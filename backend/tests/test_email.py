"""이메일 알림 테스트: 실제 발송 연결, 마감 D-3 알림, 실패 재시도, 하루 요약, 방해 금지, 테스트 메일."""
import os
import tempfile
from datetime import datetime, time as dtime, timedelta

import pytest

if "DATABASE_URL" not in os.environ:
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/email.db"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app import clock, mailer  # noqa: E402
from app import scheduler as S  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import NotificationLog  # noqa: E402

PREF = {"web_push_enabled": False, "email_enabled": True, "delivery_mode": "IMMEDIATE", "digest_time": "08:00:00",
        "quiet_hours_start": None, "quiet_hours_end": None, "email": "me@example.com"}


class Outbox:
    def __init__(self):
        self.sent = []
        self.fail_next = 0

    def __call__(self, to, subject, html, text):
        if self.fail_next:
            self.fail_next -= 1
            raise mailer.MailError("일시 오류")
        self.sent.append({"to": to, "subject": subject, "html": html, "text": text})
        return f"id-{len(self.sent)}"


@pytest.fixture()
def box():
    b = Outbox()
    mailer.set_test_sender(b)
    yield b
    mailer.set_test_sender(None)
    clock.set_now(None)


@pytest.fixture()
def c(box):
    with TestClient(app) as client:
        client.post("/api/demo/reset?samples=true")
        client.post("/api/onboarding", json=client.get("/api/demo-persona").json())
        client.put("/api/preferences", json=PREF)
        box.sent.clear()
        yield client


def first_deadline(c):
    items = [m for m in c.get("/api/matches").json()["items"]
             if m["eligibility_status"] in ("ELIGIBLE", "NEEDS_REVIEW") and m["effective_deadline"]]
    m = min(items, key=lambda m: m["effective_deadline"])
    return m, datetime.fromisoformat(m["effective_deadline"])


def tick():
    with SessionLocal() as db:
        return S.run_tick(db)


def test_new_notice_sends_real_email(c, box):
    c.post("/api/demo/new-notice")
    mails = [m for m in box.sent if "새로 지원 가능한 공고" in m["subject"]]
    assert len(mails) == 1 and mails[0]["to"] == "me@example.com"
    assert "청약홈 원문" in mails[0]["html"] or "대시보드" in mails[0]["html"]
    logs = c.get("/api/notifications").json()
    assert any(l["event_type"] == "NEW_MATCH" and l["channel"] == "EMAIL" and l["status"] == "SENT" for l in logs)


def test_deadline_d3_alert_once(c, box):
    m, dl = first_deadline(c)
    clock.set_now(datetime.combine(dl.date() - timedelta(days=4), dtime(9, 0)))
    assert tick()["deadline_alerts"] == 0  # D-4: 아직
    clock.set_now(datetime.combine(dl.date() - timedelta(days=3), dtime(7, 0)))
    assert tick()["deadline_alerts"] == 0  # D-3이지만 아침 8시 전
    clock.set_now(datetime.combine(dl.date() - timedelta(days=3), dtime(8, 30)))
    r = tick()
    assert r["deadline_alerts"] >= 1
    subj = [x["subject"] for x in box.sent if "마감 임박" in x["subject"]]
    assert any(m["title"] in s and "D-3" in s for s in subj)
    n = len(box.sent)
    clock.set_now(datetime.combine(dl.date() - timedelta(days=1), dtime(9, 0)))
    tick()
    assert not any(m["title"] in x["subject"] and "마감 임박" in x["subject"] for x in box.sent[n:])  # 공고당 한 번


def test_dismissed_notice_gets_no_deadline_alert(c, box):
    m, dl = first_deadline(c)
    r = c.post(f"/api/matches/{m['match_id']}/decision", json={"action": "DISMISS"})
    assert r.status_code == 200, r.text
    clock.set_now(datetime.combine(dl.date() - timedelta(days=2), dtime(9, 0)))
    tick()
    assert not any(m["title"] in x["subject"] for x in box.sent)


def test_failed_email_is_retried(c, box):
    box.fail_next = 1
    c.post("/api/demo/new-notice")
    with SessionLocal() as db:
        failed = db.scalars(select(NotificationLog).where(NotificationLog.status == "FAILED")).all()
        assert len(failed) == 1 and failed[0].retry_count == 1
    assert tick()["retried"] == 1
    with SessionLocal() as db:
        assert db.scalars(select(NotificationLog).where(NotificationLog.status == "FAILED")).first() is None
    assert any("새로 지원 가능한 공고" in x["subject"] for x in box.sent)


def test_retry_gives_up_after_three(c, box):
    box.fail_next = 10
    c.post("/api/demo/new-notice")
    for _ in range(5):
        tick()
    with SessionLocal() as db:
        log = db.scalars(select(NotificationLog).where(NotificationLog.status == "FAILED")).one()
        assert log.retry_count == 3


def test_daily_digest_email_lists_items(c, box):
    c.put("/api/preferences", json={**PREF, "delivery_mode": "DAILY_DIGEST", "digest_time": "08:00:00"})
    c.post("/api/demo/new-notice")
    assert box.sent == []  # 요약 모드에서는 바로 보내지 않음
    today = clock.today_kst()
    clock.set_now(datetime.combine(today + timedelta(days=1), dtime(8, 5)))
    tick()
    digests = [x for x in box.sent if "오늘의 공고 요약" in x["subject"]]
    assert len(digests) == 1 and "[새 공고]" in digests[0]["html"]
    tick()
    assert len([x for x in box.sent if "오늘의 공고 요약" in x["subject"]]) == 1


def test_quiet_hours_hold_deadline_alert(c, box):
    m, dl = first_deadline(c)
    c.put("/api/preferences", json={**PREF, "quiet_hours_start": "08:00:00", "quiet_hours_end": "10:00:00"})
    clock.set_now(datetime.combine(dl.date() - timedelta(days=3), dtime(9, 0)))
    tick()
    assert not any("마감 임박" in x["subject"] for x in box.sent)
    clock.set_now(datetime.combine(dl.date() - timedelta(days=3), dtime(10, 5)))
    tick()
    assert any("마감 임박" in x["subject"] for x in box.sent)


def test_test_email_endpoint(c, box):
    r = c.post("/api/notifications/test-email", json={})
    assert r.status_code == 200 and r.json()["to"] == "me@example.com"
    assert box.sent[-1]["subject"] == "[청약 알림] 테스트 메일"
    assert c.post("/api/notifications/test-email", json={"email": "not-an-email"}).status_code == 400
    assert c.get("/api/notifications/email-status").json() == {"configured": True, "deadline_alert_days": 3}


def test_without_resend_key_only_records(c, box, monkeypatch):
    mailer.set_test_sender(None)
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    assert c.get("/api/notifications/email-status").json()["configured"] is False
    c.post("/api/demo/new-notice")
    logs = c.get("/api/notifications").json()
    assert any(l["channel"] == "EMAIL" and l["status"] == "SENT" for l in logs)  # 기록만 남김
    r = c.post("/api/notifications/test-email", json={})
    assert r.status_code == 400 and "RESEND_API_KEY" in r.json()["detail"]


def test_resend_request_format(monkeypatch):
    """실제 Resend API 호출 형식 (네트워크 없이 확인)."""
    seen = {}

    class R:
        status_code = 200

        def json(self):
            return {"id": "abc"}

    def fake_post(url, json, timeout, headers):
        seen.update(url=url, json=json, headers=headers)
        return R()

    mailer.set_test_sender(None)
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.delenv("MAIL_FROM", raising=False)
    monkeypatch.setattr(mailer.httpx, "post", fake_post)
    assert mailer.send_email("me@example.com", "제목", "<p>본문</p>", "본문") == "abc"
    assert seen["url"] == "https://api.resend.com/emails"
    assert seen["headers"]["Authorization"] == "Bearer re_test"
    assert seen["json"]["to"] == ["me@example.com"] and seen["json"]["from"] == mailer.DEFAULT_FROM

    class Bad(R):
        status_code = 403

        def json(self):
            return {"message": "You can only send testing emails to your own email address"}

    monkeypatch.setattr(mailer.httpx, "post", lambda *a, **k: Bad())
    with pytest.raises(mailer.MailError, match="403"):
        mailer.send_email("other@example.com", "s", "h", "t")
