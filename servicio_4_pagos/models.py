from sqlalchemy import (
    CheckConstraint,
    Column,
    Integer,
    MetaData,
    Table,
    Text,
)

metadata = MetaData()


pagos = Table(
    "pagos",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("referencia_cita", Text, nullable=False, unique=True),
    Column("monto", Text, nullable=False),
    Column("metodo_pago", Text, nullable=False),
    Column("estado", Text, nullable=False),
    CheckConstraint(" estado IN ( 'APROBADO', 'RECHAZADO', 'REEMBOLSADO' ) "),
    Column("fecha_creacion", Text, nullable=False),
    Column("fecha_reembolso", Text),
    sqlite_autoincrement=True,
)
