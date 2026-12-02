import uuid
from datetime import date, datetime
from textwrap import dedent

from database import conectar, inicializar
from fastapi import FastAPI, HTTPException
from schemas import BloqueoEntrada, HorarioEntrada, HorarioSalida, MedicoEntrada
from sqlalchemy.exc import IntegrityError

inicializar()


app = FastAPI(
    title="Microservicio de Médicos y Agendas",
    description=dedent("""
    ## Sistema de Citas Médicas y Laboratorio

    Microservicio encargado de administrar médicos,
    especialidades y horarios de atención.

    ### Funcionalidades
    - Registrar, consultar y actualizar médicos.
    - Realizar bajas lógicas.
    - Crear y consultar horarios.
    - Consultar disponibilidad.
    - Bloquear horarios temporalmente.
    - Confirmar y cancelar reservaciones.
    - Liberar bloqueos ante fallos.

    ### Arquitectura
    - Framework: FastAPI.
    - Base de datos: SQLite (medicos.db).
    - Puerto: 8001.
    - Comunicación: HTTP REST.

    El Orquestador de Citas consulta este servicio
    para validar y reservar horarios médicos.
    """).strip(),
    version="1.1.0",
    openapi_tags=[
        {"name": "Inicio", "description": "Verificación del microservicio."},
        {
            "name": "Médicos",
            "description": "Registro, consulta, actualización y baja de médicos.",
        },
        {
            "name": "Horarios",
            "description": "Gestión de horarios y disponibilidad médica.",
        },
        {
            "name": "Reservaciones",
            "description": "Bloqueo, confirmación, liberación y cancelación.",
        },
    ],
)


def medico_salida(f):
    d = dict(f)
    d["activo"] = bool(d["activo"])
    return d


def validar_fecha_hora(fecha, hora):
    # Solo permite horarios futuros en horas exactas.
    if (
        hora.minute != 0
        or hora.second != 0
        or datetime.combine(fecha, hora) <= datetime.now()
    ):
        raise HTTPException(
            400, "El horario debe ser una hora exacta futura (ej. 10:00)"
        )


@app.get(
    "/",
    tags=["Inicio"],
    summary="Verificar funcionamiento",
    description="Comprueba que el microservicio está activo.",
    responses={
        200: {
            "content": {
                "application/json": {
                    "example": {"servicio": "medicos", "estado": "activo"}
                }
            },
            "description": "Servicio disponible",
        }
    },
)
def salud():
    return {"servicio": "medicos", "estado": "activo"}


@app.post(
    "/medicos",
    status_code=201,
    tags=["Médicos"],
    summary="Registrar un nuevo médico",
    description=(
        "Registra un médico con sus datos personales, "
        "especialidad y medios de contacto. "
        "El médico inicia con estado activo."
    ),
    responses={
        201: {
            "content": {
                "application/json": {
                    "example": {
                        "id": 1,
                        "nombre": "Ana",
                        "apellido_paterno": "Pérez",
                        "apellido_materno": None,
                        "especialidad": "Medicina general",
                        "telefono": "4427654321",
                        "correo": "medico@example.com",
                        "activo": True,
                    }
                }
            },
            "description": "Médico registrado correctamente",
        },
        422: {"description": "Datos de entrada inválidos"},
    },
)
def crear_medico(p: MedicoEntrada):
    with conectar() as db:
        cur = db.exec_driver_sql(
            """
            INSERT INTO medicos (
                nombre, apellido_paterno, apellido_materno,
                especialidad, telefono, correo
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """,
            (
                p.nombre,
                p.apellido_paterno,
                p.apellido_materno,
                p.especialidad,
                p.telefono,
                str(p.correo),
            ),
        )

        f = (
            db.exec_driver_sql("SELECT * FROM medicos WHERE id=?", (cur.lastrowid,))
            .mappings()
            .fetchone()
        )

    return medico_salida(f)


@app.get(
    "/medicos",
    tags=["Médicos"],
    summary="Consultar médicos registrados",
    description=(
        "Devuelve todos los médicos registrados, incluyendo activos e inactivos."
    ),
    responses={
        200: {
            "content": {
                "application/json": {
                    "example": [
                        {
                            "id": 1,
                            "nombre": "Ana",
                            "apellido_paterno": "Pérez",
                            "apellido_materno": None,
                            "especialidad": "Medicina general",
                            "telefono": "4427654321",
                            "correo": "medico@example.com",
                            "activo": True,
                        }
                    ]
                }
            },
            "description": "Listado de médicos obtenido",
        }
    },
)
def listar_medicos():
    with conectar() as db:
        filas = (
            db.exec_driver_sql("SELECT * FROM medicos ORDER BY id")
            .mappings()
            .fetchall()
        )

    return [medico_salida(f) for f in filas]


@app.get(
    "/medicos/{medico_id}",
    tags=["Médicos"],
    summary="Consultar médico por ID",
    description=(
        "Obtiene la información de un médico mediante su identificador único."
    ),
    responses={
        200: {
            "content": {
                "application/json": {
                    "example": {
                        "id": 1,
                        "nombre": "Ana",
                        "apellido_paterno": "Pérez",
                        "apellido_materno": None,
                        "especialidad": "Medicina general",
                        "telefono": "4427654321",
                        "correo": "medico@example.com",
                        "activo": True,
                    }
                }
            },
            "description": "Médico encontrado",
        },
        404: {"description": "Médico no encontrado"},
        422: {"description": "Identificador inválido"},
    },
)
def obtener_medico(medico_id: int):
    with conectar() as db:
        f = (
            db.exec_driver_sql("SELECT * FROM medicos WHERE id=?", (medico_id,))
            .mappings()
            .fetchone()
        )

    if not f:
        raise HTTPException(404, "Médico no encontrado")

    return medico_salida(f)


@app.put(
    "/medicos/{medico_id}",
    tags=["Médicos"],
    summary="Actualizar información de un médico",
    description=(
        "Modifica los datos personales, especialidad y contacto de un médico activo."
    ),
    responses={
        200: {
            "content": {
                "application/json": {
                    "example": {
                        "id": 1,
                        "nombre": "Ana",
                        "apellido_paterno": "Pérez",
                        "apellido_materno": None,
                        "especialidad": "Medicina general",
                        "telefono": "4427654321",
                        "correo": "medico@example.com",
                        "activo": True,
                    }
                }
            },
            "description": "Médico actualizado",
        },
        404: {"description": "Médico inexistente o inactivo"},
        422: {"description": "Datos inválidos"},
    },
)
def actualizar_medico(medico_id: int, p: MedicoEntrada):
    with conectar() as db:
        cur = db.exec_driver_sql(
            """
            UPDATE medicos
            SET nombre=?,
                apellido_paterno=?,
                apellido_materno=?,
                especialidad=?,
                telefono=?,
                correo=?
            WHERE id=? AND activo=1
        """,
            (
                p.nombre,
                p.apellido_paterno,
                p.apellido_materno,
                p.especialidad,
                p.telefono,
                str(p.correo),
                medico_id,
            ),
        )

        if cur.rowcount == 0:
            raise HTTPException(404, "Médico inexistente o inactivo")

        f = (
            db.exec_driver_sql("SELECT * FROM medicos WHERE id=?", (medico_id,))
            .mappings()
            .fetchone()
        )

    return medico_salida(f)


@app.delete(
    "/medicos/{medico_id}",
    tags=["Médicos"],
    summary="Dar de baja a un médico",
    description=(
        "Realiza una baja lógica. No permite desactivar "
        "a un médico con horarios futuros bloqueados "
        "o reservados."
    ),
    responses={
        200: {
            "content": {"application/json": {"example": {"id": 1, "activo": False}}},
            "description": "Médico dado de baja",
        },
        404: {"description": "Médico inexistente o inactivo"},
        409: {"description": "Médico con horarios ocupados"},
    },
)
def baja_medico(medico_id: int):
    with conectar() as db:
        ocupados = db.exec_driver_sql(
            """
            SELECT COUNT(*)
            FROM horarios
            WHERE medico_id=?
              AND estado IN ('BLOQUEADO','RESERVADO')
              AND fecha>=?
        """,
            (medico_id, date.today().isoformat()),
        ).scalar_one()

        if ocupados:
            raise HTTPException(409, "El médico tiene horarios futuros ocupados")

        cur = db.exec_driver_sql(
            "UPDATE medicos SET activo=0 WHERE id=? AND activo=1", (medico_id,)
        )

        if cur.rowcount == 0:
            raise HTTPException(404, "Médico inexistente o inactivo")

    return {"id": medico_id, "activo": False}


@app.post(
    "/horarios",
    status_code=201,
    response_model=HorarioSalida,
    tags=["Horarios"],
    summary="Registrar un horario médico",
    description=(
        "Crea un horario futuro para un médico activo. "
        "Solo acepta horas exactas y evita horarios "
        "duplicados para el mismo médico."
    ),
    responses={
        201: {
            "content": {
                "application/json": {
                    "example": {
                        "id": 2,
                        "medico_id": 1,
                        "fecha": "2030-05-15",
                        "hora": "09:00",
                        "estado": "DISPONIBLE",
                        "bloqueo_id": None,
                    }
                }
            },
            "description": "Horario creado",
        },
        400: {"description": "Fecha u hora no válida"},
        404: {"description": "Médico inexistente o inactivo"},
        409: {"description": "El horario ya existe"},
        422: {"description": "Datos inválidos"},
    },
)
def crear_horario(p: HorarioEntrada):
    validar_fecha_hora(p.fecha, p.hora)

    with conectar() as db:
        medico = (
            db.exec_driver_sql(
                "SELECT id FROM medicos WHERE id=? AND activo=1", (p.medico_id,)
            )
            .mappings()
            .fetchone()
        )

        if not medico:
            raise HTTPException(404, "Médico inexistente o inactivo")

        try:
            cur = db.exec_driver_sql(
                """
                INSERT INTO horarios(medico_id, fecha, hora)
                VALUES (?, ?, ?)
            """,
                (p.medico_id, p.fecha.isoformat(), p.hora.strftime("%H:%M")),
            )
        except IntegrityError:
            raise HTTPException(409, "Ya existe ese horario para el médico")

        f = (
            db.exec_driver_sql("SELECT * FROM horarios WHERE id=?", (cur.lastrowid,))
            .mappings()
            .fetchone()
        )

    return dict(f)


@app.get(
    "/horarios",
    tags=["Horarios"],
    summary="Consultar horarios médicos",
    description=(
        "Lista los horarios registrados. Permite filtrar "
        "por identificador del médico y fecha."
    ),
    responses={
        200: {
            "content": {
                "application/json": {
                    "example": [
                        {
                            "id": 2,
                            "medico_id": 1,
                            "fecha": "2030-05-15",
                            "hora": "09:00",
                            "estado": "DISPONIBLE",
                            "bloqueo_id": None,
                        }
                    ]
                }
            },
            "description": "Listado de horarios obtenido",
        },
        422: {"description": "Filtros inválidos"},
    },
)
def listar_horarios(medico_id: int | None = None, fecha: date | None = None):
    sql = "SELECT * FROM horarios WHERE 1=1"
    args = []

    if medico_id is not None:
        sql += " AND medico_id=?"
        args.append(medico_id)

    if fecha is not None:
        sql += " AND fecha=?"
        args.append(fecha.isoformat())

    sql += " ORDER BY fecha, hora"

    with conectar() as db:
        filas = db.exec_driver_sql(sql, tuple(args)).mappings().fetchall()

    return [dict(f) for f in filas]


@app.get(
    "/horarios/disponibles",
    tags=["Horarios"],
    summary="Consultar horarios disponibles",
    description=(
        "Muestra los horarios futuros en estado DISPONIBLE "
        "de un médico activo. Permite filtrar por fecha."
    ),
    responses={
        200: {
            "content": {
                "application/json": {
                    "example": [
                        {
                            "id": 2,
                            "medico_id": 1,
                            "fecha": "2030-05-15",
                            "hora": "09:00",
                            "estado": "DISPONIBLE",
                            "bloqueo_id": None,
                        }
                    ]
                }
            },
            "description": "Horarios disponibles obtenidos",
        },
        404: {"description": "Médico no encontrado"},
        422: {"description": "Parámetros inválidos"},
    },
)
def disponibles(medico_id: int, fecha: date | None = None):
    filas = listar_horarios(medico_id, fecha)

    return [
        f
        for f in filas
        if f["estado"] == "DISPONIBLE"
        and datetime.fromisoformat(f["fecha"] + "T" + f["hora"]) > datetime.now()
        and obtener_medico(medico_id)["activo"]
    ]


@app.get(
    "/horarios/{horario_id}",
    tags=["Horarios"],
    summary="Consultar horario por ID",
    description=("Obtiene la fecha, hora y estado actual de un horario específico."),
    responses={
        200: {
            "content": {
                "application/json": {
                    "example": {
                        "id": 2,
                        "medico_id": 1,
                        "fecha": "2030-05-15",
                        "hora": "09:00",
                        "estado": "DISPONIBLE",
                        "bloqueo_id": None,
                    }
                }
            },
            "description": "Horario encontrado",
        },
        404: {"description": "Horario no encontrado"},
        422: {"description": "Identificador inválido"},
    },
)
def obtener_horario(horario_id: int):
    with conectar() as db:
        f = (
            db.exec_driver_sql("SELECT * FROM horarios WHERE id=?", (horario_id,))
            .mappings()
            .fetchone()
        )

    if not f:
        raise HTTPException(404, "Horario no encontrado")

    return dict(f)


@app.patch(
    "/horarios/{horario_id}/bloquear",
    tags=["Reservaciones"],
    summary="Bloquear un horario disponible",
    description=(
        "Cambia un horario de DISPONIBLE a BLOQUEADO "
        "y genera un identificador de bloqueo. "
        "Lo utiliza el Orquestador antes del pago."
    ),
    responses={
        200: {
            "content": {
                "application/json": {
                    "example": {
                        "horario_id": 2,
                        "bloqueo_id": "84dcc466-0000-4000-8000-22f24acb0001",
                        "estado": "BLOQUEADO",
                    }
                }
            },
            "description": "Horario bloqueado",
        },
        409: {"description": "Horario ocupado o vencido"},
    },
)
def bloquear(horario_id: int, p: BloqueoEntrada | None = None):
    token = p.bloqueo_id if p else str(uuid.uuid4())

    with conectar() as db:
        cur = db.exec_driver_sql(
            """
            UPDATE horarios
            SET estado='BLOQUEADO',
                bloqueo_id=?
            WHERE id=?
              AND estado='DISPONIBLE'
              AND medico_id IN (
                  SELECT id FROM medicos WHERE activo=1
              )
        """,
            (token, horario_id),
        )

        if cur.rowcount == 0:
            raise HTTPException(409, "Horario no disponible")

        f = (
            db.exec_driver_sql("SELECT * FROM horarios WHERE id=?", (horario_id,))
            .mappings()
            .fetchone()
        )

        if datetime.fromisoformat(f["fecha"] + "T" + f["hora"]) <= datetime.now():
            raise HTTPException(409, "El horario ya pasó")

    return {"horario_id": horario_id, "bloqueo_id": token, "estado": "BLOQUEADO"}


@app.patch(
    "/horarios/{horario_id}/confirmar",
    tags=["Reservaciones"],
    summary="Confirmar un horario bloqueado",
    description=(
        "Cambia el estado de BLOQUEADO a RESERVADO "
        "cuando el identificador de bloqueo es válido."
    ),
    responses={
        200: {
            "content": {
                "application/json": {
                    "example": {"horario_id": 2, "estado": "RESERVADO"}
                }
            },
            "description": "Reservación confirmada",
        },
        409: {"description": "Bloqueo inválido"},
    },
)
def confirmar(horario_id: int, p: BloqueoEntrada):
    with conectar() as db:
        cur = db.exec_driver_sql(
            """
            UPDATE horarios
            SET estado='RESERVADO'
            WHERE id=?
              AND estado='BLOQUEADO'
              AND bloqueo_id=?
        """,
            (horario_id, p.bloqueo_id),
        )

        if cur.rowcount == 0:
            raise HTTPException(409, "Bloqueo no válido para confirmar")

    return {"horario_id": horario_id, "estado": "RESERVADO"}


@app.patch(
    "/horarios/{horario_id}/liberar",
    tags=["Reservaciones"],
    summary="Liberar un horario bloqueado",
    description=(
        "Devuelve un horario BLOQUEADO a DISPONIBLE. "
        "Se utiliza cuando falla el pago o se cancela "
        "una operación antes de confirmar."
    ),
    responses={
        200: {
            "content": {
                "application/json": {
                    "example": {"horario_id": 2, "estado": "DISPONIBLE"}
                }
            },
            "description": "Horario liberado",
        },
        409: {"description": "Bloqueo no válido"},
    },
)
def liberar(horario_id: int, p: BloqueoEntrada):
    with conectar() as db:
        cur = db.exec_driver_sql(
            """
            UPDATE horarios
            SET estado='DISPONIBLE',
                bloqueo_id=NULL
            WHERE id=?
              AND estado='BLOQUEADO'
              AND bloqueo_id=?
        """,
            (horario_id, p.bloqueo_id),
        )

        if cur.rowcount == 0:
            raise HTTPException(409, "No existe un bloqueo válido para liberar")

    return {"horario_id": horario_id, "estado": "DISPONIBLE"}


@app.patch(
    "/horarios/{horario_id}/cancelar",
    tags=["Reservaciones"],
    summary="Cancelar una reservación confirmada",
    description=(
        "Permite devolver un horario RESERVADO "
        "a DISPONIBLE cuando se proporciona "
        "el identificador de reserva correcto."
    ),
    responses={
        200: {
            "content": {
                "application/json": {
                    "example": {"horario_id": 2, "estado": "DISPONIBLE"}
                }
            },
            "description": "Reservación cancelada",
        },
        409: {"description": "Reservación no válida"},
    },
)
def cancelar(horario_id: int, p: BloqueoEntrada):
    # Solo el identificador correcto permite cancelar.
    with conectar() as db:
        cur = db.exec_driver_sql(
            """
            UPDATE horarios
            SET estado='DISPONIBLE',
                bloqueo_id=NULL
            WHERE id=?
              AND estado='RESERVADO'
              AND bloqueo_id=?
        """,
            (horario_id, p.bloqueo_id),
        )

        if cur.rowcount == 0:
            raise HTTPException(409, "No existe una reserva válida para cancelar")

    return {"horario_id": horario_id, "estado": "DISPONIBLE"}
