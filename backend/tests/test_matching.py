from datetime import date

from app import matching as M
from app.notifications import dedup_key

ANN = date(2026, 12, 1)

YOUTH = {"categories": [{
    "code": "YOUTH_SPECIAL", "deadline": "2026-12-08T17:30:00+09:00",
    "rules": [
        {"field": "age", "op": "between", "value": [19, 39]},
        {"field": "is_homeless", "op": "eq", "value": True},
        {"field": "deposit_count", "op": "gte", "value": 6},
    ],
    "priority_rules": [{"field": "income_tax_paid_years", "op": "gte", "value": 5, "label": "우선"}],
}]}


def profile(**kw):
    base = {"birth_date": date(1998, 5, 1), "is_homeless": True, "deposit_count_confirmed": 30,
            "deposit_count_confirmed_at": ANN, "is_auto_debit": False, "income_tax_paid_years": 3}
    base.update(kw)
    return base


def test_months_and_age():
    assert M.months_between(date(2026, 1, 31), date(2026, 2, 28)) == 0
    assert M.months_between(date(2026, 1, 15), date(2026, 2, 15)) == 1
    assert M.full_age(date(1987, 12, 2), date(2026, 12, 1)) == 38
    assert M.full_age(date(1987, 12, 1), date(2026, 12, 1)) == 39


def test_age_judged_on_announcement_date():
    # 공고일에 만 39세면, 이후 생일이 지나도 그 공고에서는 충족 (7.4)
    p = profile(birth_date=date(1987, 12, 2))
    r = M.evaluate_notice(p, ANN, YOUTH)
    assert r["status"] == M.ELIGIBLE


def test_eligible_scores_100():
    r = M.evaluate_notice(profile(), ANN, YOUTH)
    assert r["status"] == M.ELIGIBLE and r["fulfillment_score"] == 100.0
    assert r["effective_deadline"] == "2026-12-08T17:30:00+09:00"


def test_missing_value_needs_review():
    r = M.evaluate_notice(profile(deposit_count_confirmed=None), ANN, YOUTH)
    assert r["status"] == M.NEEDS_REVIEW
    assert r["fulfillment_score"] == round(2 / 3 * 100, 1)


def test_fail_is_ineligible():
    r = M.evaluate_notice(profile(is_homeless=False), ANN, YOUTH)
    assert r["status"] == M.INELIGIBLE and r["eligible_categories"] == []


def test_estimated_deposit_boundary_needs_review():
    # 확인 4회 + 자동이체 2개월 = 추정 6회. 기준 6회에 딱 걸림 → 원문 확인 필요 (v2 4.2)
    p = profile(deposit_count_confirmed=4, deposit_count_confirmed_at=date(2026, 10, 1), is_auto_debit=True)
    r = M.evaluate_notice(p, ANN, YOUTH)
    item = next(i for i in r["categories"][0]["items"] if i["field"] == "deposit_count")
    assert item["value"] == 6 and item["is_estimated"] and item["result"] == M.REVIEW
    assert r["status"] == M.NEEDS_REVIEW


def test_estimated_with_margin_passes_and_below_fails():
    ok = profile(deposit_count_confirmed=7, deposit_count_confirmed_at=date(2026, 10, 1), is_auto_debit=True)
    assert M.evaluate_notice(ok, ANN, YOUTH)["status"] == M.ELIGIBLE  # 추정 9회, 여유 3
    low = profile(deposit_count_confirmed=2, deposit_count_confirmed_at=date(2026, 10, 1), is_auto_debit=True)
    assert M.evaluate_notice(low, ANN, YOUTH)["status"] == M.INELIGIBLE  # 추정 4회


def test_confirmed_value_is_not_estimated():
    p = profile(deposit_count_confirmed=6)
    assert M.evaluate_notice(p, ANN, YOUTH)["status"] == M.ELIGIBLE


def test_unparsed_condition_adds_review_item():
    cats = {"categories": [dict(YOUTH["categories"][0], unparsed_conditions=["원문 참조"])]}
    r = M.evaluate_notice(profile(), ANN, cats)
    assert r["status"] == M.NEEDS_REVIEW and r["fulfillment_score"] == 75.0


def test_best_category_wins_and_deadline_is_latest_eligible():
    cats = {"categories": [
        {"code": "A", "deadline": "2026-12-05T17:30:00+09:00", "rules": [{"field": "is_homeless", "op": "eq", "value": True}]},
        {"code": "B", "deadline": "2026-12-10T17:30:00+09:00", "rules": [{"field": "is_homeless", "op": "eq", "value": False}]},
        {"code": "C", "deadline": "2026-12-07T17:30:00+09:00", "rules": [{"field": "parent_asset_value_krw", "op": "lte", "value": 1}]},
    ]}
    r = M.evaluate_notice(profile(), ANN, cats)
    assert r["status"] == M.ELIGIBLE and r["representative"] == "A"
    assert r["eligible_categories"] == ["A", "C"]
    assert r["effective_deadline"] == "2026-12-07T17:30:00+09:00"


def test_priority_badge():
    r = M.evaluate_notice(profile(income_tax_paid_years=5), ANN, YOUTH)
    assert r["categories"][0]["priority_badges"] == ["우선"]


def test_digest_dedup_key_changes_daily():
    a = dedup_key("u", "DAILY_DIGEST", "WEB_PUSH", digest_date=date(2026, 12, 1))
    b = dedup_key("u", "DAILY_DIGEST", "WEB_PUSH", digest_date=date(2026, 12, 2))
    assert a != b
    n1 = dedup_key("u", "NEW_MATCH", "WEB_PUSH", notice_id="N", notice_version=1)
    n2 = dedup_key("u", "NEW_MATCH", "WEB_PUSH", notice_id="N", notice_version=2)
    assert n1 != n2
