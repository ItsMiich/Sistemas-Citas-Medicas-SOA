import json
import os
from pathlib import Path

import pika
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env", encoding="utf-8-sig")

COLA = "laboratorio_queue"
DLQ = "laboratorio_dlq"
EXCHANGE = "laboratorio_eventos"
ROUTING_KEY = "orden.registrada"
DLX = "laboratorio_dlx"
RUTA_FALLIDA = "fallido"


def conectar_rabbitmq():
    usuario = os.getenv("RABBITMQ_USER")
    password = os.getenv("RABBITMQ_PASSWORD")
    if not usuario or not password:
        raise RuntimeError("Configura RABBITMQ_USER y RABBITMQ_PASSWORD en .env")
    return pika.BlockingConnection(
        pika.ConnectionParameters(
            host=os.getenv("RABBITMQ_HOST", "127.0.0.1"),
            port=int(os.getenv("RABBITMQ_PORT", "5672")),
            credentials=pika.PlainCredentials(usuario, password),
            connection_attempts=1,
            socket_timeout=2,
            stack_timeout=4,
            blocked_connection_timeout=3,
            heartbeat=30,
        )
    )


def declarar_topologia(canal):
    canal.exchange_declare(EXCHANGE, exchange_type="direct", durable=True)
    canal.exchange_declare(DLX, exchange_type="direct", durable=True)
    canal.queue_declare(DLQ, durable=True)
    canal.queue_bind(DLQ, DLX, RUTA_FALLIDA)
    canal.queue_declare(
        COLA,
        durable=True,
        arguments={
            "x-dead-letter-exchange": DLX,
            "x-dead-letter-routing-key": RUTA_FALLIDA,
        },
    )
    canal.queue_bind(COLA, EXCHANGE, ROUTING_KEY)


def publicar(mensaje, mensaje_id):
    with conectar_rabbitmq() as conexion:
        canal = conexion.channel()
        declarar_topologia(canal)
        canal.confirm_delivery()
        canal.basic_publish(
            exchange=EXCHANGE,
            routing_key=ROUTING_KEY,
            body=json.dumps(mensaje, ensure_ascii=False).encode(),
            properties=pika.BasicProperties(
                content_type="application/json",
                delivery_mode=2,
                message_id=mensaje_id,
            ),
            mandatory=True,
        )
