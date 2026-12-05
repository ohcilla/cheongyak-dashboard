"""배포용 기능 테스트: 접근 코드 보호, /api/cron."""
import os
import tempfile

import pytest

os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.mkdtemp()}/deploy.db")

from fastapi.testclient import TestClient  # noqa: E402

from app.db import _normalize  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture()
def c(monkeypatch):
    monkeypatch.setenv("ACCESS_CODE", "s3cret")
    monkeypatch.setenv("CRON_TOKEN", "tok")
    monkeypatch.delenv("DATA_GO_KR_SERVICE_KEY", raising=False)
    with TestClient(app) as client:
        yield client


def test_access_code_blocks_api(c):
    assert c.get("/api/health").status_code == 200  # 열린 경로
    assert c.get("/api/auth/required").json() == {"required": True}
    r = c.get("/api/matches")
    assert r.status_code == 401 and r.json()["detail"] == "ACCESS_CODE_REQUIRED"
    assert c.get("/api/matches", headers={"X-Access-Code": "wrong"}).status_code == 401
    assert c.post("/api/demo/reset").status_code == 401  # 데모 도구도 막힘
    ok = c.get("/api/demo-persona", headers={"X-Access-Code": "s3cret"})
    assert ok.status_code == 200


def test_auth_check(c):
    assert c.post("/api/auth/check", json={"code": "s3cret"}).json()["ok"] is True
    assert c.post("/api/auth/check", json={"code": "nope"}).status_code == 401


def test_cors_header_on_401(c):
    r = c.get("/api/matches", headers={"Origin": "https://example.vercel.app"})
    assert r.status_code == 401 and r.headers.get("access-control-allow-origin") in ("*", "https://example.vercel.app")


def test_cron_requires_token_and_runs_tick(c):
    assert c.post("/api/cron").status_code == 401
    assert c.post("/api/cron", headers={"X-Cron-Token": "bad"}).status_code == 401
    r = c.post("/api/cron", headers={"X-Cron-Token": "tok"}).json()
    assert r["tick"] is not None and "DATA_GO_KR_SERVICE_KEY" in r["collect_error"]


def test_no_access_code_means_open(monkeypatch):
    monkeypatch.delenv("ACCESS_CODE", raising=False)
    with TestClient(app) as client:
        assert client.get("/api/auth/required").json() == {"required": False}
        assert client.get("/api/demo-persona").status_code == 200


def test_database_url_normalize():
    assert _normalize("postgres://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert _normalize("postgresql://u:p@h/db?sslmode=require") == "postgresql+psycopg://u:p@h/db?sslmode=require"
    assert _normalize("sqlite:///./x.db") == "sqlite:///./x.db"
