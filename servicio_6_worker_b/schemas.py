from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class NuevaOrden(BaseModel):
    cita_id: int = Field(
        gt=0,
        description=(
            "Identificador de una cita existente y confirmada en el Orquestador."
        ),
        examples=[1],
    )

    paciente_id: int = Field(
        gt=0,
        description=(
            "Identificador del paciente. Debe coincidir "
            "con el paciente registrado en la cita."
        ),
        examples=[1],
    )

    estudio: str = Field(
        min_length=2,
        description="Nombre del estudio solicitado.",
        examples=["Biometría hemática"],
    )

    observaciones: str = Field(
        default="",
        description=(
            "Indicaciones u observaciones adicionales para el estudio de laboratorio."
        ),
        examples=["Paciente en ayuno de 8 horas"],
    )

    simular_fallo: bool = Field(
        default=False,
        description=(
            "Permite simular un error durante el "
            "procesamiento de la orden por el Worker. "
            "Se utiliza para probar la DLQ."
        ),
        examples=[False],
    )

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "cita_id": 1,
                    "paciente_id": 1,
                    "estudio": "Biometría hemática",
                    "observaciones": ("Paciente en ayuno de 8 horas"),
                    "simular_fallo": False,
                }
            ]
        }
    )


class OrdenRegistrada(BaseModel):
    orden_id: int = Field(description="Identificador de la orden.", examples=[1])
    estado_publicacion: Literal["PUBLICADA", "PENDIENTE"] = Field(
        description="Disponibilidad del mensaje para el consumidor.",
        examples=["PUBLICADA"],
    )
    mensaje: str = Field(
        description="Confirmación del registro.",
        examples=["Orden registrada correctamente"],
    )
