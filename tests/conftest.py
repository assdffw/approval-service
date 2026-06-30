import base64
import json
import os
import tempfile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Point the app at a throwaway SQLite file *before* importing the app, since
# app.config.get_settings() / app.database read DATABASE_URL at import time.
_db_fd, _db_path = tempfile.mkstemp(suffix=".db")
os.close(_db_fd)
os.environ["DATABASE_URL"] = f"sqlite:///{_db_path}"

from app.database import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402

engine = create_engine(f"sqlite:///{_db_path}", connect_args={"check_same_thread": False}, future=True)
TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


@pytest.fixture(scope="session", autouse=True)
def _setup_database():
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)
    try:
        os.remove(_db_path)
    except OSError:
        pass


@pytest.fixture(autouse=True)
def _clean_tables():
    """Truncate all tables between tests so they stay independent."""
    yield
    with engine.begin() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(table.delete())


def _override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


ALL_ACTIONS = ["approval:read", "approval:create", "approval:decide", "approval:cancel"]


def make_token(workspace_id: str, user_id: str, actions: list[str] | None = None) -> str:
    """Builds the base64 bearer token expected by app.auth.get_auth_context."""
    payload = {
        "workspaceId": workspace_id,
        "userId": user_id,
        "actions": ALL_ACTIONS if actions is None else actions,
    }
    raw = json.dumps(payload).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def auth_headers(workspace_id: str, user_id: str, actions: list[str] | None = None) -> dict:
    return {"Authorization": f"Bearer {make_token(workspace_id, user_id, actions)}"}
