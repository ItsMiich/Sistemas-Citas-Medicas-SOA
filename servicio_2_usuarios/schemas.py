from datetime import date
from typing import Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class Paciente(BaseModel):
    nombre: str = Field(
        min_length=1, description="Nombre del paciente", examples=["Maria"]
    )

    apellido_paterno: str = Field(
        min_length=1, description="Primer apellido", examples=["Lopez"]
    )

    apellido_materno: Optional[str] = Field(
        default=None, description="Segundo apellido (opcional)", examples=["Garcia"]
    )

    fecha_nacimiento: date = Field(
        description=(
            "Fecha de nacimiento en formato AAAA-MM-DD. "
            "Se utiliza para calcular la edad."
        ),
        examples=["2002-05-15"],
    )

    telefono: str = Field(
        min_length=10,
        max_length=15,
        description="Numero telefonico del paciente",
        examples=["4421234567"],
    )

    correo: EmailStr = Field(
        description="Correo electronico de contacto", examples=["maria@ejemplo.com"]
    )

    sexo: Optional[str] = Field(
        default=None, description="Sexo del paciente (opcional)", examples=["Femenino"]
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
                    "sexo": "Femenino",
                }
            ]
        }
    )


class PacienteActualizar(Paciente):
    pass


class PacienteCreado(BaseModel):
    id: int = Field(description="Identificador del paciente.", examples=[1])
    edad: int = Field(
        description="Edad calculada a partir de la fecha de nacimiento.", examples=[28]
    )
    mensaje: str = Field(
        description="Confirmación del registro.",
        examples=["Paciente registrado correctamente"],
    )
