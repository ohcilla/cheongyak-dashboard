"""알림 큐잉·중복 방지·하루 요약 (제안서 v2 3.5, 4.1 NotificationLog, 4.3 6~7단계).

이메일: RESEND_API_KEY가 설정돼 있으면 Resend로 실제 발송한다(mailer.py). 없으면 기록만 남긴다.
웹 푸시: 아직 기록만 남긴다.
"""
from __future__ import annotations

import hashlib
import logging
from datetime import date, datetime, time
from typing import Optional

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import config, mailer
from .clock import now_kst
from .models import (NotificationLog, NotificationPreference, SubscriptionNotice, SubscriptionNoticeVersion,
                     UserNoticeMatch)

log_ = logging.getLogger("notifications")

# 마감 임박 알림은 요약 모드여도 바로 보낸다(방해 금지 시간대에는 끝난 뒤)
URGENT_EVENTS = {"INELIGIBLE_CHANGE", "CANCELLATION", "DEADLINE_SOON"}
NOTICE_EVENTS = {"NEW_MATCH", "CORRECTION", "INELIGIBLE_CHANGE", "CANCELLATION"}
MAX_RETRY = 3
EVENT_TITLE = {"NEW_MATCH": "새로 지원 가능한 공고", "CORRECTION": "정정 공고", "INELIGIBLE_CHANGE": "자격 변경(부적격)",
               "CANCELLATION": "공고 취소", "DEADLINE_SOON": "접수 마감 임박", "DAILY_DIGEST": "오늘의 공고 요약",
               "BACKFILL_SUMMARY": "현재 신청 가능한 공고"}


def deadline_alert_days() -> int:
    try:
        return max(0, int(config.get("DEADLINE_ALERT_DAYS", "3") or 3))
    except ValueError:
        return 3


def dedup_key(user_id: str, event_type: str, channel: str, *, notice_id: str | None = None,
              notice_version: int | None = None, digest_date: date | None = None) -> str:
    """이벤트 유형별 dedup_key 규칙 (v2 4.1 표)."""
    if event_type == "DEADLINE_SOON":  # 공고당 한 번만 (정정돼도 다시 보내지 않음)
        raw = f"{user_id}|{notice_id}|DEADLINE_SOON|{channel}"
    elif event_type in NOTICE_EVENTS:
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


# ---------- 실제 발송 ----------

def _notice_info(db: Session, notice_id: Optional[str]):
    if not notice_id:
        return None, None, None
    notice = db.get(SubscriptionNotice, notice_id)
    if notice is None:
        return None, None, None
    v = db.get(SubscriptionNoticeVersion, (notice_id, notice.current_version))
    return notice, v, None


def render_email(db: Session, log: NotificationLog) -> tuple[str, str, str]:
    """알림 로그 → (제목, HTML, 텍스트)."""
    app_url = mailer._app_url()
    kind = EVENT_TITLE.get(log.event_type, "알림")
    if log.event_type == "DAILY_DIGEST":
        items = db.scalars(select(NotificationLog).where(NotificationLog.digest_log_id == log.log_id)
                           .order_by(NotificationLog.created_at)).all()
        lis = "".join(f'<li style="margin:6px 0">{mailer.html.escape(i.message)}</li>' for i in items)
        body = (f'<p style="color:#334155">새 공고·정정 소식 {len(items)}건을 모았어요.</p>'
                f'<ul style="padding-left:18px;color:#0f172a;line-height:1.5">{lis}</ul>')
        title = f"[청약 알림] 오늘의 공고 요약 {len(items)}건"
        links = [(app_url, "대시보드 열기")]
        return title, mailer.layout(title, body, links), mailer.to_text(title, [f"- {i.message}" for i in items], links)

    notice, v, _ = _notice_info(db, log.notice_id)
    m = None
    if notice is not None:
        m = db.scalars(select(UserNoticeMatch).where(UserNoticeMatch.user_id == log.user_id,
                                                     UserNoticeMatch.notice_id == notice.notice_id)).first()
    name = v.title if v is not None else ""
    deadline = (m.effective_deadline if m and m.effective_deadline else (v.application_deadline if v else None))
    rows = []
    if v is not None:
        rows.append(("위치", v.address))
    if deadline:
        days = (deadline.date() - now_kst().date()).days
        dd = f" (D-{days})" if days > 0 else (" (오늘 마감)" if days == 0 else "")
        rows.append(("내 접수 마감", mailer._fmt(deadline) + dd))
    if m is not None and m.eligible_categories:
        rows.append(("지원 가능 유형", ", ".join(map(str, m.eligible_categories))))
    table = "".join(
        f'<tr><td style="padding:4px 12px 4px 0;color:#64748b;white-space:nowrap">{mailer.html.escape(k)}</td>'
        f'<td style="padding:4px 0;color:#0f172a">{mailer.html.escape(str(val))}</td></tr>' for k, val in rows)
    body = (f'<p style="margin:0 0 12px;color:#334155">{mailer.html.escape(log.message)}</p>'
            f'<table style="font-size:14px;border-collapse:collapse">{table}</table>')
    subject = f"[청약 알림] {kind}" + (f" — {name}" if name and name not in kind else "")
    if deadline and log.event_type in ("DEADLINE_SOON", "CORRECTION", "NEW_MATCH"):
        days = (deadline.date() - now_kst().date()).days
        if days >= 0:
            subject += f" (마감 D-{days})" if days else " (오늘 마감)"
    links = [(app_url, "대시보드 열기"), (notice.source_url if notice is not None else "", "청약홈 원문")]
    text = mailer.to_text(subject, [log.message] + [f"{k}: {val}" for k, val in rows], links)
    return subject, mailer.layout(f"{kind}" + (f": {name}" if name else ""), body, links), text


def send_now(log: NotificationLog, db: Optional[Session] = None) -> None:
    """채널별 발송. 이메일은 RESEND_API_KEY가 있을 때 실제로 보내고, 실패하면 FAILED로 두어 나중에 재시도한다."""
    if log.channel == "EMAIL" and db is not None and mailer.enabled():
        pref = db.get(NotificationPreference, log.user_id)
        try:
            subject, html_body, text = render_email(db, log)
            mailer.send_email((pref.email or "").strip() if pref else "", subject, html_body, text)
        except Exception as e:  # noqa: BLE001 — 발송 실패가 수집·매칭을 멈추면 안 된다
            log.status = "FAILED"
            log.retry_count = (log.retry_count or 0) + 1
            log_.warning("이메일 발송 실패 (%s, %d회): %s", log.event_type, log.retry_count, e)
            return
    log.status = "SENT"
    log.sent_at = now_kst()
    if log.event_type == "DAILY_DIGEST" and db is not None:
        for b in db.scalars(select(NotificationLog).where(NotificationLog.digest_log_id == log.log_id)).all():
            b.status = "SENT"
            b.sent_at = log.sent_at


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
            send_now(log, db)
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
            send_now(log, db)
            out.append(log)
    return out


def run_daily_digest(db: Session, user_id: str, digest_date: date | None = None) -> list[NotificationLog]:
    """BATCHED 로그를 묶어 채널별 DAILY_DIGEST 1건을 보낸다. 묶을 것이 없으면 보내지 않는다."""
    digest_date = digest_date or now_kst().date()
    out = []
    for ch in ("WEB_PUSH", "EMAIL"):
        batched = db.scalars(select(NotificationLog).where(
            NotificationLog.user_id == user_id, NotificationLog.channel == ch,
            NotificationLog.status == "BATCHED", NotificationLog.digest_log_id.is_(None))).all()
        if not batched:
            continue
        digest = NotificationLog(user_id=user_id, event_type="DAILY_DIGEST", channel=ch, status="QUEUED",
                                 dedup_key=dedup_key(user_id, "DAILY_DIGEST", ch, digest_date=digest_date),
                                 message=f"오늘의 새 공고 요약 {len(batched)}건")
        if _insert(db, digest) is None:
            continue  # 오늘 요약은 이미 보냄. 남은 BATCHED는 내일 요약에 들어간다
        for b in batched:
            b.digest_log_id = digest.log_id
        db.flush()
        send_now(digest, db)  # 성공하면 묶인 알림도 SENT, 실패하면 재시도 때 함께 처리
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
        send_now(log, db)
    return len(logs)


def retry_failed(db: Session, user_id: str) -> int:
    """발송에 실패한 이메일을 최대 MAX_RETRY번까지 다시 보낸다 (30분마다 실행)."""
    pref = get_pref(db, user_id)
    if _in_quiet_hours(pref, now_kst().time()):
        return 0
    logs = db.scalars(select(NotificationLog).where(
        NotificationLog.user_id == user_id, NotificationLog.status == "FAILED",
        NotificationLog.retry_count < MAX_RETRY)).all()
    ok = 0
    for log in logs:
        send_now(log, db)
        ok += log.status == "SENT"
    return ok


def queue_deadline_alerts(db: Session, user_id: str) -> int:
    """지원 가능한 공고의 접수 마감이 N일(기본 3일) 이내로 들어오면 한 번 알린다.
    아침 알림 시각(digest_time, 기본 08:00) 이후에만 보내 새벽 메일을 피한다."""
    from .matching import ELIGIBLE, NEEDS_REVIEW
    pref = get_pref(db, user_id)
    now = now_kst()
    if now.time() < pref.digest_time:
        return 0
    days_limit = deadline_alert_days()
    matches = db.scalars(select(UserNoticeMatch).where(
        UserNoticeMatch.user_id == user_id,
        UserNoticeMatch.eligibility_status.in_((ELIGIBLE, NEEDS_REVIEW)),
        UserNoticeMatch.effective_deadline.is_not(None),
        UserNoticeMatch.effective_deadline > now,
        UserNoticeMatch.user_decision_state.not_in(("DISMISSED", "EXPIRED", "APPLIED")))).all()
    sent = 0
    for m in matches:
        notice = db.get(SubscriptionNotice, m.notice_id)
        if notice is None or notice.status in ("CANCELLED", "CLOSED"):
            continue
        days = (m.effective_deadline.date() - now.date()).days
        if not 0 <= days <= days_limit:
            continue
        v = db.get(SubscriptionNoticeVersion, (notice.notice_id, notice.current_version))
        title = v.title if v else notice.notice_id
        when = "오늘" if days == 0 else f"D-{days}"
        msg = f"[마감 {when}] {title} — {m.effective_deadline.month}/{m.effective_deadline.day} {m.effective_deadline:%H:%M} 접수 마감"
        sent += len(queue_notice_event(db, user_id, "DEADLINE_SOON", notice.notice_id, notice.current_version, msg))
    return sent


def send_test_email(db: Session, user_id: str, to: Optional[str] = None) -> str:
    """설정 화면의 '테스트 메일 보내기'. 실패하면 mailer.MailError."""
    pref = get_pref(db, user_id)
    to = (to or pref.email or "").strip()
    if not mailer.enabled():
        raise mailer.MailError("서버에 RESEND_API_KEY가 설정되지 않아 메일을 보낼 수 없습니다")
    title = "테스트 메일이 도착했어요"
    now = now_kst()
    body = ('<p style="color:#334155">이 메일이 보이면 이메일 알림 설정이 끝난 거예요.</p>'
            f'<p style="color:#64748b;font-size:13px">보낸 시각: {mailer._fmt(now)} (한국 시간)<br>'
            f'마감 임박 알림: 접수 마감 {deadline_alert_days()}일 전부터 한 번</p>')
    links = [(mailer._app_url(), "대시보드 열기")]
    mailer.send_email(to, "[청약 알림] 테스트 메일", mailer.layout(title, body, links),
                      mailer.to_text(title, ["이메일 알림 설정이 끝났어요."], links))
    return to
