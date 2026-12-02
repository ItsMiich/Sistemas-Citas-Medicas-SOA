from pathlib import Path

from models import metadata
from sqlalchemy import URL, create_engine, event

DB_PATH = Path(__file__).resolve().with_name("recordatorios.db")
engine = create_engine(
    URL.create("sqlite+pysqlite", database=str(DB_PATH)),
    connect_args={"timeout": 10},
)


@event.listens_for(engine, "connect")
def habilitar_claves_foraneas(conexion, _registro):
    conexion.execute("PRAGMA foreign_keys = ON")


def inicializar():
    metadata.create_all(engine)


def conectar():
    """Abre una transacción local con commit o rollback automático."""
    return engine.begin()
