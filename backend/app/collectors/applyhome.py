"""청약홈 분양정보 수집기 (공공데이터포털 '한국부동산원_청약홈 분양정보 조회 서비스').

흐름: APT 분양 상세 조회 → 주택형별 분양가 조회 → 우리 공고 형식으로 변환 → (선택) 카카오 로컬 API로
좌표·주변 시설 계산 → services.ingest_notice() 저장. 신규·정정 감지와 재매칭은 ingest_notice가 맡는다.

자격 규칙에 대해: 이 API는 일정·세대수·분양가는 주지만 소득·자산·통장 순위 같은 세부 자격 기준은 주지 않는다.
그래서 확실히 알 수 있는 조건(거주 지역, 본인 무주택 등)만 규칙으로 넣고, 나머지는 '원문 확인 필요'로 남긴다.
잘못된 규칙으로 '부적격' 판정을 내리는 것보다, 확인이 필요하다고 알리는 쪽이 안전하기 때문이다(제안서 4.2·7.4).

직접 실행(DB 저장 없이 변환 결과만 확인):
    python -m app.collectors.applyhome --days 30 --dry-run
"""
from __future__ import annotations

import argparse
import json
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import unquote

import httpx

from .. import config
from ..clock import today_kst

BASE_URL = "https://api.odcloud.kr/api/ApplyhomeInfoDetailSvc/v1"
KAKAO_LOCAL = "https://dapi.kakao.com/v2/local"
APPLYHOME_URL = "https://www.applyhome.co.kr/ai/aia/selectAPTLttotPblancListView.do"

# 청약 지역명 → 우리 거주 지역 코드(행정 시·도 코드 앞 2자리)
REGION_CODE = {
    "서울": "11", "부산": "26", "대구": "27", "인천": "28", "광주": "29", "대전": "30", "울산": "31", "세종": "36",
    "경기": "41", "강원": "51", "충북": "43", "충남": "44", "전북": "52", "전남": "46", "경북": "47", "경남": "48",
    "제주": "50",
}
METRO = ["11", "28", "41"]
# 지오코딩이 안 될 때 쓰는 시·도 대표 좌표(대략값)
REGION_CENTER = {
    "11": (37.5665, 126.9780), "26": (35.1796, 129.0756), "27": (35.8714, 128.6014), "28": (37.4563, 126.7052),
    "29": (35.1595, 126.8526), "30": (36.3504, 127.3845), "31": (35.5384, 129.3114), "36": (36.4800, 127.2890),
    "41": (37.2752, 127.0095), "51": (37.8813, 127.7298), "43": (36.6357, 127.4917), "44": (36.6588, 126.6728),
    "52": (35.8242, 127.1480), "46": (34.8161, 126.4630), "47": (36.5760, 128.5056), "48": (35.2383, 128.6925),
    "50": (33.4996, 126.5312),
}

APPROX_MARK = " (정확한 위치 미확인)"          # 좌표를 못 찾아 시·도 대표 위치
REGION_MARK = " (읍·면·동 중심 대략 위치)"       # 주소가 동 단위까지만 맞음
LOCATION_MARKS = (APPROX_MARK, REGION_MARK)
DATE_RE = re.compile(r"(\d{4})[-.]?(\d{2})[-.]?(\d{2})")


class CollectorError(Exception):
    pass


# ---------- 값 파싱 ----------

def dates_in(value: Any) -> List[date]:
    """'2026-12-08', '20261208', '2026-12-08 ~ 2026-12-09' 등에서 날짜를 모두 뽑는다."""
    if value in (None, ""):
        return []
    out = []
    for y, m, d in DATE_RE.findall(str(value)):
        try:
            out.append(date(int(y), int(m), int(d)))
        except ValueError:
            pass
    return out


def first_date(*values: Any) -> Optional[date]:
    for v in values:
        ds = dates_in(v)
        if ds:
            return ds[0]
    return None


def to_int(value: Any) -> Optional[int]:
    if value in (None, ""):
        return None
    try:
        return int(float(str(value).replace(",", "").strip()))
    except ValueError:
        return None


def kst(d: date, hh: int, mm: int = 0) -> str:
    return datetime(d.year, d.month, d.day, hh, mm).isoformat() + "+09:00"


def area_label(house_ty: Any, suply_ar: Any) -> str:
    """'084.9800A' → '84A㎡'"""
    s = str(house_ty or "").strip()
    m = re.match(r"0*(\d+)(?:\.\d+)?\s*([A-Za-z]*)", s)
    if m:
        return f"{int(m.group(1))}{m.group(2).upper()}㎡"
    ar = to_int(suply_ar)
    return f"{ar}㎡" if ar else (s or "기타")


# ---------- API 호출 ----------

@dataclass
class ApplyhomeClient:
    service_key: str
    timeout: float = 15.0
    http: Optional[httpx.Client] = None

    def __post_init__(self):
        # 포털의 'Encoding' 키를 넣어도 동작하게 한 번 풀어 준다 (httpx가 다시 인코딩함)
        self.service_key = unquote(self.service_key.strip())
        if self.http is None:
            self.http = httpx.Client(timeout=self.timeout)

    def _get(self, op: str, params: Dict[str, Any]) -> Dict[str, Any]:
        q = {"serviceKey": self.service_key, "returnType": "JSON", **params}
        try:
            r = self.http.get(f"{BASE_URL}/{op}", params=q)
        except httpx.HTTPError as e:
            raise CollectorError(f"청약홈 API에 연결할 수 없습니다: {e}") from e
        if r.status_code in (401, 403):
            raise CollectorError(f"인증키 오류({r.status_code}). 활용신청 승인 여부와 backend/.env의 키를 확인하세요: {r.text[:200]}")
        if r.status_code != 200:
            raise CollectorError(f"청약홈 API 오류 {r.status_code}: {r.text[:200]}")
        try:
            body = r.json()
        except ValueError as e:
            raise CollectorError(f"JSON이 아닌 응답: {r.text[:200]}") from e
        if "data" not in body:
            raise CollectorError(f"예상과 다른 응답: {json.dumps(body, ensure_ascii=False)[:200]}")
        return body

    def list_apt_details(self, since: date, max_pages: int = 20, per_page: int = 100) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        for page in range(1, max_pages + 1):
            body = self._get("getAPTLttotPblancDetail", {
                "page": page, "perPage": per_page, "cond[RCRIT_PBLANC_DE::GTE]": since.isoformat(),
            })
            rows.extend(body["data"])
            total = to_int(body.get("matchCount")) or to_int(body.get("totalCount")) or 0
            if len(rows) >= total or not body["data"]:
                break
        return rows

    def list_apt_models(self, house_manage_no: str, pblanc_no: str) -> List[Dict[str, Any]]:
        body = self._get("getAPTLttotPblancMdl", {
            "page": 1, "perPage": 100,
            "cond[HOUSE_MANAGE_NO::EQ]": house_manage_no, "cond[PBLANC_NO::EQ]": pblanc_no,
        })
        return body["data"]


@dataclass
class KakaoLocal:
    """주소 → 좌표, 좌표 주변 시설. REST API 키가 없으면 쓰지 않는다."""
    rest_key: str
    http: Optional[httpx.Client] = None

    def __post_init__(self):
        if self.http is None:
            self.http = httpx.Client(timeout=10.0, headers={"Authorization": f"KakaoAK {self.rest_key}"})

    def geocode(self, address: str) -> Optional[Tuple[float, float, bool]]:
        """(위도, 경도, 번지까지 정확한지). 동 단위까지만 맞으면 정확도 False인 결과를 돌려준다."""
        region_hit = None
        for q in _address_candidates(address):
            r = self.http.get(f"{KAKAO_LOCAL}/search/address.json", params={"query": q, "size": 1})
            if r.status_code != 200:
                raise CollectorError(f"카카오 로컬 API 오류 {r.status_code}: {r.text[:200]}")
            docs = r.json().get("documents", [])
            if not docs:
                continue
            doc = docs[0]
            point = (float(doc["y"]), float(doc["x"]))
            if doc.get("address_type") in ("REGION_ADDR", "ROAD_ADDR"):  # 지번·도로명 주소까지 맞음
                return point[0], point[1], True
            if region_hit is None:
                region_hit = point
        return (region_hit[0], region_hit[1], False) if region_hit else None

    def keyword(self, query: str, near: Tuple[float, float], radius: int = 20000) -> Optional[Tuple[float, float, str]]:
        """장소 이름 검색. near 반경 안에서 가장 잘 맞는 곳 (위도, 경도, 장소명)."""
        r = self.http.get(f"{KAKAO_LOCAL}/search/keyword.json",
                          params={"query": query, "x": near[1], "y": near[0], "radius": radius, "size": 5})
        if r.status_code != 200:
            return None
        for doc in r.json().get("documents", []):
            # 견본주택·홍보관은 실제 단지와 다른 곳에 있으므로 건너뛴다
            if re.search(r"견본주택|모델하우스|홍보관|분양사무소", doc.get("place_name", "") + doc.get("category_name", "")):
                continue
            return float(doc["y"]), float(doc["x"]), doc.get("place_name", "")
        return None

    def nearby(self, lat: float, lng: float, radius: int = 1000) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        searches = [("SUBWAY", "category", "SW8", 3), ("SCHOOL", "category", "SC4", 2),
                    ("HOSPITAL", "category", "HP8", 2), ("COMMERCIAL", "category", "MT1", 2),
                    ("PARK", "keyword", "공원", 2)]
        for cat, kind, q, n in searches:
            params = {"x": lng, "y": lat, "radius": radius, "sort": "distance", "size": n}
            if kind == "category":
                url, params["category_group_code"] = f"{KAKAO_LOCAL}/search/category.json", q
            else:
                url, params["query"] = f"{KAKAO_LOCAL}/search/keyword.json", q
            r = self.http.get(url, params=params)
            if r.status_code != 200:
                continue
            for i, d in enumerate(r.json().get("documents", [])[:n]):
                dist = to_int(d.get("distance")) or 0
                out.append({
                    "category": cat, "name": d.get("place_name", ""), "lat": float(d["y"]), "lng": float(d["x"]),
                    "distance_meters": dist, "walking_minutes": max(1, math.ceil(dist / 67)),  # 도보 분속 약 67m
                    "is_promoted_highlight": cat == "SUBWAY" and i == 0,
                })
        return out


def _address_candidates(address: str) -> List[str]:
    """'서울특별시 강서구 마곡동 일원 (마곡지구 3블록)' → 괄호·'일원' 등을 떼어 낸 후보들."""
    a = re.sub(r"\(.*?\)", " ", address or "")
    a = re.sub(r"(\d+(?:-\d+)?)\s*번지", r"\1", a)  # '698번지' → '698' (카카오 주소 검색 형식)
    a = re.sub(r"\b(일원|일대|외\s*\d+\s*필지|외)\b", " ", a)
    a = re.sub(r"\s+", " ", a).strip()
    parts = a.split(" ")
    cands = [a]
    while len(parts) > 2:  # 뒤에서부터 한 단어씩 줄여 가며 재시도
        parts = parts[:-1]
        cands.append(" ".join(parts))
    return [c for i, c in enumerate(cands) if c and c not in cands[:i]]


_PLACE_SUFFIX = r"(?:복합타운|신혼희망타운|타운|공공주택지구|택지개발지구|도시개발구역|지구|일반산업단지|산업단지|클러스터|신도시|국제도시|생활권)"
_GENERIC = {"공공주택지구", "택지개발지구", "도시개발구역", "지구", "일반산업단지", "산업단지", "클러스터", "신도시",
            "국제도시", "생활권", "타운", "복합타운", "신혼희망타운"}
_TITLE_NOISE = r"(공공분양주택|공공분양|민영주택|민간분양|분양주택|사전청약|본청약|입주자\s*모집|\[.*?\]|\(.*?\))"


def place_keywords(title: str, address: str) -> List[str]:
    """주소에 번지가 없을 때 장소 검색에 쓸 후보: 단지명, '○○복합타운·○○지구' 같은 사업지 이름."""
    out: List[str] = []
    name = re.sub(r"\s+", " ", re.sub(_TITLE_NOISE, " ", title or "")).strip()
    if name:
        out.append(name)
    for text in (title or "", address or ""):
        for m in re.findall(r"[가-힣A-Za-z0-9][가-힣A-Za-z0-9-]*" + _PLACE_SUFFIX, text):
            if m not in _GENERIC:
                out.append(m)
    return [k for i, k in enumerate(out) if k and k not in out[:i]]


def resolve_location(kakao: "KakaoLocal", title: str, address: str, region_code: Optional[str]):
    """(위도, 경도, 주소 뒤에 붙일 표시). 번지 주소 → 단지·사업지 장소 검색 → 동 중심 → 시·도 중심 순."""
    g = kakao.geocode(address)
    if g and g[2]:
        return g[0], g[1], ""
    near = (g[0], g[1]) if g else REGION_CENTER.get(region_code or "11", REGION_CENTER["11"])
    for kw in place_keywords(title, address):
        hit = kakao.keyword(kw, near)
        if hit:
            return hit[0], hit[1], ""
    if g:
        return g[0], g[1], REGION_MARK
    return near[0], near[1], APPROX_MARK


# ---------- 변환 ----------

RANK_FIELDS = [
    # (일정 라벨, 공급 유형 코드, 후보 필드들)
    ("1순위 해당지역 접수", "GENERAL", ["GNRL_RNK1_CRSPAREA_RCPTDE", "GNRL_RNK1_CRSPAREA_RCEPT_PD", "GNRL_RNK1_CRSPAREA_ENDDE"]),
    ("1순위 경기지역 접수", "GENERAL", ["GNRL_RNK1_ETC_GG_RCPTDE", "GNRL_RNK1_ETC_GG_RCPTDE_PD", "GNRL_RNK1_ETC_GG_ENDDE"]),
    ("1순위 기타지역 접수", "GENERAL", ["GNRL_RNK1_ETC_AREA_RCPTDE", "GNRL_RNK1_ETC_AREA_RCPTDE_PD", "GNRL_RNK1_ETC_AREA_ENDDE"]),
    ("2순위 해당지역 접수", "GENERAL", ["GNRL_RNK2_CRSPAREA_RCPTDE", "GNRL_RNK2_CRSPAREA_RCEPT_PD", "GNRL_RNK2_CRSPAREA_ENDDE"]),
    ("2순위 경기지역 접수", "GENERAL", ["GNRL_RNK2_ETC_GG_RCPTDE", "GNRL_RNK2_ETC_GG_RCPTDE_PD", "GNRL_RNK2_ETC_GG_ENDDE"]),
    ("2순위 기타지역 접수", "GENERAL", ["GNRL_RNK2_ETC_AREA_RCPTDE", "GNRL_RNK2_ETC_AREA_RCPTDE_PD", "GNRL_RNK2_ETC_AREA_ENDDE"]),
]

SPECIAL_COUNTS = [("NWWDS_HSHLDCO", "신혼부부"), ("NWBB_HSHLDCO", "신생아"), ("LFE_FRST_HSHLDCO", "생애최초"),
                  ("YGMN_HSHLDCO", "청년"), ("MNYCH_HSHLDCO", "다자녀"), ("OLD_PARNTS_SUPORT_HSHLDCO", "노부모부양"),
                  ("INSTT_RECOMEND_HSHLDCO", "기관추천"), ("TRANSR_INSTT_ENFSN_HSHLDCO", "이전기관"),
                  ("ETC_HSHLDCO", "기타")]


def _span(row: Dict[str, Any], names: List[str]) -> Tuple[Optional[date], Optional[date]]:
    ds: List[date] = []
    for n in names:
        ds.extend(dates_in(row.get(n)))
    return (min(ds), max(ds)) if ds else (None, None)


def _residence_rule(region_code: Optional[str], region_name: str) -> Optional[dict]:
    if region_code is None:
        return None
    if region_code in METRO:
        return {"field": "residence_region_code", "op": "in", "value": METRO, "required": True,
                "note": "수도권(서울·인천·경기) 거주 — 해당지역 우선 여부는 공고문 확인"}
    return {"field": "residence_region_code", "op": "in", "value": [region_code], "required": True,
            "note": f"{region_name} 거주 — 기타지역 접수 가능 여부는 공고문 확인"}


def to_notice(detail: Dict[str, Any], models: List[Dict[str, Any]], today: date) -> Optional[dict]:
    """API 상세 1건(+주택형 목록) → ingest_notice()가 받는 dict. 좌표는 아직 비어 있다(lat/lng=None).

    접수가 이미 끝났거나 필수 값이 없으면 None.
    """
    hm, pb = str(detail.get("HOUSE_MANAGE_NO") or "").strip(), str(detail.get("PBLANC_NO") or "").strip()
    ann = first_date(detail.get("RCRIT_PBLANC_DE"))
    if not hm or not ann:
        return None

    region_name = str(detail.get("SUBSCRPT_AREA_CODE_NM") or "").strip()
    region_code = REGION_CODE.get(region_name[:2]) if region_name else None
    res_rule = _residence_rule(region_code, region_name)

    steps: List[dict] = [{"kind": "ANNOUNCE", "label": "모집공고", "start": kst(ann, 9)}]
    categories: List[dict] = []

    # 특별공급: 접수일이 있으면 그 일정으로, 없어도 주택형에 특별공급 세대가 있으면 항목을 만든다
    sp_s, sp_e = _span(detail, ["SPSPLY_RCEPT_BGNDE", "SPSPLY_RCEPT_ENDDE"])
    counts = {label: sum(to_int(m.get(k)) or 0 for m in models) for k, label in SPECIAL_COUNTS}
    sp_units = sum(to_int(m.get("SPSPLY_HSHLDCO")) or 0 for m in models) or sum(counts.values())
    if sp_s or sp_units:
        types = ", ".join(f"{k} {v}세대" for k, v in counts.items() if v) or "유형 정보 없음"
        unparsed = [f"특별공급 유형별 자격·소득·자산 기준은 공고문 확인 ({types})"]
        if sp_s:
            steps.append({"kind": "APPLY", "category": "SPECIAL", "label": "특별공급 접수",
                          "start": kst(sp_s, 9), "end": kst(sp_e or sp_s, 17, 30)})
            sp_deadline = kst(sp_e or sp_s, 17, 30)
        else:
            unparsed.append("특별공급 접수일이 API에 없어 공고문 확인 필요 (전체 접수 마감일 기준으로 표시)")
            _, all_e = _span(detail, ["RCEPT_BGNDE", "RCEPT_ENDDE"])
            sp_deadline = kst(all_e, 17, 30) if all_e else None
        if sp_deadline:
            rules = [{"field": "is_homeless", "op": "eq", "value": True, "required": True,
                      "note": "무주택(특별공급 공통) — 세대 기준 여부는 유형별로 다름"}]
            if res_rule:
                rules.append(res_rule)
            categories.append({"code": "SPECIAL", "name": f"특별공급 {sp_units}세대" if sp_units else "특별공급",
                               "deadline": sp_deadline, "rules": rules, "unparsed_conditions": unparsed})

    # 일반공급
    gen_dates: List[date] = []
    for label, _, names in RANK_FIELDS:
        s, e = _span(detail, names)
        if s:
            gen_dates.extend([s, e or s])
            step = {"kind": "APPLY", "category": "GENERAL", "label": label,
                    "start": kst(s, 9), "end": kst(e or s, 17, 30)}
            prev = steps[-1] if steps else None
            rank = label.split(" ")[0]
            if prev and prev.get("category") == "GENERAL" and prev["label"].startswith(rank) \
                    and (prev["start"], prev["end"]) == (step["start"], step["end"]):
                areas = prev["label"][len(rank):].replace("접수", "").strip(" ()")
                prev["label"] = f"{rank} 접수 ({areas}·{label[len(rank):].replace('접수', '').strip()})"
            else:
                steps.append(step)
    if not gen_dates:  # 순위별 일정이 없으면 전체 접수기간으로 대체
        s, e = _span(detail, ["RCEPT_BGNDE", "RCEPT_ENDDE", "SUBSCRPT_RCEPT_BGNDE", "SUBSCRPT_RCEPT_ENDDE"])
        if s:
            gen_dates.extend([s, e or s])
            steps.append({"kind": "APPLY", "category": "GENERAL", "label": "일반공급 접수",
                          "start": kst(s, 9), "end": kst(e or s, 17, 30)})
    if gen_dates:
        rules = [{"field": "account_months", "op": "gte", "value": 0, "required": True,
                  "note": "청약통장 보유 — 순위별 가입기간·예치금은 공고문 확인"}]
        if res_rule:
            rules.append(res_rule)
        categories.append({
            "code": "GENERAL", "name": "일반공급(1·2순위)", "deadline": kst(max(gen_dates), 17, 30), "rules": rules,
            "unparsed_conditions": ["청약통장 가입기간·예치금·납입횟수 등 순위 요건과 재당첨 제한은 공고문 확인"],
        })

    if not categories:
        return None
    last = max(datetime.fromisoformat(c["deadline"][:19]) for c in categories)
    if last.date() < today:
        return None  # 이미 마감

    winner = first_date(detail.get("PRZWNER_PRESNATN_DE"))
    if winner:
        steps.append({"kind": "WINNER", "label": "당첨자 발표", "start": kst(winner, 10)})
    c_s, c_e = _span(detail, ["CNTRCT_CNCLS_BGNDE", "CNTRCT_CNCLS_ENDDE"])
    if c_s:
        steps.append({"kind": "CONTRACT", "label": "계약", "start": kst(c_s, 9), "end": kst(c_e or c_s, 17, 30)})

    items = []
    for m in models:
        amt = to_int(m.get("LTTOT_TOP_AMOUNT"))
        if amt:
            items.append({"area": area_label(m.get("HOUSE_TY"), m.get("SUPLY_AR")), "min": amt, "max": amt})
    items.sort(key=lambda i: i["min"])

    dtl = str(detail.get("HOUSE_DTL_SECD_NM") or "")
    housing_type = "PUBLIC_SALE" if ("국민" in dtl or "공공" in dtl) else "PRIVATE_SALE"
    total = to_int(detail.get("TOT_SUPLY_HSHLDCO")) or sum(to_int(m.get("SUPLY_HSHLDCO")) or 0 for m in models)

    return {
        "notice_id": f"APPLYHOME-{hm}-{pb or '0'}",
        "source_type": "APPLYHOME_API",
        "source_url": str(detail.get("PBLANC_URL") or detail.get("HMPG_ADRES") or APPLYHOME_URL).strip() or APPLYHOME_URL,
        "title": str(detail.get("HOUSE_NM") or "이름 없는 공고").strip(),
        "housing_type": housing_type,
        "announcement_date": ann,
        "supply_categories": {"categories": categories},
        "price_summary": {"items": items, "unit": "만원(주택형별 분양최고금액)"},
        "total_units": total or 0,
        "address": str(detail.get("HSSPLY_ADRES") or region_name).strip(),
        "lat": None,
        "lng": None,
        "schedule_timeline": {"steps": steps},
        "application_deadline": kst(last.date(), 17, 30),
        "_region_code": region_code,
    }


# ---------- 전체 수집 ----------

@dataclass
class CollectResult:
    fetched: int = 0
    new: int = 0
    corrected: int = 0
    unchanged: int = 0
    skipped: int = 0
    geocoded: int = 0
    approx_location: int = 0
    relocated: int = 0
    kakao_rest_key_used: bool = False
    errors: List[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return self.__dict__.copy()


def locate(data: dict, kakao: Optional[KakaoLocal], result: CollectResult) -> List[dict]:
    """좌표를 채우고 주변 시설 목록을 돌려준다. 정확한 위치를 못 찾으면 주소 끝에 대략 위치 표시를 붙인다."""
    region_center = REGION_CENTER.get(data.get("_region_code") or "11", REGION_CENTER["11"])
    lat, lng, mark = region_center[0], region_center[1], APPROX_MARK
    pois: List[dict] = []
    if kakao:
        try:
            lat, lng, mark = resolve_location(kakao, data["title"], data["address"], data.get("_region_code"))
            if mark != APPROX_MARK:
                pois = kakao.nearby(lat, lng)
        except (CollectorError, httpx.HTTPError) as e:
            result.errors.append(f"{data['title']}: 위치 계산 실패({e})")
        if mark:
            result.errors.append(f"{data['title']}: 정확한 위치를 못 찾아 대략 위치로 표시({data['address']})")
    if mark:
        result.approx_location += 1
    else:
        result.geocoded += 1
    data["lat"], data["lng"] = lat, lng
    data["address"] += mark
    return pois


def strip_marks(address: str) -> str:
    for m in LOCATION_MARKS:
        if address.endswith(m):
            return address[: -len(m)]
    return address


def collect(db, days: int = 30, client: Optional[ApplyhomeClient] = None,
            kakao: Optional[KakaoLocal] = None) -> CollectResult:
    from ..services import ingest_notice  # 순환 import 방지

    if client is None:
        key = config.get("DATA_GO_KR_SERVICE_KEY")
        if not key:
            raise CollectorError("backend/.env에 DATA_GO_KR_SERVICE_KEY가 없습니다.")
        client = ApplyhomeClient(key)
    if kakao is None and config.get("KAKAO_REST_API_KEY"):
        kakao = KakaoLocal(config.get("KAKAO_REST_API_KEY"))

    today = today_kst()
    result = CollectResult(kakao_rest_key_used=kakao is not None)
    details = client.list_apt_details(since=today - timedelta(days=days))
    result.fetched = len(details)
    for d in details:
        try:
            models = client.list_apt_models(str(d.get("HOUSE_MANAGE_NO")), str(d.get("PBLANC_NO")))
        except CollectorError as e:
            models = []
            result.errors.append(f"{d.get('HOUSE_NM')}: 주택형 조회 실패({e})")
        data = to_notice(d, models, today)
        if data is None:
            result.skipped += 1
            continue
        if _needs_location(db, data["notice_id"]):
            pois = locate(data, kakao, result)
        else:
            pois = []
            if kakao:
                _relocate_if_approx(db, data["notice_id"], kakao, result)
            _keep_location(db, data)  # 이미 저장된 공고: 저장된 좌표·주소 유지 (재수집마다 정정으로 오인하지 않게)
        data.pop("_region_code", None)
        kind = ingest_notice(db, data, pois=pois).kind
        if kind == "NEW":
            result.new += 1
        elif kind == "CORRECTION":
            result.corrected += 1
        else:
            result.unchanged += 1
    db.commit()
    return result


def _needs_location(db, notice_id: str) -> bool:
    from ..models import SubscriptionNotice
    return db.get(SubscriptionNotice, notice_id) is None


def _relocate_if_approx(db, notice_id: str, kakao: KakaoLocal, result: CollectResult, force: bool = False) -> None:
    """대략 위치로 저장된 공고(또는 force면 모든 공고)의 위치를 다시 계산한다.

    위치 보강은 공고 내용의 정정이 아니므로 새 버전을 만들지 않고 현재 버전을 직접 고치며,
    다음 수집 때 정정으로 오인하지 않도록 content_hash도 다시 계산한다.
    """
    from ..models import NoticeAmenityPOI, SubscriptionNotice
    from ..services import _version_payload, content_hash, current_version
    v = current_version(db, db.get(SubscriptionNotice, notice_id))
    if not force and not v.address.endswith(LOCATION_MARKS):
        return
    clean = strip_marks(v.address)
    region_code = _region_from_address(clean)
    try:
        lat, lng, mark = resolve_location(kakao, v.title, clean, region_code)
        pois = kakao.nearby(lat, lng) if mark != APPROX_MARK else []
    except (CollectorError, httpx.HTTPError) as e:
        result.errors.append(f"{v.title}: 위치 보강 실패({e})")
        return
    if mark:
        result.errors.append(f"{v.title}: 정확한 위치를 못 찾아 대략 위치로 표시({clean})")
    new_addr = clean + mark
    if (round(v.lat, 6), round(v.lng, 6), v.address) == (round(lat, 6), round(lng, 6), new_addr):
        return
    v.lat, v.lng, v.address = lat, lng, new_addr
    v.content_hash = content_hash(_version_payload(v))
    for old in db.query(NoticeAmenityPOI).filter(NoticeAmenityPOI.notice_id == notice_id).all():
        db.delete(old)
    for p in pois:
        db.add(NoticeAmenityPOI(notice_id=notice_id, **p))
    db.flush()
    result.relocated += 1


def _region_from_address(address: str) -> Optional[str]:
    full = {"서울": "11", "부산": "26", "대구": "27", "인천": "28", "광주": "29", "대전": "30", "울산": "31",
            "세종": "36", "경기": "41", "강원": "51", "충청북": "43", "충북": "43", "충청남": "44", "충남": "44",
            "전북": "52", "전라북": "52", "전남": "46", "전라남": "46", "경상북": "47", "경북": "47",
            "경상남": "48", "경남": "48", "제주": "50"}
    for k, v in full.items():
        if address.startswith(k):
            return v
    return None


def relocate_all(db, kakao: Optional[KakaoLocal] = None) -> CollectResult:
    """이미 저장된 실제 공고 전체의 위치·주변 시설을 다시 계산한다(위치 계산 방식이 바뀌었을 때)."""
    from ..models import SubscriptionNotice
    from ..services import ACTIVE_NOTICE
    if kakao is None:
        key = config.get("KAKAO_REST_API_KEY")
        if not key:
            raise CollectorError("backend/.env에 KAKAO_REST_API_KEY가 없습니다.")
        kakao = KakaoLocal(key)
    result = CollectResult(kakao_rest_key_used=True)
    notices = db.query(SubscriptionNotice).filter(SubscriptionNotice.notice_id.like("APPLYHOME-%"),
                                                  SubscriptionNotice.status.in_(ACTIVE_NOTICE)).all()
    result.fetched = len(notices)
    for n in notices:
        _relocate_if_approx(db, n.notice_id, kakao, result, force=True)
    db.commit()
    return result


def _keep_location(db, data: dict) -> None:
    from ..models import SubscriptionNotice
    from ..services import current_version
    n = db.get(SubscriptionNotice, data["notice_id"])
    v = current_version(db, n)
    data["lat"], data["lng"], data["address"] = v.lat, v.lng, v.address


# ---------- CLI ----------

def main() -> None:
    ap = argparse.ArgumentParser(description="청약홈 분양정보 수집기")
    ap.add_argument("--days", type=int, default=30, help="최근 며칠 안에 모집공고가 난 공고를 가져올지")
    ap.add_argument("--dry-run", action="store_true", help="DB에 저장하지 않고 원본 1건과 변환 결과만 출력")
    args = ap.parse_args()

    if args.dry_run:
        key = config.get("DATA_GO_KR_SERVICE_KEY")
        if not key:
            raise SystemExit("backend/.env에 DATA_GO_KR_SERVICE_KEY가 없습니다.")
        client = ApplyhomeClient(key)
        today = today_kst()
        details = client.list_apt_details(since=today - timedelta(days=args.days), max_pages=1)
        print(f"가져온 공고 {len(details)}건 (최근 {args.days}일 모집공고)")
        if not details:
            return
        d = details[0]
        models = client.list_apt_models(str(d.get("HOUSE_MANAGE_NO")), str(d.get("PBLANC_NO")))
        print("\n=== 원본 첫 공고 ===")
        print(json.dumps(d, ensure_ascii=False, indent=2))
        print(f"\n=== 주택형 {len(models)}건 중 첫 번째 ===")
        print(json.dumps(models[:1], ensure_ascii=False, indent=2))
        print("\n=== 변환 결과 ===")
        converted = to_notice(d, models, today)
        print(json.dumps(converted, ensure_ascii=False, indent=2, default=str) if converted else "(이미 마감되었거나 필수 값이 없어 건너뜀)")
        usable = sum(1 for x in details if to_notice(x, [], today))
        print(f"\n접수 중이거나 예정인 공고: {usable}건 / {len(details)}건")
        return

    from ..db import Base, SessionLocal, engine
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        print(json.dumps(collect(db, days=args.days).as_dict(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
