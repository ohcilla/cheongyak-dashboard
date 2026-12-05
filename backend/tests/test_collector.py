"""청약홈 수집기 테스트. 실제 API 대신 httpx.MockTransport로 응답을 흉내 낸다."""
import json
import os
import tempfile
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

if "DATABASE_URL" not in os.environ:
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/collector.db"

from app.clock import today_kst  # noqa: E402
from app.collectors import applyhome as A  # noqa: E402

T = today_kst()


def d(days):
    return (T + timedelta(days=days)).isoformat()


def detail(**over):
    base = {
        "HOUSE_MANAGE_NO": "2026000123", "PBLANC_NO": "2026000123", "HOUSE_NM": "테스트 센트럴 아파트",
        "HSSPLY_ADRES": "서울특별시 강서구 마곡동 123 일원", "SUBSCRPT_AREA_CODE_NM": "서울",
        "HOUSE_DTL_SECD_NM": "민영", "TOT_SUPLY_HSHLDCO": 500, "RCRIT_PBLANC_DE": d(-3),
        "SPSPLY_RCEPT_BGNDE": d(3), "SPSPLY_RCEPT_ENDDE": d(3),
        "GNRL_RNK1_CRSPAREA_RCEPT_PD": d(4), "GNRL_RNK1_ETC_AREA_RCPTDE_PD": f"{d(4)} ~ {d(4)}",
        "GNRL_RNK2_CRSPAREA_RCEPT_PD": d(5),
        "PRZWNER_PRESNATN_DE": d(11), "CNTRCT_CNCLS_BGNDE": d(25), "CNTRCT_CNCLS_ENDDE": d(27),
        "HMPG_ADRES": "http://example.com",
    }
    base.update(over)
    return base


MODELS = [
    {"HOUSE_TY": "084.9800A", "SUPLY_AR": "112.3", "LTTOT_TOP_AMOUNT": "98,500", "SUPLY_HSHLDCO": 100,
     "NWWDS_HSHLDCO": 20, "LFE_FRST_HSHLDCO": 10, "ETC_HSHLDCO": 0},
    {"HOUSE_TY": "059.9900B", "SUPLY_AR": "80.1", "LTTOT_TOP_AMOUNT": "72000", "SUPLY_HSHLDCO": 80,
     "NWWDS_HSHLDCO": 15, "LFE_FRST_HSHLDCO": 8},
]


def test_parsers():
    assert [x.isoformat() for x in A.dates_in("2026-12-08 ~ 2026-12-09")] == ["2026-12-08", "2026-12-09"]
    assert A.dates_in("20261208")[0].isoformat() == "2026-12-08"
    assert A.dates_in(None) == [] and A.dates_in("") == []
    assert A.area_label("084.9800A", None) == "84A㎡"
    assert A.to_int("98,500") == 98500
    assert A._address_candidates("서울특별시 강서구 마곡동 123 일원 (3블록)")[0] == "서울특별시 강서구 마곡동 123"


def test_to_notice_mapping():
    n = A.to_notice(detail(), MODELS, T)
    cats = {c["code"]: c for c in n["supply_categories"]["categories"]}
    assert set(cats) == {"SPECIAL", "GENERAL"}
    assert cats["SPECIAL"]["deadline"] == f"{d(3)}T17:30:00+09:00"
    assert cats["GENERAL"]["deadline"] == f"{d(5)}T17:30:00+09:00"
    assert "신혼부부 35세대" in cats["SPECIAL"]["unparsed_conditions"][0]
    # 서울 공고 → 수도권 거주 규칙
    assert {"field": "residence_region_code", "op": "in", "value": ["11", "28", "41"]}.items() <= cats["GENERAL"]["rules"][1].items()
    assert n["housing_type"] == "PRIVATE_SALE"
    assert [i["area"] for i in n["price_summary"]["items"]] == ["59B㎡", "84A㎡"]
    labels = [s["label"] for s in n["schedule_timeline"]["steps"]]
    assert labels[:4] == ["모집공고", "특별공급 접수", "1순위 접수 (해당지역·기타지역)", "2순위 해당지역 접수"] and "계약" in labels


def test_closed_or_broken_notice_skipped():
    past = detail(SPSPLY_RCEPT_BGNDE=d(-10), SPSPLY_RCEPT_ENDDE=d(-10), GNRL_RNK1_CRSPAREA_RCEPT_PD=d(-9),
                  GNRL_RNK1_ETC_AREA_RCPTDE_PD=d(-9), GNRL_RNK2_CRSPAREA_RCEPT_PD=d(-8))
    assert A.to_notice(past, [], T) is None
    assert A.to_notice(detail(RCRIT_PBLANC_DE=None), [], T) is None


def test_non_metro_region_rule():
    n = A.to_notice(detail(SUBSCRPT_AREA_CODE_NM="부산"), [], T)
    rule = n["supply_categories"]["categories"][0]["rules"][1]
    assert rule["value"] == ["26"]


def test_encoding_key_is_unquoted():
    c = A.ApplyhomeClient("abc%2Bdef%3D%3D", http=httpx.Client())
    assert c.service_key == "abc+def=="


# ---------- 전체 흐름 (가짜 API) ----------

def fake_apis(details, models=MODELS, status=200, address_type="REGION_ADDR", keyword_docs=None):
    keyword_docs = keyword_docs or {}
    def handler(req: httpx.Request):
        url = str(req.url)
        if "getAPTLttotPblancDetail" in url:
            if status != 200:
                return httpx.Response(status, text='{"code":-4,"msg":"등록되지 않은 인증키"}')
            return httpx.Response(200, json={"page": 1, "perPage": 100, "currentCount": len(details),
                                             "matchCount": len(details), "totalCount": len(details), "data": details})
        if "getAPTLttotPblancMdl" in url:
            return httpx.Response(200, json={"matchCount": len(models), "data": models})
        q = parse_qs(urlparse(url).query)
        if "search/address" in url:
            return httpx.Response(200, json={"documents": [{"x": "126.83", "y": "37.56", "address_type": address_type}]})
        if "search/category" in url:
            code = q["category_group_code"][0]
            return httpx.Response(200, json={"documents": [
                {"place_name": f"{code} 시설", "x": "126.831", "y": "37.561", "distance": "350"}]})
        if "search/keyword" in url:
            if q["query"][0] == "공원":
                return httpx.Response(200, json={"documents": [
                    {"place_name": "근린공원", "x": "126.829", "y": "37.559", "distance": "500"}]})
            return httpx.Response(200, json={"documents": keyword_docs.get(q["query"][0], [])})
        return httpx.Response(404)
    t = httpx.MockTransport(handler)
    return A.ApplyhomeClient("KEY", http=httpx.Client(transport=t)), A.KakaoLocal("REST", http=httpx.Client(transport=t))


@pytest.fixture()
def db():
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db import SessionLocal
    with TestClient(app) as c:
        c.post("/api/demo/reset?samples=false")
        persona = c.get("/api/demo-persona").json()
        c.post("/api/onboarding", json=persona)
        with SessionLocal() as s:
            yield s, c


def test_collect_end_to_end(db):
    s, c = db
    client, kakao = fake_apis([detail()])
    r = A.collect(s, client=client, kakao=kakao)
    assert (r.fetched, r.new, r.geocoded) == (1, 1, 1)

    items = c.get("/api/matches").json()["items"]
    assert len(items) == 1 and items[0]["eligibility_status"] == "NEEDS_REVIEW"  # 세부 기준은 원문 확인
    det = c.get(f"/api/matches/{items[0]['match_id']}").json()
    assert det["notice"]["lat"] == 37.56 and len(det["pois"]) == 5
    assert any(p["is_promoted_highlight"] for p in det["pois"] if p["category"] == "SUBWAY")

    # 같은 내용으로 다시 수집 → 정정으로 오인하지 않음
    r2 = A.collect(s, client=client, kakao=kakao)
    assert (r2.new, r2.corrected, r2.unchanged) == (0, 0, 1)

    # 접수일이 바뀌면 정정으로 감지
    client3, _ = fake_apis([detail(GNRL_RNK2_CRSPAREA_RCEPT_PD=d(6))])
    r3 = A.collect(s, client=client3, kakao=kakao)
    assert r3.corrected == 1
    events = [n["event_type"] for n in c.get("/api/notifications").json()]
    assert "CORRECTION" in events


def test_collect_without_kakao_uses_region_center(db):
    s, c = db
    client, _ = fake_apis([detail(SUBSCRPT_AREA_CODE_NM="경기")])
    r = A.collect(s, client=client, kakao=None)
    assert r.approx_location == 1
    det = c.get(f"/api/matches/{c.get('/api/matches').json()['items'][0]['match_id']}").json()
    assert (det["notice"]["lat"], det["notice"]["lng"]) == A.REGION_CENTER["41"]
    assert "정확한 위치 미확인" in det["notice"]["address"]


def test_relocate_after_rest_key_added(db):
    s, c = db
    client, kakao = fake_apis([detail()])
    A.collect(s, client=client, kakao=None)  # 키 없이: 시·도 대표 위치
    r = A.collect(s, client=client, kakao=kakao)  # 키 생긴 뒤 다시 가져오기
    assert (r.relocated, r.corrected, r.unchanged) == (1, 0, 1)  # 정정으로 오인하지 않음
    det = c.get(f"/api/matches/{c.get('/api/matches').json()['items'][0]['match_id']}").json()
    assert det["notice"]["lat"] == 37.56 and "미확인" not in det["notice"]["address"] and len(det["pois"]) == 5
    assert "CORRECTION" not in [n["event_type"] for n in c.get("/api/notifications").json()]
    r2 = A.collect(s, client=client, kakao=kakao)
    assert (r2.relocated, r2.unchanged) == (0, 1)


def test_place_keywords():
    assert A.place_keywords("병점복합타운 주복1블록 공공분양", "경기도 화성시 병점구 병점동, 진안동 일원 병점복합타운 내 주복1블록") == \
        ["병점복합타운 주복1블록", "병점복합타운"]
    assert "5-1생활권" in A.place_keywords("세종 L7", "세종특별자치시 합강동 산74-1번지 일원(행정중심복합도시 5-1생활권 L7BL)")


def test_region_level_address_uses_place_search(db):
    s, c = db
    # 주소가 동 단위까지만 맞음(REGION) → 단지명 검색, 견본주택은 건너뜀
    docs = {"테스트 센트럴": [
        {"place_name": "테스트 센트럴 견본주택", "x": "127.5", "y": "37.0", "category_name": "부동산 > 견본주택"},
        {"place_name": "테스트 센트럴 아파트 공사현장", "x": "126.84", "y": "37.57"}]}
    client, kakao = fake_apis([detail(HOUSE_NM="테스트 센트럴 공공분양주택")], address_type="REGION", keyword_docs=docs)
    r = A.collect(s, client=client, kakao=kakao)
    assert (r.geocoded, r.approx_location) == (1, 0)
    det = c.get(f"/api/matches/{c.get('/api/matches').json()['items'][0]['match_id']}").json()
    assert (det["notice"]["lat"], det["notice"]["lng"]) == (37.57, 126.84)


def test_region_level_without_place_marks_address(db):
    s, c = db
    client, kakao = fake_apis([detail()], address_type="REGION")
    r = A.collect(s, client=client, kakao=kakao)
    assert r.approx_location == 1
    det = c.get(f"/api/matches/{c.get('/api/matches').json()['items'][0]['match_id']}").json()
    assert det["notice"]["address"].endswith(A.REGION_MARK) and len(det["pois"]) == 5  # 동 중심이라도 주변 시설은 계산


def test_relocate_all_fixes_saved_notice(db):
    s, c = db
    client, kakao_region = fake_apis([detail()], address_type="REGION")
    A.collect(s, client=client, kakao=kakao_region)  # 동 중심 대략 위치로 저장됨
    _, kakao_exact = fake_apis([], address_type="REGION_ADDR")
    r = A.relocate_all(s, kakao=kakao_exact)
    assert r.relocated == 1
    det = c.get(f"/api/matches/{c.get('/api/matches').json()['items'][0]['match_id']}").json()
    assert not det["notice"]["address"].endswith(A.REGION_MARK)
    assert A.relocate_all(s, kakao=kakao_exact).relocated == 0  # 바뀐 게 없으면 다시 고치지 않음
    assert A.collect(s, client=client, kakao=kakao_exact).corrected == 0  # 정정으로 오인하지 않음


def test_bad_key_raises(db):
    s, _ = db
    client, _ = fake_apis([], status=401)
    with pytest.raises(A.CollectorError, match="인증키"):
        A.collect(s, client=client, kakao=None)


# ---------- 실제 응답 형식 (2026-12-05 dry-run에서 받은 의정부법조타운 S1 공고, 날짜만 상대값으로) ----------

REAL_DETAIL = {
    "HOUSE_MANAGE_NO": "2026000621", "PBLANC_NO": "2026000621", "HOUSE_NM": "의정부법조타운지구 S1블록 공공분양주택",
    "HSSPLY_ADRES": "경기도 의정부시 고산동 698번지 일원 의정부법조타운 공공주택지구 내 S1블록",
    "SUBSCRPT_AREA_CODE": "410", "SUBSCRPT_AREA_CODE_NM": "경기", "HOUSE_DTL_SECD_NM": "국민", "TOT_SUPLY_HSHLDCO": 354,
    "RCRIT_PBLANC_DE": d(-1), "RCEPT_BGNDE": d(10), "RCEPT_ENDDE": d(13),
    "SPSPLY_RCEPT_BGNDE": None, "SPSPLY_RCEPT_ENDDE": None,
    "GNRL_RNK1_CRSPAREA_RCPTDE": d(10), "GNRL_RNK1_CRSPAREA_ENDDE": d(11),
    "GNRL_RNK1_ETC_AREA_RCPTDE": d(10), "GNRL_RNK1_ETC_AREA_ENDDE": d(11),
    "GNRL_RNK1_ETC_GG_RCPTDE": None, "GNRL_RNK1_ETC_GG_ENDDE": None,
    "GNRL_RNK2_CRSPAREA_RCPTDE": d(12), "GNRL_RNK2_CRSPAREA_ENDDE": d(13),
    "GNRL_RNK2_ETC_AREA_RCPTDE": d(12), "GNRL_RNK2_ETC_AREA_ENDDE": d(13),
    "PRZWNER_PRESNATN_DE": d(32), "CNTRCT_CNCLS_BGNDE": d(110), "CNTRCT_CNCLS_ENDDE": d(116),
    "PBLANC_URL": "https://www.applyhome.co.kr/ai/aia/selectAPTLttotPblancDetail.do?houseManageNo=2026000621&pblancNo=2026000621",
}
REAL_MODEL = {"HOUSE_TY": "059.0000A", "LTTOT_TOP_AMOUNT": "44807", "SPSPLY_HSHLDCO": 144, "SUPLY_HSHLDCO": 49,
              "NWWDS_HSHLDCO": 19, "NWBB_HSHLDCO": 38, "LFE_FRST_HSHLDCO": 29, "MNYCH_HSHLDCO": 19,
              "OLD_PARNTS_SUPORT_HSHLDCO": 6, "INSTT_RECOMEND_HSHLDCO": 29, "ETC_HSHLDCO": 4, "YGMN_HSHLDCO": 0}


def test_real_response_shape():
    n = A.to_notice(REAL_DETAIL, [REAL_MODEL], T)
    cats = {c["code"]: c for c in n["supply_categories"]["categories"]}
    # 특별공급 접수일이 비어 있어도 특별공급 세대가 있으면 항목을 만든다
    assert cats["SPECIAL"]["name"] == "특별공급 144세대"
    assert cats["SPECIAL"]["deadline"] == f"{d(13)}T17:30:00+09:00"
    assert "신생아 38세대" in cats["SPECIAL"]["unparsed_conditions"][0]
    assert "청년" not in cats["SPECIAL"]["unparsed_conditions"][0]  # 0세대는 표시하지 않음
    assert n["housing_type"] == "PUBLIC_SALE" and n["source_url"].startswith("https://www.applyhome.co.kr")
    labels = [s["label"] for s in n["schedule_timeline"]["steps"]]
    assert labels == ["모집공고", "1순위 접수 (해당지역·기타지역)", "2순위 접수 (해당지역·기타지역)", "당첨자 발표", "계약"]
