"""Database wiring for the leads module.

Standalone: uses its own engine from LEADS_DATABASE_URL.
Merged into the main site: call `configure(SessionLocal)` with the site's session factory
(same PostgreSQL database), so the leads tables live next to the site's tables.
"""
from collections.abc import Iterator

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings


class Base(DeclarativeBase):
    pass


_session_factory: sessionmaker | None = None


def make_engine(url: str):
    if url.startswith("sqlite"):
        engine = create_engine(url, connect_args={"check_same_thread": False})

        @event.listens_for(engine, "connect")
        def _fk_on(dbapi_conn, _):  # SQLite needs this for ON DELETE CASCADE
            dbapi_conn.execute("PRAGMA foreign_keys=ON")

        return engine
    return create_engine(url, pool_pre_ping=True)


# Columns added after the first release. create_all() makes new tables but never changes existing ones, so these
# are added at start-up when missing. Safe to run any number of times; existing data is not touched.
NEW_COLUMNS = [("leads_task_runs", "details", "JSON"), ("leads_contacts", "department", "VARCHAR(20)"),
               ("leads_search_tasks", "feed_urls", "JSON DEFAULT '[]'"),
               ("leads_search_tasks", "fairs", "JSON DEFAULT '[]'"),
               ("leads_companies", "search_text", "VARCHAR(700)"),
               ("leads_companies", "alert_at", "TIMESTAMP WITH TIME ZONE")]  # old tasks get an empty list, not NULL


def upgrade_schema(engine) -> list[str]:
    """Add any missing NEW_COLUMNS. Returns what was added."""
    added = []
    insp = inspect(engine)
    tables = set(insp.get_table_names())
    for table, column, sql_type in NEW_COLUMNS:
        if table in tables and column not in {c["name"] for c in insp.get_columns(table)}:
            try:
                with engine.begin() as conn:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}"))
            except Exception:
                # Another worker starting at the same moment may have added it first.
                if column not in {c["name"] for c in inspect(engine).get_columns(table)}:
                    raise
                continue
            added.append(f"{table}.{column}")
    return added


# Indexes added after a table already existed: create_all() never adds them to an existing table.
NEW_INDEXES = [
    ("ix_leads_companies_alert_at", "leads_companies", "alert_at"),
]


def upgrade_indexes(engine) -> list[str]:
    """Create any missing NEW_INDEXES (PostgreSQL and SQLite both know CREATE INDEX IF NOT EXISTS)."""
    added = []
    insp = inspect(engine)
    tables = set(insp.get_table_names())
    for name, table, column in NEW_INDEXES:
        if table in tables and name not in {ix["name"] for ix in insp.get_indexes(table)}:
            with engine.begin() as conn:
                conn.execute(text(f"CREATE INDEX IF NOT EXISTS {name} ON {table} ({column})"))
            added.append(name)
    return added


def fill_search_text(engine, batch: int = 1000) -> int:
    """Fill search_text for companies saved before 0.3 (new ones get it when saved). Safe to run at every start."""
    from .normalize import fold
    done = 0
    while True:
        with engine.begin() as conn:
            rows = conn.execute(text("SELECT id, name, city FROM leads_companies WHERE search_text IS NULL LIMIT :n"),
                                {"n": batch}).all()
            if not rows:
                return done
            conn.execute(text("UPDATE leads_companies SET search_text = :t WHERE id = :id"),
                         [{"id": r.id, "t": fold(f"{r.name} {r.city or ''}")[:700]} for r in rows])
            done += len(rows)


def configure(factory: sessionmaker) -> None:
    global _session_factory
    _session_factory = factory


def get_session_factory() -> sessionmaker:
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(make_engine(settings.database_url), expire_on_commit=False)
    return _session_factory


def get_db() -> Iterator[Session]:
    db = get_session_factory()()
    try:
        yield db
    finally:
        db.close()
