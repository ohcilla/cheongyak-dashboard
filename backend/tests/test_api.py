"""API 전체 흐름 테스트: 온보딩 백필 → 열람 → 정정 → 프로필 변경 → 하루 요약 → 취소."""
import os
import tempfile
from datetime import datetime, timedelta

import pytest

_tmp = tempfile.mkdtemp()
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_tmp}/test.db")

from fastapi.testclient import TestClient  # noqa: E402

from app import clock  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture()
def client():
    with TestClient(app) as c:
        c.post("/api/demo/reset")
        yield c
    clock.set_now(None)


def onboard(c):
    persona = c.get("/api/demo-persona").json()
    r = c.post("/api/onboarding", json=persona)
    assert r.status_code == 200, r.text
    return r.json()


def active(c):
    return c.get("/api/matches").json()["items"]


def test_onboarding_backfill(client):
    out = onboard(client)
    items = active(client)
    titles = {i["title"] for i in items}
    # 페르소나: 마곡(적격), 영등포(원문 확인 필요), 송파(적격). 검단(신혼·생애최초)은 부적격이라 없어야 함
    assert out["backfill_count"] == 3 and len(items) == 3
    assert not any("검단" in t for t in titles)
    yd = next(i for i in items if "영등포" in i["title"])
    assert yd["eligibility_status"] == "NEEDS_REVIEW" and "원문 확인 필요" in yd["badges"]
    notes = client.get("/api/notifications").json()
    assert [n["event_type"] for n in notes] == ["BACKFILL_SUMMARY"]  # 공고별 알림 없음


def test_view_correction_banner_and_versions(client):
    onboard(client)
    mg = next(i for i in active(client) if "마곡" in i["title"])
    client.post(f"/api/matches/{mg['match_id']}/view")
    r = client.post("/api/demo/notices/SAMPLE-2026-0001/correct", json={"kind": "price"}).json()
    assert r == {"kind": "CORRECTION", "new_version": 2}

    item = next(i for i in active(client) if i["match_id"] == mg["match_id"])
    assert "정정" in item["badges"]
    d = client.get(f"/api/matches/{mg['match_id']}").json()
    assert all(k.startswith("price_summary:") for k in d["changes_since_viewed"])  # 마감 시각 등은 오탐하지 않음
    assert d["changes_since_viewed"]["price_summary:49㎡"]["after"] == "3억 1,930만 ~ 3억 4,505만"
    assert d["notice"]["current_version"] == 2

    # 이전 버전 스냅샷이 남아 있음
    v1 = client.get(f"/api/matches/{mg['match_id']}?version=1").json()
    assert v1["read_only"] and v1["notice"]["price_summary"] != d["notice"]["price_summary"]

    # 판정 이력: BACKFILL → CORRECTION
    assert [h["trigger"] for h in d["evaluation_history"]] == ["BACKFILL", "CORRECTION"]

    client.post(f"/api/matches/{mg['match_id']}/view")
    item = next(i for i in active(client) if i["match_id"] == mg["match_id"])
    assert "정정" not in item["badges"]
    events = [n["event_type"] for n in client.get("/api/notifications").json()]
    assert "CORRECTION" in events


def test_changes_merge_across_versions(client):
    onboard(client)
    mg = next(i for i in active(client) if "마곡" in i["title"])
    client.post(f"/api/matches/{mg['match_id']}/view")
    client.post("/api/demo/notices/SAMPLE-2026-0001/correct", json={"kind": "deadline"})
    client.post("/api/demo/notices/SAMPLE-2026-0001/correct", json={"kind": "deadline"})
    ch = client.get(f"/api/matches/{mg['match_id']}").json()["changes_since_viewed"]
    dl = ch["application_deadline"]
    # v1 → v3을 한 번에: 처음 값과 마지막 값만 (2일 + 2일 연기)
    assert dl["before"] != dl["after"]
    assert "supply_categories:YOUTH_SPECIAL:deadline" in ch


def test_correction_makes_ineligible(client):
    onboard(client)
    yd = next(i for i in active(client) if "영등포" in i["title"])
    client.post(f"/api/demo/notices/SAMPLE-2026-0002/correct", json={"kind": "income_rule"})
    assert all(i["match_id"] != yd["match_id"] for i in active(client))
    events = [n["event_type"] for n in client.get("/api/notifications").json()]
    assert "INELIGIBLE_CHANGE" in events


def test_profile_update_summary_and_warning(client):
    onboard(client)
    mg = next(i for i in active(client) if "마곡" in i["title"])
    client.post(f"/api/matches/{mg['match_id']}/view")
    client.post(f"/api/matches/{mg['match_id']}/decision", json={"action": "APPLY_INTENDED"})

    p = client.get("/api/me").json()
    p.pop("user_id")
    p["is_homeless"] = False
    p["is_household_homeless"] = False
    r = client.put("/api/me", json=p).json()
    assert any("마곡" in t for t in r["summary"]["no_longer_eligible"])
    events = [n["event_type"] for n in client.get("/api/notifications").json()]
    assert "INELIGIBLE_CHANGE" in events  # 신청 예정이던 공고라 경고


def test_daily_digest_batches_and_dedups(client):
    onboard(client)
    pref = client.get("/api/preferences").json()
    pref["delivery_mode"] = "DAILY_DIGEST"
    client.put("/api/preferences", json=pref)

    client.post("/api/demo/new-notice")
    client.post("/api/demo/new-notice")
    logs = client.get("/api/notifications").json()
    assert sum(1 for l in logs if l["event_type"] == "NEW_MATCH" and l["status"] == "BATCHED") == 2

    sent = client.post("/api/demo/digest").json()["sent"]
    assert len(sent) == 1 and "2건" in sent[0]["message"]
    logs = client.get("/api/notifications").json()
    assert all(l["status"] == "SENT" for l in logs if l["event_type"] == "NEW_MATCH")
    # 같은 날 다시 돌려도, 묶을 것이 없으니 보내지 않음
    assert client.post("/api/demo/digest").json()["sent"] == []


def test_cancel_and_expiry(client):
    onboard(client)
    mg = next(i for i in active(client) if "마곡" in i["title"])
    client.post(f"/api/matches/{mg['match_id']}/view")
    client.post(f"/api/matches/{mg['match_id']}/decision", json={"action": "APPLY_INTENDED"})
    client.post(f"/api/matches/{mg['match_id']}/decision", json={"action": "APPLIED"})
    client.post("/api/demo/notices/SAMPLE-2026-0001/cancel")
    hist = client.get("/api/matches?scope=history").json()
    assert [h["title"] for h in hist["cancelled"]] == [mg["title"]]

    # 송파 마감 후에는 EXPIRED로 이동
    sp = next(i for i in active(client) if "송파" in i["title"])
    clock.set_now(datetime.fromisoformat(sp["effective_deadline"]) + timedelta(minutes=1))
    assert all(i["match_id"] != sp["match_id"] for i in active(client))
    hist = client.get("/api/matches?scope=history").json()
    assert any(h["match_id"] == sp["match_id"] for h in hist["closed"])


def test_decision_guard(client):
    onboard(client)
    mg = active(client)[0]
    r = client.post(f"/api/matches/{mg['match_id']}/decision", json={"action": "APPLIED"})
    assert r.status_code == 409
