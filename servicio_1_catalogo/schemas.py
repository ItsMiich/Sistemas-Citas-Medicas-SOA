from datetime import date, time
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class MedicoEntrada(BaseModel):
    nombre: str = Field(min_length=1, description="Nombre del médico", examples=["Ana"])

    apellido_paterno: str = Field(
        min_length=1, description="Primer apellido del médico", examples=["Garcia"]
    )

    apellido_materno: str | None = Field(
        default=None, description="Segundo apellido, opcional", examples=["Lopez"]
    )

    especialidad: str = Field(
        min_length=1, description="Especialidad médica", examples=["Medicina General"]
    )

    telefono: str = Field(
        pattern=r"^\d{10,15}$",
        description="Número telefónico de 10 a 15 dígitos",
        examples=["4421234567"],
    )

    correo: EmailStr = Field(
        description="Correo electrónico del médico", examples=["ana.garcia@ejemplo.com"]
    )

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "nombre": "Ana",
                    "apellido_paterno": "Garcia",
                    "apellido_materno": "Lopez",
                    "especialidad": "Medicina General",
                    "telefono": "4421234567",
                    "correo": "ana.garcia@ejemplo.com",
                }
            ]
        }
    )


class HorarioEntrada(BaseModel):
    medico_id: int = Field(gt=0, description="ID del médico activo", examples=[1])

    fecha: date = Field(
        description="Fecha futura del horario, AAAA-MM-DD", examples=["2026-12-15"]
    )

    hora: time = Field(
        description="Hora exacta, sin minutos intermedios", examples=["09:00"]
    )

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"medico_id": 1, "fecha": "2026-12-15", "hora": "09:00"}]
        }
    )


class BloqueoEntrada(BaseModel):
    bloqueo_id: str = Field(
        min_length=1,
        description=(
            "Identificador generado al bloquear un horario. "
            "Debe corresponder al bloqueo original."
        ),
        examples=["78725498-5566-4066-ad40-16d212aff67b"],
    )


class HorarioSalida(BaseModel):
    id: int = Field(description="Identificador del horario.", examples=[2])
    medico_id: int = Field(description="Médico asignado.", examples=[1])
    fecha: date = Field(description="Fecha del horario.", examples=["2030-05-15"])
    hora: str = Field(description="Hora local en formato HH:MM.", examples=["09:00"])
    estado: Literal["DISPONIBLE", "BLOQUEADO", "RESERVADO"] = Field(
        description="Estado actual de la reserva.", examples=["DISPONIBLE"]
    )
    bloqueo_id: str | None = Field(
        description="Identificador del bloqueo, si existe.", examples=[None]
    )
