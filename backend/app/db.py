from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


def _make_engine(url: str):
    if url.startswith("sqlite"):
        db_path = url.split("///", 1)[-1]
        if db_path and db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})
        if db_path and db_path != ":memory:":
            # WAL lets the board read while a scan or submission thread writes; busy_timeout waits instead of
            # failing with "database is locked".
            @event.listens_for(engine, "connect")
            def _pragmas(conn, _record):
                cur = conn.cursor()
                cur.execute("PRAGMA journal_mode=WAL")
                cur.execute("PRAGMA busy_timeout=30000")
                cur.close()
        return engine
    return create_engine(url, pool_pre_ping=True)


engine = _make_engine(get_settings().database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def init_db() -> None:
    from app import models  # noqa: F401  (register tables)

    Base.metadata.create_all(engine)
    _add_missing_columns()


def _add_missing_columns() -> None:
    """Tiny forward-only migration: add columns that newer code defines but an older database lacks.

    Enough for this single-user app; switch to Alembic when the schema needs renames or data moves.
    """
    from sqlalchemy import inspect, text
    from sqlalchemy.schema import CreateColumn

    insp = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            existing = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in existing:
                    continue
                ddl = str(CreateColumn(col.copy()).compile(dialect=engine.dialect))
                ddl = ddl.replace(" NOT NULL", "")  # older rows have no value yet
                conn.execute(text(f"ALTER TABLE {table.name} ADD COLUMN {ddl}"))
                default = col.default.arg if col.default is not None and col.default.is_scalar else None
                if default is not None:
                    conn.execute(text(f"UPDATE {table.name} SET {col.name} = :v WHERE {col.name} IS NULL"),
                                 {"v": default})


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
