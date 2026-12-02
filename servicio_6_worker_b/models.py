from sqlalchemy import (
    Column,
    Integer,
    MetaData,
    Table,
    Text,
    text,
)

metadata = MetaData()


ordenes = Table(
    "ordenes",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("cita_id", Integer, nullable=False),
    Column("paciente_id", Integer, nullable=False),
    Column("estudio", Text, nullable=False),
    Column("observaciones", Text),
    Column("simular_fallo", Integer, nullable=False, server_default=text("0")),
    Column("estado", Text, nullable=False, server_default=text("'PENDIENTE'")),
    Column("fecha_creacion", Text, nullable=False),
    Column("fecha_procesamiento", Text),
    sqlite_autoincrement=True,
)
