"""세부 자격 기준 직접 입력 테스트."""
import os
import tempfile

import pytest

if "DATABASE_URL" not in os.environ:
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/rules.db"

from fastapi.testclient import TestClient  # noqa: E402

from app import matching  # noqa: E402
from app.main import app  # noqa: E402

YD = "SAMPLE-2026-0002"  # 영등포 청년안심주택: 미정형 조건 때문에 '원문 확인 필요'


@pytest.fixture()
def c():
    with TestClient(app) as client:
        client.post("/api/demo/reset?samples=true")
        client.post("/api/onboarding", json=client.get("/api/demo-persona").json())
        yield client


def yd_match(c):
    return next((i for i in c.get("/api/matches").json()["items"] if i["notice_id"] == YD), None)


def rules_without_unparsed(c, **rule_override):
    cat = dict(c.get(f"/api/admin/notices/{YD}/rules").json()["api_categories"][0])
    cat["base_code"] = cat["code"]
    cat["unparsed_conditions"] = []  # 공고문에서 확인해 미정형 조건을 해소했다고 가정
    cat.pop("deadline", None)
    if rule_override:
        cat["rules"] = [dict(r, **rule_override.get(r["field"], {})) for r in cat["rules"]]
    return {"categories": [cat], "note": "공고문 5쪽 확인"}


def test_validation_messages():
    errs = matching.validate_categories([{"code": "A", "name": "A", "rules": [
        {"field": "age", "op": "between", "value": [39, 19]},
        {"field": "is_homeless", "op": "gte", "value": True},
        {"field": "nope", "op": "eq", "value": 1}]}])
    assert len(errs) == 3
    assert matching.validate_categories([]) == ["공급 유형이 하나 이상 있어야 합니다"]


def test_resolving_unparsed_makes_eligible(c):
    assert yd_match(c)["eligibility_status"] == "NEEDS_REVIEW"
    r = c.put(f"/api/admin/notices/{YD}/rules", json=rules_without_unparsed(c)).json()
    assert r["my_status"] == "ELIGIBLE" and r["my_score"] == 100.0
    assert yd_match(c)["eligibility_status"] == "ELIGIBLE"
    d = c.get(f"/api/matches/{yd_match(c)['match_id']}").json()
    assert d["rules_override"]["note"] == "공고문 5쪽 확인"
    assert d["evaluation"]["rules_source"] == "MANUAL"
    assert d["notice"]["has_unparsed_conditions"] is False
    # 마감은 API 쪽 공급 유형을 따른다
    assert d["evaluation"]["effective_deadline"] == c.get(f"/api/admin/notices/{YD}/rules").json()["api_categories"][0]["deadline"]


def test_stricter_rule_makes_ineligible_and_notifies(c):
    body = rules_without_unparsed(c, personal_income_bracket_pct={"value": 100})  # 페르소나는 120%
    r = c.put(f"/api/admin/notices/{YD}/rules", json=body).json()
    assert r["my_status"] == "INELIGIBLE" and r["summary"]["no_longer_eligible"] == 1
    assert yd_match(c) is None
    assert "INELIGIBLE_CHANGE" in [n["event_type"] for n in c.get("/api/notifications").json()]

    # 직접 입력을 지우면 API 값으로 돌아간다
    r2 = c.delete(f"/api/admin/notices/{YD}/rules").json()
    assert r2["my_status"] == "NEEDS_REVIEW" and yd_match(c) is not None


def test_override_survives_api_correction(c):
    c.put(f"/api/admin/notices/{YD}/rules", json=rules_without_unparsed(c))
    c.post(f"/api/demo/notices/{YD}/correct", json={"kind": "deadline"})  # API 쪽 정정(마감 연기)
    rules = c.get(f"/api/admin/notices/{YD}/rules").json()
    assert rules["override"] is not None
    assert rules["effective"][0]["deadline"] == rules["api_categories"][0]["deadline"]  # 연기된 마감을 따라감
    assert yd_match(c)["eligibility_status"] == "ELIGIBLE"


def test_invalid_rules_rejected(c):
    body = rules_without_unparsed(c)
    body["categories"][0]["rules"].append({"field": "age", "op": "in", "value": [1]})
    r = c.put(f"/api/admin/notices/{YD}/rules", json=body)
    assert r.status_code == 422 and "연산" in r.json()["detail"]


def test_admin_list_and_fields(c):
    lst = c.get("/api/admin/notices").json()
    assert any(n["notice_id"] == YD and n["unparsed_count"] == 1 for n in lst)
    fields = {f["field"]: f for f in c.get("/api/admin/rule-fields").json()}
    assert fields["residence_region_code"]["type"] == "region" and fields["age"]["label"] == "나이"


def test_sample_sources_not_marked_stale(c):
    assert all(not s["source_type"].startswith("SH") for s in c.get("/api/sources").json())
