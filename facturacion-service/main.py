
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Literal
import sqlite3

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, ConfigDict


# ==========================================
# CONFIGURACION Y DOCUMENTACION GENERAL
# ==========================================

app = FastAPI(
    title="Microservicio de Facturación y Cobro",
    description="""
    ## Sistema de Citas Médicas y Laboratorio

    Microservicio encargado de gestionar y simular
    los cobros correspondientes a las citas médicas.

    ### Funcionalidades
    - Procesar pagos simulados.
    - Simular pagos aprobados y rechazados.
    - Consultar el historial de pagos.
    - Buscar pagos por ID o referencia.
    - Realizar reembolsos simulados.
    - Evitar cobros duplicados mediante referencias únicas.

    ### Arquitectura
    - Framework: FastAPI.
    - Base de datos: SQLite (facturacion.db).
    - Puerto: 8004.
    - Comunicación: HTTP REST.

    El Orquestador de Citas utiliza este servicio
    para procesar pagos y ejecutar operaciones
    compensatorias cuando ocurren errores.

    **Nota:** Este microservicio no procesa dinero real.
    """,
    version="1.1.0",
    openapi_tags=[
        {
            "name": "Estado",
            "description": "Verificación del funcionamiento del servicio."
        },
        {
            "name": "Pagos",
            "description": (
                "Registro, consulta y procesamiento "
                "de pagos simulados."
            )
        },
        {
            "name": "Reembolsos",
            "description": (
                "Reversión de pagos previamente aprobados."
            )
        }
    ]
)

DB = Path(__file__).resolve().parent / "facturacion.db"


# ==========================================
# MODELO PYDANTIC CON EJEMPLOS
# ==========================================

class PagoEntrada(BaseModel):

    referencia_cita: str = Field(
        min_length=1,
        description=(
            "Referencia única generada por el Orquestador "
            "para identificar la operación de cobro."
        ),
        examples=["CITA-001"]
    )

    monto: Decimal = Field(
        gt=0,
        decimal_places=2,
        description=(
            "Monto del pago. Debe ser mayor que cero "
            "y tener como máximo dos decimales."
        ),
        examples=[500.00]
    )

    metodo_pago: Literal[
        "EFECTIVO", "TARJETA", "TRANSFERENCIA"
    ] = Field(
        description="Método de pago simulado.",
        examples=["TARJETA"]
    )

    simular_rechazo: bool = Field(
        default=False,
        description=(
            "Indica si se debe simular un pago rechazado. "
            "true = rechazado, false = aprobado."
        ),
        examples=[False]
    )

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "referencia_cita": "CITA-001",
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

    db = sqlite3.connect(DB, timeout=10)
    db.row_factory = sqlite3.Row

    try:
        yield db
        db.commit()

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()


# ==========================================
# FUNCIONES AUXILIARES
# ==========================================

def ahora():
    return datetime.now(timezone.utc).isoformat()


def inicializar():

    with conectar() as db:

        db.execute("""
            CREATE TABLE IF NOT EXISTS pagos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                referencia_cita TEXT NOT NULL UNIQUE,
                monto TEXT NOT NULL,
                metodo_pago TEXT NOT NULL,
                estado TEXT NOT NULL CHECK(
                    estado IN (
                        'APROBADO',
                        'RECHAZADO',
                        'REEMBOLSADO'
                    )
                ),
                fecha_creacion TEXT NOT NULL,
                fecha_reembolso TEXT
            )
        """)


inicializar()


def salida(f):
    d = dict(f)
    d["monto"] = float(d["monto"])
    return d


# ==========================================
# ESTADO DEL MICROSERVICIO
# ==========================================

@app.get(
    "/",
    tags=["Estado"],
    summary="Verificar funcionamiento del servicio",
    description=(
        "Comprueba que el microservicio de Facturación "
        "se encuentra activo y disponible."
    ),
    responses={
        200: {
            "description": "Servicio funcionando correctamente"
        }
    }
)
def salud():
    return {
        "servicio": "facturacion",
        "estado": "activo"
    }


# ==========================================
# PROCESAR PAGO
# ==========================================

@app.post(
    "/pagos",
    status_code=201,
    tags=["Pagos"],
    summary="Procesar un pago simulado",
    description="""
    Registra y procesa el cobro de una cita médica.

    ### Reglas de negocio
    - El monto debe ser mayor que cero.
    - Se permiten efectivo, tarjeta y transferencia.
    - `simular_rechazo = false`: pago aprobado.
    - `simular_rechazo = true`: pago rechazado.
    - Una referencia existente permite recuperar
      el mismo pago cuando los datos coinciden.
    - Si la referencia tiene datos incompatibles,
      la operación se rechaza con HTTP 409.

    Este endpoint es utilizado por el Orquestador
    durante el proceso de registro de citas.
    """,
    responses={
        201: {
            "description": (
                "Pago registrado o pago existente "
                "recuperado correctamente."
            )
        },
        409: {
            "description": (
                "La referencia ya está asociada "
                "a otro pago incompatible."
            )
        },
        422: {
            "description": "Datos de entrada inválidos."
        }
    }
)
def pagar(p: PagoEntrada):

    estado = (
        "RECHAZADO"
        if p.simular_rechazo
        else "APROBADO"
    )

    with conectar() as db:

        existente = db.execute(
            "SELECT * FROM pagos WHERE referencia_cita=?",
            (p.referencia_cita,)
        ).fetchone()

        if existente:

            # Misma referencia = mismo cobro.
            # Permite reintentos seguros del Orquestador.

            if (
                Decimal(existente["monto"]) != p.monto
                or existente["metodo_pago"] != p.metodo_pago
                or (
                    existente["estado"] in (
                        "APROBADO", "RECHAZADO"
                    )
                    and existente["estado"] != estado
                )
            ):
                raise HTTPException(
                    409,
                    "La referencia ya está asociada a otro pago"
                )

            return salida(existente)

        cur = db.execute("""
            INSERT INTO pagos (
                referencia_cita,
                monto,
                metodo_pago,
                estado,
                fecha_creacion
            )
            VALUES (?, ?, ?, ?, ?)
        """, (
            p.referencia_cita,
            str(p.monto),
            p.metodo_pago,
            estado,
            ahora()
        ))

        f = db.execute(
            "SELECT * FROM pagos WHERE id=?",
            (cur.lastrowid,)
        ).fetchone()

    return salida(f)


# ==========================================
# LISTAR PAGOS
# ==========================================

@app.get(
    "/pagos",
    tags=["Pagos"],
    summary="Consultar todos los pagos",
    description="""
    Obtiene el historial de pagos registrados.

    Incluye pagos con estado:
    - APROBADO
    - RECHAZADO
    - REEMBOLSADO

    Los registros se presentan del más reciente
    al más antiguo.
    """,
    responses={
        200: {
            "description": "Listado de pagos obtenido correctamente."
        }
    }
)
def listar():

    with conectar() as db:

        filas = db.execute("""
            SELECT * FROM pagos
            ORDER BY id DESC
        """).fetchall()

    return [salida(f) for f in filas]


# ==========================================
# CONSULTAR PAGO POR REFERENCIA
# ==========================================

@app.get(
    "/pagos/referencia/{referencia}",
    tags=["Pagos"],
    summary="Consultar pago por referencia",
    description=(
        "Busca un pago mediante la referencia única "
        "generada por el Orquestador de Citas. "
        "Permite comprobar el resultado de un cobro "
        "sin realizar otro pago."
    ),
    responses={
        200: {
            "description": "Pago encontrado."
        },
        404: {
            "description": "Referencia no encontrada."
        },
        422: {
            "description": "Parámetro inválido."
        }
    }
)
def por_referencia(referencia: str):

    with conectar() as db:

        f = db.execute("""
            SELECT * FROM pagos
            WHERE referencia_cita=?
        """, (referencia,)).fetchone()

    if not f:
        raise HTTPException(
            404,
            "Referencia no encontrada"
        )

    return salida(f)


# ==========================================
# CONSULTAR PAGO POR ID
# ==========================================

@app.get(
    "/pagos/{pago_id}",
    tags=["Pagos"],
    summary="Consultar pago por ID",
    description=(
        "Obtiene los detalles de un pago utilizando "
        "su identificador numérico."
    ),
    responses={
        200: {
            "description": "Pago encontrado."
        },
        404: {
            "description": "Pago no encontrado."
        },
        422: {
            "description": "Identificador inválido."
        }
    }
)
def obtener(pago_id: int):

    with conectar() as db:

        f = db.execute("""
            SELECT * FROM pagos
            WHERE id=?
        """, (pago_id,)).fetchone()

    if not f:
        raise HTTPException(
            404,
            "Pago no encontrado"
        )

    return salida(f)


# ==========================================
# REEMBOLSAR PAGO
# ==========================================

@app.patch(
    "/pagos/{pago_id}/reembolsar",
    tags=["Reembolsos"],
    summary="Realizar un reembolso simulado",
    description="""
    Simula la devolución de un pago aprobado.

    ### Reglas de negocio
    - El pago debe existir.
    - El pago debe tener estado APROBADO.
    - El estado cambia a REEMBOLSADO.
    - Se registra la fecha del reembolso.
    - No se permite reembolsar pagos rechazados
      ni pagos previamente reembolsados.

    Esta operación puede utilizarse como
    compensación cuando falla una transacción
    distribuida del Orquestador de Citas.

    **Nota:** No se devuelve dinero real.
    """,
    responses={
        200: {
            "description": "Reembolso simulado correctamente."
        },
        409: {
            "description": (
                "El pago no existe o no está aprobado."
            )
        },
        422: {
            "description": "Identificador inválido."
        }
    }
)
def reembolsar(pago_id: int):

    with conectar() as db:

        cur = db.execute("""
            UPDATE pagos
            SET estado='REEMBOLSADO',
                fecha_reembolso=?
            WHERE id=?
              AND estado='APROBADO'
        """, (
            ahora(),
            pago_id
        ))

        if cur.rowcount == 0:
            raise HTTPException(
                409,
                "El pago no existe o no está APROBADO"
            )

    return {
        "id": pago_id,
        "estado": "REEMBOLSADO",
        "mensaje": "Reembolso simulado"
    }
