import asyncio
import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from threading import Event, Thread

import pika
from database import conectar
from rabbitmq import COLA, DLQ, conectar_rabbitmq, declarar_topologia

logger = logging.getLogger("uvicorn.error")
MAX_INTENTOS = 3


def procesar(mensaje):

    if mensaje.get("simular_fallo", False):
        raise RuntimeError("Fallo simulado del envio de correo")

    with conectar() as conexion:
        existente = (
            conexion.exec_driver_sql(
                """
            SELECT id
            FROM recordatorios
            WHERE mensaje_id = ?
        """,
                (mensaje["mensaje_id"],),
            )
            .mappings()
            .fetchone()
        )

        if existente:
            print("Mensaje procesado anteriormente")
            return

        conexion.exec_driver_sql(
            """
            INSERT INTO recordatorios (
                mensaje_id,
                cita_id,
                paciente_id,
                correo,
                fecha,
                hora,
                estado,
                fecha_procesamiento
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
            (
                mensaje["mensaje_id"],
                mensaje["cita_id"],
                mensaje["paciente_id"],
                mensaje["correo"],
                mensaje["fecha"],
                mensaje["hora"],
                "ENVIADO",
                datetime.now(timezone.utc).isoformat(),
            ),
        )

    print("----------------------------------")
    print("Recordatorio procesado correctamente")
    print("Correo:", mensaje["correo"])
    print("Cita:", mensaje["cita_id"])
    print("Fecha:", mensaje["fecha"])
    print("Hora:", mensaje["hora"])
    print("----------------------------------")


def extraer_trabajo(mensaje):
    return mensaje


procesar_trabajo = procesar


def registrar_fallo(_mensaje):
    """La DLQ conserva la confirmación que agotó sus intentos."""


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
