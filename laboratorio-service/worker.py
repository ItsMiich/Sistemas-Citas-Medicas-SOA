
import os
from pathlib import Path
from contextlib import contextmanager
from datetime import datetime, timezone
import sqlite3
import pika
import json
import time
import os

DB = Path(__file__).resolve().parent / "laboratorio.db"

COLA = "laboratorio_queue"
DLQ = "laboratorio_dlq"
DLX = "laboratorio_dlx"
MAX_INTENTOS = 3


# =====================================
# SQLITE
# =====================================

@contextmanager
def conectar():
    conexion = sqlite3.connect(DB, timeout=10)
    conexion.row_factory = sqlite3.Row

    try:
        yield conexion
        conexion.commit()
    except Exception:
        conexion.rollback()
        raise
    finally:
        conexion.close()


def crear_tabla():
    with conectar() as conexion:
        conexion.execute("""
            CREATE TABLE IF NOT EXISTS ordenes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cita_id INTEGER NOT NULL,
                paciente_id INTEGER NOT NULL,
                estudio TEXT NOT NULL,
                observaciones TEXT,
                simular_fallo INTEGER NOT NULL DEFAULT 0,
                estado TEXT NOT NULL DEFAULT 'PENDIENTE',
                fecha_creacion TEXT NOT NULL,
                fecha_procesamiento TEXT
            )
        """)


# =====================================
# RABBITMQ
# =====================================

def conectar_rabbitmq():
    return pika.BlockingConnection(
        pika.ConnectionParameters(
            host="localhost",
            port=5672,
            credentials=pika.PlainCredentials(
                os.environ["RABBITMQ_USER"],
                os.environ["RABBITMQ_PASSWORD"],
            ),
            heartbeat=60,
            blocked_connection_timeout=10
        )
    )


def declarar_colas(canal):
    canal.exchange_declare(
        exchange=DLX,
        exchange_type="direct",
        durable=True
    )

    canal.queue_declare(
        queue=DLQ,
        durable=True
    )

    canal.queue_bind(
        queue=DLQ,
        exchange=DLX,
        routing_key="fallido"
    )

    canal.queue_declare(
        queue=COLA,
        durable=True,
        arguments={
            "x-dead-letter-exchange": DLX,
            "x-dead-letter-routing-key": "fallido"
        }
    )


# =====================================
# PROCESAR ORDEN
# =====================================

def procesar_orden(orden_id):

    with conectar() as conexion:
        fila = conexion.execute("""
            SELECT * FROM ordenes WHERE id = ?
        """, (orden_id,)).fetchone()

    if fila is None:
        raise RuntimeError("Orden no encontrada")

    if fila["estado"] == "PROCESADA":
        print("Orden ya procesada anteriormente")
        return

    if fila["simular_fallo"]:
        raise RuntimeError(
            "Fallo simulado del laboratorio"
        )

    with conectar() as conexion:
        conexion.execute("""
            UPDATE ordenes
            SET estado = 'PROCESADA',
                fecha_procesamiento = ?
            WHERE id = ?
              AND estado != 'PROCESADA'
        """, (
            datetime.now(timezone.utc).isoformat(),
            orden_id
        ))

    print("-----------------------------------")
    print("Orden procesada correctamente")
    print("Orden:", orden_id)
    print("Estudio:", fila["estudio"])
    print("Paciente:", fila["paciente_id"])
    print("-----------------------------------")


def marcar_fallida(orden_id):
    with conectar() as conexion:
        conexion.execute("""
            UPDATE ordenes
            SET estado = 'FALLIDA'
            WHERE id = ?
              AND estado != 'PROCESADA'
        """, (orden_id,))


# =====================================
# CONSUMIDOR
# =====================================

def iniciar_worker():

    crear_tabla()

    conexion = conectar_rabbitmq()
    canal = conexion.channel()

    declarar_colas(canal)
    canal.basic_qos(prefetch_count=1)

    def recibir(ch, method, properties, body):

        try:
            mensaje = json.loads(
                body.decode("utf-8")
            )
            orden_id = int(mensaje["orden_id"])

        except (ValueError, KeyError, TypeError) as error:
            print("Mensaje invalido:", error)
            ch.basic_reject(
                delivery_tag=method.delivery_tag,
                requeue=False
            )
            return

        for intento in range(1, MAX_INTENTOS + 1):

            try:
                print(
                    f"Procesando orden {orden_id}. "
                    f"Intento {intento} de {MAX_INTENTOS}"
                )

                procesar_orden(orden_id)

                ch.basic_ack(
                    delivery_tag=method.delivery_tag
                )

                print("Mensaje confirmado")
                return

            except Exception as error:
                print("Error:", error)

                if intento < MAX_INTENTOS:
                    time.sleep(1)

        try:
            marcar_fallida(orden_id)
        except sqlite3.Error as error:
            print("No se pudo guardar estado:", error)
            ch.basic_nack(
                delivery_tag=method.delivery_tag,
                requeue=True
            )
            return

        print("Tres intentos fallidos")
        print("Enviando mensaje a laboratorio_dlq")

        ch.basic_reject(
            delivery_tag=method.delivery_tag,
            requeue=False
        )

    canal.basic_consume(
        queue=COLA,
        on_message_callback=recibir,
        auto_ack=False
    )

    print("==================================")
    print("WORKER DE LABORATORIO INICIADO")
    print("==================================")
    print("Esperando ordenes de RabbitMQ...")

    try:
        canal.start_consuming()
    except KeyboardInterrupt:
        if canal.is_open:
            canal.stop_consuming()
    finally:
        if conexion.is_open:
            conexion.close()

        print("Worker detenido")


if __name__ == "__main__":
    iniciar_worker()
