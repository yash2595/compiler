import os
import tempfile

# Point the app at a throwaway database BEFORE app.main is imported.
_tmp = tempfile.mkdtemp(prefix="codearena-tests-")
os.environ["CODEARENA_DB_PATH"] = os.path.join(_tmp, "test.db")
os.environ.pop("CODEARENA_API_KEY", None)

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.seed import seed


@pytest.fixture(scope="session", autouse=True)
def _seeded():
    seed()


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def admin_client():
    with TestClient(app) as c:
        r = c.post("/api/auth/login", json={
            "identifier": "admin@codearena.local", "password": "Admin@123"})
        assert r.status_code == 200, r.text
        yield c


@pytest.fixture()
def student_client():
    with TestClient(app) as c:
        r = c.post("/api/auth/login", json={
            "identifier": "student@codearena.local", "password": "Student@123"})
        assert r.status_code == 200, r.text
        yield c
