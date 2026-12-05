export const HOUSING_TYPE: Record<string, string> = {
  PUBLIC_SALE: "공공분양",
  PRIVATE_SALE: "민영분양",
  PUBLIC_RENTAL: "공공임대",
};

export const STATUS_LABEL: Record<string, string> = {
  ELIGIBLE: "적격",
  NEEDS_REVIEW: "원문 확인 필요",
  INELIGIBLE: "부적격",
};

export const DECISION_LABEL: Record<string, string> = {
  NOTIFIED: "새 공고",
  VIEWED: "열람함",
  APPLY_INTENDED: "신청 예정",
  APPLIED: "신청 완료",
  DISMISSED: "패스",
  EXPIRED: "마감",
  CANCELLED: "취소됨",
};

export const TRIGGER_LABEL: Record<string, string> = {
  NEW_NOTICE: "신규 공고",
  CORRECTION: "정정 공고",
  PROFILE_UPDATE: "프로필 변경",
  BACKFILL: "가입 시 백필",
  RULE_UPDATE: "자격 기준 직접 입력",
};

export const REGIONS: { code: string; name: string }[] = [
  { code: "11", name: "서울특별시" },
  { code: "28", name: "인천광역시" },
  { code: "41", name: "경기도" },
  { code: "26", name: "부산광역시" },
  { code: "27", name: "대구광역시" },
  { code: "29", name: "광주광역시" },
  { code: "30", name: "대전광역시" },
  { code: "31", name: "울산광역시" },
  { code: "36", name: "세종특별자치시" },
  { code: "51", name: "강원특별자치도" },
  { code: "43", name: "충청북도" },
  { code: "44", name: "충청남도" },
  { code: "52", name: "전북특별자치도" },
  { code: "46", name: "전라남도" },
  { code: "47", name: "경상북도" },
  { code: "48", name: "경상남도" },
  { code: "50", name: "제주특별자치도" },
];

/** 백엔드는 KST 기준 시각 문자열을 준다. 브라우저 시간대와 무관하게 그대로 읽는다. */
export function parseKst(s: string): Date {
  const clean = s.replace(/([+-]\d\d:\d\d|Z)$/, "");
  const [d, t = "00:00:00"] = clean.split("T");
  const [y, mo, da] = d.split("-").map(Number);
  const [h, mi, se = "0"] = t.split(":");
  return new Date(y, mo - 1, da, Number(h), Number(mi), Math.floor(Number(se)));
}

export function fmtDate(s?: string | null, withTime = false): string {
  if (!s) return "-";
  const d = parseKst(s);
  const base = `${d.getMonth() + 1}/${d.getDate()}(${"일월화수목금토"[d.getDay()]})`;
  if (!withTime) return base;
  return `${base} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

export function dday(s?: string | null, now = new Date()): string {
  if (!s) return "";
  const d = parseKst(s);
  const a = new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const b = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const diff = Math.round((a - b) / 86400000);
  return diff === 0 ? "D-Day" : diff > 0 ? `D-${diff}` : `D+${-diff}`;
}

export function won(manwon: number): string {
  if (manwon >= 10000) {
    const eok = Math.floor(manwon / 10000);
    const rest = manwon % 10000;
    return rest ? `${eok}억 ${rest.toLocaleString()}만` : `${eok}억`;
  }
  return `${manwon.toLocaleString()}만`;
}

export function krw(v: unknown): string {
  if (typeof v !== "number") return String(v ?? "-");
  if (v >= 100_000_000) return `${(v / 100_000_000).toFixed(2).replace(/\.?0+$/, "")}억 원`;
  if (v >= 10_000) return `${Math.round(v / 10_000).toLocaleString()}만 원`;
  return `${v.toLocaleString()}원`;
}

export function showValue(field: string | null, v: unknown): string {
  if (v === null || v === undefined) return "미입력";
  if (Array.isArray(v)) return v.map((x) => showValue(field, x)).join(", ");
  if (typeof v === "boolean") return v ? "예" : "아니요";
  if (field && field.endsWith("_krw")) return krw(v);
  if (field === "residence_region_code") return REGIONS.find((r) => r.code === v)?.name ?? String(v);
  if (field === "marital_status") return v === "SINGLE" ? "미혼" : "기혼";
  return String(v);
}

export function showRule(field: string | null, op: string | null, target: unknown): string {
  if (!op) return "";
  if (op === "between" && Array.isArray(target)) return `${target[0]} ~ ${target[1]}`;
  const t = showValue(field, target);
  return { eq: `= ${t}`, lte: `≤ ${t}`, gte: `≥ ${t}`, in: `∈ ${t}` }[op] ?? `${op} ${t}`;
}
