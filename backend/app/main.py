"""FastAPI 앱. 실행: uvicorn app.main:app --reload (backend 폴더에서)

MVP 단순화: 로그인 없이 '사용자 1명'을 가정한다. 첫 번째 UserProfile이 현재 사용자다.
"""
from __future__ import annotations

import copy
import hmac
from contextlib import asynccontextmanager
from datetime import date, datetime, time, timedelta
from typing import List, Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from . import services
from . import config  # noqa: F401  (backend/.env 로딩)
from .clock import now_kst, parse_kst, today_kst
from .db import Base, SessionLocal, engine, get_db
from . import matching
from .models import (MatchEvaluation, NoticeAmenityPOI, NoticeRevisionLog, NoticeRuleOverride, NotificationLog,
                     NotificationPreference, SourceSyncStatus,
                     SubscriptionNotice, SubscriptionNoticeVersion, UserNoticeMatch, UserProfile)
from .notifications import get_pref, run_daily_digest
from .seed import build_seed_notices, demo_persona_profile, seed

DISCLAIMER = ("매칭 결과와 자격 충족률은 사전 스크리닝용 참고 자료입니다. 최종 자격 확인과 신청 책임은 "
              "공식 입주자모집공고문과 청약홈 기준에 있습니다.")

@asynccontextmanager
async def lifespan(_app: FastAPI):
    _init_db()
    from .scheduler import scheduler
    if scheduler.enabled:
        scheduler.start()
    yield
    scheduler.stop()


def _init_db() -> None:
    """테이블 생성과 시드. 백엔드 창이 두 개 동시에 켜지는 등 경합이 나도 멈추지 않게 한 번 더 시도한다."""
    for attempt in range(2):
        try:
            Base.metadata.create_all(engine, checkfirst=True)
            break
        except OperationalError as e:
            if "already exists" not in str(e) or attempt == 1:
                raise
    with SessionLocal() as db:
        if config.get("SEED_SAMPLES", "true").lower() != "false" and db.scalar(select(SubscriptionNotice).limit(1)) is None:
            try:
                seed(db)
            except IntegrityError:
                db.rollback()  # 다른 프로세스가 먼저 시드를 넣음


app = FastAPI(title="청약 자동 매칭 대시보드 API (MVP)", lifespan=lifespan)

# ---------- 접근 코드 (배포용 간단 보호) ----------
# ACCESS_CODE가 설정돼 있으면, 아래 경로를 뺀 모든 /api 요청은 X-Access-Code 헤더가 맞아야 한다.
# PC 개발 환경처럼 ACCESS_CODE가 비어 있으면 검사하지 않는다.
OPEN_PATHS = {"/api/health", "/api/cron", "/api/auth/check", "/api/auth/required"}


@app.middleware("http")
async def access_code_guard(request, call_next):
    code = config.get("ACCESS_CODE")
    path = request.url.path
    if code and request.method != "OPTIONS" and path.startswith("/api/") and path not in OPEN_PATHS:
        given = request.headers.get("x-access-code", "")
        if not hmac.compare_digest(given.encode(), code.encode()):
            from fastapi.responses import JSONResponse
            return JSONResponse({"detail": "ACCESS_CODE_REQUIRED"}, status_code=401)
    return await call_next(request)


# CORS는 접근 코드 검사보다 바깥에서 동작해야 401 응답에도 헤더가 붙는다 (나중에 추가한 미들웨어가 바깥)
_origins = [o.strip() for o in config.get("CORS_ORIGINS", "*").split(",") if o.strip()]
app.add_middleware(CORSMiddleware, allow_origins=_origins or ["*"], allow_methods=["*"], allow_headers=["*"])


class AccessIn(BaseModel):
    code: str


@app.post("/api/auth/check")
def auth_check(body: AccessIn):
    """프론트엔드 접근 코드 화면에서 코드가 맞는지 확인한다."""
    code = config.get("ACCESS_CODE")
    if not code:
        return {"ok": True, "required": False}
    if not hmac.compare_digest(body.code.encode(), code.encode()):
        raise HTTPException(401, "접근 코드가 맞지 않습니다")
    return {"ok": True, "required": True}


@app.get("/api/auth/required")
def auth_required():
    return {"required": bool(config.get("ACCESS_CODE"))}


# ---------- 스키마 ----------

class ProfileIn(BaseModel):
    birth_date: date
    marital_status: Literal["SINGLE", "MARRIED"] = "SINGLE"
    marriage_date: Optional[date] = None
    is_household_head: bool = True
    household_member_count: int = 1
    dependents_count: Optional[int] = None
    is_homeless: bool = True
    is_household_homeless: bool = True
    homeless_since_date: Optional[date] = None
    has_ever_owned_home: bool = False
    household_ever_owned_home: bool = False
    has_win_history_5yr: bool = False
    residence_region_code: str
    residence_start_date: date
    account_open_date: Optional[date] = None
    deposit_count_confirmed: Optional[int] = None
    deposit_count_confirmed_at: Optional[date] = None
    is_auto_debit: bool = False
    deposit_balance_krw: Optional[int] = None
    deposit_balance_confirmed_at: Optional[date] = None
    household_income_bracket_pct: Optional[int] = None
    personal_income_bracket_pct: Optional[int] = None
    income_tax_paid_years: Optional[int] = None
    asset_value_krw: Optional[int] = None
    parent_asset_value_krw: Optional[int] = None
    vehicle_value_krw: Optional[int] = None


class PrefIn(BaseModel):
    web_push_enabled: bool = True
    email_enabled: bool = False
    delivery_mode: Literal["IMMEDIATE", "DAILY_DIGEST"] = "IMMEDIATE"
    digest_time: time = time(8, 0)
    quiet_hours_start: Optional[time] = None
    quiet_hours_end: Optional[time] = None
    email: Optional[str] = None


class DecisionIn(BaseModel):
    action: Literal["APPLY_INTENDED", "CANCEL_INTENT", "APPLIED", "DISMISS", "UNDISMISS"]


class CorrectionIn(BaseModel):
    kind: Literal["deadline", "price", "income_rule"]


# ---------- 공통 ----------

def current_user(db: Session) -> UserProfile:
    u = db.scalar(select(UserProfile).limit(1))
    if u is None:
        raise HTTPException(404, "프로필이 없습니다. 온보딩을 먼저 진행하세요.")
    return u


def _profile_dict(u: UserProfile) -> dict:
    return {"user_id": u.user_id, **u.as_rule_input()}


def _match_summary(db: Session, m: UserNoticeMatch) -> dict:
    n = m.notice
    v = services.current_version(db, n)
    badges = []
    if m.user_decision_state == "NOTIFIED":
        badges.append("NEW")
    if m.viewed_notice_version is not None and m.viewed_notice_version < n.current_version:
        badges.append("정정")
    if m.eligibility_status == "NEEDS_REVIEW":
        badges.append("원문 확인 필요")
    return {
        "match_id": m.match_id, "notice_id": n.notice_id, "title": v.title, "housing_type": v.housing_type,
        "notice_status": n.status, "eligibility_status": m.eligibility_status,
        "decision_state": m.user_decision_state, "fulfillment_score": m.fulfillment_score,
        "effective_deadline": m.effective_deadline.isoformat() if m.effective_deadline else None,
        "badges": badges, "cancelled_at": n.cancelled_at.isoformat() if n.cancelled_at else None,
        "schedule_timeline": v.schedule_timeline,
    }


def _get_match(db: Session, match_id: str) -> UserNoticeMatch:
    m = db.get(UserNoticeMatch, match_id)
    if m is None:
        raise HTTPException(404, "매칭을 찾을 수 없습니다")
    return m


# ---------- 프로필 ----------

@app.get("/api/health")
def health():
    return {"ok": True, "now": now_kst().isoformat()}


@app.get("/api/demo-persona")
def demo_persona():
    return demo_persona_profile(today_kst())


@app.get("/api/me")
def get_me(db: Session = Depends(get_db)):
    return _profile_dict(current_user(db))


@app.post("/api/onboarding")
def onboarding(body: ProfileIn, db: Session = Depends(get_db)):
    if db.scalar(select(UserProfile).limit(1)) is not None:
        raise HTTPException(409, "이미 프로필이 있습니다. '내 자격 정보'에서 수정하세요.")
    u = UserProfile(**body.model_dump())
    db.add(u)
    db.flush()
    get_pref(db, u.user_id)
    services.sweep(db)
    count = services.onboard_user(db, u)
    db.commit()
    return {"user": _profile_dict(u), "backfill_count": count}


@app.put("/api/me")
def update_me(body: ProfileIn, db: Session = Depends(get_db)):
    u = current_user(db)
    for k, val in body.model_dump().items():
        setattr(u, k, val)
    u.updated_at = now_kst()
    db.flush()
    services.sweep(db)
    summary = services.update_profile(db, u)
    db.commit()
    return {"user": _profile_dict(u), "summary": summary}


# ---------- 매칭 ----------

@app.get("/api/matches")
def list_matches(scope: Literal["active", "history"] = "active", db: Session = Depends(get_db)):
    u = current_user(db)
    services.sweep(db)
    db.commit()
    ms = db.scalars(select(UserNoticeMatch).where(UserNoticeMatch.user_id == u.user_id)).all()
    if scope == "active":
        rows = [m for m in ms if m.eligibility_status in services.OK
                and m.user_decision_state in services.ACTIVE_DECISION
                and m.notice.status in services.ACTIVE_NOTICE]
        items = [_match_summary(db, m) for m in rows]
        items.sort(key=lambda x: ("NEW" not in x["badges"], x["effective_deadline"] or "9999"))
        last = max((n.last_synced_at for n in db.scalars(select(SubscriptionNotice)).all()), default=None)
        return {"items": items, "last_synced_at": last.isoformat() if last else None}

    tabs = {"applied": [], "closed": [], "cancelled": []}
    for m in ms:
        s = _match_summary(db, m)
        if m.user_decision_state == "APPLIED":
            tabs["applied"].append(s)
        elif m.user_decision_state in ("EXPIRED", "DISMISSED"):
            s["can_undismiss"] = (m.user_decision_state == "DISMISSED" and m.effective_deadline is not None
                                  and now_kst() < m.effective_deadline and m.notice.status in services.ACTIVE_NOTICE)
            tabs["closed"].append(s)
        elif m.user_decision_state == "CANCELLED":
            tabs["cancelled"].append(s)
    return tabs


@app.get("/api/matches/{match_id}")
def match_detail(match_id: str, version: Optional[int] = None, db: Session = Depends(get_db)):
    """version을 주면 그 버전 기준 읽기 전용 화면(이력 화면용). 없으면 최신 버전."""
    m = _get_match(db, match_id)
    n = m.notice
    show_v = version or n.current_version
    v = db.get(SubscriptionNoticeVersion, (n.notice_id, show_v))
    if v is None:
        raise HTTPException(404, "해당 버전이 없습니다")

    ev = db.get(MatchEvaluation, m.latest_evaluation_id) if m.latest_evaluation_id else None
    if version is not None:
        ev = db.scalars(select(MatchEvaluation).where(MatchEvaluation.match_id == m.match_id,
                                                      MatchEvaluation.notice_version == show_v)
                        .order_by(MatchEvaluation.evaluated_at.desc())).first() or ev

    since = show_v if version is not None else m.viewed_notice_version
    changes = services.changes_since(db, n.notice_id, since, n.current_version)
    history = db.scalars(select(MatchEvaluation).where(MatchEvaluation.match_id == m.match_id)
                         .order_by(MatchEvaluation.evaluated_at)).all()
    return {
        "match": _match_summary(db, m) | {
            "viewed_notice_version": m.viewed_notice_version,
            "decision_notice_version": m.decision_notice_version,
            "eligible_categories": m.eligible_categories,
        },
        "notice": {
            "notice_id": n.notice_id, "status": n.status, "source_type": n.source_type, "source_url": n.source_url,
            "current_version": n.current_version, "shown_version": show_v, "is_corrected": n.is_corrected,
            "last_synced_at": n.last_synced_at.isoformat(),
            "title": v.title, "housing_type": v.housing_type, "announcement_date": v.announcement_date.isoformat(),
            "price_summary": v.price_summary, "total_units": v.total_units, "address": v.address,
            "lat": v.lat, "lng": v.lng, "schedule_timeline": v.schedule_timeline,
            "has_unparsed_conditions": any(c.get("unparsed_conditions")
                                           for c in services.effective_categories(db, n, v)["categories"]),
            "application_deadline": v.application_deadline.isoformat(),
        },
        "pois": [{"category": p.category, "name": p.name, "lat": p.lat, "lng": p.lng,
                  "walking_minutes": p.walking_minutes, "distance_meters": p.distance_meters,
                  "is_promoted_highlight": p.is_promoted_highlight} for p in n.pois],
        "evaluation": ev.eligibility_breakdown if ev else None,
        "rules_override": _override_info(db, n.notice_id),
        "evaluation_history": [{"evaluated_at": h.evaluated_at.isoformat(), "trigger": h.trigger,
                                "notice_version": h.notice_version, "status": h.eligibility_status,
                                "score": h.fulfillment_score} for h in history],
        "changes_since_viewed": changes,
        "read_only": version is not None,
        "disclaimer": DISCLAIMER,
    }


def _override_info(db: Session, notice_id: str):
    ov = db.get(NoticeRuleOverride, notice_id)
    return {"updated_at": ov.updated_at.isoformat(), "note": ov.note} if ov else None


@app.post("/api/matches/{match_id}/view")
def mark_viewed(match_id: str, db: Session = Depends(get_db)):
    m = _get_match(db, match_id)
    m.viewed_notice_version = m.notice.current_version
    m.last_viewed_at = now_kst()
    if m.user_decision_state == "NOTIFIED":
        m.user_decision_state = "VIEWED"
    db.commit()
    return {"ok": True, "decision_state": m.user_decision_state}


_TRANSITIONS = {
    "APPLY_INTENDED": ({"VIEWED", "NOTIFIED"}, "APPLY_INTENDED"),
    "CANCEL_INTENT": ({"APPLY_INTENDED"}, "VIEWED"),
    "APPLIED": ({"APPLY_INTENDED"}, "APPLIED"),
    "DISMISS": ({"VIEWED", "NOTIFIED"}, "DISMISSED"),
    "UNDISMISS": ({"DISMISSED"}, "VIEWED"),
}


@app.post("/api/matches/{match_id}/decision")
def decide(match_id: str, body: DecisionIn, db: Session = Depends(get_db)):
    m = _get_match(db, match_id)
    allowed, target = _TRANSITIONS[body.action]
    if m.user_decision_state not in allowed:
        raise HTTPException(409, f"{m.user_decision_state} 상태에서는 {body.action}을 할 수 없습니다")
    if body.action == "UNDISMISS" and (m.effective_deadline is None or now_kst() >= m.effective_deadline):
        raise HTTPException(409, "접수 마감 후에는 숨김을 해제할 수 없습니다")
    m.user_decision_state = target
    if body.action in ("APPLY_INTENDED", "APPLIED"):
        m.decision_notice_version = m.notice.current_version
    m.updated_at = now_kst()
    db.commit()
    return {"ok": True, "decision_state": m.user_decision_state}


# ---------- 알림 ----------

@app.get("/api/preferences")
def get_preferences(db: Session = Depends(get_db)):
    u = current_user(db)
    p = get_pref(db, u.user_id)
    db.commit()
    return PrefIn.model_validate(p, from_attributes=True)


@app.put("/api/preferences")
def put_preferences(body: PrefIn, db: Session = Depends(get_db)):
    u = current_user(db)
    p = get_pref(db, u.user_id)
    for k, val in body.model_dump().items():
        setattr(p, k, val)
    db.commit()
    return body


class TestEmailIn(BaseModel):
    email: Optional[str] = None


@app.get("/api/notifications/email-status")
def email_status():
    from . import mailer
    from .notifications import deadline_alert_days
    return {"configured": mailer.enabled(), "deadline_alert_days": deadline_alert_days()}


@app.post("/api/notifications/test-email")
def test_email(body: TestEmailIn, db: Session = Depends(get_db)):
    from .mailer import MailError
    from .notifications import send_test_email
    u = current_user(db)
    try:
        to = send_test_email(db, u.user_id, body.email)
    except MailError as e:
        raise HTTPException(400, str(e))
    db.commit()
    return {"ok": True, "to": to}


@app.get("/api/notifications")
def notifications(db: Session = Depends(get_db)):
    u = current_user(db)
    logs = db.scalars(select(NotificationLog).where(NotificationLog.user_id == u.user_id)
                      .order_by(NotificationLog.created_at.desc())).all()
    return [{"log_id": l.log_id, "event_type": l.event_type, "channel": l.channel, "status": l.status,
             "message": l.message, "notice_id": l.notice_id, "notice_version": l.notice_version,
             "digest_log_id": l.digest_log_id, "created_at": l.created_at.isoformat(),
             "sent_at": l.sent_at.isoformat() if l.sent_at else None} for l in logs]


@app.get("/api/sources")
def sources(db: Session = Depends(get_db)):
    """5.6 신선도 배너용. 실제 수집 소스는 SourceSyncStatus(연속 실패 3회 이상 또는 마지막 성공 후 2시간)로 판단한다."""
    from .scheduler import source_health
    h = source_health(db)
    if h is None:
        return []  # 아직 수집한 적 없음(샘플 공고만 있음)
    return [{"source_type": h["source_type"], "last_success_at": h["last_success_at"], "stale": h["stale"],
             "consecutive_failures": h["consecutive_failures"], "last_error": h["last_error"]}]


# ---------- 세부 자격 기준 직접 입력 ----------

class RuleCategoryIn(BaseModel):
    code: str
    name: str
    base_code: Optional[str] = None
    rules: list = []
    priority_rules: list = []
    unparsed_conditions: List[str] = []


class RulesIn(BaseModel):
    categories: List[RuleCategoryIn]
    note: Optional[str] = None


@app.get("/api/admin/rule-fields")
def rule_fields():
    return [{"field": f, "label": matching.FIELD_LABELS.get(f, f), **meta} for f, meta in matching.RULE_FIELDS.items()]


@app.get("/api/admin/notices")
def admin_notices(db: Session = Depends(get_db)):
    services.sweep(db)
    db.commit()
    out = []
    for n in db.scalars(select(SubscriptionNotice).where(SubscriptionNotice.status.in_(services.ACTIVE_NOTICE))).all():
        v = services.current_version(db, n)
        cats = services.effective_categories(db, n, v)["categories"]
        out.append({
            "notice_id": n.notice_id, "title": v.title, "status": n.status, "housing_type": v.housing_type,
            "address": v.address, "deadline": v.application_deadline.isoformat(), "source_url": n.source_url,
            "has_override": db.get(NoticeRuleOverride, n.notice_id) is not None,
            "unparsed_count": sum(len(c.get("unparsed_conditions") or []) for c in cats),
            "category_count": len(cats),
        })
    out.sort(key=lambda x: (x["has_override"], x["deadline"]))
    return out


def _get_notice(db: Session, notice_id: str) -> SubscriptionNotice:
    n = db.get(SubscriptionNotice, notice_id)
    if n is None:
        raise HTTPException(404, "공고를 찾을 수 없습니다")
    return n


@app.get("/api/admin/notices/{notice_id}/rules")
def get_rules(notice_id: str, db: Session = Depends(get_db)):
    n = _get_notice(db, notice_id)
    v = services.current_version(db, n)
    ov = db.get(NoticeRuleOverride, notice_id)
    return {
        "notice_id": n.notice_id, "title": v.title, "source_url": n.source_url, "status": n.status,
        "api_categories": v.supply_categories["categories"],
        "override": {"categories": ov.categories, "note": ov.note, "updated_at": ov.updated_at.isoformat()} if ov else None,
        "effective": services.effective_categories(db, n, v)["categories"],
    }


@app.put("/api/admin/notices/{notice_id}/rules")
def put_rules(notice_id: str, body: RulesIn, db: Session = Depends(get_db)):
    n = _get_notice(db, notice_id)
    cats = [c.model_dump() for c in body.categories]
    for c in cats:
        c["unparsed_conditions"] = [t.strip() for t in c["unparsed_conditions"] if t and t.strip()]
    errors = matching.validate_categories(cats)
    if errors:
        raise HTTPException(422, " / ".join(errors))
    ov = db.get(NoticeRuleOverride, notice_id)
    if ov is None:
        ov = NoticeRuleOverride(notice_id=notice_id, categories=cats, note=body.note)
        db.add(ov)
    else:
        ov.categories, ov.note, ov.updated_at = cats, body.note, now_kst()
    db.flush()
    summary = services.rematch_notice(db, n)
    db.commit()
    return {"ok": True, "summary": summary, **_my_status(db, notice_id)}


@app.delete("/api/admin/notices/{notice_id}/rules")
def delete_rules(notice_id: str, db: Session = Depends(get_db)):
    n = _get_notice(db, notice_id)
    ov = db.get(NoticeRuleOverride, notice_id)
    if ov is not None:
        db.delete(ov)
        db.flush()
    summary = services.rematch_notice(db, n)
    db.commit()
    return {"ok": True, "summary": summary, **_my_status(db, notice_id)}


def _my_status(db: Session, notice_id: str) -> dict:
    """MVP는 사용자 1명이므로, 저장 직후 '내 판정'을 바로 보여준다."""
    u = db.scalar(select(UserProfile).limit(1))
    if u is None:
        return {"my_status": None}
    m = db.scalars(select(UserNoticeMatch).where(UserNoticeMatch.user_id == u.user_id,
                                                 UserNoticeMatch.notice_id == notice_id)).first()
    if m is None:
        return {"my_status": "INELIGIBLE", "my_score": None}
    return {"my_status": m.eligibility_status, "my_score": m.fulfillment_score}


# ---------- 실제 공고 수집 ----------

@app.post("/api/admin/collect/applyhome")
def collect_applyhome(days: int = 30, db: Session = Depends(get_db)):
    """청약홈 API에서 최근 days일 안에 모집공고가 난 APT 공고를 가져와 저장·매칭한다."""
    from .collectors.applyhome import CollectorError
    from .scheduler import AlreadyRunning, run_collect
    try:
        return run_collect(db, days=days)
    except AlreadyRunning as e:
        raise HTTPException(409, str(e))
    except CollectorError as e:
        raise HTTPException(502, str(e))


@app.post("/api/admin/relocate")
def relocate(db: Session = Depends(get_db)):
    """저장된 실제 공고 전체의 위치·주변 시설을 다시 계산한다."""
    from .collectors.applyhome import CollectorError, relocate_all
    try:
        return relocate_all(db).as_dict()
    except CollectorError as e:
        db.rollback()
        raise HTTPException(400, str(e))


@app.get("/api/admin/collect/status")
def collect_status(db: Session = Depends(get_db)):
    from .scheduler import source_health
    h = source_health(db)
    last = None
    if h and h["last_attempt_at"]:
        ok = h["last_error"] is None
        last = {"ok": ok, "at": h["last_success_at"] if ok else h["last_attempt_at"], "error": h["last_error"]}
    return {
        "service_key_set": bool(config.get("DATA_GO_KR_SERVICE_KEY")),
        "kakao_rest_key_set": bool(config.get("KAKAO_REST_API_KEY")),
        "last": last,
    }


# ---------- 외부 스케줄러용 (GitHub Actions가 30분마다 호출) ----------

@app.post("/api/cron")
def cron(request: Request, days: int = 30, db: Session = Depends(get_db)):
    """배포 환경에서는 서버가 잠들기 때문에 내장 스케줄러 대신 외부에서 이 주소를 주기적으로 부른다.
    한 번 호출에 공고 수집 + 마감·알림·하루 요약 처리를 모두 한다. CRON_TOKEN이 맞아야 실행된다."""
    from .collectors.applyhome import CollectorError
    from .scheduler import AlreadyRunning, run_collect, run_tick
    token = config.get("CRON_TOKEN")
    if not token or not hmac.compare_digest(request.headers.get("x-cron-token", "").encode(), token.encode()):
        raise HTTPException(401, "CRON_TOKEN이 맞지 않습니다")
    out = {"collect": None, "collect_error": None, "tick": None, "at": now_kst().isoformat()}
    if config.get("DATA_GO_KR_SERVICE_KEY"):
        try:
            out["collect"] = run_collect(db, days=days)
        except AlreadyRunning as e:
            out["collect_error"] = str(e)
        except CollectorError as e:
            out["collect_error"] = str(e)  # 실패는 SourceSyncStatus에 기록되고, 마감·알림 처리는 계속한다
    else:
        out["collect_error"] = "DATA_GO_KR_SERVICE_KEY가 없어 수집을 건너뜀"
    out["tick"] = run_tick(db)
    return out


# ---------- 자동 수집 스케줄러 ----------

class SchedulerIn(BaseModel):
    enabled: bool


@app.get("/api/admin/scheduler")
def scheduler_status(db: Session = Depends(get_db)):
    from .scheduler import scheduler, source_health
    return {**scheduler.snapshot(), "source": source_health(db)}


@app.post("/api/admin/scheduler")
def scheduler_toggle(body: SchedulerIn):
    from .scheduler import scheduler
    scheduler.set_enabled(body.enabled)
    return scheduler.snapshot()


@app.post("/api/admin/scheduler/run-now")
def scheduler_run_now():
    from .scheduler import scheduler
    if not scheduler.running:
        raise HTTPException(409, "스케줄러가 꺼져 있습니다. 먼저 켜거나 [가져오기]를 쓰세요.")
    scheduler.trigger_collect()
    return scheduler.snapshot()


# ---------- 데모 도구 (발표·테스트용) ----------

def _seed_data(notice_id: str) -> tuple[dict, list]:
    for data, pois in build_seed_notices(today_kst()):
        if data["notice_id"] == notice_id:
            return data, pois
    raise HTTPException(404, "시드 공고가 아닙니다")


def _data_from_version(n: SubscriptionNotice, v: SubscriptionNoticeVersion) -> dict:
    d = {k: copy.deepcopy(getattr(v, k)) for k in services.HASHED_FIELDS}
    d["application_deadline"] = v.application_deadline.isoformat() + "+09:00"
    d.update(notice_id=n.notice_id, source_type=n.source_type, source_url=n.source_url)
    return d


@app.post("/api/demo/notices/{notice_id}/correct")
def demo_correct(notice_id: str, body: CorrectionIn, db: Session = Depends(get_db)):
    """정정 공고를 흉내 낸다: 접수일 연기 / 분양가 인상 / 소득 기준 강화."""
    n = db.get(SubscriptionNotice, notice_id)
    if n is None:
        raise HTTPException(404)
    d = _data_from_version(n, services.current_version(db, n))
    if body.kind == "deadline":
        def shift(s):
            return (parse_kst(s) + timedelta(days=2)).isoformat() + "+09:00" if s else s
        for c in d["supply_categories"]["categories"]:
            c["deadline"] = shift(c["deadline"])
        for st in d["schedule_timeline"]["steps"]:
            if st["kind"] != "ANNOUNCE":
                st["start"] = shift(st.get("start"))
                if st.get("end"):
                    st["end"] = shift(st["end"])
        d["application_deadline"] = shift(d["application_deadline"])
    elif body.kind == "price":
        for it in d["price_summary"]["items"]:
            it["min"] = int(it["min"] * 1.03)
            it["max"] = int(it["max"] * 1.03)
    else:
        for c in d["supply_categories"]["categories"]:
            for r in c["rules"]:
                if r["field"] in ("personal_income_bracket_pct", "household_income_bracket_pct"):
                    r["value"] = 100
                    r["note"] = (r.get("note") or "") + " → 100%로 강화(정정)"
    r = services.ingest_notice(db, d)
    db.commit()
    return {"kind": r.kind, "new_version": r.version.notice_version}


@app.post("/api/demo/notices/{notice_id}/cancel")
def demo_cancel(notice_id: str, db: Session = Depends(get_db)):
    n = services.cancel_notice(db, notice_id)
    db.commit()
    return {"status": n.status if n else None}


@app.post("/api/demo/new-notice")
def demo_new_notice(db: Session = Depends(get_db)):
    """새 공고 등록을 흉내 낸다 (NEW_MATCH 알림 흐름 확인용)."""
    base, pois = _seed_data("SAMPLE-2026-0001")
    k = db.query(SubscriptionNotice).count() + 1
    base = copy.deepcopy(base)
    base["notice_id"] = f"SAMPLE-2026-{k:04d}"
    base["title"] = f"[샘플] 신규 공공분양 {k}호"
    base["lat"] += 0.01 * (k % 3)
    base["lng"] += 0.01 * (k % 2)
    r = services.ingest_notice(db, base, pois=[dict(p) for p in pois])
    db.commit()
    return {"kind": r.kind, "notice_id": base["notice_id"]}


@app.post("/api/demo/digest")
def demo_digest(db: Session = Depends(get_db)):
    u = current_user(db)
    out = run_daily_digest(db, u.user_id)
    db.commit()
    return {"sent": [{"channel": d.channel, "message": d.message} for d in out]}


@app.post("/api/demo/reset")
def demo_reset(samples: Optional[bool] = None, db: Session = Depends(get_db)):
    """전체 초기화. samples=false면 샘플 공고 없이 빈 상태로 (실제 공고만 쓰고 싶을 때)."""
    for model in (NotificationLog, MatchEvaluation, UserNoticeMatch, NoticeRuleOverride, NoticeRevisionLog, NoticeAmenityPOI,
                  SourceSyncStatus,
                  SubscriptionNoticeVersion, SubscriptionNotice, NotificationPreference, UserProfile):
        db.execute(delete(model))
    db.commit()
    if samples is None:
        samples = config.get("SEED_SAMPLES", "true").lower() != "false"
    if samples:
        seed(db)
    return {"ok": True, "samples": samples}
