import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def db_file(tmp_path, monkeypatch):
    path = tmp_path / "test.db"
    monkeypatch.setenv("BAHICHECK_DB_PATH", str(path))
    monkeypatch.setenv("SEED_DEMO_DATA", "false")
    return path


@pytest.fixture
def conn(db_file):
    from app.db import connect
    from app.main import bootstrap

    c = connect()
    bootstrap(c)
    yield c
    c.close()


@pytest.fixture
def client(db_file):
    from app.main import app

    with TestClient(app) as c:
        yield c


_counter = {"n": 0}


def rid() -> str:
    _counter["n"] += 1
    return f"test-req-{_counter['n']:06d}"
