import uuid
from textwrap import dedent

from consumer import lifespan
from database import conectar, inicializar
from fastapi import FastAPI, HTTPException
from rabbitmq import publicar
from schemas import NuevoRecordatorio, PublicacionAceptada

inicializar()


app = FastAPI(
    lifespan=lifespan,
    title="Microservicio de Recordatorios",
    description=dedent("""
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
    - Consumidor: consumer.py.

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
    """).strip(),
    version="1.1.0",
    openapi_tags=[
        {"name": "Inicio", "description": "Verificación del microservicio."},
        {
            "name": "RabbitMQ",
            "description": (
                "Publicación de mensajes asíncronos en la cola de recordatorios."
            ),
        },
        {
            "name": "Recordatorios",
            "description": (
                "Consulta de recordatorios procesados y almacenados en SQLite."
            ),
        },
    ],
)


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
                    "example": {"mensaje": ("Microservicio de Recordatorios activo")}
                }
            },
        }
    },
)
def inicio():

    return {"mensaje": "Microservicio de Recordatorios activo"}


@app.post(
    "/recordatorios/publicar",
    status_code=202,
    response_model=PublicacionAceptada,
    tags=["RabbitMQ"],
    summary="Publicar un recordatorio en RabbitMQ",
    description=dedent("""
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
    """).strip(),
    responses={
        202: {
            "description": ("Solicitud aceptada y publicación en RabbitMQ ejecutada."),
            "content": {
                "application/json": {
                    "example": {
                        "mensaje": ("Recordatorio enviado a RabbitMQ"),
                        "mensaje_id": ("78725498-5566-4066-ad40-16d212aff67b"),
                        "cita_id": 1,
                        "estado": "EN_COLA",
                    }
                }
            },
        },
        503: {
            "description": (
                "No fue posible publicar el mensaje por un error de RabbitMQ."
            )
        },
        422: {"description": "Datos de entrada inválidos."},
    },
)
def publicar_recordatorio(recordatorio: NuevoRecordatorio):

    mensaje = recordatorio.model_dump()
    mensaje["mensaje_id"] = str(uuid.uuid4())

    try:
        publicar(mensaje, mensaje["mensaje_id"])
    except Exception as error:
        raise HTTPException(503, f"No se pudo publicar: {error}") from error

    return {
        "mensaje": "Recordatorio enviado a RabbitMQ",
        "mensaje_id": mensaje["mensaje_id"],
        "cita_id": mensaje["cita_id"],
        "estado": "EN_COLA",
    }


@app.get(
    "/recordatorios",
    tags=["Recordatorios"],
    summary="Consultar recordatorios procesados",
    description=dedent("""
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
    """).strip(),
    responses={
        200: {
            "description": (
                "Listado de recordatorios procesados obtenido correctamente."
            ),
            "content": {
                "application/json": {
                    "example": [
                        {
                            "id": 1,
                            "mensaje_id": "cita-confirmada-1",
                            "cita_id": 1,
                            "paciente_id": 1,
                            "correo": "paciente@example.com",
                            "fecha": "2030-05-15",
                            "hora": "09:00",
                            "estado": "ENVIADO",
                            "fecha_procesamiento": "2030-05-10T15:00:00+00:00",
                        }
                    ]
                }
            },
        }
    },
)
def listar_recordatorios():

    with conectar() as conexion:
        filas = (
            conexion.exec_driver_sql("""
            SELECT *
            FROM recordatorios
            ORDER BY id DESC
        """)
            .mappings()
            .fetchall()
        )

    return [dict(fila) for fila in filas]


@app.get(
    "/recordatorios/{recordatorio_id}",
    tags=["Recordatorios"],
    summary="Consultar un recordatorio por ID",
    description=(
        "Busca un recordatorio procesado mediante su identificador numérico en SQLite."
    ),
    responses={
        200: {
            "description": "Recordatorio encontrado.",
            "content": {
                "application/json": {
                    "example": {
                        "id": 1,
                        "mensaje_id": "cita-confirmada-1",
                        "cita_id": 1,
                        "paciente_id": 1,
                        "correo": "paciente@example.com",
                        "fecha": "2030-05-15",
                        "hora": "09:00",
                        "estado": "ENVIADO",
                        "fecha_procesamiento": "2030-05-10T15:00:00+00:00",
                    }
                }
            },
        },
        404: {"description": "Recordatorio no encontrado."},
        422: {"description": "Identificador inválido."},
    },
)
def consultar_recordatorio(recordatorio_id: int):

    with conectar() as conexion:
        fila = (
            conexion.exec_driver_sql(
                """
            SELECT *
            FROM recordatorios
            WHERE id = ?
        """,
                (recordatorio_id,),
            )
            .mappings()
            .fetchone()
        )

    if fila is None:
        raise HTTPException(status_code=404, detail="Recordatorio no encontrado")

    return dict(fila)
