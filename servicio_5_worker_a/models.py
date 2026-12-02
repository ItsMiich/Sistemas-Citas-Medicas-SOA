from sqlalchemy import (
    Column,
    Integer,
    MetaData,
    Table,
    Text,
)

metadata = MetaData()


recordatorios = Table(
    "recordatorios",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("mensaje_id", Text, nullable=False, unique=True),
    Column("cita_id", Integer, nullable=False),
    Column("paciente_id", Integer, nullable=False),
    Column("correo", Text, nullable=False),
    Column("fecha", Text, nullable=False),
    Column("hora", Text, nullable=False),
    Column("estado", Text, nullable=False),
    Column("fecha_procesamiento", Text, nullable=False),
    sqlite_autoincrement=True,
)
