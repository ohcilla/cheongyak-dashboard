"""자동 수집 스케줄러 테스트: 수집 상태 기록, 동시 실행 방지, 1분 작업(마감·알림·하루 요약), 스레드 동작."""
import os
import tempfile
import time
from datetime import datetime, time as dtime, timedelta

import pytest

if "DATABASE_URL" not in os.environ:
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/sched.db"

from fastapi.testclient import TestClient  # noqa: E402

from app import clock, scheduler as S  # noqa: E402
from app.collectors.applyhome import CollectorError  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from tests.test_collector import detail, fake_apis  # noqa: E402


@pytest.fixture()
def c():
    with TestClient(app) as client:
        client.post("/api/demo/reset?samples=false")
        client.post("/api/onboarding", json=client.get("/api/demo-persona").json())
        yield client
    clock.set_now(None)


def test_collect_success_and_failure_tracking(c):
    client, kakao = fake_apis([detail()])
    with SessionLocal() as db:
        r = S.run_collect(db, client=client, kakao=kakao)
    assert r["new"] == 1
    h = c.get("/api/admin/scheduler").json()["source"]
    assert h["consecutive_failures"] == 0 and h["last_result"]["new"] == 1 and h["stale"] is False

    bad, _ = fake_apis([], status=401)
    for i in range(3):
        with SessionLocal() as db, pytest.raises(CollectorError):
            S.run_collect(db, client=bad)
    src = c.get("/api/sources").json()[0]
    assert src["consecutive_failures"] == 3 and src["stale"] is True and "인증키" in src["last_error"]
    st = c.get("/api/admin/collect/status").json()["last"]
    assert st["ok"] is False

    with SessionLocal() as db:  # 다시 성공하면 경고가 풀린다
        S.run_collect(db, client=client, kakao=kakao)
    assert c.get("/api/sources").json()[0]["stale"] is False


def test_stale_after_two_hours(c):
    client, kakao = fake_apis([detail()])
    with SessionLocal() as db:
        S.run_collect(db, client=client, kakao=kakao)
    clock.set_now(datetime.now() + timedelta(hours=3))
    assert c.get("/api/sources").json()[0]["stale"] is True


def test_no_overlapping_collect(c):
    assert S._collect_lock.acquire(blocking=False)
    try:
        with SessionLocal() as db, pytest.raises(S.AlreadyRunning):
            S.run_collect(db)
        assert c.post("/api/admin/collect/applyhome").status_code == 409
    finally:
        S._collect_lock.release()


def test_tick_sends_daily_digest_once_at_time(c):
    pref = c.get("/api/preferences").json()
    pref.update(delivery_mode="DAILY_DIGEST", digest_time="08:00:00")
    c.put("/api/preferences", json=pref)
    c.post("/api/demo/reset?samples=true")  # 공고·프로필 초기화 후 다시 온보딩 → 설정도 다시
    c.post("/api/onboarding", json=c.get("/api/demo-persona").json())
    c.put("/api/preferences", json=pref)
    c.post("/api/demo/new-notice")  # 요약 대기(BATCHED) 1건

    today = datetime.now().date()
    clock.set_now(datetime.combine(today, dtime(7, 30)))
    with SessionLocal() as db:
        assert S.run_tick(db)["digests"] == 0  # 아직 요약 시각 전
    clock.set_now(datetime.combine(today, dtime(8, 1)))
    with SessionLocal() as db:
        assert S.run_tick(db)["digests"] == 1
    with SessionLocal() as db:
        assert S.run_tick(db)["digests"] == 0  # 같은 날 다시 보내지 않음


def test_tick_expires_past_deadline(c):
    c.post("/api/demo/reset?samples=true")
    c.post("/api/onboarding", json=c.get("/api/demo-persona").json())
    items = c.get("/api/matches").json()["items"]
    last = max(datetime.fromisoformat(i["effective_deadline"]) for i in items)
    clock.set_now(last + timedelta(minutes=1))
    with SessionLocal() as db:
        S.run_tick(db)
    assert c.get("/api/matches").json()["items"] == []


def test_scheduler_thread_runs_jobs():
    sch = S.Scheduler()
    calls = []
    sch._do_collect = lambda: calls.append("collect") or "ok"
    sch._do_tick = lambda: calls.append("tick") or "ok"
    sch.start()
    try:
        sch.trigger_collect()
        sch.jobs["tick"]["next_run"] = clock.now_kst()
        for _ in range(30):
            if "collect" in calls and "tick" in calls:
                break
            time.sleep(0.1)
        snap = sch.snapshot()
        assert {"collect", "tick"} <= set(calls) and snap["running"]
        assert snap["jobs"]["collect"]["last_ok"] is True and snap["jobs"]["collect"]["next_run"] is not None
    finally:
        sch.stop()
    assert not sch.running


def test_scheduler_api_toggle(c):
    assert c.get("/api/admin/scheduler").json()["enabled"] is False  # 테스트에서는 꺼져 있음
    assert c.post("/api/admin/scheduler/run-now").status_code == 409
    on = c.post("/api/admin/scheduler", json={"enabled": True}).json()
    assert on["running"] is True
    off = c.post("/api/admin/scheduler", json={"enabled": False}).json()
    assert off["running"] is False
