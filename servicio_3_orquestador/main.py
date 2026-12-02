import json
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from textwrap import dedent

import httpx
from database import conectar, inicializar
from fastapi import FastAPI, HTTPException
from models import citas, notificaciones_pendientes, turnos_paciente
from rabbitmq_publisher import publicar
from schemas import CitaConfirmada, SolicitudCita
from sqlalchemy import delete, insert, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

inicializar()


app = FastAPI(
    title="Microservicio Orquestador de Citas",
    description=dedent("""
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
      el exchange citas_eventos de RabbitMQ.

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
    """).strip(),
    version="1.1.0",
    openapi_tags=[
        {"name": "Inicio", "description": "Verificación del Orquestador."},
        {
            "name": "Citas",
            "description": (
                "Registro y consulta de citas médicas "
                "con validaciones y operaciones compensatorias."
            ),
        },
        {
            "name": "Notificaciones",
            "description": (
                "Consulta y recuperación de notificaciones pendientes del sistema."
            ),
        },
    ],
)


MEDICOS_URL = "http://127.0.0.1:8001"
PACIENTES_URL = "http://127.0.0.1:8002"
PAGOS_URL = "http://127.0.0.1:8004"
TARIFA_CONSULTA = Decimal("500.00")


def fecha_actual():
    return datetime.now(timezone.utc).isoformat()


def solicitar(metodo, url, **kwargs):
    try:
        return httpx.request(metodo, url, timeout=5, trust_env=False, **kwargs)
    except httpx.RequestError as error:
        raise HTTPException(
            status_code=503, detail=f"Servicio no disponible: {url}. {error}"
        )


def consultar(metodo, url):
    respuesta = solicitar(metodo, url)

    if respuesta.status_code == 404:
        raise HTTPException(status_code=404, detail=f"Recurso no encontrado: {url}")

    if not respuesta.is_success:
        raise HTTPException(
            status_code=502,
            detail={
                "servicio": url,
                "codigo": respuesta.status_code,
                "respuesta": respuesta.text,
            },
        )

    return respuesta.json()


def revertir_horario(horario_id, bloqueo_id):
    url = f"{MEDICOS_URL}/horarios/{horario_id}"
    for operacion in ("liberar", "cancelar"):
        try:
            respuesta = solicitar(
                "PATCH", f"{url}/{operacion}", json={"bloqueo_id": bloqueo_id}
            )
            if respuesta.is_success:
                return True
        except HTTPException:
            continue
    try:
        horario = consultar("GET", url)
        return horario.get("bloqueo_id") != bloqueo_id
    except HTTPException:
        return False


def revertir_pago(referencia, pago_id):
    try:
        if pago_id is None:
            respuesta = solicitar("GET", f"{PAGOS_URL}/pagos/referencia/{referencia}")
            if respuesta.status_code == 404:
                return True
            if not respuesta.is_success:
                return False
            pago = respuesta.json()
            if pago["estado"] in ("RECHAZADO", "REEMBOLSADO"):
                return True
            pago_id = pago["id"]
        return solicitar("PATCH", f"{PAGOS_URL}/pagos/{pago_id}/reembolsar").is_success
    except (HTTPException, ValueError, KeyError):
        return False


def reservar_turno_paciente(paciente_id, fecha, hora):
    # Las citas de versiones anteriores identificaban la fecha por su horario médico.
    with conectar() as conexion:
        horarios_previos = set(
            conexion.execute(
                select(citas.c.horario_id).where(
                    citas.c.paciente_id == paciente_id,
                    citas.c.estado == "CONFIRMADA",
                    ~citas.c.id.in_(
                        select(turnos_paciente.c.cita_id).where(
                            turnos_paciente.c.cita_id.is_not(None)
                        )
                    ),
                )
            ).scalars()
        )

    if horarios_previos:
        horarios = consultar("GET", f"{MEDICOS_URL}/horarios?fecha={fecha}")
        if any(h["id"] in horarios_previos and h["hora"] == hora for h in horarios):
            raise HTTPException(409, "El paciente ya tiene una cita a esa hora")

    turno = {"paciente_id": paciente_id, "fecha": fecha, "hora": hora}
    try:
        with conectar() as conexion:
            conexion.execute(insert(turnos_paciente).values(**turno))
    except IntegrityError as error:
        raise HTTPException(409, "El paciente ya tiene una cita a esa hora") from error
    return turno


def publicar_notificacion(notificacion_id):
    tabla = notificaciones_pendientes
    with conectar() as conexion:
        fila = (
            conexion.execute(select(tabla).where(tabla.c.id == notificacion_id))
            .mappings()
            .one_or_none()
        )

    if fila is None:
        raise HTTPException(404, "Notificación no encontrada")
    if fila["estado"] == "PUBLICADA":
        return {
            "notificacion_id": notificacion_id,
            "estado": "PUBLICADA",
            "detalle": "Ya fue publicada",
        }

    mensaje = json.loads(fila["mensaje"])
    mensaje_id = f"cita-confirmada-{fila['cita_id']}"
    mensaje["mensaje_id"] = mensaje_id
    try:
        publicar(mensaje, mensaje_id)
        estado, error = "PUBLICADA", None
    except Exception as exc:
        estado, error = "PENDIENTE", str(exc)

    with conectar() as conexion:
        conexion.execute(
            update(tabla)
            .where(
                tabla.c.id == notificacion_id,
                tabla.c.estado != "PUBLICADA",
            )
            .values(estado=estado, intentos=tabla.c.intentos + 1, ultimo_error=error)
        )
        estado = conexion.execute(
            select(tabla.c.estado).where(tabla.c.id == notificacion_id)
        ).scalar_one()
    return {
        "notificacion_id": notificacion_id,
        "estado": estado,
        "detalle": "Mensaje confirmado por RabbitMQ"
        if estado == "PUBLICADA"
        else f"Pendiente de reintento: {error}",
    }


@app.get(
    "/",
    tags=["Inicio"],
    summary="Verificar funcionamiento del Orquestador",
    description=(
        "Comprueba que el microservicio Orquestador de Citas se encuentra disponible."
    ),
    responses={
        200: {
            "description": "Orquestador funcionando correctamente.",
            "content": {
                "application/json": {
                    "example": {
                        "mensaje": "Orquestador de Citas activo",
                        "version": "1.1.0",
                    }
                }
            },
        }
    },
)
def inicio():
    return {"mensaje": "Orquestador de Citas activo", "version": "1.1.0"}


@app.post(
    "/citas",
    status_code=201,
    response_model=CitaConfirmada,
    tags=["Citas"],
    summary="Registrar una nueva cita médica",
    description=dedent("""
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
    8. Publica el evento cita.confirmada en RabbitMQ.

    ### Operaciones compensatorias
    - Si el pago es rechazado, libera el horario.
    - Si ocurre un error después del pago aprobado,
      intenta realizar un reembolso.
    - Si falla la publicación del recordatorio,
      la notificación queda pendiente.

    ### Estados
    - CONFIRMADA: cita registrada correctamente.
    - PUBLICADA: recordatorio confirmado por RabbitMQ.
    - PENDIENTE: recordatorio pendiente de reintento.
    """).strip(),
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
                        "monto": "500.00",
                        "estado": "CONFIRMADA",
                        "recordatorio": "PUBLICADA",
                        "mensaje": "Cita registrada correctamente",
                    }
                }
            },
        },
        400: {
            "description": (
                "Paciente inactivo, médico inactivo, fecha inválida o pago rechazado."
            )
        },
        404: {"description": "Paciente u horario no encontrado."},
        409: {"description": "Horario médico no disponible."},
        502: {"description": "Error de comunicación o respuesta de otro servicio."},
        503: {
            "description": (
                "Servicio no disponible u operación incompleta que requiere revisión."
            )
        },
        422: {"description": "Datos de entrada inválidos."},
    },
)
def registrar_cita(solicitud: SolicitudCita):
    paciente = consultar("GET", f"{PACIENTES_URL}/pacientes/{solicitud.paciente_id}")
    if not paciente.get("activo"):
        raise HTTPException(400, "El paciente está inactivo")
    if not paciente.get("correo"):
        raise HTTPException(400, "El paciente no tiene correo")

    horario_url = f"{MEDICOS_URL}/horarios/{solicitud.horario_id}"
    horario = consultar("GET", horario_url)
    if horario["estado"] != "DISPONIBLE":
        raise HTTPException(409, "El horario no está disponible")

    fecha, hora = horario["fecha"], horario["hora"]
    if date.fromisoformat(fecha) < date.today():
        raise HTTPException(400, "No se permiten citas en fechas pasadas")
    medico_id = horario["medico_id"]
    medico = consultar("GET", f"{MEDICOS_URL}/medicos/{medico_id}")
    if not medico.get("activo"):
        raise HTTPException(400, "El médico está inactivo")

    turno = reservar_turno_paciente(solicitud.paciente_id, fecha, hora)
    referencia = f"CITA-{uuid.uuid4()}"
    bloqueo_id = str(uuid.uuid4())
    pago_id = None
    cobro_iniciado = False
    bloqueo_posible = True

    try:
        bloqueo = solicitar(
            "PATCH", f"{horario_url}/bloquear", json={"bloqueo_id": bloqueo_id}
        )
        if bloqueo.status_code == 409:
            bloqueo_posible = False
            raise HTTPException(409, "No se pudo bloquear el horario")
        if not bloqueo.is_success:
            raise HTTPException(
                502, "El servicio de Médicos no pudo bloquear el horario"
            )

        cobro_iniciado = True
        pago = solicitar(
            "POST",
            f"{PAGOS_URL}/pagos",
            json={
                "referencia_cita": referencia,
                "monto": str(TARIFA_CONSULTA),
                "metodo_pago": solicitud.metodo_pago,
                "simular_rechazo": solicitud.simular_rechazo,
            },
        )
        if not pago.is_success:
            raise HTTPException(502, "Error al procesar el pago")
        datos_pago = pago.json()
        if datos_pago["estado"] != "APROBADO":
            cobro_iniciado = False
            raise HTTPException(400, "Pago rechazado. Cita no registrada")
        pago_id = datos_pago["id"]

        confirmacion = solicitar(
            "PATCH", f"{horario_url}/confirmar", json={"bloqueo_id": bloqueo_id}
        )
        if not confirmacion.is_success:
            raise HTTPException(502, "No se pudo confirmar el horario")

        with conectar() as conexion:
            cita_id = conexion.execute(
                insert(citas).values(
                    paciente_id=solicitud.paciente_id,
                    medico_id=medico_id,
                    horario_id=solicitud.horario_id,
                    referencia_pago=referencia,
                    pago_id=pago_id,
                    monto=str(TARIFA_CONSULTA),
                    estado="CONFIRMADA",
                    fecha_creacion=fecha_actual(),
                )
            ).inserted_primary_key[0]
            conexion.execute(
                update(turnos_paciente).filter_by(**turno).values(cita_id=cita_id)
            )
            mensaje = {
                "cita_id": cita_id,
                "paciente_id": solicitud.paciente_id,
                "correo": paciente["correo"],
                "fecha": fecha,
                "hora": hora,
                "simular_fallo": solicitud.simular_fallo_recordatorio,
            }
            notificacion_id = conexion.execute(
                insert(notificaciones_pendientes).values(
                    cita_id=cita_id,
                    mensaje=json.dumps(mensaje),
                    fecha_creacion=fecha_actual(),
                )
            ).inserted_primary_key[0]
    except (HTTPException, SQLAlchemyError, ValueError, KeyError) as error:
        pago_revertido = not cobro_iniciado or revertir_pago(referencia, pago_id)
        horario_revertido = not bloqueo_posible or revertir_horario(
            solicitud.horario_id, bloqueo_id
        )
        with conectar() as conexion:
            conexion.execute(delete(turnos_paciente).filter_by(**turno))

        if not pago_revertido or not horario_revertido:
            raise HTTPException(
                503,
                {
                    "mensaje": "Compensación incompleta. Revisar pago y horario.",
                    "referencia_pago": referencia,
                    "pago_id": pago_id,
                    "horario_id": solicitud.horario_id,
                    "bloqueo_id": bloqueo_id,
                    "pago_revertido": pago_revertido,
                    "horario_revertido": horario_revertido,
                },
            ) from error
        if isinstance(error, HTTPException):
            raise
        raise HTTPException(
            503, "No se pudo guardar la cita. Se revirtió el pago y el horario."
        ) from error

    try:
        estado_recordatorio = publicar_notificacion(notificacion_id)["estado"]
    except SQLAlchemyError:
        estado_recordatorio = "PENDIENTE"
    return {
        "cita_id": cita_id,
        "paciente_id": solicitud.paciente_id,
        "medico_id": medico_id,
        "horario_id": solicitud.horario_id,
        "pago_id": pago_id,
        "monto": str(TARIFA_CONSULTA),
        "estado": "CONFIRMADA",
        "recordatorio": estado_recordatorio,
        "mensaje": "Cita registrada correctamente",
    }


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
            "description": "Listado de citas obtenido correctamente.",
            "content": {
                "application/json": {
                    "example": [
                        {
                            "id": 1,
                            "paciente_id": 1,
                            "medico_id": 1,
                            "horario_id": 2,
                            "referencia_pago": "CITA-001",
                            "pago_id": 1,
                            "monto": "500.00",
                            "estado": "CONFIRMADA",
                            "fecha_creacion": "2030-05-10T15:00:00+00:00",
                        }
                    ]
                }
            },
        }
    },
)
def listar_citas():

    with conectar() as conexion:
        filas = (
            conexion.exec_driver_sql("""
            SELECT * FROM citas
            ORDER BY id DESC
        """)
            .mappings()
            .fetchall()
        )

    return [dict(fila) for fila in filas]


@app.get(
    "/citas/{cita_id}",
    tags=["Citas"],
    summary="Consultar una cita por ID",
    description=(
        "Busca una cita mediante su identificador y devuelve la información almacenada."
    ),
    responses={
        200: {
            "description": "Cita encontrada.",
            "content": {
                "application/json": {
                    "example": {
                        "id": 1,
                        "paciente_id": 1,
                        "medico_id": 1,
                        "horario_id": 2,
                        "referencia_pago": "CITA-001",
                        "pago_id": 1,
                        "monto": "500.00",
                        "estado": "CONFIRMADA",
                        "fecha_creacion": "2030-05-10T15:00:00+00:00",
                    }
                }
            },
        },
        404: {"description": "Cita no encontrada."},
        422: {"description": "Identificador inválido."},
    },
)
def consultar_cita(cita_id: int):

    with conectar() as conexion:
        fila = (
            conexion.exec_driver_sql(
                """
            SELECT * FROM citas
            WHERE id = ?
        """,
                (cita_id,),
            )
            .mappings()
            .fetchone()
        )

    if fila is None:
        raise HTTPException(404, "Cita no encontrada")

    return dict(fila)


@app.get(
    "/notificaciones",
    tags=["Notificaciones"],
    summary="Consultar notificaciones de citas",
    description=dedent("""
    Obtiene las notificaciones registradas
    por el Orquestador.

    ### Estados
    - PENDIENTE: publicación no completada.
    - PUBLICADA: mensaje confirmado por RabbitMQ.

    También muestra el número de intentos,
    el último error y la fecha de creación.

    Este endpoint permite identificar las
    notificaciones que necesitan un reintento.
    """).strip(),
    responses={
        200: {
            "description": "Listado de notificaciones obtenido.",
            "content": {
                "application/json": {
                    "example": [
                        {
                            "id": 1,
                            "cita_id": 1,
                            "estado": "PUBLICADA",
                            "intentos": 1,
                            "ultimo_error": None,
                            "fecha_creacion": "2030-05-10T15:00:00+00:00",
                        }
                    ]
                }
            },
        }
    },
)
def listar_notificaciones():

    with conectar() as conexion:
        filas = (
            conexion.exec_driver_sql("""
            SELECT id, cita_id, estado,
                   intentos, ultimo_error,
                   fecha_creacion
            FROM notificaciones_pendientes
            ORDER BY id DESC
        """)
            .mappings()
            .fetchall()
        )

    return [dict(fila) for fila in filas]


@app.post(
    "/notificaciones/{notificacion_id}/reintentar",
    tags=["Notificaciones"],
    summary="Reintentar una notificación pendiente",
    description=dedent("""
    Permite volver a publicar una notificación
    que no pudo enviarse anteriormente.

    ### Funcionamiento
    1. Busca la notificación almacenada.
    2. Comprueba su estado actual.
    3. Si está pendiente, publica el evento en RabbitMQ.
    4. Actualiza el estado y número de intentos.

    Si la notificación ya tiene estado PUBLICADA,
    no vuelve a enviarla.

    No crea otra cita ni procesa otro pago.
    """).strip(),
    responses={
        200: {
            "description": ("Resultado del reintento: PUBLICADA o PENDIENTE."),
            "content": {
                "application/json": {
                    "example": {
                        "notificacion_id": 1,
                        "estado": "PUBLICADA",
                        "detalle": "Mensaje confirmado por RabbitMQ",
                    }
                }
            },
        },
        404: {"description": "Notificación no encontrada."},
        422: {"description": "Identificador inválido."},
    },
)
def reintentar_notificacion(notificacion_id: int):

    return publicar_notificacion(notificacion_id)
