
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, ConfigDict
from pathlib import Path
from contextlib import contextmanager
from datetime import datetime, timezone
import sqlite3
import requests
import pika
import json
import os


# =====================================
# CONFIGURACION Y DOCUMENTACION
# =====================================

app = FastAPI(
    title="Microservicio de Laboratorio",
    description="""
    ## Sistema de Citas Médicas y Laboratorio

    Microservicio encargado de registrar y procesar
    órdenes de estudios de laboratorio mediante
    comunicación síncrona y asíncrona.

    ### Funcionalidades
    - Registrar órdenes de estudios.
    - Validar citas médicas confirmadas.
    - Verificar que el paciente corresponda a la cita.
    - Publicar órdenes en RabbitMQ.
    - Consultar órdenes registradas.
    - Reintentar la publicación de órdenes pendientes.
    - Gestionar mensajes fallidos mediante una DLQ.

    ### Arquitectura
    - Framework: FastAPI.
    - Base de datos: SQLite (laboratorio.db).
    - Puerto: 8006.
    - Comunicación síncrona: HTTP REST.
    - Comunicación asíncrona: RabbitMQ.
    - Consumidor: worker.py.

    ### Microservicio relacionado
    - Orquestador de Citas: puerto 8003.

    ### Configuración RabbitMQ
    - Cola principal: laboratorio_queue.
    - Dead Letter Exchange: laboratorio_dlx.
    - Dead Letter Queue: laboratorio_dlq.
    - Routing key de fallos: fallido.

    ### Funcionamiento
    Antes de registrar una orden, el servicio consulta
    al Orquestador para comprobar que la cita exista,
    esté confirmada y corresponda al paciente.

    Después guarda la orden en SQLite e intenta
    publicarla en RabbitMQ.

    El Worker se encarga del procesamiento asíncrono.
    Los mensajes rechazados sin reencolamiento pueden
    enviarse a la Dead Letter Queue.

    **Nota:** El procesamiento de estudios es simulado.
    """,
    version="1.1.0",
    openapi_tags=[
        {
            "name": "Inicio",
            "description": "Verificación del microservicio."
        },
        {
            "name": "Ordenes",
            "description": (
                "Registro y consulta de órdenes "
                "de estudios de laboratorio."
            )
        },
        {
            "name": "RabbitMQ",
            "description": (
                "Publicación y reintento de mensajes "
                "para procesamiento asíncrono."
            )
        }
    ]
)

DB = Path(__file__).resolve().parent / "laboratorio.db"

CITAS_URL = "http://127.0.0.1:8003"

COLA = "laboratorio_queue"
DLQ = "laboratorio_dlq"
DLX = "laboratorio_dlx"


# =====================================
# MODELO PYDANTIC CON EJEMPLOS
# =====================================

class NuevaOrden(BaseModel):

    cita_id: int = Field(
        gt=0,
        description=(
            "Identificador de una cita existente "
            "y confirmada en el Orquestador."
        ),
        examples=[1]
    )

    paciente_id: int = Field(
        gt=0,
        description=(
            "Identificador del paciente. Debe coincidir "
            "con el paciente registrado en la cita."
        ),
        examples=[1]
    )

    estudio: str = Field(
        min_length=2,
        description="Nombre del estudio solicitado.",
        examples=["Biometría hemática"]
    )

    observaciones: str = Field(
        default="",
        description=(
            "Indicaciones u observaciones adicionales "
            "para el estudio de laboratorio."
        ),
        examples=["Paciente en ayuno de 8 horas"]
    )

    simular_fallo: bool = Field(
        default=False,
        description=(
            "Permite simular un error durante el "
            "procesamiento de la orden por el Worker. "
            "Se utiliza para probar la DLQ."
        ),
        examples=[False]
    )

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "cita_id": 1,
                    "paciente_id": 1,
                    "estudio": "Biometría hemática",
                    "observaciones": (
                        "Paciente en ayuno de 8 horas"
                    ),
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


# =====================================
# CREACION DE TABLA
# =====================================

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


crear_tabla()


# =====================================
# FUNCIONES AUXILIARES
# =====================================

def ahora():
    return datetime.now(timezone.utc).isoformat()


def preparar_orden(fila):
    orden = dict(fila)
    orden["simular_fallo"] = bool(
        orden["simular_fallo"]
    )
    return orden


# =====================================
# CONEXION A RABBITMQ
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


# =====================================
# DECLARACION DE COLAS Y DLQ
# =====================================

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
# PUBLICACION DE ORDEN
# =====================================

def publicar_orden(orden_id):

    with conectar() as conexion:
        fila = conexion.execute(
            "SELECT * FROM ordenes WHERE id = ?",
            (orden_id,)
        ).fetchone()

    if fila is None:
        raise HTTPException(
            404,
            "Orden no encontrada"
        )

    if fila["estado"] not in ("PENDIENTE",):
        raise HTTPException(
            409,
            "La orden ya fue enviada o procesada"
        )

    mensaje = {
        "orden_id": fila["id"]
    }

    conexion_rabbit = None

    try:
        conexion_rabbit = conectar_rabbitmq()
        canal = conexion_rabbit.channel()

        declarar_colas(canal)
        canal.confirm_delivery()

        canal.basic_publish(
            exchange="",
            routing_key=COLA,
            body=json.dumps(mensaje).encode("utf-8"),
            properties=pika.BasicProperties(
                delivery_mode=2,
                content_type="application/json",
                message_id=str(orden_id)
            ),
            mandatory=True
        )

    except Exception as error:

        return {
            "orden_id": orden_id,
            "estado": "PENDIENTE",
            "detalle": (
                f"Publicacion pendiente: {error}"
            )
        }

    finally:
        if conexion_rabbit and conexion_rabbit.is_open:
            conexion_rabbit.close()

    # El Worker puede procesar la orden antes
    # de que se actualice este estado.

    with conectar() as conexion:
        conexion.execute("""
            UPDATE ordenes
            SET estado = 'EN_COLA'
            WHERE id = ?
              AND estado = 'PENDIENTE'
        """, (orden_id,))

    return {
        "orden_id": orden_id,
        "estado": "PUBLICADA",
        "mensaje": "Orden aceptada por RabbitMQ"
    }


# =====================================
# ESTADO DEL MICROSERVICIO
# =====================================

@app.get(
    "/",
    tags=["Inicio"],
    summary="Verificar funcionamiento de Laboratorio",
    description=(
        "Comprueba que la API de Laboratorio está "
        "activa. No verifica el estado de RabbitMQ "
        "ni del Orquestador."
    ),
    responses={
        200: {
            "description": "Microservicio activo.",
            "content": {
                "application/json": {
                    "example": {
                        "mensaje": "Laboratorio activo"
                    }
                }
            }
        }
    }
)
def inicio():

    return {
        "mensaje": "Laboratorio activo"
    }


# =====================================
# REGISTRAR ORDEN DE LABORATORIO
# =====================================

@app.post(
    "/ordenes",
    status_code=201,
    tags=["Ordenes"],
    summary="Registrar una orden de laboratorio",
    description="""
    Registra una orden de estudios asociada
    a una cita médica confirmada.

    ### Flujo de operación
    1. Consulta la cita en el Orquestador mediante HTTP.
    2. Comprueba que la cita exista.
    3. Verifica que el paciente corresponda a la cita.
    4. Comprueba que la cita esté CONFIRMADA.
    5. Registra la orden en SQLite.
    6. Intenta publicar la orden en RabbitMQ.

    ### Publicación asíncrona
    Si RabbitMQ acepta la publicación, la respuesta
    incluye `estado_publicacion = PUBLICADA`.

    Si la publicación falla, la orden permanece
    registrada y su publicación queda PENDIENTE.

    La respuesta HTTP 201 confirma el registro
    de la orden, no que el Worker haya terminado
    de procesar el estudio.

    ### Pruebas de fallos
    El campo `simular_fallo` permite probar errores
    durante el procesamiento asíncrono y la DLQ.
    """,
    responses={
        201: {
            "description": (
                "Orden registrada. La publicación puede "
                "estar PUBLICADA o PENDIENTE."
            ),
            "content": {
                "application/json": {
                    "example": {
                        "orden_id": 1,
                        "estado_publicacion": "PUBLICADA",
                        "mensaje": (
                            "Orden registrada correctamente"
                        )
                    }
                }
            }
        },
        400: {
            "description": (
                "Paciente diferente al de la cita "
                "o cita no confirmada."
            )
        },
        404: {
            "description": "La cita no existe."
        },
        502: {
            "description": (
                "No se pudo consultar correctamente "
                "la cita en el Orquestador."
            )
        },
        503: {
            "description": (
                "El Orquestador de Citas no está disponible."
            )
        },
        422: {
            "description": "Datos de entrada inválidos."
        }
    }
)
def registrar_orden(orden: NuevaOrden):

    # 1. VALIDAR CITA MEDIANTE HTTP REST

    try:
        respuesta = requests.get(
            f"{CITAS_URL}/citas/{orden.cita_id}",
            timeout=5
        )

    except requests.RequestException:
        raise HTTPException(
            503,
            "Orquestador de Citas no disponible"
        )

    if respuesta.status_code == 404:
        raise HTTPException(
            404,
            "La cita no existe"
        )

    if not respuesta.ok:
        raise HTTPException(
            502,
            "No se pudo consultar la cita"
        )

    cita = respuesta.json()

    # 2. VALIDAR PACIENTE

    if cita["paciente_id"] != orden.paciente_id:
        raise HTTPException(
            400,
            "El paciente no corresponde a la cita"
        )

    # 3. VALIDAR CONFIRMACION

    if cita["estado"] != "CONFIRMADA":
        raise HTTPException(
            400,
            "La cita no esta confirmada"
        )

    # 4. GUARDAR ORDEN EN SQLITE

    with conectar() as conexion:

        cursor = conexion.execute("""
            INSERT INTO ordenes (
                cita_id,
                paciente_id,
                estudio,
                observaciones,
                simular_fallo,
                estado,
                fecha_creacion
            )
            VALUES (?, ?, ?, ?, ?, 'PENDIENTE', ?)
        """, (
            orden.cita_id,
            orden.paciente_id,
            orden.estudio,
            orden.observaciones,
            int(orden.simular_fallo),
            ahora()
        ))

        orden_id = cursor.lastrowid

    # 5. PUBLICAR EN RABBITMQ

    publicacion = publicar_orden(orden_id)

    return {
        "orden_id": orden_id,
        "estado_publicacion": publicacion["estado"],
        "mensaje": "Orden registrada correctamente"
    }


# =====================================
# CONSULTAR TODAS LAS ORDENES
# =====================================

@app.get(
    "/ordenes",
    tags=["Ordenes"],
    summary="Consultar órdenes de laboratorio",
    description="""
    Devuelve todas las órdenes registradas
    en la base de datos SQLite.

    ### Información consultada
    - ID de la orden y de la cita.
    - Paciente y estudio solicitado.
    - Observaciones.
    - Indicador de simulación de fallos.
    - Estado actual de la orden.
    - Fechas de creación y procesamiento.

    La información se ordena del registro
    más reciente al más antiguo.
    """,
    responses={
        200: {
            "description": (
                "Listado de órdenes obtenido correctamente."
            )
        }
    }
)
def listar_ordenes():

    with conectar() as conexion:

        filas = conexion.execute("""
            SELECT *
            FROM ordenes
            ORDER BY id DESC
        """).fetchall()

    return [
        preparar_orden(fila)
        for fila in filas
    ]


# =====================================
# CONSULTAR ORDEN POR ID
# =====================================

@app.get(
    "/ordenes/{orden_id}",
    tags=["Ordenes"],
    summary="Consultar una orden por ID",
    description=(
        "Obtiene los detalles de una orden de laboratorio "
        "mediante su identificador numérico."
    ),
    responses={
        200: {
            "description": "Orden encontrada."
        },
        404: {
            "description": "Orden no encontrada."
        },
        422: {
            "description": "Identificador inválido."
        }
    }
)
def consultar_orden(orden_id: int):

    with conectar() as conexion:

        fila = conexion.execute("""
            SELECT *
            FROM ordenes
            WHERE id = ?
        """, (orden_id,)).fetchone()

    if fila is None:
        raise HTTPException(
            404,
            "Orden no encontrada"
        )

    return preparar_orden(fila)


# =====================================
# REINTENTAR PUBLICACION
# =====================================

@app.post(
    "/ordenes/{orden_id}/reintentar",
    tags=["RabbitMQ"],
    summary="Reintentar publicación de una orden",
    description="""
    Permite volver a intentar la publicación
    de una orden que permanece PENDIENTE.

    ### Funcionamiento
    1. Busca la orden en SQLite.
    2. Comprueba que su estado sea PENDIENTE.
    3. Intenta conectarse a RabbitMQ.
    4. Publica el mensaje en la cola principal.
    5. Actualiza el estado cuando corresponde.

    ### Restricciones
    No permite republicar órdenes que ya tienen
    otro estado, como EN_COLA o PROCESADA.

    Si RabbitMQ no está disponible, devuelve
    un resultado con estado PENDIENTE y el detalle
    del error.

    El reintento no crea otra orden.
    """,
    responses={
        200: {
            "description": (
                "Resultado del reintento: "
                "PUBLICADA o PENDIENTE."
            )
        },
        404: {
            "description": "Orden no encontrada."
        },
        409: {
            "description": (
                "La orden ya fue enviada o procesada."
            )
        },
        422: {
            "description": "Identificador inválido."
        }
    }
)
def reintentar_publicacion(orden_id: int):

    return publicar_orden(orden_id)
