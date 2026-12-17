import pytest

from app.db import init_db, make_engine, make_session_factory
from app.storage import OriginalStore


@pytest.fixture
def sf(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path/'t.db'}")
    init_db(engine)
    return make_session_factory(engine)


@pytest.fixture
def store(tmp_path):
    return OriginalStore(str(tmp_path / "orig"))
