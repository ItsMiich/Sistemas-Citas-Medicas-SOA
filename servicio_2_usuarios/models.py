from sqlalchemy import (
    Column,
    Integer,
    MetaData,
    Table,
    Text,
    text,
)

metadata = MetaData()


pacientes = Table(
    "pacientes",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("nombre", Text, nullable=False),
    Column("apellido_paterno", Text, nullable=False),
    Column("apellido_materno", Text),
    Column("fecha_nacimiento", Text, nullable=False),
    Column("telefono", Text, nullable=False),
    Column("correo", Text, nullable=False),
    Column("sexo", Text),
    Column("activo", Integer, nullable=False, server_default=text("1")),
    sqlite_autoincrement=True,
)
