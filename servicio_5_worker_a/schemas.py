from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class NuevoRecordatorio(BaseModel):
    cita_id: int = Field(
        gt=0, description="Identificador de la cita médica.", examples=[1]
    )

    paciente_id: int = Field(
        gt=0, description="Identificador del paciente.", examples=[1]
    )

    correo: str = Field(
        min_length=3,
        description="Correo de destino del recordatorio simulado.",
        examples=["paciente@ejemplo.com"],
    )

    fecha: str = Field(
        min_length=1, description="Fecha de la cita médica.", examples=["2026-12-15"]
    )

    hora: str = Field(
        min_length=1, description="Hora programada de la cita.", examples=["10:00"]
    )

    simular_fallo: bool = Field(
        default=False,
        description=(
            "Permite simular un fallo en el Worker. "
            "Cuando es true, el consumidor puede rechazar "
            "el mensaje y enviarlo a la DLQ."
        ),
        examples=[False],
    )

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "cita_id": 1,
                    "paciente_id": 1,
                    "correo": "paciente@ejemplo.com",
                    "fecha": "2026-12-15",
                    "hora": "10:00",
                    "simular_fallo": False,
                }
            ]
        }
    )


class PublicacionAceptada(BaseModel):
    mensaje: str = Field(
        description="Resultado de la publicación.",
        examples=["Recordatorio enviado a RabbitMQ"],
    )
    mensaje_id: str = Field(
        description="Identificador del mensaje.",
        examples=["31a6baef-e520-43ae-a946-2fb742ad56b2"],
    )
    cita_id: int = Field(description="Cita que originó la confirmación.", examples=[1])
    estado: Literal["EN_COLA"] = Field(
        description="Aceptado por RabbitMQ.", examples=["EN_COLA"]
    )
