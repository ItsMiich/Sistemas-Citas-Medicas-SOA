from datetime import datetime, timezone
from decimal import Decimal
from textwrap import dedent

from database import conectar, inicializar
from fastapi import FastAPI, HTTPException
from schemas import PagoEntrada, PagoSalida

inicializar()


app = FastAPI(
    title="Microservicio de Facturación y Cobro",
    description=dedent("""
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
    """).strip(),
    version="1.1.0",
    openapi_tags=[
        {
            "name": "Estado",
            "description": "Verificación del funcionamiento del servicio.",
        },
        {
            "name": "Pagos",
            "description": ("Registro, consulta y procesamiento de pagos simulados."),
        },
        {
            "name": "Reembolsos",
            "description": ("Reversión de pagos previamente aprobados."),
        },
    ],
)


def ahora():
    return datetime.now(timezone.utc).isoformat()


def salida(f):
    d = dict(f)
    d["monto"] = float(d["monto"])
    return d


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
            "description": "Servicio funcionando correctamente",
            "content": {
                "application/json": {
                    "example": {"servicio": "facturacion", "estado": "activo"}
                }
            },
        }
    },
)
def salud():
    return {"servicio": "facturacion", "estado": "activo"}


@app.post(
    "/pagos",
    status_code=201,
    response_model=PagoSalida,
    tags=["Pagos"],
    summary="Procesar un pago simulado",
    description=dedent("""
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
    """).strip(),
    responses={
        201: {
            "description": (
                "Pago registrado o pago existente recuperado correctamente."
            ),
            "content": {
                "application/json": {
                    "example": {
                        "id": 1,
                        "referencia_cita": "CITA-001",
                        "monto": 500.0,
                        "metodo_pago": "TARJETA",
                        "estado": "APROBADO",
                        "fecha_creacion": "2030-05-10T15:00:00+00:00",
                        "fecha_reembolso": None,
                    }
                }
            },
        },
        409: {
            "description": ("La referencia ya está asociada a otro pago incompatible.")
        },
        422: {"description": "Datos de entrada inválidos."},
    },
)
def pagar(p: PagoEntrada):

    estado = "RECHAZADO" if p.simular_rechazo else "APROBADO"

    with conectar() as db:
        existente = (
            db.exec_driver_sql(
                "SELECT * FROM pagos WHERE referencia_cita=?", (p.referencia_cita,)
            )
            .mappings()
            .fetchone()
        )

        if existente:
            # Misma referencia = mismo cobro.
            # Permite reintentos seguros del Orquestador.

            if (
                Decimal(existente["monto"]) != p.monto
                or existente["metodo_pago"] != p.metodo_pago
                or (
                    existente["estado"] in ("APROBADO", "RECHAZADO")
                    and existente["estado"] != estado
                )
            ):
                raise HTTPException(409, "La referencia ya está asociada a otro pago")

            return salida(existente)

        cur = db.exec_driver_sql(
            """
            INSERT INTO pagos (
                referencia_cita,
                monto,
                metodo_pago,
                estado,
                fecha_creacion
            )
            VALUES (?, ?, ?, ?, ?)
        """,
            (p.referencia_cita, str(p.monto), p.metodo_pago, estado, ahora()),
        )

        f = (
            db.exec_driver_sql("SELECT * FROM pagos WHERE id=?", (cur.lastrowid,))
            .mappings()
            .fetchone()
        )

    return salida(f)


@app.get(
    "/pagos",
    tags=["Pagos"],
    summary="Consultar todos los pagos",
    description=dedent("""
    Obtiene el historial de pagos registrados.

    Incluye pagos con estado:
    - APROBADO
    - RECHAZADO
    - REEMBOLSADO

    Los registros se presentan del más reciente
    al más antiguo.
    """).strip(),
    responses={
        200: {
            "description": "Listado de pagos obtenido correctamente.",
            "content": {
                "application/json": {
                    "example": [
                        {
                            "id": 1,
                            "referencia_cita": "CITA-001",
                            "monto": 500.0,
                            "metodo_pago": "TARJETA",
                            "estado": "APROBADO",
                            "fecha_creacion": "2030-05-10T15:00:00+00:00",
                            "fecha_reembolso": None,
                        }
                    ]
                }
            },
        }
    },
)
def listar():

    with conectar() as db:
        filas = (
            db.exec_driver_sql("""
            SELECT * FROM pagos
            ORDER BY id DESC
        """)
            .mappings()
            .fetchall()
        )

    return [salida(f) for f in filas]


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
            "description": "Pago encontrado.",
            "content": {
                "application/json": {
                    "example": {
                        "id": 1,
                        "referencia_cita": "CITA-001",
                        "monto": 500.0,
                        "metodo_pago": "TARJETA",
                        "estado": "APROBADO",
                        "fecha_creacion": "2030-05-10T15:00:00+00:00",
                        "fecha_reembolso": None,
                    }
                }
            },
        },
        404: {"description": "Referencia no encontrada."},
        422: {"description": "Parámetro inválido."},
    },
)
def por_referencia(referencia: str):

    with conectar() as db:
        f = (
            db.exec_driver_sql(
                """
            SELECT * FROM pagos
            WHERE referencia_cita=?
        """,
                (referencia,),
            )
            .mappings()
            .fetchone()
        )

    if not f:
        raise HTTPException(404, "Referencia no encontrada")

    return salida(f)


@app.get(
    "/pagos/{pago_id}",
    tags=["Pagos"],
    summary="Consultar pago por ID",
    description=(
        "Obtiene los detalles de un pago utilizando su identificador numérico."
    ),
    responses={
        200: {
            "description": "Pago encontrado.",
            "content": {
                "application/json": {
                    "example": {
                        "id": 1,
                        "referencia_cita": "CITA-001",
                        "monto": 500.0,
                        "metodo_pago": "TARJETA",
                        "estado": "APROBADO",
                        "fecha_creacion": "2030-05-10T15:00:00+00:00",
                        "fecha_reembolso": None,
                    }
                }
            },
        },
        404: {"description": "Pago no encontrado."},
        422: {"description": "Identificador inválido."},
    },
)
def obtener(pago_id: int):

    with conectar() as db:
        f = (
            db.exec_driver_sql(
                """
            SELECT * FROM pagos
            WHERE id=?
        """,
                (pago_id,),
            )
            .mappings()
            .fetchone()
        )

    if not f:
        raise HTTPException(404, "Pago no encontrado")

    return salida(f)


@app.patch(
    "/pagos/{pago_id}/reembolsar",
    tags=["Reembolsos"],
    summary="Realizar un reembolso simulado",
    description=dedent("""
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
    """).strip(),
    responses={
        200: {
            "description": "Reembolso simulado correctamente.",
            "content": {
                "application/json": {
                    "example": {
                        "id": 1,
                        "estado": "REEMBOLSADO",
                        "mensaje": "Reembolso simulado",
                    }
                }
            },
        },
        409: {"description": ("El pago no existe o no está aprobado.")},
        422: {"description": "Identificador inválido."},
    },
)
def reembolsar(pago_id: int):

    with conectar() as db:
        cur = db.exec_driver_sql(
            """
            UPDATE pagos
            SET estado='REEMBOLSADO',
                fecha_reembolso=?
            WHERE id=?
              AND estado='APROBADO'
        """,
            (ahora(), pago_id),
        )

        if cur.rowcount == 0:
            raise HTTPException(409, "El pago no existe o no está APROBADO")

    return {"id": pago_id, "estado": "REEMBOLSADO", "mensaje": "Reembolso simulado"}
