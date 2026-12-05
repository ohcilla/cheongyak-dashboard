"""매칭 엔진 (제안서 v2 4.1 파생값 규칙 + 4.2 판정 규칙).

DB나 웹 프레임워크에 의존하지 않는 순수 함수만 둔다.
그래서 테스트하기 쉽고, 나중에 Celery 워커에서도 그대로 쓸 수 있다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, List

# 항목별 판정
PASS = "PASS"            # 충족
FAIL = "FAIL"            # 미충족
REVIEW = "REVIEW"        # 원문 확인 필요

# 공급 유형 / 공고 판정
ELIGIBLE = "ELIGIBLE"
NEEDS_REVIEW = "NEEDS_REVIEW"
INELIGIBLE = "INELIGIBLE"

_RANK = {ELIGIBLE: 2, NEEDS_REVIEW: 1, INELIGIBLE: 0}

# 4.2: 추정값 안전 여유분. gte 규칙에서 0 <= 추정값 - 기준값 < 여유분이면 원문 확인 필요
DEFAULT_ESTIMATE_MARGIN = 3

FIELD_LABELS = {
    "age": "나이",
    "marital_status": "혼인 여부",
    "is_household_head": "세대주",
    "household_member_count": "세대원 수",
    "is_homeless": "본인 무주택",
    "is_household_homeless": "세대 전원 무주택",
    "homeless_months": "무주택 기간(개월)",
    "has_ever_owned_home": "본인 과거 주택 소유",
    "household_ever_owned_home": "세대 과거 주택 소유",
    "has_win_history_5yr": "5년 내 당첨 이력",
    "residence_region_code": "거주 지역",
    "residence_months": "거주 기간(개월)",
    "account_months": "통장 가입 기간(개월)",
    "deposit_count": "납입 횟수",
    "deposit_balance_krw": "예치금",
    "household_income_bracket_pct": "세대 소득 구간(%)",
    "personal_income_bracket_pct": "본인 소득 구간(%)",
    "income_tax_paid_years": "소득세 납부 연수",
    "asset_value_krw": "본인 총자산",
    "parent_asset_value_krw": "부모 총자산",
    "vehicle_value_krw": "자동차 가액",
    "marriage_months": "혼인 기간(개월)",
    "dependents_count": "부양가족 수",
}

# 자격 기준 입력 화면에서 쓸 수 있는 항목: 값의 종류와 허용 연산자 (화면과 검증이 같은 정의를 쓴다)
_INT_OPS = ["gte", "lte", "between", "eq"]
RULE_FIELDS = {
    "age": {"type": "int", "unit": "세", "ops": _INT_OPS},
    "marital_status": {"type": "enum", "options": [["SINGLE", "미혼"], ["MARRIED", "기혼"]], "ops": ["eq"]},
    "marriage_months": {"type": "int", "unit": "개월", "ops": _INT_OPS},
    "is_household_head": {"type": "bool", "ops": ["eq"]},
    "household_member_count": {"type": "int", "unit": "명", "ops": _INT_OPS},
    "dependents_count": {"type": "int", "unit": "명", "ops": _INT_OPS},
    "is_homeless": {"type": "bool", "ops": ["eq"]},
    "is_household_homeless": {"type": "bool", "ops": ["eq"]},
    "homeless_months": {"type": "int", "unit": "개월", "ops": _INT_OPS},
    "has_ever_owned_home": {"type": "bool", "ops": ["eq"]},
    "household_ever_owned_home": {"type": "bool", "ops": ["eq"]},
    "has_win_history_5yr": {"type": "bool", "ops": ["eq"]},
    "residence_region_code": {"type": "region", "ops": ["in"]},
    "residence_months": {"type": "int", "unit": "개월", "ops": _INT_OPS},
    "account_months": {"type": "int", "unit": "개월", "ops": _INT_OPS},
    "deposit_count": {"type": "int", "unit": "회", "ops": _INT_OPS},
    "deposit_balance_krw": {"type": "krw", "ops": ["gte", "lte"]},
    "household_income_bracket_pct": {"type": "int", "unit": "%", "ops": ["lte", "gte"]},
    "personal_income_bracket_pct": {"type": "int", "unit": "%", "ops": ["lte", "gte"]},
    "income_tax_paid_years": {"type": "int", "unit": "년", "ops": _INT_OPS},
    "asset_value_krw": {"type": "krw", "ops": ["lte", "gte"]},
    "parent_asset_value_krw": {"type": "krw", "ops": ["lte", "gte"]},
    "vehicle_value_krw": {"type": "krw", "ops": ["lte", "gte"]},
}


def _check_value(meta: dict, op: str, value) -> bool:
    t = meta["type"]
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)  # noqa: E731
    if op == "between":
        return isinstance(value, list) and len(value) == 2 and all(num(v) for v in value) and value[0] <= value[1]
    if t == "bool":
        return isinstance(value, bool)
    if t == "enum":
        return value in [o[0] for o in meta["options"]]
    if t == "region":
        return isinstance(value, list) and len(value) > 0 and all(isinstance(v, str) for v in value)
    return num(value)


def validate_categories(categories: list) -> List[str]:
    """직접 입력한 공급 유형 목록을 검사해 오류 문장 목록을 돌려준다(없으면 빈 목록)."""
    errors: List[str] = []
    if not isinstance(categories, list) or not categories:
        return ["공급 유형이 하나 이상 있어야 합니다"]
    codes = set()
    for i, c in enumerate(categories, 1):
        name = c.get("name") or f"{i}번째 공급 유형"
        code = str(c.get("code") or "").strip()
        if not code:
            errors.append(f"{name}: 코드가 비어 있습니다")
        elif code in codes:
            errors.append(f"{name}: 코드 {code}가 중복됩니다")
        codes.add(code)
        for j, r in enumerate(c.get("rules") or [], 1):
            f, op = r.get("field"), r.get("op")
            meta = RULE_FIELDS.get(f)
            label = FIELD_LABELS.get(f, f)
            if meta is None:
                errors.append(f"{name} {j}번째 조건: 지원하지 않는 항목({f})")
            elif op not in meta["ops"]:
                errors.append(f"{name} · {label}: '{op}' 연산은 쓸 수 없습니다")
            elif not _check_value(meta, op, r.get("value")):
                errors.append(f"{name} · {label}: 값이 올바르지 않습니다")
        for j, r in enumerate(c.get("priority_rules") or [], 1):
            if r.get("field") not in RULE_FIELDS:
                errors.append(f"{name} 우선공급 {j}번째: 지원하지 않는 항목")
    return errors


def months_between(start: date | None, ref: date) -> int | None:
    """start부터 ref까지 꽉 채운 개월 수. start가 ref보다 뒤면 0."""
    if start is None:
        return None
    months = (ref.year - start.year) * 12 + (ref.month - start.month)
    if ref.day < start.day:
        months -= 1
    return max(months, 0)


def full_age(birth: date | None, ref: date) -> int | None:
    if birth is None:
        return None
    years = ref.year - birth.year
    if (ref.month, ref.day) < (birth.month, birth.day):
        years -= 1
    return years


@dataclass
class Derived:
    values: dict[str, Any]
    estimated: set[str] = field(default_factory=set)


def derive_values(profile: dict[str, Any], ref: date) -> Derived:
    """프로필(저장값)과 판정 기준일로 규칙이 읽을 값 전체를 만든다 (4.1 파생값 계산 규칙)."""
    v = dict(profile)
    estimated: set[str] = set()

    v["age"] = full_age(profile.get("birth_date"), ref)
    v["account_months"] = months_between(profile.get("account_open_date"), ref)
    v["residence_months"] = months_between(profile.get("residence_start_date"), ref)
    v["homeless_months"] = months_between(profile.get("homeless_since_date"), ref)
    v["marriage_months"] = months_between(profile.get("marriage_date"), ref)

    confirmed = profile.get("deposit_count_confirmed")
    confirmed_at = profile.get("deposit_count_confirmed_at")
    if confirmed is None:
        v["deposit_count"] = None
    elif profile.get("is_auto_debit") and confirmed_at is not None:
        extra = months_between(confirmed_at, ref) or 0
        v["deposit_count"] = confirmed + extra
        if extra > 0:
            estimated.add("deposit_count")
    else:
        v["deposit_count"] = confirmed
    return Derived(values=v, estimated=estimated)


def _compare(op: str, value: Any, target: Any) -> bool:
    if op == "eq":
        return value == target
    if op == "lte":
        return value <= target
    if op == "gte":
        return value >= target
    if op == "between":
        lo, hi = target
        return lo <= value <= hi
    if op == "in":
        return value in target
    raise ValueError(f"지원하지 않는 연산자: {op}")


def evaluate_rule(rule: dict, derived: Derived, margin: int = DEFAULT_ESTIMATE_MARGIN) -> dict:
    fld, op, target = rule["field"], rule["op"], rule["value"]
    value = derived.values.get(fld)
    is_est = fld in derived.estimated
    item = {
        "field": fld,
        "label": FIELD_LABELS.get(fld, fld),
        "op": op,
        "target": target,
        "value": value,
        "is_estimated": is_est,
        "note": rule.get("note"),
    }
    if value is None:
        item["result"] = REVIEW
        item["reason"] = "프로필에 값이 없음"
        return item

    ok = _compare(op, value, target)
    if not ok:
        item["result"] = FAIL
        return item

    # 4.2 세 번째 원문 확인 조건: 추정값이 기준을 아슬아슬하게 넘는 경우
    if is_est and op == "gte" and (value - target) < margin:
        item["result"] = REVIEW
        item["reason"] = f"추정값이 기준에 가까움(여유 {margin} 미만)"
        return item

    item["result"] = PASS
    return item


def evaluate_category(category: dict, derived: Derived, margin: int = DEFAULT_ESTIMATE_MARGIN) -> dict:
    items = [evaluate_rule(r, derived, margin) for r in category.get("rules", []) if r.get("required", True)]
    for text in category.get("unparsed_conditions", []) or []:
        items.append({
            "field": None, "label": "원문 조건", "note": text, "result": REVIEW,
            "reason": "미정형 조건", "is_estimated": False, "value": None, "target": None, "op": None,
        })

    n_fail = sum(1 for i in items if i["result"] == FAIL)
    n_review = sum(1 for i in items if i["result"] == REVIEW)
    n_pass = sum(1 for i in items if i["result"] == PASS)
    if n_fail:
        status = INELIGIBLE
    elif n_review:
        status = NEEDS_REVIEW
    else:
        status = ELIGIBLE

    priority = []
    for pr in category.get("priority_rules", []) or []:
        val = derived.values.get(pr["field"])
        if val is not None and _compare(pr["op"], val, pr["value"]):
            priority.append(pr.get("label", pr["field"]))

    total = len(items)
    return {
        "code": category["code"],
        "name": category.get("name", category["code"]),
        "deadline": category.get("deadline"),
        "status": status,
        "items": items,
        "pass_count": n_pass,
        "total_count": total,
        "pass_ratio": (n_pass / total) if total else 1.0,
        "priority_badges": priority,
    }


def evaluate_notice(profile: dict[str, Any], announcement_date: date, supply_categories: dict,
                    margin: int = DEFAULT_ESTIMATE_MARGIN) -> dict:
    """공고 버전 하나를 프로필 하나로 판정한다. 반환값은 eligibility_breakdown으로 그대로 저장된다."""
    derived = derive_values(profile, announcement_date)
    cats = [evaluate_category(c, derived, margin) for c in supply_categories.get("categories", [])]

    if not cats:
        return {"status": INELIGIBLE, "categories": [], "eligible_categories": [],
                "fulfillment_score": 0.0, "representative": None, "effective_deadline": None,
                "derived": _derived_snapshot(derived)}

    status = max((c["status"] for c in cats), key=_RANK.__getitem__)
    rep = max(cats, key=lambda c: (_RANK[c["status"]], c["pass_ratio"]))
    eligible = [c for c in cats if c["status"] in (ELIGIBLE, NEEDS_REVIEW)]
    deadlines = [c["deadline"] for c in eligible if c.get("deadline")]
    return {
        "status": status,
        "categories": cats,
        "eligible_categories": [c["code"] for c in eligible],
        "representative": rep["code"],
        "fulfillment_score": round(rep["pass_ratio"] * 100, 1),
        "effective_deadline": max(deadlines, key=_parse_dt) if deadlines else None,
        "derived": _derived_snapshot(derived),
    }


def _parse_dt(s: str) -> datetime:
    return datetime.fromisoformat(s)


def _derived_snapshot(d: Derived) -> dict:
    keys = ["age", "account_months", "residence_months", "homeless_months", "deposit_count"]
    return {k: d.values.get(k) for k in keys} | {"estimated": sorted(d.estimated)}
