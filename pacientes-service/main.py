
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, EmailStr, Field, ConfigDict
from datetime import date
from pathlib import Path
from typing import Optional
from contextlib import contextmanager
import sqlite3


# ==========================================
# CONFIGURACION DEL MICROSERVICIO
# ==========================================

app = FastAPI(
    title="Microservicio de Pacientes",
    description="""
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
    """,
    version="1.1.0",
    openapi_tags=[
        {
            "name": "Inicio",
            "description": "Verificacion del microservicio."
        },
        {
            "name": "Pacientes",
            "description": (
                "Operaciones de registro, consulta, "
                "actualizacion y baja de pacientes."
            )
        }
    ]
)

DB_PATH = Path(__file__).resolve().parent / "pacientes.db"


# ==========================================
# MODELOS PYDANTIC
# ==========================================

class Paciente(BaseModel):

    nombre: str = Field(
        min_length=1,
        description="Nombre del paciente",
        examples=["Maria"]
    )

    apellido_paterno: str = Field(
        min_length=1,
        description="Primer apellido",
        examples=["Lopez"]
    )

    apellido_materno: Optional[str] = Field(
        default=None,
        description="Segundo apellido (opcional)",
        examples=["Garcia"]
    )

    fecha_nacimiento: date = Field(
        description=(
            "Fecha de nacimiento en formato AAAA-MM-DD. "
            "Se utiliza para calcular la edad."
        ),
        examples=["2002-05-15"]
    )

    telefono: str = Field(
        min_length=10,
        max_length=15,
        description="Numero telefonico del paciente",
        examples=["4421234567"]
    )

    correo: EmailStr = Field(
        description="Correo electronico de contacto",
        examples=["maria@ejemplo.com"]
    )

    sexo: Optional[str] = Field(
        default=None,
        description="Sexo del paciente (opcional)",
        examples=["Femenino"]
    )

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "nombre": "Maria",
                    "apellido_paterno": "Lopez",
                    "apellido_materno": "Garcia",
                    "fecha_nacimiento": "2002-05-15",
                    "telefono": "4421234567",
                    "correo": "maria@ejemplo.com",
                    "sexo": "Femenino"
                }
            ]
        }
    )


class PacienteActualizar(Paciente):
    pass


# ==========================================
# CONEXION SQLITE
# ==========================================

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


# ==========================================
# CREAR TABLA
# ==========================================

def crear_tabla():

    with conectar() as conexion:
        conexion.execute("""
            CREATE TABLE IF NOT EXISTS pacientes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre TEXT NOT NULL,
                apellido_paterno TEXT NOT NULL,
                apellido_materno TEXT,
                fecha_nacimiento TEXT NOT NULL,
                telefono TEXT NOT NULL,
                correo TEXT NOT NULL,
                sexo TEXT,
                activo INTEGER NOT NULL DEFAULT 1
            )
        """)


crear_tabla()


# ==========================================
# CALCULAR EDAD
# ==========================================

def calcular_edad(fecha_nacimiento):

    nacimiento = date.fromisoformat(
        fecha_nacimiento
    )

    hoy = date.today()

    edad = (
        hoy.year - nacimiento.year
        - (
            (hoy.month, hoy.day)
            <
            (nacimiento.month, nacimiento.day)
        )
    )

    return edad


def preparar_paciente(fila):

    paciente = dict(fila)

    paciente["edad"] = calcular_edad(
        paciente["fecha_nacimiento"]
    )

    paciente["activo"] = bool(
        paciente["activo"]
    )

    return paciente


# ==========================================
# INICIO
# ==========================================

@app.get(
    "/",
    tags=["Inicio"],
    summary="Verificar funcionamiento",
    description=(
        "Comprueba que el microservicio de "
        "Pacientes se encuentra disponible."
    ),
    responses={
        200: {
            "description": "Servicio funcionando correctamente"
        }
    }
)
def inicio():

    return {
        "mensaje": "Microservicio de Pacientes activo"
    }


# ==========================================
# REGISTRAR PACIENTE
# ==========================================

@app.post(
    "/pacientes",
    status_code=201,
    tags=["Pacientes"],
    summary="Registrar un nuevo paciente",
    description="""
    Registra un paciente en la base de datos SQLite.

    **Validaciones:**
    - El nombre y apellido paterno son obligatorios.
    - El correo debe tener un formato valido.
    - El telefono debe contener entre 10 y 15 caracteres.
    - La fecha de nacimiento no puede ser futura.

    El paciente se registra inicialmente como activo.
    La edad se calcula automaticamente.
    """,
    responses={
        201: {
            "description": "Paciente registrado correctamente"
        },
        400: {
            "description": "Fecha de nacimiento invalida"
        },
        422: {
            "description": "Datos de entrada invalidos"
        }
    }
)
def registrar_paciente(paciente: Paciente):

    if paciente.fecha_nacimiento > date.today():
        raise HTTPException(
            status_code=400,
            detail="La fecha de nacimiento no puede ser futura"
        )

    with conectar() as conexion:

        cursor = conexion.execute("""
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
        """, (
            paciente.nombre,
            paciente.apellido_paterno,
            paciente.apellido_materno,
            paciente.fecha_nacimiento.isoformat(),
            paciente.telefono,
            str(paciente.correo),
            paciente.sexo
        ))

        paciente_id = cursor.lastrowid

    return {
        "id": paciente_id,
        "edad": calcular_edad(
            paciente.fecha_nacimiento.isoformat()
        ),
        "mensaje": "Paciente registrado correctamente"
    }


# ==========================================
# LISTAR PACIENTES
# ==========================================

@app.get(
    "/pacientes",
    tags=["Pacientes"],
    summary="Consultar todos los pacientes",
    description="""
    Obtiene el listado completo de pacientes.

    Incluye pacientes activos e inactivos.

    La respuesta incorpora la edad calculada
    y el estado actual de cada paciente.
    """,
    responses={
        200: {
            "description": "Listado de pacientes obtenido"
        }
    }
)
def listar_pacientes():

    with conectar() as conexion:

        filas = conexion.execute("""
            SELECT * FROM pacientes
            ORDER BY id
        """).fetchall()

    return [
        preparar_paciente(fila)
        for fila in filas
    ]


# ==========================================
# CONSULTAR PACIENTE POR ID
# ==========================================

@app.get(
    "/pacientes/{paciente_id}",
    tags=["Pacientes"],
    summary="Consultar un paciente por ID",
    description="""
    Busca un paciente utilizando su
    identificador unico.

    Devuelve sus datos personales,
    edad calculada y estado.

    Esta operacion tambien puede ser utilizada
    por el Orquestador de Citas para validar
    que un paciente existe y esta activo.
    """,
    responses={
        200: {
            "description": "Paciente encontrado"
        },
        404: {
            "description": "Paciente no encontrado"
        },
        422: {
            "description": "Identificador invalido"
        }
    }
)
def obtener_paciente(paciente_id: int):

    with conectar() as conexion:

        fila = conexion.execute("""
            SELECT * FROM pacientes
            WHERE id = ?
        """, (paciente_id,)).fetchone()

    if fila is None:
        raise HTTPException(
            status_code=404,
            detail="Paciente no encontrado"
        )

    return preparar_paciente(fila)


# ==========================================
# ACTUALIZAR PACIENTE
# ==========================================

@app.put(
    "/pacientes/{paciente_id}",
    tags=["Pacientes"],
    summary="Actualizar datos del paciente",
    description="""
    Permite modificar los datos personales
    y de contacto de un paciente activo.

    Se deben proporcionar todos los campos
    obligatorios del modelo.

    No se permite actualizar pacientes
    que se encuentren inactivos.
    """,
    responses={
        200: {
            "description": "Paciente actualizado correctamente"
        },
        400: {
            "description": "Fecha de nacimiento invalida"
        },
        404: {
            "description": "Paciente inexistente o inactivo"
        },
        422: {
            "description": "Datos invalidos"
        }
    }
)
def actualizar_paciente(
    paciente_id: int,
    paciente: PacienteActualizar
):

    if paciente.fecha_nacimiento > date.today():
        raise HTTPException(
            status_code=400,
            detail="La fecha de nacimiento no puede ser futura"
        )

    with conectar() as conexion:

        cursor = conexion.execute("""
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
        """, (
            paciente.nombre,
            paciente.apellido_paterno,
            paciente.apellido_materno,
            paciente.fecha_nacimiento.isoformat(),
            paciente.telefono,
            str(paciente.correo),
            paciente.sexo,
            paciente_id
        ))

        if cursor.rowcount == 0:
            raise HTTPException(
                status_code=404,
                detail="Paciente no encontrado o inactivo"
            )

    return {
        "mensaje": "Paciente actualizado correctamente"
    }


# ==========================================
# BAJA LOGICA
# ==========================================

@app.delete(
    "/pacientes/{paciente_id}",
    tags=["Pacientes"],
    summary="Dar de baja a un paciente",
    description="""
    Realiza una baja logica del paciente.

    No elimina fisicamente el registro.

    El campo activo cambia de 1 a 0,
    conservando su informacion historica.

    El Orquestador de Citas debe impedir
    que los pacientes inactivos registren
    nuevas citas.
    """,
    responses={
        200: {
            "description": "Paciente dado de baja"
        },
        404: {
            "description": "Paciente inexistente o ya inactivo"
        }
    }
)
def eliminar_paciente(paciente_id: int):

    with conectar() as conexion:

        cursor = conexion.execute("""
            UPDATE pacientes
            SET activo = 0
            WHERE id = ?
              AND activo = 1
        """, (paciente_id,))

        if cursor.rowcount == 0:
            raise HTTPException(
                status_code=404,
                detail="Paciente no encontrado o ya inactivo"
            )

    return {
        "mensaje": "Paciente dado de baja correctamente"
    }
