
import os
from pathlib import Path
from datetime import datetime, timezone
from contextlib import contextmanager
import sqlite3
import pika
import json
import time
import os

# =====================================
# CONFIGURACIÓN
# =====================================

DB_PATH = Path(__file__).resolve().parent / "recordatorios.db"

COLA = "recordatorios_queue"
DLQ = "citas_dlq"
DLX = "citas_dlx"

MAX_INTENTOS = 3


# =====================================
# CONEXIÓN SQLITE
# =====================================

@contextmanager
def conectar():
    conexion = sqlite3.connect(DB_PATH, timeout=10)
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
            CREATE TABLE IF NOT EXISTS recordatorios (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                mensaje_id TEXT NOT NULL UNIQUE,
                cita_id INTEGER NOT NULL,
                paciente_id INTEGER NOT NULL,
                correo TEXT NOT NULL,
                fecha TEXT NOT NULL,
                hora TEXT NOT NULL,
                estado TEXT NOT NULL,
                fecha_procesamiento TEXT NOT NULL
            )
        """)


# =====================================
# CONEXIÓN RABBITMQ
# =====================================

def conexion_rabbitmq():
    parametros = pika.ConnectionParameters(
        host="localhost",
        port=5672,
        credentials=pika.PlainCredentials(
            os.environ["RABBITMQ_USER"],
            os.environ["RABBITMQ_PASSWORD"],
        ),
        heartbeat=60,
        blocked_connection_timeout=10
    )

    return pika.BlockingConnection(parametros)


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
# PROCESAR RECORDATORIO
# =====================================

def procesar(mensaje):

    if mensaje.get("simular_fallo", False):
        raise RuntimeError(
            "Fallo simulado del envio de correo"
        )

    with conectar() as conexion:

        existente = conexion.execute("""
            SELECT id
            FROM recordatorios
            WHERE mensaje_id = ?
        """, (mensaje["mensaje_id"],)).fetchone()

        if existente:
            print("Mensaje procesado anteriormente")
            return

        conexion.execute("""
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
        """, (
            mensaje["mensaje_id"],
            mensaje["cita_id"],
            mensaje["paciente_id"],
            mensaje["correo"],
            mensaje["fecha"],
            mensaje["hora"],
            "ENVIADO",
            datetime.now(timezone.utc).isoformat()
        ))

    print("----------------------------------")
    print("Recordatorio procesado correctamente")
    print("Correo:", mensaje["correo"])
    print("Cita:", mensaje["cita_id"])
    print("Fecha:", mensaje["fecha"])
    print("Hora:", mensaje["hora"])
    print("----------------------------------")


# =====================================
# WORKER
# =====================================

def iniciar_worker():

    crear_tabla()

    conexion = conexion_rabbitmq()
    canal = conexion.channel()

    declarar_colas(canal)

    canal.basic_qos(prefetch_count=1)

    print("=================================")
    print("WORKER DE RECORDATORIOS INICIADO")
    print("=================================")
    print("Esperando mensajes de RabbitMQ...")
    print("Presiona Ctrl+C para detener")
    print("")

    def recibir(ch, method, properties, body):

        try:
            mensaje = json.loads(
                body.decode("utf-8")
            )
        except (UnicodeDecodeError, ValueError) as error:
            print("Mensaje JSON invalido:", error)

            ch.basic_reject(
                delivery_tag=method.delivery_tag,
                requeue=False
            )
            return

        procesado = False

        for intento in range(1, MAX_INTENTOS + 1):

            try:
                print(
                    f"Procesando mensaje. "
                    f"Intento {intento} de {MAX_INTENTOS}"
                )

                procesar(mensaje)

                procesado = True
                break

            except Exception as error:

                print(
                    f"Error en intento {intento}: {error}"
                )

                if intento < MAX_INTENTOS:
                    print("Preparando siguiente intento...")
                    time.sleep(1)

        if procesado:

            ch.basic_ack(
                delivery_tag=method.delivery_tag
            )

            print("Mensaje confirmado correctamente")
            print("")

        else:

            print("=================================")
            print("SE ALCANZARON LOS 3 INTENTOS")
            print("ENVIANDO MENSAJE A CITAS_DLQ")
            print("=================================")

            ch.basic_reject(
                delivery_tag=method.delivery_tag,
                requeue=False
            )

    canal.basic_consume(
        queue=COLA,
        on_message_callback=recibir,
        auto_ack=False
    )

    try:
        canal.start_consuming()

    except KeyboardInterrupt:
        print("\nDeteniendo Worker...")

        if canal.is_open:
            canal.stop_consuming()

    finally:
        if conexion.is_open:
            conexion.close()

        print("Worker detenido")


if __name__ == "__main__":
    iniciar_worker()
