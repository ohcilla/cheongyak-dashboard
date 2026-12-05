"use client";

import { useState } from "react";
import type { Profile } from "@/lib/types";
import { REGIONS } from "@/lib/format";

type Field =
  | { key: string; label: string; type: "date"; optional?: boolean; help?: string; showIf?: (p: Profile) => boolean }
  | { key: string; label: string; type: "bool"; help?: string; showIf?: (p: Profile) => boolean }
  | { key: string; label: string; type: "int"; optional?: boolean; suffix?: string; help?: string; showIf?: (p: Profile) => boolean }
  | { key: string; label: string; type: "manwon"; optional?: boolean; help?: string; showIf?: (p: Profile) => boolean }
  | { key: string; label: string; type: "select"; options: { value: string; label: string }[]; help?: string; showIf?: (p: Profile) => boolean };

const PCT = [80, 100, 110, 120, 130, 140, 160, 200].map((v) => ({ value: String(v), label: `${v}% 이하` }));

export const STEPS: { title: string; desc: string; fields: Field[] }[] = [
  {
    title: "무주택·세대",
    desc: "청년 특공은 본인 기준, 대부분의 공급 유형은 세대 기준으로 무주택을 봅니다.",
    fields: [
      { key: "birth_date", label: "생년월일", type: "date", help: "나이는 공고일 기준으로 자동 계산합니다" },
      { key: "is_household_head", label: "세대주입니다", type: "bool" },
      { key: "household_member_count", label: "세대원 수(본인 포함)", type: "int", suffix: "명" },
      { key: "is_homeless", label: "본인 무주택", type: "bool" },
      { key: "is_household_homeless", label: "세대 전원 무주택", type: "bool" },
      { key: "homeless_since_date", label: "무주택 시작일", type: "date", optional: true, help: "가점 계산용, 모르면 비워 두세요" },
      { key: "has_ever_owned_home", label: "본인이 과거에 주택을 소유한 적 있음", type: "bool" },
      { key: "household_ever_owned_home", label: "세대원 누구라도 과거에 주택을 소유한 적 있음", type: "bool" },
      { key: "has_win_history_5yr", label: "5년 이내 청약 당첨 이력 있음", type: "bool" },
    ],
  },
  {
    title: "혼인·부양가족",
    desc: "신혼부부 특공과 가점 계산에 쓰입니다.",
    fields: [
      { key: "marital_status", label: "혼인 여부", type: "select", options: [{ value: "SINGLE", label: "미혼" }, { value: "MARRIED", label: "기혼" }] },
      { key: "marriage_date", label: "혼인신고일", type: "date", optional: true, showIf: (p) => p.marital_status === "MARRIED" },
      { key: "dependents_count", label: "부양가족 수", type: "int", optional: true, suffix: "명", help: "선택 항목" },
    ],
  },
  {
    title: "청약통장",
    desc: "가입 기간은 가입일로 자동 계산하고, 자동이체라면 납입 횟수도 추정합니다.",
    fields: [
      { key: "account_open_date", label: "청약통장 가입일", type: "date", optional: true },
      { key: "deposit_count_confirmed", label: "현재 납입 인정 횟수", type: "int", optional: true, suffix: "회", help: "청약홈에서 확인한 값" },
      { key: "deposit_count_confirmed_at", label: "납입 횟수 확인일", type: "date", optional: true },
      { key: "is_auto_debit", label: "매월 자동이체 중", type: "bool" },
      { key: "deposit_balance_krw", label: "예치금", type: "manwon", optional: true },
      { key: "deposit_balance_confirmed_at", label: "예치금 확인일", type: "date", optional: true },
    ],
  },
  {
    title: "거주지",
    desc: "지역 우선공급과 거주 기간 요건에 쓰입니다.",
    fields: [
      { key: "residence_region_code", label: "거주 시·도", type: "select", options: REGIONS.map((r) => ({ value: r.code, label: r.name })) },
      { key: "residence_start_date", label: "현 지역 전입일", type: "date" },
    ],
  },
  {
    title: "소득·자산",
    desc: "정확한 금액 대신 구간값으로 저장합니다. 소득은 도시근로자 가구원수별 월평균소득 대비 비율입니다.",
    fields: [
      { key: "personal_income_bracket_pct", label: "본인 월평균소득 구간", type: "select", options: PCT, help: "청년 특공 판정용" },
      { key: "household_income_bracket_pct", label: "세대 월평균소득 구간", type: "select", options: PCT, help: "신혼·생애최초 판정용" },
      { key: "income_tax_paid_years", label: "소득세 납부 연수", type: "int", optional: true, suffix: "년" },
      { key: "asset_value_krw", label: "본인 총자산", type: "manwon", optional: true },
      { key: "parent_asset_value_krw", label: "부모 총자산", type: "manwon", optional: true, help: "선택 항목, 비우면 해당 규칙은 '원문 확인 필요'" },
      { key: "vehicle_value_krw", label: "자동차 가액", type: "manwon", optional: true },
    ],
  },
];

export const EMPTY_PROFILE: Profile = {
  birth_date: "", marital_status: "SINGLE", marriage_date: null, is_household_head: true, household_member_count: 1,
  dependents_count: null, is_homeless: true, is_household_homeless: true, homeless_since_date: null,
  has_ever_owned_home: false, household_ever_owned_home: false, has_win_history_5yr: false,
  residence_region_code: "11", residence_start_date: "", account_open_date: null, deposit_count_confirmed: null,
  deposit_count_confirmed_at: null, is_auto_debit: false, deposit_balance_krw: null, deposit_balance_confirmed_at: null,
  household_income_bracket_pct: null, personal_income_bracket_pct: null, income_tax_paid_years: null,
  asset_value_krw: null, parent_asset_value_krw: null, vehicle_value_krw: null,
};

function FieldInput({ f, p, set }: { f: Field; p: Profile; set: (k: string, v: any) => void }) {
  const v = p[f.key];
  if (f.type === "bool") {
    return (
      <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm">
        <input type="checkbox" checked={!!v} onChange={(e) => set(f.key, e.target.checked)} />
        {f.label}
      </label>
    );
  }
  return (
    <div>
      <label className="field-label">
        {f.label}
        {"optional" in f && f.optional && <span className="ml-1 text-xs font-normal text-slate-400">(선택)</span>}
      </label>
      {f.type === "date" && (
        <input type="date" className="input" value={v ?? ""} onChange={(e) => set(f.key, e.target.value || null)} />
      )}
      {f.type === "int" && (
        <div className="flex items-center gap-2">
          <input type="number" min={0} className="input" value={v ?? ""}
            onChange={(e) => set(f.key, e.target.value === "" ? null : Number(e.target.value))} />
          {f.suffix && <span className="text-sm text-slate-500">{f.suffix}</span>}
        </div>
      )}
      {f.type === "manwon" && (
        <div className="flex items-center gap-2">
          <input type="number" min={0} className="input" value={v == null ? "" : v / 10000}
            onChange={(e) => set(f.key, e.target.value === "" ? null : Math.round(Number(e.target.value) * 10000))} />
          <span className="shrink-0 text-sm text-slate-500">만 원</span>
        </div>
      )}
      {f.type === "select" && (
        <select className="input" value={v == null ? "" : String(v)}
          onChange={(e) => {
            const raw = e.target.value;
            set(f.key, raw === "" ? null : f.key.endsWith("_pct") ? Number(raw) : raw);
          }}>
          <option value="">선택</option>
          {f.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
        </select>
      )}
      {f.help && <p className="mt-1 text-xs text-slate-500">{f.help}</p>}
    </div>
  );
}

export function missingRequired(p: Profile, steps = STEPS): string[] {
  const miss: string[] = [];
  for (const s of steps)
    for (const f of s.fields) {
      if (f.showIf && !f.showIf(p)) continue;
      const optional = "optional" in f && f.optional;
      if (f.type === "bool" || optional) continue;
      if (p[f.key] === null || p[f.key] === "" || p[f.key] === undefined) miss.push(f.label);
    }
  return miss;
}

export function StepFields({ step, p, setP }: { step: (typeof STEPS)[number]; p: Profile; setP: (p: Profile) => void }) {
  const set = (k: string, v: any) => setP({ ...p, [k]: v });
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      {step.fields.filter((f) => !f.showIf || f.showIf(p)).map((f) => (
        <div key={f.key} className={f.type === "bool" ? "sm:col-span-2" : ""}>
          <FieldInput f={f} p={p} set={set} />
        </div>
      ))}
    </div>
  );
}

export function useProfileState(initial: Profile) {
  return useState<Profile>(initial);
}
