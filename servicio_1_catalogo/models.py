from sqlalchemy import (
    CheckConstraint,
    Column,
    ForeignKey,
    Integer,
    MetaData,
    Table,
    Text,
    UniqueConstraint,
    text,
)

metadata = MetaData()


medicos = Table(
    "medicos",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("nombre", Text, nullable=False),
    Column("apellido_paterno", Text, nullable=False),
    Column("apellido_materno", Text),
    Column("especialidad", Text, nullable=False),
    Column("telefono", Text, nullable=False),
    Column("correo", Text, nullable=False),
    Column("activo", Integer, nullable=False, server_default=text("1")),
    sqlite_autoincrement=True,
)

horarios = Table(
    "horarios",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("medico_id", Integer, ForeignKey("medicos.id"), nullable=False),
    Column("fecha", Text, nullable=False),
    Column("hora", Text, nullable=False),
    Column("estado", Text, nullable=False, server_default=text("'DISPONIBLE'")),
    CheckConstraint("estado IN ( 'DISPONIBLE', 'BLOQUEADO', 'RESERVADO' )"),
    Column("bloqueo_id", Text),
    UniqueConstraint("medico_id", "fecha", "hora"),
    sqlite_autoincrement=True,
)
