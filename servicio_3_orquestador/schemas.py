from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class SolicitudCita(BaseModel):
    paciente_id: int = Field(
        gt=0, description="ID de un paciente registrado y activo.", examples=[1]
    )

    horario_id: int = Field(
        gt=0, description="ID del horario médico disponible.", examples=[2]
    )

    monto: Decimal | None = Field(
        default=None,
        gt=0,
        decimal_places=2,
        deprecated=True,
        description="Campo opcional para clientes anteriores. La tarifa la calcula el Orquestador.",
    )

    metodo_pago: Literal["EFECTIVO", "TARJETA", "TRANSFERENCIA"] = Field(
        description="Método de pago de la cita.", examples=["TARJETA"]
    )

    simular_rechazo: bool = Field(
        default=False,
        description=(
            "Permite simular el rechazo del pago. true = rechazo; false = aprobación."
        ),
        examples=[False],
    )

    simular_fallo_recordatorio: bool = Field(
        default=False,
        description="Provoca un fallo controlado en el consumidor para demostrar la DLQ.",
        examples=[False],
    )

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "paciente_id": 1,
                    "horario_id": 2,
                    "metodo_pago": "TARJETA",
                    "simular_rechazo": False,
                    "simular_fallo_recordatorio": False,
                }
            ]
        }
    )


class CitaConfirmada(BaseModel):
    cita_id: int = Field(
        description="Identificador de la cita confirmada.", examples=[1]
    )
    paciente_id: int = Field(description="Paciente atendido.", examples=[1])
    medico_id: int = Field(description="Médico que atenderá la cita.", examples=[1])
    horario_id: int = Field(description="Horario reservado.", examples=[2])
    pago_id: int = Field(description="Identificador del cobro aprobado.", examples=[1])
    monto: str = Field(description="Tarifa aplicada en MXN.", examples=["500.00"])
    estado: Literal["CONFIRMADA"] = Field(
        description="Estado de la cita.", examples=["CONFIRMADA"]
    )
    recordatorio: Literal["PUBLICADA", "PENDIENTE"] = Field(
        description="Estado del evento de recordatorio.", examples=["PUBLICADA"]
    )
    mensaje: str = Field(
        description="Confirmación del registro.",
        examples=["Cita registrada correctamente"],
    )
