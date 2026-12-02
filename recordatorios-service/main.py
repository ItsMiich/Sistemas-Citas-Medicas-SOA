
import os

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, ConfigDict
from pathlib import Path
from contextlib import contextmanager
from datetime import datetime, timezone
import sqlite3
import json
import uuid
import pika
import os


# =====================================
# CONFIGURACION Y DOCUMENTACION
# =====================================

app = FastAPI(
    title="Microservicio de Recordatorios",
    description="""
    ## Sistema de Citas Médicas y Laboratorio

    Microservicio encargado de gestionar recordatorios
    de citas médicas mediante mensajería asíncrona.

    ### Funcionalidades
    - Recibir solicitudes de recordatorios.
    - Publicar mensajes en RabbitMQ.
    - Permitir procesamiento mediante un Worker.
    - Consultar los recordatorios procesados.
    - Gestionar mensajes fallidos mediante una DLQ.

    ### Arquitectura
    - Framework: FastAPI.
    - Base de datos: SQLite (recordatorios.db).
    - Puerto: 8005.
    - Comunicación: HTTP REST y RabbitMQ.
    - Consumidor: worker.py.

    ### RabbitMQ
    - Cola principal: recordatorios_queue.
    - Dead Letter Exchange: citas_dlx.
    - Dead Letter Queue: citas_dlq.
    - Routing key de fallos: fallido.

    ### Funcionamiento
    El Orquestador de Citas solicita la publicación
    del recordatorio mediante HTTP REST.

    Este microservicio publica el mensaje en RabbitMQ
    y responde con HTTP 202.

    Posteriormente, el Worker consume los mensajes
    y registra los recordatorios procesados en SQLite.

    Los mensajes rechazados sin reencolamiento
    se envían a la Dead Letter Queue.

    **Nota:** El servicio simula el procesamiento
    de recordatorios; no envía correos electrónicos reales.
    """,
    version="1.1.0",
    openapi_tags=[
        {
            "name": "Inicio",
            "description": "Verificación del microservicio."
        },
        {
            "name": "RabbitMQ",
            "description": (
                "Publicación de mensajes asíncronos "
                "en la cola de recordatorios."
            )
        },
        {
            "name": "Recordatorios",
            "description": (
                "Consulta de recordatorios procesados "
                "y almacenados en SQLite."
            )
        }
    ]
)

DB_PATH = Path(__file__).resolve().parent / "recordatorios.db"

COLA = "recordatorios_queue"
DLQ = "citas_dlq"
DLX = "citas_dlx"


# =====================================
# MODELO PYDANTIC CON EJEMPLOS
# =====================================

class NuevoRecordatorio(BaseModel):

    cita_id: int = Field(
        gt=0,
        description="Identificador de la cita médica.",
        examples=[1]
    )

    paciente_id: int = Field(
        gt=0,
        description="Identificador del paciente.",
        examples=[1]
    )

    correo: str = Field(
        min_length=3,
        description="Correo de destino del recordatorio simulado.",
        examples=["paciente@ejemplo.com"]
    )

    fecha: str = Field(
        min_length=1,
        description="Fecha de la cita médica.",
        examples=["2026-12-15"]
    )

    hora: str = Field(
        min_length=1,
        description="Hora programada de la cita.",
        examples=["10:00"]
    )

    simular_fallo: bool = Field(
        default=False,
        description=(
            "Permite simular un fallo en el Worker. "
            "Cuando es true, el consumidor puede rechazar "
            "el mensaje y enviarlo a la DLQ."
        ),
        examples=[False]
    )

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "cita_id": 1,
                    "paciente_id": 1,
                    "correo": "paciente@ejemplo.com",
                    "fecha": "2026-12-15",
                    "hora": "10:00",
                    "simular_fallo": False
                }
            ]
        }
    )


# =====================================
# BASE DE DATOS SQLITE
# =====================================

@contextmanager
def conectar():

    conexion = sqlite3.connect(
        DB_PATH,
        timeout=10
    )

    conexion.row_factory = sqlite3.Row

    try:
        yield conexion
        conexion.commit()

    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()


# =====================================
# CREACION DE TABLA
# =====================================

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


crear_tabla()


# =====================================
# CONEXION A RABBITMQ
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


# =====================================
# DECLARACION DE COLAS Y DLQ
# =====================================

def declarar_colas(canal):

    # Exchange de mensajes fallidos.
    canal.exchange_declare(
        exchange=DLX,
        exchange_type="direct",
        durable=True
    )

    # Cola de mensajes fallidos.
    canal.queue_declare(
        queue=DLQ,
        durable=True
    )

    canal.queue_bind(
        queue=DLQ,
        exchange=DLX,
        routing_key="fallido"
    )

    # Cola principal con configuracion de DLQ.
    canal.queue_declare(
        queue=COLA,
        durable=True,
        arguments={
            "x-dead-letter-exchange": DLX,
            "x-dead-letter-routing-key": "fallido"
        }
    )


# =====================================
# ESTADO DEL MICROSERVICIO
# =====================================

@app.get(
    "/",
    tags=["Inicio"],
    summary="Verificar funcionamiento del servicio",
    description=(
        "Comprueba que la API de Recordatorios "
        "se encuentra activa. "
        "No verifica la conexión con RabbitMQ."
    ),
    responses={
        200: {
            "description": "API funcionando correctamente.",
            "content": {
                "application/json": {
                    "example": {
                        "mensaje": (
                            "Microservicio de Recordatorios activo"
                        )
                    }
                }
            }
        }
    }
)
def inicio():

    return {
        "mensaje": "Microservicio de Recordatorios activo"
    }


# =====================================
# PUBLICAR RECORDATORIO EN RABBITMQ
# =====================================

@app.post(
    "/recordatorios/publicar",
    status_code=202,
    tags=["RabbitMQ"],
    summary="Publicar un recordatorio en RabbitMQ",
    description="""
    Recibe la información de una cita médica
    y publica un mensaje en RabbitMQ.

    ### Flujo de operación
    1. Valida los datos del recordatorio.
    2. Genera un identificador UUID para el mensaje.
    3. Establece conexión con RabbitMQ.
    4. Declara la cola principal y la DLQ.
    5. Publica un mensaje persistente.
    6. Responde con HTTP 202.

    ### Procesamiento asíncrono
    El mensaje permanece en la cola hasta que
    el Worker lo consume.

    La respuesta HTTP 202 indica que la solicitud
    fue aceptada para su procesamiento, no que
    el recordatorio ya fue procesado.

    ### Simulación de fallos
    El campo simular_fallo permite generar
    mensajes de prueba que pueden terminar
    en la Dead Letter Queue.

    ### Estados
    - EN_COLA: mensaje publicado por la API.
    - Los resultados del procesamiento se consultan
      mediante los endpoints de Recordatorios.
    """,
    responses={
        202: {
            "description": (
                "Solicitud aceptada y publicación "
                "en RabbitMQ ejecutada."
            ),
            "content": {
                "application/json": {
                    "example": {
                        "mensaje": (
                            "Recordatorio enviado a RabbitMQ"
                        ),
                        "mensaje_id": (
                            "78725498-5566-4066-ad40-16d212aff67b"
                        ),
                        "cita_id": 1,
                        "estado": "EN_COLA"
                    }
                }
            }
        },
        503: {
            "description": (
                "No fue posible publicar el mensaje "
                "por un error de RabbitMQ."
            )
        },
        422: {
            "description": "Datos de entrada inválidos."
        }
    }
)
def publicar_recordatorio(
    recordatorio: NuevoRecordatorio
):

    mensaje = recordatorio.model_dump()
    mensaje["mensaje_id"] = str(uuid.uuid4())

    conexion = None

    try:
        conexion = conexion_rabbitmq()
        canal = conexion.channel()

        declarar_colas(canal)

        canal.basic_publish(
            exchange="",
            routing_key=COLA,
            body=json.dumps(mensaje).encode("utf-8"),
            properties=pika.BasicProperties(
                delivery_mode=2,
                content_type="application/json",
                message_id=mensaje["mensaje_id"]
            ),
            mandatory=True
        )

    except Exception as error:

        raise HTTPException(
            status_code=503,
            detail=f"No se pudo publicar: {error}"
        )

    finally:

        if conexion and conexion.is_open:
            conexion.close()

    return {
        "mensaje": "Recordatorio enviado a RabbitMQ",
        "mensaje_id": mensaje["mensaje_id"],
        "cita_id": mensaje["cita_id"],
        "estado": "EN_COLA"
    }


# =====================================
# CONSULTAR TODOS LOS RECORDATORIOS
# =====================================

@app.get(
    "/recordatorios",
    tags=["Recordatorios"],
    summary="Consultar recordatorios procesados",
    description="""
    Obtiene los recordatorios registrados
    por el Worker en SQLite.

    La lista se ordena del registro más reciente
    al más antiguo.

    ### Información devuelta
    - Identificador del recordatorio.
    - Identificador del mensaje RabbitMQ.
    - Identificadores de cita y paciente.
    - Correo, fecha y hora.
    - Estado del procesamiento.
    - Fecha de procesamiento.

    Los mensajes que todavía están en la cola
    no necesariamente aparecen en esta consulta.
    """,
    responses={
        200: {
            "description": (
                "Listado de recordatorios procesados "
                "obtenido correctamente."
            )
        }
    }
)
def listar_recordatorios():

    with conectar() as conexion:

        filas = conexion.execute("""
            SELECT *
            FROM recordatorios
            ORDER BY id DESC
        """).fetchall()

    return [dict(fila) for fila in filas]


# =====================================
# CONSULTAR RECORDATORIO POR ID
# =====================================

@app.get(
    "/recordatorios/{recordatorio_id}",
    tags=["Recordatorios"],
    summary="Consultar un recordatorio por ID",
    description=(
        "Busca un recordatorio procesado mediante "
        "su identificador numérico en SQLite."
    ),
    responses={
        200: {
            "description": "Recordatorio encontrado."
        },
        404: {
            "description": "Recordatorio no encontrado."
        },
        422: {
            "description": "Identificador inválido."
        }
    }
)
def consultar_recordatorio(recordatorio_id: int):

    with conectar() as conexion:

        fila = conexion.execute("""
            SELECT *
            FROM recordatorios
            WHERE id = ?
        """, (recordatorio_id,)).fetchone()

    if fila is None:

        raise HTTPException(
            status_code=404,
            detail="Recordatorio no encontrado"
        )

    return dict(fila)
