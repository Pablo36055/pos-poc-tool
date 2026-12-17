"""Datenbank-Verbindung und Schema-Anlage."""
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker


class Base(DeclarativeBase):
    pass


# Das Protokoll ist nur-anhaengend: UPDATE und DELETE werden in Postgres per Trigger verweigert.
_PG_APPEND_ONLY = """
CREATE OR REPLACE FUNCTION protokoll_append_only() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'protokoll ist nur-anhaengend (ISCC: Pruefpfad darf nicht veraendert werden)';
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS protokoll_no_change ON protokoll;
CREATE TRIGGER protokoll_no_change BEFORE UPDATE OR DELETE ON protokoll
  FOR EACH ROW EXECUTE FUNCTION protokoll_append_only();
DROP TRIGGER IF EXISTS dateien_no_delete ON dateien;
CREATE TRIGGER dateien_no_delete BEFORE DELETE ON dateien
  FOR EACH ROW EXECUTE FUNCTION protokoll_append_only();
"""


def make_engine(url: str):
    engine = create_engine(url, future=True)
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _fk(dbapi_conn, _):
            dbapi_conn.execute("PRAGMA foreign_keys=ON")
    return engine


def init_db(engine) -> None:
    from . import models  # noqa: F401  (Tabellen registrieren)

    Base.metadata.create_all(engine)
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            conn.execute(text(_PG_APPEND_ONLY))


def make_session_factory(engine):
    return sessionmaker(engine, expire_on_commit=False, future=True)
