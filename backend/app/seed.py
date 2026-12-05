"""데모용 시드 데이터.

모든 공고는 실제 공고가 아닌 '[샘플]' 가상 공고다. 단지명·세대수·분양가·자격 기준은 시연용 예시이며,
주변 시설 좌표는 대략적인 위치다. 날짜는 실행일 기준 상대값이라 언제 실행해도 접수 중인 공고가 보인다.

실제 데이터로 바꿀 때는 이 파일 대신 청약홈 API 수집기(collectors/)가 ingest_notice()를 호출하면 된다.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from sqlalchemy.orm import Session

from .clock import today_kst
from .services import ingest_notice

SEOUL_METRO = ["11", "28", "41"]  # 서울, 인천, 경기


def _dt(d: date, hh: int, mm: int = 0) -> str:
    return datetime.combine(d, time(hh, mm)).isoformat() + "+09:00"


def _apply(label: str, code: str, d: date) -> dict:
    return {"kind": "APPLY", "category": code, "label": label, "start": _dt(d, 9), "end": _dt(d, 17, 30)}


def _timeline(ann: date, applies: list[dict], announce_offset: int) -> dict:
    last_apply = max(date.fromisoformat(a["start"][:10]) for a in applies)
    winner = last_apply + timedelta(days=announce_offset)
    return {"steps": [
        {"kind": "ANNOUNCE", "label": "모집공고", "start": _dt(ann, 9)},
        *applies,
        {"kind": "WINNER", "label": "당첨자 발표", "start": _dt(winner, 10)},
        {"kind": "DOCS", "label": "서류 접수", "start": _dt(winner + timedelta(days=4), 9),
         "end": _dt(winner + timedelta(days=6), 17, 30)},
        {"kind": "CONTRACT", "label": "계약", "start": _dt(winner + timedelta(days=20), 9),
         "end": _dt(winner + timedelta(days=22), 17, 30)},
    ]}


def _youth_rules(extra: list[dict] | None = None) -> list[dict]:
    return [
        {"field": "age", "op": "between", "value": [19, 39], "required": True, "note": "만 19세 이상 만 39세 이하"},
        {"field": "marital_status", "op": "eq", "value": "SINGLE", "required": True, "note": "혼인 중이 아닐 것"},
        {"field": "is_homeless", "op": "eq", "value": True, "required": True, "note": "본인 무주택"},
        {"field": "has_ever_owned_home", "op": "eq", "value": False, "required": True, "note": "과거 주택 소유 사실 없음"},
        {"field": "residence_region_code", "op": "in", "value": SEOUL_METRO, "required": True, "note": "수도권 거주"},
        {"field": "account_months", "op": "gte", "value": 6, "required": True, "note": "통장 가입 6개월 경과"},
        {"field": "deposit_count", "op": "gte", "value": 6, "required": True, "note": "월납입금 6회 이상"},
        {"field": "personal_income_bracket_pct", "op": "lte", "value": 140, "required": True,
         "note": "본인 월평균소득 140% 이하"},
        {"field": "asset_value_krw", "op": "lte", "value": 270_000_000, "required": True, "note": "본인 총자산 2.7억 이하"},
        {"field": "parent_asset_value_krw", "op": "lte", "value": 1_011_000_000, "required": True,
         "note": "부모 총자산 10.11억 이하"},
        *(extra or []),
    ]


def build_seed_notices(today: date) -> list[tuple[dict, list[dict]]]:
    out: list[tuple[dict, list[dict]]] = []

    # 1) 공공분양 — 청년 특공 + 일반 1순위 (페르소나: 적격)
    ann = today - timedelta(days=3)
    d1, d2 = today + timedelta(days=4), today + timedelta(days=6)
    applies = [_apply("청년 특별공급 접수", "YOUTH_SPECIAL", d1), _apply("일반공급 1순위 접수", "GENERAL_FIRST_RANK", d2)]
    out.append(({
        "notice_id": "SAMPLE-2026-0001", "source_type": "APPLYHOME_API", "source_url": "https://www.applyhome.co.kr",
        "title": "[샘플] 마곡 리버뷰 공공분양(나눔형)", "housing_type": "PUBLIC_SALE", "announcement_date": ann,
        "supply_categories": {"categories": [
            {"code": "YOUTH_SPECIAL", "name": "청년 특별공급", "deadline": _dt(d1, 17, 30),
             "rules": _youth_rules(),
             "priority_rules": [{"field": "income_tax_paid_years", "op": "gte", "value": 5,
                                 "label": "소득세 5년 이상 납부자 우선 물량"}],
             "unparsed_conditions": []},
            {"code": "GENERAL_FIRST_RANK", "name": "일반공급 1순위", "deadline": _dt(d2, 17, 30),
             "rules": [
                 {"field": "is_household_head", "op": "eq", "value": True, "required": True, "note": "세대주"},
                 {"field": "is_household_homeless", "op": "eq", "value": True, "required": True, "note": "세대 전원 무주택"},
                 {"field": "has_win_history_5yr", "op": "eq", "value": False, "required": True, "note": "5년 내 당첨 이력 없음"},
                 {"field": "residence_region_code", "op": "in", "value": SEOUL_METRO, "required": True, "note": "수도권 거주"},
                 {"field": "account_months", "op": "gte", "value": 24, "required": True, "note": "통장 가입 24개월"},
                 {"field": "deposit_count", "op": "gte", "value": 24, "required": True, "note": "납입 24회 이상"},
             ], "unparsed_conditions": []},
        ]},
        "price_summary": {"items": [{"area": "49㎡", "min": 31_000, "max": 33_500}, {"area": "59㎡", "min": 36_800, "max": 39_900}],
                          "unit": "만원"},
        "total_units": 420, "address": "서울특별시 강서구 마곡동 일원(샘플)", "lat": 37.5617, "lng": 126.8290,
        "schedule_timeline": _timeline(ann, applies, 7),
        "application_deadline": _dt(d2, 17, 30),
    }, [
        {"category": "SUBWAY", "name": "마곡나루역(9호선·공항철도)", "lat": 37.5667, "lng": 126.8273, "walking_minutes": 7, "distance_meters": 560, "is_promoted_highlight": True},
        {"category": "SUBWAY", "name": "마곡역(5호선)", "lat": 37.5601, "lng": 126.8255, "walking_minutes": 5, "distance_meters": 380, "is_promoted_highlight": False},
        {"category": "PARK", "name": "서울식물원", "lat": 37.5694, "lng": 126.8350, "walking_minutes": 12, "distance_meters": 950, "is_promoted_highlight": True},
        {"category": "HOSPITAL", "name": "이대서울병원", "lat": 37.5570, "lng": 126.8365, "walking_minutes": 11, "distance_meters": 860, "is_promoted_highlight": False},
        {"category": "SCHOOL", "name": "인근 초등학교(샘플)", "lat": 37.5640, "lng": 126.8320, "walking_minutes": 6, "distance_meters": 450, "is_promoted_highlight": False},
        {"category": "COMMERCIAL", "name": "마곡 중심상업지구", "lat": 37.5603, "lng": 126.8340, "walking_minutes": 8, "distance_meters": 600, "is_promoted_highlight": False},
    ]))

    # 2) 청년안심주택 — 미정형 조건이 있어 '원문 확인 필요'
    ann = today - timedelta(days=2)
    d1 = today + timedelta(days=9)
    applies = [_apply("청년 일반공급 접수", "YOUTH_RENTAL", d1)]
    out.append(({
        "notice_id": "SAMPLE-2026-0002", "source_type": "SH_COLLECTOR", "source_url": "https://www.i-sh.co.kr",
        "title": "[샘플] 영등포 청년안심주택 입주자 모집", "housing_type": "PUBLIC_RENTAL", "announcement_date": ann,
        "supply_categories": {"categories": [
            {"code": "YOUTH_RENTAL", "name": "청년 일반공급", "deadline": _dt(d1, 17, 30),
             "rules": [
                 {"field": "age", "op": "between", "value": [19, 39], "required": True, "note": "만 19~39세"},
                 {"field": "is_homeless", "op": "eq", "value": True, "required": True, "note": "본인 무주택"},
                 {"field": "residence_region_code", "op": "in", "value": ["11"], "required": True, "note": "서울 거주"},
                 {"field": "personal_income_bracket_pct", "op": "lte", "value": 120, "required": True, "note": "본인 소득 120% 이하"},
                 {"field": "asset_value_krw", "op": "lte", "value": 254_000_000, "required": True, "note": "총자산 2.54억 이하"},
             ],
             "unparsed_conditions": ["자동차 기준가액 산정 방식은 공고문 원문 참조"]},
        ]},
        "price_summary": {"items": [{"area": "전용 17㎡", "min": 3_000, "max": 4_500}], "unit": "만원(임대보증금)"},
        "total_units": 180, "address": "서울특별시 영등포구 당산동 일원(샘플)", "lat": 37.5340, "lng": 126.9010,
        "schedule_timeline": _timeline(ann, applies, 21),
        "application_deadline": _dt(d1, 17, 30),
    }, [
        {"category": "SUBWAY", "name": "당산역(2·9호선)", "lat": 37.5343, "lng": 126.9025, "walking_minutes": 3, "distance_meters": 200, "is_promoted_highlight": True},
        {"category": "PARK", "name": "한강공원 양화지구", "lat": 37.5385, "lng": 126.8990, "walking_minutes": 9, "distance_meters": 700, "is_promoted_highlight": True},
        {"category": "COMMERCIAL", "name": "영등포 상권", "lat": 37.5250, "lng": 126.9050, "walking_minutes": 13, "distance_meters": 1000, "is_promoted_highlight": False},
    ]))

    # 3) 민영 일반공급 (페르소나: 적격)
    ann = today - timedelta(days=1)
    d1 = today + timedelta(days=12)
    applies = [_apply("일반공급 1순위 접수", "GENERAL_FIRST_RANK", d1)]
    out.append(({
        "notice_id": "SAMPLE-2026-0003", "source_type": "APPLYHOME_API", "source_url": "https://www.applyhome.co.kr",
        "title": "[샘플] 송파 그린파크 민영 아파트", "housing_type": "PRIVATE_SALE", "announcement_date": ann,
        "supply_categories": {"categories": [
            {"code": "GENERAL_FIRST_RANK", "name": "일반공급 1순위(85㎡ 이하)", "deadline": _dt(d1, 17, 30),
             "rules": [
                 {"field": "is_household_head", "op": "eq", "value": True, "required": True, "note": "세대주"},
                 {"field": "has_win_history_5yr", "op": "eq", "value": False, "required": True, "note": "5년 내 당첨 이력 없음"},
                 {"field": "residence_region_code", "op": "in", "value": SEOUL_METRO, "required": True, "note": "수도권 거주"},
                 {"field": "account_months", "op": "gte", "value": 24, "required": True, "note": "통장 가입 24개월"},
                 {"field": "deposit_balance_krw", "op": "gte", "value": 3_000_000, "required": True, "note": "예치금 300만 원 이상"},
             ], "unparsed_conditions": []},
        ]},
        "price_summary": {"items": [{"area": "59㎡", "min": 98_000, "max": 105_000}, {"area": "84㎡", "min": 128_000, "max": 139_000}],
                          "unit": "만원"},
        "total_units": 312, "address": "서울특별시 송파구 일원(샘플)", "lat": 37.5045, "lng": 127.1140,
        "schedule_timeline": _timeline(ann, applies, 8),
        "application_deadline": _dt(d1, 17, 30),
    }, [
        {"category": "SUBWAY", "name": "인근 지하철역(샘플)", "lat": 37.5020, "lng": 127.1120, "walking_minutes": 6, "distance_meters": 480, "is_promoted_highlight": True},
        {"category": "PARK", "name": "근린공원(샘플)", "lat": 37.5070, "lng": 127.1180, "walking_minutes": 5, "distance_meters": 400, "is_promoted_highlight": True},
        {"category": "SCHOOL", "name": "인근 중학교(샘플)", "lat": 37.5060, "lng": 127.1105, "walking_minutes": 7, "distance_meters": 520, "is_promoted_highlight": False},
        {"category": "COMMERCIAL", "name": "대형마트(샘플)", "lat": 37.5010, "lng": 127.1170, "walking_minutes": 10, "distance_meters": 780, "is_promoted_highlight": False},
    ]))

    # 4) 신혼부부·생애최초 특공만 있는 공고 (페르소나: 부적격 → 리스트에 안 보여야 함)
    ann = today - timedelta(days=4)
    d1 = today + timedelta(days=5)
    applies = [_apply("신혼부부 특별공급 접수", "NEWLYWED_SPECIAL", d1), _apply("생애최초 특별공급 접수", "FIRST_LIFE_SPECIAL", d1)]
    out.append(({
        "notice_id": "SAMPLE-2026-0004", "source_type": "LH_COLLECTOR", "source_url": "https://apply.lh.or.kr",
        "title": "[샘플] 검단 호수공원 공공분양(신혼·생애최초)", "housing_type": "PUBLIC_SALE", "announcement_date": ann,
        "supply_categories": {"categories": [
            {"code": "NEWLYWED_SPECIAL", "name": "신혼부부 특별공급", "deadline": _dt(d1, 17, 30),
             "rules": [
                 {"field": "marital_status", "op": "eq", "value": "MARRIED", "required": True, "note": "혼인 중"},
                 {"field": "marriage_months", "op": "lte", "value": 84, "required": True, "note": "혼인 7년 이내"},
                 {"field": "is_household_homeless", "op": "eq", "value": True, "required": True, "note": "세대 전원 무주택"},
             ], "unparsed_conditions": []},
            {"code": "FIRST_LIFE_SPECIAL", "name": "생애최초 특별공급", "deadline": _dt(d1, 17, 30),
             "rules": [
                 {"field": "household_ever_owned_home", "op": "eq", "value": False, "required": True, "note": "세대 전원 주택 소유 이력 없음"},
                 {"field": "income_tax_paid_years", "op": "gte", "value": 5, "required": True, "note": "소득세 5년 이상 납부"},
                 {"field": "household_income_bracket_pct", "op": "lte", "value": 130, "required": True, "note": "세대 소득 130% 이하"},
             ], "unparsed_conditions": []},
        ]},
        "price_summary": {"items": [{"area": "59㎡", "min": 28_000, "max": 30_500}], "unit": "만원"},
        "total_units": 650, "address": "인천광역시 서구 검단 일원(샘플)", "lat": 37.5950, "lng": 126.6650,
        "schedule_timeline": _timeline(ann, applies, 7),
        "application_deadline": _dt(d1, 17, 30),
    }, []))
    return out


DEMO_PERSONA = {
    # 제안서 2.2 페르소나: 만 28세, 서울 2년 이상 거주, 통장 36개월 이상
    "years_old": 28,
    "marital_status": "SINGLE",
    "is_household_head": True,
    "household_member_count": 1,
    "dependents_count": 0,
    "is_homeless": True,
    "is_household_homeless": True,
    "has_ever_owned_home": False,
    "household_ever_owned_home": False,
    "has_win_history_5yr": False,
    "residence_region_code": "11",
    "is_auto_debit": True,
    "deposit_balance_krw": 3_000_000,
    "household_income_bracket_pct": 120,
    "personal_income_bracket_pct": 120,
    "income_tax_paid_years": 3,
    "asset_value_krw": 150_000_000,
    "parent_asset_value_krw": 600_000_000,
    "vehicle_value_krw": 0,
}


def _years_ago(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year - years)
    except ValueError:  # 2월 29일
        return d.replace(year=d.year - years, day=28)


def demo_persona_profile(today: date) -> dict:
    p = dict(DEMO_PERSONA)
    p.pop("years_old")
    p.update({
        "birth_date": _years_ago(today, 28) - timedelta(days=100),
        "homeless_since_date": None,
        "residence_start_date": _years_ago(today, 3),
        "account_open_date": _years_ago(today, 3) - timedelta(days=40),
        "deposit_count_confirmed": 36,
        "deposit_count_confirmed_at": today - timedelta(days=45),
        "deposit_balance_confirmed_at": today - timedelta(days=45),
    })
    return p


def seed(db: Session) -> int:
    n = 0
    for data, pois in build_seed_notices(today_kst()):
        r = ingest_notice(db, data, pois=pois)
        n += r.kind == "NEW"
    db.commit()
    return n
