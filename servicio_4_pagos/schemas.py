from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PagoEntrada(BaseModel):
    referencia_cita: str = Field(
        min_length=1,
        description=(
            "Referencia única generada por el Orquestador "
            "para identificar la operación de cobro."
        ),
        examples=["CITA-001"],
    )

    monto: Decimal = Field(
        gt=0,
        decimal_places=2,
        description=(
            "Monto del pago. Debe ser mayor que cero y tener como máximo dos decimales."
        ),
        examples=[500.00],
    )

    metodo_pago: Literal["EFECTIVO", "TARJETA", "TRANSFERENCIA"] = Field(
        description="Método de pago simulado.", examples=["TARJETA"]
    )

    simular_rechazo: bool = Field(
        default=False,
        description=(
            "Indica si se debe simular un pago rechazado. "
            "true = rechazado, false = aprobado."
        ),
        examples=[False],
    )

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "referencia_cita": "CITA-001",
                    "monto": 500.00,
                    "metodo_pago": "TARJETA",
                    "simular_rechazo": False,
                }
            ]
        }
    )


class PagoSalida(BaseModel):
    id: int = Field(description="Identificador del pago.", examples=[1])
    referencia_cita: str = Field(
        description="Referencia única del cobro.", examples=["CITA-001"]
    )
    monto: float = Field(description="Monto simulado en MXN.", examples=[500.0])
    metodo_pago: Literal["EFECTIVO", "TARJETA", "TRANSFERENCIA"] = Field(
        description="Método de pago seleccionado.", examples=["TARJETA"]
    )
    estado: Literal["APROBADO", "RECHAZADO", "REEMBOLSADO"] = Field(
        description="Resultado del cobro simulado.", examples=["APROBADO"]
    )
    fecha_creacion: str = Field(
        description="Fecha de registro del pago.",
        examples=["2030-05-10T15:00:00+00:00"],
    )
    fecha_reembolso: str | None = Field(
        description="Fecha de reembolso, si lo hubo.", examples=[None]
    )
