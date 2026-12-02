from sqlalchemy import (
    Column,
    ForeignKey,
    Integer,
    MetaData,
    Table,
    Text,
    text,
)

metadata = MetaData()


citas = Table(
    "citas",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("paciente_id", Integer, nullable=False),
    Column("medico_id", Integer, nullable=False),
    Column("horario_id", Integer, nullable=False, unique=True),
    Column("referencia_pago", Text, nullable=False, unique=True),
    Column("pago_id", Integer, nullable=False),
    Column("monto", Text, nullable=False),
    Column("estado", Text, nullable=False),
    Column("fecha_creacion", Text, nullable=False),
    sqlite_autoincrement=True,
)

notificaciones_pendientes = Table(
    "notificaciones_pendientes",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("cita_id", Integer, ForeignKey("citas.id"), nullable=False, unique=True),
    Column("mensaje", Text, nullable=False),
    Column("estado", Text, nullable=False, server_default=text("'PENDIENTE'")),
    Column("intentos", Integer, nullable=False, server_default=text("0")),
    Column("ultimo_error", Text),
    Column("fecha_creacion", Text, nullable=False),
    sqlite_autoincrement=True,
)


turnos_paciente = Table(
    "turnos_paciente",
    metadata,
    Column("paciente_id", Integer, primary_key=True),
    Column("fecha", Text, primary_key=True),
    Column("hora", Text, primary_key=True),
    Column("cita_id", Integer, ForeignKey("citas.id"), unique=True),
)
