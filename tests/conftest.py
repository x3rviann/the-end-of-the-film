import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["ADMIN_USERNAMES"] = "boss,boss2"
os.environ["TMDB_API_KEY"] = ""
os.environ["ENV"] = "development"
os.environ["SEED_DEMO"] = "true"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def anon():
    with TestClient(app) as c:  # запускает lifespan: таблицы + демо-данные
        yield c


def _client():
    return TestClient(app)  # отдельный набор cookie = отдельный пользователь


@pytest.fixture(scope="session")
def make_user(anon):
    def make(name):
        c = _client()
        r = c.post("/api/auth/register", json={"username": name, "password": "password123"})
        assert r.status_code == 200, r.text
        return c
    return make
