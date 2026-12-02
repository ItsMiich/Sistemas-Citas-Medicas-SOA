import asyncio
import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from threading import Event, Thread

import pika
from database import conectar
from rabbitmq import COLA, DLQ, conectar_rabbitmq, declarar_topologia
from sqlalchemy.exc import SQLAlchemyError

logger = logging.getLogger("uvicorn.error")
MAX_INTENTOS = 3


def procesar_orden(orden_id):

    with conectar() as conexion:
        fila = (
            conexion.exec_driver_sql(
                """
            SELECT * FROM ordenes WHERE id = ?
        """,
                (orden_id,),
            )
            .mappings()
            .fetchone()
        )

    if fila is None:
        raise RuntimeError("Orden no encontrada")

    if fila["estado"] == "PROCESADA":
        print("Orden ya procesada anteriormente")
        return

    if fila["simular_fallo"]:
        raise RuntimeError("Fallo simulado del laboratorio")

    with conectar() as conexion:
        conexion.exec_driver_sql(
            """
            UPDATE ordenes
            SET estado = 'PROCESADA',
                fecha_procesamiento = ?
            WHERE id = ?
              AND estado != 'PROCESADA'
        """,
            (datetime.now(timezone.utc).isoformat(), orden_id),
        )

    print("-----------------------------------")
    print("Orden procesada correctamente")
    print("Orden:", orden_id)
    print("Estudio:", fila["estudio"])
    print("Paciente:", fila["paciente_id"])
    print("-----------------------------------")


def marcar_fallida(orden_id):
    with conectar() as conexion:
        conexion.exec_driver_sql(
            """
            UPDATE ordenes
            SET estado = 'FALLIDA'
            WHERE id = ?
              AND estado != 'PROCESADA'
        """,
            (orden_id,),
        )


def extraer_trabajo(mensaje):
    return int(mensaje["orden_id"])


procesar_trabajo = procesar_orden


def registrar_fallo(orden_id):
    try:
        marcar_fallida(orden_id)
    except SQLAlchemyError:
        logger.exception("No se pudo registrar el fallo de la orden %s", orden_id)


@asynccontextmanager
async def lifespan(_app):
    detener = Event()
    hilo = Thread(target=consumir, args=(detener,), name=COLA, daemon=True)
    hilo.start()
    try:
        yield
    finally:
        detener.set()
        await asyncio.to_thread(hilo.join, 7)


def consumir(detener):
    while not detener.is_set():
        try:
            with conectar_rabbitmq() as conexion:
                canal = conexion.channel()
                declarar_topologia(canal)
                canal.basic_qos(prefetch_count=1)
                canal.basic_consume(COLA, recibir, auto_ack=False)
                logger.info("Escuchando %s", COLA)
                while not detener.is_set() and canal.is_open:
                    conexion.process_data_events(time_limit=1)
        except (pika.exceptions.AMQPError, OSError, RuntimeError, ValueError) as error:
            logger.warning("Consumidor de %s en espera de RabbitMQ: %s", COLA, error)
            detener.wait(2)


def recibir(canal, entrega, _propiedades, cuerpo):
    etiqueta = entrega.delivery_tag
    try:
        mensaje = json.loads(cuerpo)
        if not isinstance(mensaje, dict):
            raise ValueError("El mensaje debe ser un objeto JSON")
        trabajo = extraer_trabajo(mensaje)
    except (ValueError, KeyError, TypeError):
        canal.basic_reject(etiqueta, requeue=False)
        return

    for intento in range(1, MAX_INTENTOS + 1):
        try:
            procesar_trabajo(trabajo)
        except Exception as error:
            logger.warning("%s, intento %s/%s: %s", COLA, intento, MAX_INTENTOS, error)
            if intento < MAX_INTENTOS:
                canal.connection.sleep(1)
        else:
            canal.basic_ack(etiqueta)
            return

    registrar_fallo(trabajo)
    canal.basic_reject(etiqueta, requeue=False)
    logger.warning("Mensaje rechazado hacia %s", DLQ)
