
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, ConfigDict
from typing import Literal
from pathlib import Path
from contextlib import contextmanager
from datetime import datetime, timezone, date
from decimal import Decimal
import sqlite3
import requests
import uuid
import json


# ==========================================
# CONFIGURACION Y DOCUMENTACION GENERAL
# ==========================================

app = FastAPI(
    title="Microservicio Orquestador de Citas",
    description="""
    ## Sistema de Citas Médicas y Laboratorio

    Microservicio encargado de coordinar el registro
    de citas médicas mediante comunicación HTTP REST.

    ### Funcionalidades
    - Validar pacientes y médicos activos.
    - Comprobar disponibilidad de horarios.
    - Bloquear horarios temporalmente.
    - Procesar pagos simulados.
    - Confirmar citas médicas.
    - Ejecutar operaciones compensatorias.
    - Publicar recordatorios automáticamente.
    - Consultar citas y notificaciones.
    - Reintentar notificaciones pendientes.

    ### Arquitectura
    - Framework: FastAPI.
    - Base de datos: SQLite (citas.db).
    - Puerto: 8003.
    - Comunicación síncrona: HTTP REST.
    - Comunicación asíncrona: RabbitMQ, mediante
      el microservicio de Recordatorios.

    ### Microservicios relacionados
    - Médicos y Agendas: puerto 8001.
    - Pacientes: puerto 8002.
    - Facturación y Cobro: puerto 8004.
    - Recordatorios: puerto 8005.

    ### Manejo de errores
    Cuando un pago es rechazado, el Orquestador
    libera el horario previamente bloqueado.

    Si la publicación del recordatorio falla después
    de registrar la cita, la notificación queda
    pendiente para su posterior reintento.
    """,
    version="1.1.0",
    openapi_tags=[
        {
            "name": "Inicio",
            "description": "Verificación del Orquestador."
        },
        {
            "name": "Citas",
            "description": (
                "Registro y consulta de citas médicas "
                "con validaciones y operaciones compensatorias."
            )
        },
        {
            "name": "Notificaciones",
            "description": (
                "Consulta y recuperación de notificaciones "
                "pendientes del sistema."
            )
        }
    ]
)

DB_PATH = Path(__file__).resolve().parent / "citas.db"

MEDICOS_URL = "http://127.0.0.1:8001"
PACIENTES_URL = "http://127.0.0.1:8002"
PAGOS_URL = "http://127.0.0.1:8004"
RECORDATORIOS_URL = "http://127.0.0.1:8005"


# ==========================================
# MODELO PYDANTIC CON EJEMPLOS
# ==========================================

class SolicitudCita(BaseModel):

    paciente_id: int = Field(
        gt=0,
        description="ID de un paciente registrado y activo.",
        examples=[1]
    )

    horario_id: int = Field(
        gt=0,
        description="ID del horario médico disponible.",
        examples=[2]
    )

    monto: Decimal = Field(
        gt=0,
        decimal_places=2,
        description="Monto simulado de la consulta médica.",
        examples=[500.00]
    )

    metodo_pago: Literal[
        "EFECTIVO", "TARJETA", "TRANSFERENCIA"
    ] = Field(
        description="Método de pago de la cita.",
        examples=["TARJETA"]
    )

    simular_rechazo: bool = Field(
        default=False,
        description=(
            "Permite simular el rechazo del pago. "
            "true = rechazo; false = aprobación."
        ),
        examples=[False]
    )

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "paciente_id": 1,
                    "horario_id": 2,
                    "monto": 500.00,
                    "metodo_pago": "TARJETA",
                    "simular_rechazo": False
                }
            ]
        }
    )


# ==========================================
# CONEXION SQLITE
# ==========================================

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


# ==========================================
# CREACION DE TABLAS
# ==========================================

def crear_tablas():
    with conectar() as conexion:

        conexion.execute("""
            CREATE TABLE IF NOT EXISTS citas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                paciente_id INTEGER NOT NULL,
                medico_id INTEGER NOT NULL,
                horario_id INTEGER NOT NULL UNIQUE,
                referencia_pago TEXT NOT NULL UNIQUE,
                pago_id INTEGER NOT NULL,
                monto TEXT NOT NULL,
                estado TEXT NOT NULL,
                fecha_creacion TEXT NOT NULL
            )
        """)

        conexion.execute("""
            CREATE TABLE IF NOT EXISTS
            notificaciones_pendientes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cita_id INTEGER NOT NULL UNIQUE,
                mensaje TEXT NOT NULL,
                estado TEXT NOT NULL DEFAULT 'PENDIENTE',
                intentos INTEGER NOT NULL DEFAULT 0,
                ultimo_error TEXT,
                fecha_creacion TEXT NOT NULL,
                FOREIGN KEY (cita_id) REFERENCES citas(id)
            )
        """)


crear_tablas()


# ==========================================
# FUNCIONES AUXILIARES
# ==========================================

def fecha_actual():
    return datetime.now(timezone.utc).isoformat()


# ==========================================
# COMUNICACION HTTP
# ==========================================

def solicitar(metodo, url, **kwargs):
    try:
        return requests.request(
            metodo,
            url,
            timeout=5,
            **kwargs
        )
    except requests.RequestException as error:
        raise HTTPException(
            status_code=503,
            detail=f"Servicio no disponible: {url}. {error}"
        )


def consultar(metodo, url):
    respuesta = solicitar(metodo, url)

    if respuesta.status_code == 404:
        raise HTTPException(
            status_code=404,
            detail=f"Recurso no encontrado: {url}"
        )

    if not respuesta.ok:
        raise HTTPException(
            status_code=502,
            detail={
                "servicio": url,
                "codigo": respuesta.status_code,
                "respuesta": respuesta.text
            }
        )

    return respuesta.json()


# ==========================================
# OPERACIONES COMPENSATORIAS
# ==========================================

def liberar_horario(horario_id, bloqueo_id):
    try:
        respuesta = requests.patch(
            f"{MEDICOS_URL}/horarios/{horario_id}/liberar",
            json={"bloqueo_id": bloqueo_id},
            timeout=5
        )
        return respuesta.ok
    except requests.RequestException:
        return False


def reembolsar_pago(pago_id):
    try:
        respuesta = requests.patch(
            f"{PAGOS_URL}/pagos/{pago_id}/reembolsar",
            timeout=5
        )
        return respuesta.ok
    except requests.RequestException:
        return False


# ==========================================
# PUBLICACION DE NOTIFICACIONES
# ==========================================

def publicar_notificacion(notificacion_id):

    with conectar() as conexion:
        fila = conexion.execute("""
            SELECT *
            FROM notificaciones_pendientes
            WHERE id = ?
        """, (notificacion_id,)).fetchone()

    if fila is None:
        raise HTTPException(
            404, "Notificacion no encontrada"
        )

    if fila["estado"] == "PUBLICADA":
        return {
            "estado": "PUBLICADA",
            "mensaje": "Ya fue publicada"
        }

    mensaje = json.loads(fila["mensaje"])

    try:
        respuesta = requests.post(
            f"{RECORDATORIOS_URL}/recordatorios/publicar",
            json=mensaje,
            timeout=5
        )

        if not respuesta.ok:
            raise RuntimeError(
                f"HTTP {respuesta.status_code}: "
                f"{respuesta.text}"
            )

        nuevo_estado = "PUBLICADA"
        error = None

    except (requests.RequestException, RuntimeError) as ex:
        nuevo_estado = "PENDIENTE"
        error = str(ex)

    with conectar() as conexion:
        conexion.execute("""
            UPDATE notificaciones_pendientes
            SET estado = ?,
                intentos = intentos + 1,
                ultimo_error = ?
            WHERE id = ?
        """, (
            nuevo_estado,
            error,
            notificacion_id
        ))

    return {
        "notificacion_id": notificacion_id,
        "estado": nuevo_estado,
        "detalle": (
            "Mensaje aceptado por Recordatorios"
            if nuevo_estado == "PUBLICADA"
            else "Pendiente de reintento: " + error
        )
    }


# ==========================================
# ESTADO DEL MICROSERVICIO
# ==========================================

@app.get(
    "/",
    tags=["Inicio"],
    summary="Verificar funcionamiento del Orquestador",
    description=(
        "Comprueba que el microservicio Orquestador "
        "de Citas se encuentra disponible."
    ),
    responses={
        200: {
            "description": "Orquestador funcionando correctamente."
        }
    }
)
def inicio():
    return {
        "mensaje": "Orquestador de Citas activo",
        "version": "1.1.0"
    }


# ==========================================
# REGISTRAR CITA
# ==========================================

@app.post(
    "/citas",
    status_code=201,
    tags=["Citas"],
    summary="Registrar una nueva cita médica",
    description="""
    Registra una cita mediante comunicación REST
    con los microservicios correspondientes.

    ### Flujo de operación
    1. Verifica que el paciente exista y esté activo.
    2. Consulta la disponibilidad del horario.
    3. Verifica que el médico esté activo.
    4. Bloquea temporalmente el horario.
    5. Procesa el pago simulado.
    6. Confirma el horario cuando el pago es aprobado.
    7. Registra la cita en SQLite.
    8. Solicita la publicación del recordatorio.

    ### Operaciones compensatorias
    - Si el pago es rechazado, libera el horario.
    - Si ocurre un error después del pago aprobado,
      intenta realizar un reembolso.
    - Si falla la publicación del recordatorio,
      la notificación queda pendiente.

    ### Estados
    - CONFIRMADA: cita registrada correctamente.
    - PUBLICADA: recordatorio aceptado por el servicio.
    - PENDIENTE: recordatorio pendiente de reintento.
    """,
    responses={
        201: {
            "description": "Cita registrada correctamente.",
            "content": {
                "application/json": {
                    "example": {
                        "cita_id": 1,
                        "paciente_id": 1,
                        "medico_id": 1,
                        "horario_id": 2,
                        "pago_id": 1,
                        "estado": "CONFIRMADA",
                        "recordatorio": "PUBLICADA",
                        "mensaje": "Cita registrada correctamente"
                    }
                }
            }
        },
        400: {
            "description": (
                "Paciente inactivo, médico inactivo, "
                "fecha inválida o pago rechazado."
            )
        },
        404: {
            "description": "Paciente u horario no encontrado."
        },
        409: {
            "description": "Horario médico no disponible."
        },
        502: {
            "description": "Error de comunicación o respuesta de otro servicio."
        },
        503: {
            "description": (
                "Servicio no disponible u operación incompleta "
                "que requiere revisión."
            )
        },
        422: {
            "description": "Datos de entrada inválidos."
        }
    }
)
def registrar_cita(solicitud: SolicitudCita):

    # 1. VALIDAR PACIENTE

    paciente = consultar(
        "GET",
        f"{PACIENTES_URL}/pacientes/"
        f"{solicitud.paciente_id}"
    )

    if not paciente.get("activo"):
        raise HTTPException(
            400, "El paciente esta inactivo"
        )

    correo = paciente.get("correo")

    if not correo:
        raise HTTPException(
            400, "El paciente no tiene correo"
        )

    # 2. CONSULTAR HORARIO

    horarios = consultar(
        "GET",
        f"{MEDICOS_URL}/horarios"
    )

    horario = next(
        (
            h for h in horarios
            if h["id"] == solicitud.horario_id
        ),
        None
    )

    if horario is None:
        raise HTTPException(
            404, "Horario no encontrado"
        )

    if horario["estado"] != "DISPONIBLE":
        raise HTTPException(
            409, "El horario no esta disponible"
        )

    fecha_horario = horario["fecha"]
    hora_horario = horario["hora"]
    medico_id = horario["medico_id"]

    # 3. VALIDAR FECHA

    if date.fromisoformat(fecha_horario) < date.today():
        raise HTTPException(
            400, "No se permiten citas en fechas pasadas"
        )

    # 4. VALIDAR MEDICO

    medico = consultar(
        "GET",
        f"{MEDICOS_URL}/medicos/{medico_id}"
    )

    if not medico.get("activo"):
        raise HTTPException(
            400, "El medico esta inactivo"
        )

    # 5. BLOQUEAR HORARIO

    respuesta_bloqueo = solicitar(
        "PATCH",
        f"{MEDICOS_URL}/horarios/"
        f"{solicitud.horario_id}/bloquear"
    )

    if not respuesta_bloqueo.ok:
        raise HTTPException(
            409, "No se pudo bloquear el horario"
        )

    bloqueo_id = respuesta_bloqueo.json()["bloqueo_id"]
    referencia = "CITA-" + str(uuid.uuid4())

    pago_id = None
    confirmado = False

    # 6. PAGO Y REGISTRO DE CITA

    try:

        respuesta_pago = solicitar(
            "POST",
            f"{PAGOS_URL}/pagos",
            json={
                "referencia_cita": referencia,
                "monto": float(solicitud.monto),
                "metodo_pago": solicitud.metodo_pago,
                "simular_rechazo": solicitud.simular_rechazo
            }
        )

        if not respuesta_pago.ok:
            raise HTTPException(
                502,
                {
                    "mensaje": "Error al procesar pago",
                    "codigo": respuesta_pago.status_code,
                    "detalle": respuesta_pago.text
                }
            )

        datos_pago = respuesta_pago.json()

        if datos_pago["estado"] != "APROBADO":
            raise HTTPException(
                400,
                "Pago rechazado. Cita no registrada"
            )

        pago_id = datos_pago["id"]

        # 7. CONFIRMAR HORARIO

        respuesta_confirmar = solicitar(
            "PATCH",
            f"{MEDICOS_URL}/horarios/"
            f"{solicitud.horario_id}/confirmar",
            json={"bloqueo_id": bloqueo_id}
        )

        if not respuesta_confirmar.ok:
            raise HTTPException(
                502, "No se pudo confirmar el horario"
            )

        confirmado = True

        # 8. GUARDAR CITA Y NOTIFICACION
        # AMBAS EN LA MISMA TRANSACCION SQLITE

        with conectar() as conexion:

            cursor = conexion.execute("""
                INSERT INTO citas (
                    paciente_id,
                    medico_id,
                    horario_id,
                    referencia_pago,
                    pago_id,
                    monto,
                    estado,
                    fecha_creacion
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                solicitud.paciente_id,
                medico_id,
                solicitud.horario_id,
                referencia,
                pago_id,
                str(solicitud.monto),
                "CONFIRMADA",
                fecha_actual()
            ))

            cita_id = cursor.lastrowid

            mensaje = {
                "cita_id": cita_id,
                "paciente_id": solicitud.paciente_id,
                "correo": correo,
                "fecha": fecha_horario,
                "hora": hora_horario,
                "simular_fallo": False
            }

            cursor_notificacion = conexion.execute("""
                INSERT INTO notificaciones_pendientes (
                    cita_id,
                    mensaje,
                    estado,
                    fecha_creacion
                )
                VALUES (?, ?, 'PENDIENTE', ?)
            """, (
                cita_id,
                json.dumps(mensaje),
                fecha_actual()
            ))

            notificacion_id = cursor_notificacion.lastrowid

    except (
        HTTPException,
        sqlite3.Error,
        requests.RequestException,
        ValueError,
        KeyError
    ) as error:

        # 9. OPERACIONES COMPENSATORIAS

        reembolso_ok = None
        liberacion_ok = None

        if pago_id is not None:
            reembolso_ok = reembolsar_pago(pago_id)

        if not confirmado:
            liberacion_ok = liberar_horario(
                solicitud.horario_id,
                bloqueo_id
            )

        if (
            confirmado
            or reembolso_ok is False
            or liberacion_ok is False
        ):
            raise HTTPException(
                status_code=503,
                detail={
                    "mensaje": (
                        "Operacion incompleta. "
                        "Revisar manualmente"
                    ),
                    "referencia_pago": referencia,
                    "pago_id": pago_id,
                    "horario_id": solicitud.horario_id,
                    "horario_confirmado": confirmado,
                    "reembolso_exitoso": reembolso_ok,
                    "liberacion_exitosa": liberacion_ok
                }
            )

        if isinstance(error, HTTPException):
            raise error

        raise HTTPException(
            503, "No se pudo registrar la cita"
        )

    # 10. PUBLICAR RECORDATORIO
    # SI FALLA, LA CITA SIGUE CONFIRMADA

    try:
        notificacion = publicar_notificacion(
            notificacion_id
        )
    except Exception:
        notificacion = {
            "estado": "PENDIENTE",
            "detalle": "Reintento necesario"
        }

    return {
        "cita_id": cita_id,
        "paciente_id": solicitud.paciente_id,
        "medico_id": medico_id,
        "horario_id": solicitud.horario_id,
        "pago_id": pago_id,
        "estado": "CONFIRMADA",
        "recordatorio": notificacion["estado"],
        "mensaje": "Cita registrada correctamente"
    }


# ==========================================
# CONSULTAR TODAS LAS CITAS
# ==========================================

@app.get(
    "/citas",
    tags=["Citas"],
    summary="Consultar todas las citas médicas",
    description=(
        "Obtiene las citas registradas en SQLite, "
        "incluyendo paciente, médico, horario, "
        "pago y estado de confirmación."
    ),
    responses={
        200: {
            "description": "Listado de citas obtenido correctamente."
        }
    }
)
def listar_citas():

    with conectar() as conexion:
        filas = conexion.execute("""
            SELECT * FROM citas
            ORDER BY id DESC
        """).fetchall()

    return [dict(fila) for fila in filas]


# ==========================================
# CONSULTAR CITA POR ID
# ==========================================

@app.get(
    "/citas/{cita_id}",
    tags=["Citas"],
    summary="Consultar una cita por ID",
    description=(
        "Busca una cita mediante su identificador "
        "y devuelve la información almacenada."
    ),
    responses={
        200: {
            "description": "Cita encontrada."
        },
        404: {
            "description": "Cita no encontrada."
        },
        422: {
            "description": "Identificador inválido."
        }
    }
)
def consultar_cita(cita_id: int):

    with conectar() as conexion:
        fila = conexion.execute("""
            SELECT * FROM citas
            WHERE id = ?
        """, (cita_id,)).fetchone()

    if fila is None:
        raise HTTPException(
            404, "Cita no encontrada"
        )

    return dict(fila)


# ==========================================
# CONSULTAR NOTIFICACIONES
# ==========================================

@app.get(
    "/notificaciones",
    tags=["Notificaciones"],
    summary="Consultar notificaciones de citas",
    description="""
    Obtiene las notificaciones registradas
    por el Orquestador.

    ### Estados
    - PENDIENTE: publicación no completada.
    - PUBLICADA: mensaje aceptado por Recordatorios.

    También muestra el número de intentos,
    el último error y la fecha de creación.

    Este endpoint permite identificar las
    notificaciones que necesitan un reintento.
    """,
    responses={
        200: {
            "description": "Listado de notificaciones obtenido."
        }
    }
)
def listar_notificaciones():

    with conectar() as conexion:
        filas = conexion.execute("""
            SELECT id, cita_id, estado,
                   intentos, ultimo_error,
                   fecha_creacion
            FROM notificaciones_pendientes
            ORDER BY id DESC
        """).fetchall()

    return [dict(fila) for fila in filas]


# ==========================================
# REINTENTAR NOTIFICACION
# ==========================================

@app.post(
    "/notificaciones/{notificacion_id}/reintentar",
    tags=["Notificaciones"],
    summary="Reintentar una notificación pendiente",
    description="""
    Permite volver a publicar una notificación
    que no pudo enviarse anteriormente.

    ### Funcionamiento
    1. Busca la notificación almacenada.
    2. Comprueba su estado actual.
    3. Si está pendiente, solicita su publicación
       al microservicio de Recordatorios.
    4. Actualiza el estado y número de intentos.

    Si la notificación ya tiene estado PUBLICADA,
    no vuelve a enviarla.

    No crea otra cita ni procesa otro pago.
    """,
    responses={
        200: {
            "description": (
                "Resultado del reintento: "
                "PUBLICADA o PENDIENTE."
            )
        },
        404: {
            "description": "Notificación no encontrada."
        },
        422: {
            "description": "Identificador inválido."
        }
    }
)
def reintentar_notificacion(notificacion_id: int):

    return publicar_notificacion(notificacion_id)
