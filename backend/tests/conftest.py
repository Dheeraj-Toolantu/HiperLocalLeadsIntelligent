import os
import sys
import tempfile

_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
os.environ["DATABASE_URL"] = f"sqlite:///{_db.name}"
os.environ["ENABLE_SCHEDULER"] = "false"
os.environ["DEV_MODE"] = "true"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.seed import DEMO_PASSWORD, seed  # noqa: E402


@pytest.fixture(scope="session")
def client():
    seed(reset=True)
    with TestClient(app) as c:
        yield c


def login(client, email, password=DEMO_PASSWORD):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="session")
def owner(client):
    return login(client, "owner@wakadinteriors.example.com")


@pytest.fixture(scope="session")
def researcher(client):
    return login(client, "research@wakadinteriors.example.com")


@pytest.fixture(scope="session")
def marketing(client):
    return login(client, "marketing@wakadinteriors.example.com")


@pytest.fixture(scope="session")
def compliance(client):
    return login(client, "compliance@wakadinteriors.example.com")


@pytest.fixture(scope="session")
def other(client):
    return login(client, "owner@other.example.com")


@pytest.fixture(scope="session")
def admin(client):
    return login(client, "admin@platform.example.com")
