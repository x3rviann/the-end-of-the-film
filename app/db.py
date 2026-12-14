from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings

_kwargs: dict = {"pool_pre_ping": True}
if settings.database_url.startswith("sqlite"):
    _kwargs["connect_args"] = {"check_same_thread": False}

engine = create_engine(settings.database_url, **_kwargs)
SessionLocal = sessionmaker(engine, autoflush=False, expire_on_commit=False)


@event.listens_for(Engine, "connect")
def _sqlite_fk(dbapi_conn, _record):
    # В SQLite внешние ключи (и каскадное удаление) по умолчанию выключены
    if settings.database_url.startswith("sqlite"):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()


class Base(DeclarativeBase):
    pass


def get_db():
    with SessionLocal() as db:
        yield db


def ensure_schema() -> None:
    """Добавляет новые колонки в уже созданные таблицы (create_all этого не делает)."""
    insp = inspect(engine)
    if "endings" in insp.get_table_names():
        cols = {c["name"] for c in insp.get_columns("endings")}
        if "is_ai" not in cols:
            default = "0" if engine.dialect.name == "sqlite" else "FALSE"
            with engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE endings ADD COLUMN is_ai BOOLEAN NOT NULL DEFAULT {default}"))
