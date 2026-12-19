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


SCHEMA_VERSION = 2  # bump when a change needs more than "add the new columns" (then add a step below)


def _add_missing_columns() -> None:
    """Forward-only migration: add columns that newer code defines but an older database lacks.

    Identifiers are quoted by the dialect, and every column added is logged. The schema version is kept in
    `schema_meta` so a future step that renames or moves data can run exactly once. If the schema ever needs
    renames or type changes regularly, switch to Alembic and start from this version.
    """
    import logging

    from sqlalchemy import inspect, text
    from sqlalchemy.schema import CreateColumn

    log = logging.getLogger(__name__)
    insp = inspect(engine)
    q = engine.dialect.identifier_preparer.quote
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
                log.info("schema: adding column %s.%s", table.name, col.name)
                conn.execute(text(f"ALTER TABLE {q(table.name)} ADD COLUMN {ddl}"))  # noqa: S608 - names come from our models
                default = col.default.arg if col.default is not None and col.default.is_scalar else None
                if default is not None:
                    conn.execute(text(f"UPDATE {q(table.name)} SET {q(col.name)} = :v WHERE {q(col.name)} IS NULL"),  # noqa: S608
                                 {"v": default})
        conn.execute(text("CREATE TABLE IF NOT EXISTS schema_meta (id INTEGER PRIMARY KEY, version INTEGER NOT NULL)"))
        current = conn.execute(text("SELECT version FROM schema_meta WHERE id = 1")).scalar()
        if current is None:
            conn.execute(text("INSERT INTO schema_meta (id, version) VALUES (1, :v)"), {"v": SCHEMA_VERSION})
        elif current > SCHEMA_VERSION:
            log.warning("database schema v%s is newer than this code (v%s). Update the code.", current, SCHEMA_VERSION)
        elif current < SCHEMA_VERSION:
            # future data migrations go here, one `if current < N:` block per version
            conn.execute(text("UPDATE schema_meta SET version = :v WHERE id = 1"), {"v": SCHEMA_VERSION})


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
