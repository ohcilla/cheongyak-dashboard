"""워크플로 (제안서 v2 4.3 ~ 4.6, 7.1).

- ingest_notice: 수집 → 해시 비교 → 신규/정정 판별 → 버전 추가 → 재매칭
- match_user_notice: 판정 1회 = MatchEvaluation 1행 추가 + UserNoticeMatch 갱신
- onboard_user / update_profile: 백필, 프로필 변경 재매칭
- sweep: 공고 상태(UPCOMING/OPEN/CLOSED)와 매칭 EXPIRED 처리
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import matching
from .clock import now_kst, parse_kst
from .models import (MatchEvaluation, NoticeAmenityPOI, NoticeRevisionLog, NoticeRuleOverride, SubscriptionNotice,
                     SubscriptionNoticeVersion, UserNoticeMatch, UserProfile)
from .notifications import queue_backfill_summary, queue_notice_event

ACTIVE_NOTICE = ("UPCOMING", "OPEN")
ACTIVE_DECISION = ("NOTIFIED", "VIEWED", "APPLY_INTENDED")
OK = (matching.ELIGIBLE, matching.NEEDS_REVIEW)

# 변경 감지 대상 핵심 필드 (7.1)
HASHED_FIELDS = ["title", "housing_type", "announcement_date", "supply_categories", "price_summary",
                 "total_units", "address", "schedule_timeline", "application_deadline", "lat", "lng"]
FIELD_NAMES_KO = {
    "title": "공고명", "housing_type": "주택 유형", "announcement_date": "모집공고일",
    "supply_categories": "자격 조건·접수 마감", "price_summary": "분양가", "total_units": "공급 세대수",
    "address": "주소", "schedule_timeline": "청약 일정", "application_deadline": "최종 접수 마감",
    "lat": "위치(위도)", "lng": "위치(경도)",
}


# ---------- 공고 수집 ----------

def _canon(v):
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    return v


def _norm(k: str, v):
    """비교용 정규화: 마감 시각은 시간대 표기와 관계없이 KST 기준 문자열로 맞춘다."""
    if k == "application_deadline" and v is not None:
        dt = v if isinstance(v, datetime) else parse_kst(v)
        return dt.isoformat()
    return _canon(v)


def content_hash(data: dict) -> str:
    payload = {k: _norm(k, data.get(k)) for k in HASHED_FIELDS}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _version_payload(v: SubscriptionNoticeVersion) -> dict:
    return {k: _norm(k, getattr(v, k)) for k in HASHED_FIELDS}


@dataclass
class IngestResult:
    kind: str  # NEW / CORRECTION / UNCHANGED
    notice: SubscriptionNotice
    version: SubscriptionNoticeVersion


def ingest_notice(db: Session, data: dict, *, pois: list[dict] | None = None) -> IngestResult:
    """data: notice_id, source_type, source_url + HASHED_FIELDS. 날짜는 ISO 문자열 또는 date."""
    h = content_hash(data)
    notice = db.get(SubscriptionNotice, data["notice_id"])
    now = now_kst()

    def build_version(n: int) -> SubscriptionNoticeVersion:
        ann = data["announcement_date"]
        return SubscriptionNoticeVersion(
            notice_id=data["notice_id"], notice_version=n, content_hash=h, title=data["title"],
            housing_type=data["housing_type"],
            announcement_date=ann if isinstance(ann, date) else date.fromisoformat(ann),
            supply_categories=data["supply_categories"],
            has_unparsed_conditions=any(c.get("unparsed_conditions") for c in data["supply_categories"]["categories"]),
            price_summary=data["price_summary"], total_units=data["total_units"], lat=data["lat"], lng=data["lng"],
            address=data["address"], schedule_timeline=data["schedule_timeline"],
            application_deadline=parse_kst(_canon(data["application_deadline"])), created_at=now,
        )

    if notice is None:
        notice = SubscriptionNotice(notice_id=data["notice_id"], source_type=data.get("source_type", "APPLYHOME_API"),
                                    source_url=data.get("source_url"), current_version=1, last_synced_at=now)
        db.add(notice)
        version = build_version(1)
        db.add(version)
        for p in pois or []:
            db.add(NoticeAmenityPOI(notice_id=notice.notice_id, **p))
        db.flush()
        _refresh_notice_status(notice, version)
        _match_all_users(db, notice, version, trigger="NEW_NOTICE")
        return IngestResult("NEW", notice, version)

    notice.last_synced_at = now
    latest = current_version(db, notice)
    if latest.content_hash == h:
        return IngestResult("UNCHANGED", notice, latest)
    if notice.status == "CANCELLED":
        return IngestResult("UNCHANGED", notice, latest)

    new_v = build_version(latest.notice_version + 1)
    db.add(new_v)
    before, after = _version_payload(latest), {k: _norm(k, data.get(k)) for k in HASHED_FIELDS}
    changed = {}
    for k in HASHED_FIELDS:
        if before[k] != after[k]:
            changed.update(describe_change(k, before[k], after[k]))
    db.add(NoticeRevisionLog(notice_id=notice.notice_id, prev_version=latest.notice_version,
                             new_version=new_v.notice_version, changed_fields=changed, detected_at=now))
    notice.current_version = new_v.notice_version
    notice.is_corrected = True  # 정정은 상태 전이가 아닌 이벤트 (4.6)
    db.flush()
    _match_all_users(db, notice, new_v, trigger="CORRECTION")
    return IngestResult("CORRECTION", notice, new_v)


def _fmt_dt(s: str | None) -> str | None:
    if not s:
        return s
    dt = parse_kst(s)
    return f"{dt.month}/{dt.day} {dt:%H:%M}"


def _won(manwon) -> str:
    """만원 단위 숫자를 '3억 1,000만' 형태로."""
    if manwon is None:
        return "-"
    eok, rest = divmod(int(manwon), 10000)
    if eok and rest:
        return f"{eok}억 {rest:,}만"
    return f"{eok}억" if eok else f"{rest:,}만"


_OP = {"eq": "=", "lte": "≤", "gte": "≥", "between": "범위", "in": "∈"}


def _rule_text(r: dict) -> str:
    v = r["value"]
    if isinstance(v, list):
        v = "~".join(map(str, v)) if r["op"] == "between" else ", ".join(map(str, v))
    return f"{_OP.get(r['op'], r['op'])} {v}"


def describe_change(k: str, before, after) -> dict:
    """사람이 읽을 수 있는 단위로 변경을 쪼갠다. 키는 changes_since()에서 버전 간 병합에 쓰인다."""
    label = FIELD_NAMES_KO.get(k, k)
    out: dict = {}
    if k == "schedule_timeline":
        bmap = {st["label"]: st for st in (before or {}).get("steps", [])}
        for st in (after or {}).get("steps", []):
            old = bmap.get(st["label"], {})
            if old.get("start") != st.get("start") or old.get("end") != st.get("end"):
                out[f"{k}:{st['label']}"] = {"label": f"일정 · {st['label']}", "before": _fmt_dt(old.get("start")),
                                             "after": _fmt_dt(st.get("start"))}
        return out or {k: {"label": label, "before": "변경 전", "after": "변경됨"}}
    if k == "supply_categories":
        bcats = {c["code"]: c for c in (before or {}).get("categories", [])}
        for c in (after or {}).get("categories", []):
            old = bcats.get(c["code"], {})
            name = c.get("name", c["code"])
            if old.get("deadline") != c.get("deadline"):
                out[f"{k}:{c['code']}:deadline"] = {"label": f"{name} · 접수 마감", "before": _fmt_dt(old.get("deadline")),
                                                    "after": _fmt_dt(c.get("deadline"))}
            brules = {r["field"]: r for r in old.get("rules", [])}
            for r in c.get("rules", []):
                ob = brules.get(r["field"])
                if ob is None or ob.get("value") != r.get("value") or ob.get("op") != r.get("op"):
                    fl = matching.FIELD_LABELS.get(r["field"], r["field"])
                    out[f"{k}:{c['code']}:{r['field']}"] = {"label": f"{name} · {fl} 기준",
                                                            "before": None if ob is None else _rule_text(ob),
                                                            "after": _rule_text(r)}
        return out or {k: {"label": label, "before": "변경 전", "after": "변경됨"}}
    if k == "price_summary":
        bitems = {i["area"]: i for i in (before or {}).get("items", [])}
        for i in (after or {}).get("items", []):
            o = bitems.get(i["area"], {})
            if o.get("min") != i.get("min") or o.get("max") != i.get("max"):
                out[f"{k}:{i['area']}"] = {"label": f"분양가 · {i['area']}",
                                           "before": f"{_won(o.get('min'))} ~ {_won(o.get('max'))}" if o else None,
                                           "after": f"{_won(i['min'])} ~ {_won(i['max'])}"}
        return out or {k: {"label": label, "before": "변경 전", "after": "변경됨"}}
    if k == "application_deadline":
        return {k: {"label": label, "before": _fmt_dt(before), "after": _fmt_dt(after)}}
    return {k: {"label": label, "before": before, "after": after}}


def current_version(db: Session, notice: SubscriptionNotice) -> SubscriptionNoticeVersion:
    return db.get(SubscriptionNoticeVersion, (notice.notice_id, notice.current_version))


def cancel_notice(db: Session, notice_id: str) -> SubscriptionNotice:
    notice = db.get(SubscriptionNotice, notice_id)
    if notice is None or notice.status not in ACTIVE_NOTICE:
        return notice
    notice.status = "CANCELLED"
    notice.cancelled_at = now_kst()
    matches = db.scalars(select(UserNoticeMatch).where(UserNoticeMatch.notice_id == notice_id)).all()
    v = current_version(db, notice)
    for m in matches:
        if m.user_decision_state in ACTIVE_DECISION + ("APPLIED",):
            m.user_decision_state = "CANCELLED"
            queue_notice_event(db, m.user_id, "CANCELLATION", notice_id, notice.current_version,
                               f"[취소] {v.title} 공고가 취소되었습니다")
    db.flush()
    return notice


# ---------- 매칭 ----------

def effective_categories(db: Session, notice: SubscriptionNotice, version: SubscriptionNoticeVersion) -> dict:
    """매칭에 쓸 공급 유형 목록: 직접 입력한 기준이 있으면 그것, 없으면 API(버전) 값.

    직접 입력한 유형의 접수 마감은 base_code로 연결된 API 유형의 현재 마감을 따른다.
    """
    ov = db.get(NoticeRuleOverride, notice.notice_id)
    if ov is None:
        return version.supply_categories
    api = {c["code"]: c for c in version.supply_categories.get("categories", [])}
    fallback = version.application_deadline.isoformat() + "+09:00"
    cats = []
    for c in ov.categories:
        base = api.get(c.get("base_code") or c.get("code"))
        cats.append({**c, "deadline": base.get("deadline") if base else (c.get("deadline") or fallback)})
    return {"categories": cats, "source": "MANUAL"}


@dataclass
class MatchOutcome:
    match: UserNoticeMatch | None
    transition: str  # NEW_MATCH / BECAME_INELIGIBLE / STILL_OK / STILL_INELIGIBLE


def match_user_notice(db: Session, user: UserProfile, notice: SubscriptionNotice,
                      version: SubscriptionNoticeVersion, trigger: str) -> MatchOutcome:
    cats = effective_categories(db, notice, version)
    result = matching.evaluate_notice(user.as_rule_input(), version.announcement_date, cats)
    result["rules_source"] = cats.get("source", "API")
    status = result["status"]
    m = db.scalars(select(UserNoticeMatch).where(UserNoticeMatch.user_id == user.user_id,
                                                 UserNoticeMatch.notice_id == notice.notice_id)).first()
    was_ok = m is not None and m.eligibility_status in OK

    # 이력 기록 대상: 이미 매칭 레코드가 있거나, 결과가 적격·확인 필요 (4.1)
    if m is None and status not in OK:
        return MatchOutcome(None, "STILL_INELIGIBLE")

    now = now_kst()
    if m is None:
        m = UserNoticeMatch(user_id=user.user_id, notice_id=notice.notice_id, user_decision_state="NOTIFIED",
                            notified_at=now, matched_notice_version=version.notice_version,
                            eligibility_status=status)
        db.add(m)
        db.flush()

    ev = MatchEvaluation(match_id=m.match_id, notice_version=version.notice_version, trigger=trigger,
                         evaluated_at=now, eligibility_status=status,
                         eligible_categories=result["eligible_categories"], eligibility_breakdown=result,
                         fulfillment_score=result["fulfillment_score"])
    db.add(ev)
    db.flush()

    m.latest_evaluation_id = ev.evaluation_id
    m.matched_notice_version = version.notice_version
    m.eligibility_status = status
    m.eligible_categories = result["eligible_categories"]
    m.fulfillment_score = result["fulfillment_score"]
    m.effective_deadline = parse_kst(result["effective_deadline"])
    m.updated_at = now

    is_ok = status in OK
    if is_ok and not was_ok:
        # 예전에 부적격으로 남아 있던 레코드가 다시 적격이 되면 활성 상태로 되돌린다
        if m.user_decision_state not in ACTIVE_DECISION + ("APPLIED",):
            m.user_decision_state = "NOTIFIED"
        m.notified_at = now
        return MatchOutcome(m, "NEW_MATCH")
    if was_ok and not is_ok:
        return MatchOutcome(m, "BECAME_INELIGIBLE")
    return MatchOutcome(m, "STILL_OK" if is_ok else "STILL_INELIGIBLE")


def _match_all_users(db: Session, notice: SubscriptionNotice, version: SubscriptionNoticeVersion, trigger: str):
    if notice.status not in ACTIVE_NOTICE:
        return
    for user in db.scalars(select(UserProfile)).all():
        out = match_user_notice(db, user, notice, version, trigger)
        title = version.title
        if trigger == "NEW_NOTICE" and out.transition == "NEW_MATCH":
            queue_notice_event(db, user.user_id, "NEW_MATCH", notice.notice_id, version.notice_version,
                               f"[새 공고] {title}")
        elif trigger == "CORRECTION":
            if out.transition == "BECAME_INELIGIBLE":
                queue_notice_event(db, user.user_id, "INELIGIBLE_CHANGE", notice.notice_id, version.notice_version,
                                   f"[긴급] 정정 공고로 {title} 지원 자격이 사라졌습니다")
            elif out.transition in ("STILL_OK", "NEW_MATCH"):
                queue_notice_event(db, user.user_id, "CORRECTION", notice.notice_id, version.notice_version,
                                   f"[정정] {title} 공고 내용이 바뀌었습니다")


def rematch_notice(db: Session, notice: SubscriptionNotice, trigger: str = "RULE_UPDATE") -> dict:
    """한 공고를 전체 사용자와 다시 대조한다(자격 기준을 직접 고쳤을 때). 결과 요약을 돌려준다."""
    v = current_version(db, notice)
    summary = {"newly_eligible": 0, "no_longer_eligible": 0, "still_ok": 0, "still_ineligible": 0}
    if notice.status not in ACTIVE_NOTICE:
        return summary
    for user in db.scalars(select(UserProfile)).all():
        out = match_user_notice(db, user, notice, v, trigger)
        if out.transition == "NEW_MATCH":
            summary["newly_eligible"] += 1
            queue_notice_event(db, user.user_id, "NEW_MATCH", notice.notice_id, v.notice_version, f"[새 공고] {v.title}")
        elif out.transition == "BECAME_INELIGIBLE":
            summary["no_longer_eligible"] += 1
            queue_notice_event(db, user.user_id, "INELIGIBLE_CHANGE", notice.notice_id, v.notice_version,
                               f"[안내] {v.title}의 세부 자격 기준을 확인한 결과 지원 대상이 아닙니다")
        elif out.transition == "STILL_OK":
            summary["still_ok"] += 1
        else:
            summary["still_ineligible"] += 1
    db.flush()
    return summary


def _active_notices(db: Session):
    for n in db.scalars(select(SubscriptionNotice).where(SubscriptionNotice.status.in_(ACTIVE_NOTICE))).all():
        yield n, current_version(db, n)


def onboard_user(db: Session, user: UserProfile) -> int:
    """신규 가입자 백필 (4.5): 공고별 알림 없이 요약 1건만."""
    count = 0
    for n, v in _active_notices(db):
        out = match_user_notice(db, user, n, v, trigger="BACKFILL")
        if out.transition == "NEW_MATCH":
            count += 1
    queue_backfill_summary(db, user.user_id, count)
    return count


def update_profile(db: Session, user: UserProfile) -> dict:
    """프로필 변경 재매칭 (4.4). 변경 요약을 돌려준다."""
    newly, lost = [], []
    for n, v in _active_notices(db):
        out = match_user_notice(db, user, n, v, trigger="PROFILE_UPDATE")
        if out.transition == "NEW_MATCH":
            newly.append(v.title)
            queue_notice_event(db, user.user_id, "NEW_MATCH", n.notice_id, v.notice_version, f"[새 공고] {v.title}")
        elif out.transition == "BECAME_INELIGIBLE":
            lost.append(v.title)
            if out.match.user_decision_state in ("APPLY_INTENDED", "APPLIED"):
                queue_notice_event(db, user.user_id, "INELIGIBLE_CHANGE", n.notice_id, v.notice_version,
                                   f"[경고] 자격 정보 변경으로 신청 예정이던 {v.title}에 지원할 수 없게 되었습니다")
    return {"newly_eligible": newly, "no_longer_eligible": lost}


# ---------- 상태 갱신 ----------

def _refresh_notice_status(notice: SubscriptionNotice, v: SubscriptionNoticeVersion, now: datetime | None = None):
    if notice.status == "CANCELLED":
        return
    now = now or now_kst()
    starts = []
    for c in v.schedule_timeline.get("steps", []):
        if c.get("kind") == "APPLY" and c.get("start"):
            starts.append(parse_kst(c["start"]))
    open_at = min(starts) if starts else None
    if now > v.application_deadline:
        notice.status = "CLOSED"
    elif open_at is not None and now < open_at:
        notice.status = "UPCOMING"
    else:
        notice.status = "OPEN"


def sweep(db: Session) -> None:
    """스케줄러가 주기적으로 돌릴 작업. MVP에서는 API 요청마다 가볍게 호출한다."""
    now = now_kst()
    for n in db.scalars(select(SubscriptionNotice).where(SubscriptionNotice.status.in_(ACTIVE_NOTICE))).all():
        _refresh_notice_status(n, current_version(db, n), now)
    for m in db.scalars(select(UserNoticeMatch).where(UserNoticeMatch.user_decision_state.in_(ACTIVE_DECISION))).all():
        if m.effective_deadline is not None and now > m.effective_deadline:
            m.user_decision_state = "EXPIRED"
    db.flush()


def changes_since(db: Session, notice_id: str, since_version: int | None, until_version: int) -> dict:
    """since_version 이후 바뀐 필드를 합쳐 '처음 값 → 현재 값'으로 돌려준다 (5.3 정정 배너)."""
    if since_version is None or since_version >= until_version:
        return {}
    logs = db.scalars(select(NoticeRevisionLog).where(
        NoticeRevisionLog.notice_id == notice_id, NoticeRevisionLog.prev_version >= since_version,
        NoticeRevisionLog.new_version <= until_version).order_by(NoticeRevisionLog.new_version)).all()
    merged: dict = {}
    for log in logs:
        for k, ch in log.changed_fields.items():
            if k not in merged:
                merged[k] = dict(ch)
            else:
                merged[k]["after"] = ch["after"]
    return {k: v for k, v in merged.items() if v["before"] != v["after"]}
