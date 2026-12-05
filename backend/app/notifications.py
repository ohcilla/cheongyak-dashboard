"""알림 큐잉·중복 방지·하루 요약 (제안서 v2 3.5, 4.1 NotificationLog, 4.3 6~7단계).

MVP에서는 실제 웹 푸시·이메일을 보내지 않고, '보냈다'고 로그에 기록만 한다.
FCM/SES 연동은 send_now() 한 곳만 바꾸면 된다.
"""
from __future__ import annotations

import hashlib
from datetime import date, time

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .clock import now_kst
from .models import NotificationLog, NotificationPreference

URGENT_EVENTS = {"INELIGIBLE_CHANGE", "CANCELLATION"}
NOTICE_EVENTS = {"NEW_MATCH", "CORRECTION", "INELIGIBLE_CHANGE", "CANCELLATION"}


def dedup_key(user_id: str, event_type: str, channel: str, *, notice_id: str | None = None,
              notice_version: int | None = None, digest_date: date | None = None) -> str:
    """이벤트 유형별 dedup_key 규칙 (v2 4.1 표)."""
    if event_type in NOTICE_EVENTS:
        raw = f"{user_id}|{notice_id}|{notice_version}|{event_type}|{channel}"
    elif event_type == "DAILY_DIGEST":
        if digest_date is None:
            raise ValueError("DAILY_DIGEST에는 발송일이 필요합니다")
        raw = f"{user_id}|DAILY_DIGEST|{digest_date.isoformat()}|{channel}"
    elif event_type == "BACKFILL_SUMMARY":
        raw = f"{user_id}|BACKFILL|{channel}"
    else:
        raise ValueError(f"알 수 없는 이벤트: {event_type}")
    return hashlib.sha256(raw.encode()).hexdigest()


def _channels(pref: NotificationPreference) -> list[str]:
    ch = []
    if pref.web_push_enabled:
        ch.append("WEB_PUSH")
    if pref.email_enabled:
        ch.append("EMAIL")
    return ch or ["WEB_PUSH"]  # 둘 다 꺼도 화면 내 알림 기록은 남긴다


def _in_quiet_hours(pref: NotificationPreference, t: time) -> bool:
    s, e = pref.quiet_hours_start, pref.quiet_hours_end
    if s is None or e is None:
        return False
    return (s <= t < e) if s < e else (t >= s or t < e)


def get_pref(db: Session, user_id: str) -> NotificationPreference:
    pref = db.get(NotificationPreference, user_id)
    if pref is None:
        pref = NotificationPreference(user_id=user_id)
        db.add(pref)
        db.flush()
    return pref


def _insert(db: Session, log: NotificationLog) -> NotificationLog | None:
    """dedup_key 유니크 제약에 걸리면 이미 보낸 알림이므로 건너뛴다."""
    try:
        with db.begin_nested():
            db.add(log)
            db.flush()
        return log
    except IntegrityError:
        return None


def send_now(log: NotificationLog) -> None:
    # TODO(운영): FCM / SES 호출. 실패 시 status=FAILED, retry_count 증가
    log.status = "SENT"
    log.sent_at = now_kst()


def queue_notice_event(db: Session, user_id: str, event_type: str, notice_id: str, notice_version: int,
                       message: str) -> list[NotificationLog]:
    pref = get_pref(db, user_id)
    created = []
    now = now_kst()
    for ch in _channels(pref):
        log = NotificationLog(
            user_id=user_id, notice_id=notice_id, notice_version=notice_version, event_type=event_type,
            channel=ch, message=message,
            dedup_key=dedup_key(user_id, event_type, ch, notice_id=notice_id, notice_version=notice_version),
            status="QUEUED",
        )
        if _insert(db, log) is None:
            continue
        urgent = event_type in URGENT_EVENTS
        if not urgent and pref.delivery_mode == "DAILY_DIGEST":
            log.status = "BATCHED"
        elif _in_quiet_hours(pref, now.time()):
            log.status = "QUEUED"  # 방해 금지 시간이 끝나면 flush_queued()가 보낸다
        else:
            send_now(log)
        created.append(log)
    return created


def queue_backfill_summary(db: Session, user_id: str, count: int) -> list[NotificationLog]:
    pref = get_pref(db, user_id)
    out = []
    for ch in _channels(pref):
        log = NotificationLog(user_id=user_id, event_type="BACKFILL_SUMMARY", channel=ch,
                              dedup_key=dedup_key(user_id, "BACKFILL_SUMMARY", ch),
                              status="QUEUED", message=f"현재 신청 가능한 공고 {count}건")
        if _insert(db, log) is not None:
            send_now(log)
            out.append(log)
    return out


def run_daily_digest(db: Session, user_id: str, digest_date: date | None = None) -> list[NotificationLog]:
    """BATCHED 로그를 묶어 채널별 DAILY_DIGEST 1건을 보낸다. 묶을 것이 없으면 보내지 않는다."""
    digest_date = digest_date or now_kst().date()
    out = []
    for ch in ("WEB_PUSH", "EMAIL"):
        batched = db.scalars(select(NotificationLog).where(
            NotificationLog.user_id == user_id, NotificationLog.channel == ch,
            NotificationLog.status == "BATCHED")).all()
        if not batched:
            continue
        digest = NotificationLog(user_id=user_id, event_type="DAILY_DIGEST", channel=ch, status="QUEUED",
                                 dedup_key=dedup_key(user_id, "DAILY_DIGEST", ch, digest_date=digest_date),
                                 message=f"오늘의 새 공고 요약 {len(batched)}건")
        if _insert(db, digest) is None:
            continue  # 오늘 요약은 이미 보냄. 남은 BATCHED는 내일 요약에 들어간다
        send_now(digest)
        for b in batched:
            b.status = "SENT"
            b.sent_at = digest.sent_at
            b.digest_log_id = digest.log_id
        out.append(digest)
    return out


def flush_queued(db: Session, user_id: str) -> int:
    """방해 금지 시간대에 쌓인 QUEUED 알림을 보낸다 (스케줄러가 주기적으로 호출)."""
    pref = get_pref(db, user_id)
    if _in_quiet_hours(pref, now_kst().time()):
        return 0
    logs = db.scalars(select(NotificationLog).where(
        NotificationLog.user_id == user_id, NotificationLog.status == "QUEUED")).all()
    for log in logs:
        send_now(log)
    return len(logs)
