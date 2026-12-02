from datetime import date
from textwrap import dedent

from database import conectar, inicializar
from fastapi import FastAPI, HTTPException
from schemas import Paciente, PacienteActualizar, PacienteCreado

inicializar()


app = FastAPI(
    title="Microservicio de Pacientes",
    description=dedent("""
    ## Sistema de Citas Medicas y Laboratorio

    Microservicio encargado de gestionar los datos
    personales y de contacto de los pacientes.

    ### Funcionalidades
    - Registrar pacientes.
    - Consultar pacientes registrados.
    - Consultar un paciente por ID.
    - Actualizar informacion personal.
    - Realizar bajas logicas.
    - Calcular automaticamente la edad.

    ### Arquitectura
    - Framework: FastAPI.
    - Base de datos: SQLite (pacientes.db).
    - Puerto: 8002.
    - Comunicacion: HTTP REST.

    Este servicio cuenta con una base de datos
    independiente y proporciona informacion al
    Orquestador de Citas mediante endpoints REST.
    """).strip(),
    version="1.1.0",
    openapi_tags=[
        {"name": "Inicio", "description": "Verificacion del microservicio."},
        {
            "name": "Pacientes",
            "description": (
                "Operaciones de registro, consulta, actualizacion y baja de pacientes."
            ),
        },
    ],
)


def calcular_edad(fecha_nacimiento):

    nacimiento = date.fromisoformat(fecha_nacimiento)

    hoy = date.today()

    edad = (
        hoy.year
        - nacimiento.year
        - ((hoy.month, hoy.day) < (nacimiento.month, nacimiento.day))
    )

    return edad


def preparar_paciente(fila):

    paciente = dict(fila)

    paciente["edad"] = calcular_edad(paciente["fecha_nacimiento"])

    paciente["activo"] = bool(paciente["activo"])

    return paciente


@app.get(
    "/",
    tags=["Inicio"],
    summary="Verificar funcionamiento",
    description=(
        "Comprueba que el microservicio de Pacientes se encuentra disponible."
    ),
    responses={
        200: {
            "description": "Servicio funcionando correctamente",
            "content": {
                "application/json": {
                    "example": {"mensaje": "Microservicio de Pacientes activo"}
                }
            },
        }
    },
)
def inicio():

    return {"mensaje": "Microservicio de Pacientes activo"}


@app.post(
    "/pacientes",
    status_code=201,
    response_model=PacienteCreado,
    tags=["Pacientes"],
    summary="Registrar un nuevo paciente",
    description=dedent("""
    Registra un paciente en la base de datos SQLite.

    **Validaciones:**
    - El nombre y apellido paterno son obligatorios.
    - El correo debe tener un formato valido.
    - El telefono debe contener entre 10 y 15 caracteres.
    - La fecha de nacimiento no puede ser futura.

    El paciente se registra inicialmente como activo.
    La edad se calcula automaticamente.
    """).strip(),
    responses={
        201: {
            "description": "Paciente registrado correctamente",
            "content": {
                "application/json": {
                    "example": {
                        "id": 1,
                        "edad": 28,
                        "mensaje": "Paciente registrado correctamente",
                    }
                }
            },
        },
        400: {"description": "Fecha de nacimiento invalida"},
        422: {"description": "Datos de entrada invalidos"},
    },
)
def registrar_paciente(paciente: Paciente):

    if paciente.fecha_nacimiento > date.today():
        raise HTTPException(
            status_code=400, detail="La fecha de nacimiento no puede ser futura"
        )

    with conectar() as conexion:
        cursor = conexion.exec_driver_sql(
            """
            INSERT INTO pacientes (
                nombre,
                apellido_paterno,
                apellido_materno,
                fecha_nacimiento,
                telefono,
                correo,
                sexo
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
            (
                paciente.nombre,
                paciente.apellido_paterno,
                paciente.apellido_materno,
                paciente.fecha_nacimiento.isoformat(),
                paciente.telefono,
                str(paciente.correo),
                paciente.sexo,
            ),
        )

        paciente_id = cursor.lastrowid

    return {
        "id": paciente_id,
        "edad": calcular_edad(paciente.fecha_nacimiento.isoformat()),
        "mensaje": "Paciente registrado correctamente",
    }


@app.get(
    "/pacientes",
    tags=["Pacientes"],
    summary="Consultar todos los pacientes",
    description=dedent("""
    Obtiene el listado completo de pacientes.

    Incluye pacientes activos e inactivos.

    La respuesta incorpora la edad calculada
    y el estado actual de cada paciente.
    """).strip(),
    responses={
        200: {
            "description": "Listado de pacientes obtenido",
            "content": {
                "application/json": {
                    "example": [
                        {
                            "id": 1,
                            "nombre": "Luis",
                            "apellido_paterno": "Prueba",
                            "apellido_materno": None,
                            "fecha_nacimiento": "2002-05-15",
                            "telefono": "4421234567",
                            "correo": "paciente@example.com",
                            "sexo": None,
                            "activo": True,
                            "edad": 28,
                        }
                    ]
                }
            },
        }
    },
)
def listar_pacientes():

    with conectar() as conexion:
        filas = (
            conexion.exec_driver_sql("""
            SELECT * FROM pacientes
            ORDER BY id
        """)
            .mappings()
            .fetchall()
        )

    return [preparar_paciente(fila) for fila in filas]


@app.get(
    "/pacientes/{paciente_id}",
    tags=["Pacientes"],
    summary="Consultar un paciente por ID",
    description=dedent("""
    Busca un paciente utilizando su
    identificador unico.

    Devuelve sus datos personales,
    edad calculada y estado.

    Esta operacion tambien puede ser utilizada
    por el Orquestador de Citas para validar
    que un paciente existe y esta activo.
    """).strip(),
    responses={
        200: {
            "description": "Paciente encontrado",
            "content": {
                "application/json": {
                    "example": {
                        "id": 1,
                        "nombre": "Luis",
                        "apellido_paterno": "Prueba",
                        "apellido_materno": None,
                        "fecha_nacimiento": "2002-05-15",
                        "telefono": "4421234567",
                        "correo": "paciente@example.com",
                        "sexo": None,
                        "activo": True,
                        "edad": 28,
                    }
                }
            },
        },
        404: {"description": "Paciente no encontrado"},
        422: {"description": "Identificador invalido"},
    },
)
def obtener_paciente(paciente_id: int):

    with conectar() as conexion:
        fila = (
            conexion.exec_driver_sql(
                """
            SELECT * FROM pacientes
            WHERE id = ?
        """,
                (paciente_id,),
            )
            .mappings()
            .fetchone()
        )

    if fila is None:
        raise HTTPException(status_code=404, detail="Paciente no encontrado")

    return preparar_paciente(fila)


@app.put(
    "/pacientes/{paciente_id}",
    tags=["Pacientes"],
    summary="Actualizar datos del paciente",
    description=dedent("""
    Permite modificar los datos personales
    y de contacto de un paciente activo.

    Se deben proporcionar todos los campos
    obligatorios del modelo.

    No se permite actualizar pacientes
    que se encuentren inactivos.
    """).strip(),
    responses={
        200: {
            "description": "Paciente actualizado correctamente",
            "content": {
                "application/json": {
                    "example": {"mensaje": "Paciente actualizado correctamente"}
                }
            },
        },
        400: {"description": "Fecha de nacimiento invalida"},
        404: {"description": "Paciente inexistente o inactivo"},
        422: {"description": "Datos invalidos"},
    },
)
def actualizar_paciente(paciente_id: int, paciente: PacienteActualizar):

    if paciente.fecha_nacimiento > date.today():
        raise HTTPException(
            status_code=400, detail="La fecha de nacimiento no puede ser futura"
        )

    with conectar() as conexion:
        cursor = conexion.exec_driver_sql(
            """
            UPDATE pacientes
            SET nombre = ?,
                apellido_paterno = ?,
                apellido_materno = ?,
                fecha_nacimiento = ?,
                telefono = ?,
                correo = ?,
                sexo = ?
            WHERE id = ?
              AND activo = 1
        """,
            (
                paciente.nombre,
                paciente.apellido_paterno,
                paciente.apellido_materno,
                paciente.fecha_nacimiento.isoformat(),
                paciente.telefono,
                str(paciente.correo),
                paciente.sexo,
                paciente_id,
            ),
        )

        if cursor.rowcount == 0:
            raise HTTPException(
                status_code=404, detail="Paciente no encontrado o inactivo"
            )

    return {"mensaje": "Paciente actualizado correctamente"}


@app.delete(
    "/pacientes/{paciente_id}",
    tags=["Pacientes"],
    summary="Dar de baja a un paciente",
    description=dedent("""
    Realiza una baja logica del paciente.

    No elimina fisicamente el registro.

    El campo activo cambia de 1 a 0,
    conservando su informacion historica.

    El Orquestador de Citas debe impedir
    que los pacientes inactivos registren
    nuevas citas.
    """).strip(),
    responses={
        200: {
            "description": "Paciente dado de baja",
            "content": {
                "application/json": {
                    "example": {"mensaje": "Paciente dado de baja correctamente"}
                }
            },
        },
        404: {"description": "Paciente inexistente o ya inactivo"},
    },
)
def eliminar_paciente(paciente_id: int):

    with conectar() as conexion:
        cursor = conexion.exec_driver_sql(
            """
            UPDATE pacientes
            SET activo = 0
            WHERE id = ?
              AND activo = 1
        """,
            (paciente_id,),
        )

        if cursor.rowcount == 0:
            raise HTTPException(
                status_code=404, detail="Paciente no encontrado o ya inactivo"
            )

    return {"mensaje": "Paciente dado de baja correctamente"}
