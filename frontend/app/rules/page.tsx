"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "@/lib/api";
import { HOUSING_TYPE, REGIONS, STATUS_LABEL, dday, fmtDate } from "@/lib/format";

type FieldMeta = {
  field: string;
  label: string;
  type: "int" | "bool" | "enum" | "krw" | "region";
  unit?: string;
  ops: string[];
  options?: [string, string][];
};
type Rule = { field: string; op: string; value: any; required?: boolean; note?: string };
type Category = {
  code: string;
  name: string;
  base_code?: string | null;
  deadline?: string;
  rules: Rule[];
  priority_rules?: any[];
  unparsed_conditions: string[];
};
type NoticeRow = {
  notice_id: string;
  title: string;
  status: string;
  housing_type: string;
  address: string;
  deadline: string;
  source_url: string | null;
  has_override: boolean;
  unparsed_count: number;
};
type RulesData = {
  notice_id: string;
  title: string;
  source_url: string | null;
  api_categories: Category[];
  override: null | { categories: Category[]; note: string | null; updated_at: string };
};

const OP_LABEL: Record<string, string> = { gte: "이상", lte: "이하", between: "범위", eq: "같음", in: "포함" };

// 템플릿 값은 예시예요. 소득·자산 기준 금액은 매년 바뀌므로 반드시 공고문 숫자로 고쳐서 저장하세요.
const TEMPLATES: { name: string; rules: Rule[] }[] = [
  {
    name: "청년 특별공급 (공공분양)",
    rules: [
      { field: "age", op: "between", value: [19, 39] },
      { field: "marital_status", op: "eq", value: "SINGLE" },
      { field: "is_homeless", op: "eq", value: true },
      { field: "has_ever_owned_home", op: "eq", value: false },
      { field: "account_months", op: "gte", value: 6 },
      { field: "deposit_count", op: "gte", value: 6 },
      { field: "personal_income_bracket_pct", op: "lte", value: 140 },
      { field: "asset_value_krw", op: "lte", value: 270_000_000 },
      { field: "parent_asset_value_krw", op: "lte", value: 1_011_000_000 },
    ],
  },
  {
    name: "신혼부부 특별공급",
    rules: [
      { field: "marital_status", op: "eq", value: "MARRIED" },
      { field: "marriage_months", op: "lte", value: 84 },
      { field: "is_household_homeless", op: "eq", value: true },
      { field: "household_income_bracket_pct", op: "lte", value: 130 },
    ],
  },
  {
    name: "생애최초 특별공급",
    rules: [
      { field: "household_ever_owned_home", op: "eq", value: false },
      { field: "is_household_homeless", op: "eq", value: true },
      { field: "income_tax_paid_years", op: "gte", value: 5 },
      { field: "household_income_bracket_pct", op: "lte", value: 130 },
    ],
  },
  {
    name: "일반공급 1순위 (국민·공공)",
    rules: [
      { field: "is_household_homeless", op: "eq", value: true },
      { field: "has_win_history_5yr", op: "eq", value: false },
      { field: "account_months", op: "gte", value: 12 },
      { field: "deposit_count", op: "gte", value: 12 },
    ],
  },
  {
    name: "일반공급 1순위 (민영)",
    rules: [
      { field: "account_months", op: "gte", value: 12 },
      { field: "deposit_balance_krw", op: "gte", value: 3_000_000 },
    ],
  },
];

function defaultValue(meta: FieldMeta, op: string): any {
  if (op === "between") return [0, 0];
  if (meta.type === "bool") return true;
  if (meta.type === "enum") return meta.options?.[0]?.[0];
  if (meta.type === "region") return ["11"];
  return 0;
}

function toDraft(cats: Category[], fromApi: boolean): Category[] {
  return cats.map((c) => ({
    code: c.code,
    name: c.name,
    base_code: fromApi ? c.code : c.base_code ?? c.code,
    rules: (c.rules ?? []).map((r) => ({ ...r })),
    priority_rules: c.priority_rules ?? [],
    unparsed_conditions: [...(c.unparsed_conditions ?? [])],
  }));
}

function NumInput({ value, onChange, unit, krw }: { value: number; onChange: (v: number) => void; unit?: string; krw?: boolean }) {
  return (
    <span className="inline-flex items-center gap-1">
      <input
        type="number"
        className="input w-28 py-1"
        value={krw ? value / 10000 : value}
        onChange={(e) => onChange(krw ? Math.round(Number(e.target.value) * 10000) : Number(e.target.value))}
      />
      <span className="text-xs text-slate-500">{krw ? "만 원" : unit}</span>
    </span>
  );
}

function ValueEditor({ meta, rule, set }: { meta: FieldMeta; rule: Rule; set: (v: any) => void }) {
  const v = rule.value;
  if (rule.op === "between") {
    const [a, b] = Array.isArray(v) ? v : [0, 0];
    return (
      <span className="inline-flex flex-wrap items-center gap-1">
        <NumInput value={a} onChange={(x) => set([x, b])} unit={meta.unit} krw={meta.type === "krw"} />~
        <NumInput value={b} onChange={(x) => set([a, x])} unit={meta.unit} krw={meta.type === "krw"} />
      </span>
    );
  }
  if (meta.type === "bool")
    return (
      <select className="input w-28 py-1" value={String(v)} onChange={(e) => set(e.target.value === "true")}>
        <option value="true">예</option>
        <option value="false">아니요</option>
      </select>
    );
  if (meta.type === "enum")
    return (
      <select className="input w-28 py-1" value={v} onChange={(e) => set(e.target.value)}>
        {meta.options?.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
      </select>
    );
  if (meta.type === "region") {
    const arr: string[] = Array.isArray(v) ? v : [];
    return (
      <span className="flex flex-wrap gap-1">
        {REGIONS.map((r) => {
          const on = arr.includes(r.code);
          return (
            <button key={r.code} type="button"
              onClick={() => set(on ? arr.filter((x) => x !== r.code) : [...arr, r.code])}
              className={`rounded border px-1.5 py-0.5 text-[11px] ${on ? "border-brand-500 bg-brand-50 text-brand-700" : "border-slate-200 text-slate-500"}`}>
              {r.name.replace(/(특별자치시|특별자치도|특별시|광역시|도)$/, "")}
            </button>
          );
        })}
      </span>
    );
  }
  return <NumInput value={typeof v === "number" ? v : 0} onChange={set} unit={meta.unit} krw={meta.type === "krw"} />;
}

export default function RulesPage() {
  const [notices, setNotices] = useState<NoticeRow[] | null>(null);
  const [fields, setFields] = useState<FieldMeta[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [data, setData] = useState<RulesData | null>(null);
  const [draft, setDraft] = useState<Category[]>([]);
  const [note, setNote] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const fieldMap = useMemo(() => Object.fromEntries(fields.map((f) => [f.field, f])), [fields]);

  const loadList = useCallback(() => api<NoticeRow[]>("/api/admin/notices").then(setNotices).catch((e) => setMsg({ ok: false, text: e.message })), []);

  useEffect(() => {
    loadList();
    api<FieldMeta[]>("/api/admin/rule-fields").then(setFields);
    const q = new URLSearchParams(window.location.search).get("notice");
    if (q) setSelected(q);
  }, [loadList]);

  useEffect(() => {
    if (!selected) return;
    setMsg(null);
    api<RulesData>(`/api/admin/notices/${encodeURIComponent(selected)}/rules`).then((d) => {
      setData(d);
      setDraft(d.override ? toDraft(d.override.categories, false) : toDraft(d.api_categories, true));
      setNote(d.override?.note ?? "");
    });
  }, [selected]);

  const updateCat = (i: number, patch: Partial<Category>) => setDraft((ds) => ds.map((c, k) => (k === i ? { ...c, ...patch } : c)));
  const updateRule = (i: number, j: number, patch: Partial<Rule>) =>
    updateCat(i, { rules: draft[i].rules.map((r, k) => (k === j ? { ...r, ...patch } : r)) });

  function changeField(i: number, j: number, field: string) {
    const meta = fieldMap[field];
    const op = meta.ops[0];
    updateRule(i, j, { field, op, value: defaultValue(meta, op), note: undefined });
  }
  function changeOp(i: number, j: number, op: string) {
    const r = draft[i].rules[j];
    const meta = fieldMap[r.field];
    const keep = (op === "between") === (r.op === "between");
    updateRule(i, j, { op, value: keep ? r.value : defaultValue(meta, op) });
  }

  async function save() {
    if (!selected) return;
    setBusy(true);
    setMsg(null);
    try {
      const r = await api<any>(`/api/admin/notices/${encodeURIComponent(selected)}/rules`, {
        method: "PUT",
        body: JSON.stringify({ categories: draft.map((c) => ({ ...c, rules: c.rules.map((r) => ({ ...r, required: true })) })), note: note || null }),
      });
      setMsg({ ok: true, text: `저장하고 다시 매칭했어요. 내 판정: ${STATUS_LABEL[r.my_status] ?? r.my_status}${r.my_score != null ? ` (충족률 ${Math.round(r.my_score)}%)` : ""}` });
      loadList();
      const d = await api<RulesData>(`/api/admin/notices/${encodeURIComponent(selected)}/rules`);
      setData(d);
    } catch (e: any) {
      setMsg({ ok: false, text: e.message });
    } finally {
      setBusy(false);
    }
  }

  async function revert() {
    if (!selected || !confirm("직접 입력한 기준을 지우고 API 기본값으로 되돌릴까요?")) return;
    setBusy(true);
    try {
      const r = await api<any>(`/api/admin/notices/${encodeURIComponent(selected)}/rules`, { method: "DELETE" });
      const d = await api<RulesData>(`/api/admin/notices/${encodeURIComponent(selected)}/rules`);
      setData(d);
      setDraft(toDraft(d.api_categories, true));
      setNote("");
      setMsg({ ok: true, text: `API 기본값으로 되돌렸어요. 내 판정: ${STATUS_LABEL[r.my_status] ?? r.my_status}` });
      loadList();
    } finally {
      setBusy(false);
    }
  }

  const apiCats = data?.api_categories ?? [];

  return (
    <div className="mx-auto flex max-w-[1400px] flex-col md:h-[calc(100vh-57px)] md:flex-row">
      {/* 공고 목록 */}
      <aside className={`${selected ? "hidden md:block" : "block"} w-full overflow-y-auto border-r border-slate-200 bg-white md:w-[30%] md:min-w-[300px]`}>
        <div className="border-b border-slate-200 px-4 py-3">
          <div className="text-sm font-semibold">세부 자격 기준 입력</div>
          <div className="text-xs text-slate-500">공고문을 보고 기준을 넣으면 '원문 확인 필요'가 적격·부적격으로 바뀌어요</div>
        </div>
        {!notices ? (
          <p className="p-4 text-sm text-slate-500">불러오는 중…</p>
        ) : notices.length === 0 ? (
          <p className="p-4 text-sm text-slate-500">접수 중이거나 예정인 공고가 없습니다.</p>
        ) : (
          <ul>
            {notices.map((n) => (
              <li key={n.notice_id}>
                <button onClick={() => setSelected(n.notice_id)}
                  className={`w-full border-b border-slate-100 px-4 py-3 text-left hover:bg-slate-50 ${selected === n.notice_id ? "bg-brand-50" : ""}`}>
                  <div className="mb-1 flex gap-1">
                    {n.has_override ? (
                      <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-800">직접 입력함</span>
                    ) : n.unparsed_count > 0 ? (
                      <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800">확인 필요 {n.unparsed_count}</span>
                    ) : null}
                  </div>
                  <div className="text-sm font-medium">{n.title}</div>
                  <div className="text-xs text-slate-500">
                    {HOUSING_TYPE[n.housing_type]} · 마감 {fmtDate(n.deadline)} <b className="text-brand-700">{dday(n.deadline)}</b>
                  </div>
                </button>
              </li>
            ))}
          </ul>
        )}
      </aside>

      {/* 편집기 */}
      <section className={`${selected ? "block" : "hidden md:block"} flex-1 overflow-y-auto p-4`}>
        {!selected || !data ? (
          <div className="flex h-full items-center justify-center text-sm text-slate-500">왼쪽에서 공고를 선택하세요.</div>
        ) : (
          <div className="mx-auto flex max-w-4xl flex-col gap-4">
            <button className="btn-ghost w-fit md:hidden" onClick={() => setSelected(null)}>← 목록</button>
            <div className="card p-4">
              <h1 className="text-lg font-bold">{data.title}</h1>
              <div className="mt-1 flex flex-wrap items-center gap-2 text-sm">
                {data.source_url && (
                  <a href={data.source_url} target="_blank" rel="noreferrer" className="btn-ghost py-1 text-xs">공고문 열기 ↗</a>
                )}
                {data.override ? (
                  <span className="text-emerald-700">직접 입력한 기준 사용 중 · {fmtDate(data.override.updated_at, true)}</span>
                ) : (
                  <span className="text-slate-500">지금은 API 기본값(거주지·무주택만 판정) 사용 중</span>
                )}
              </div>
              <p className="mt-2 text-xs leading-relaxed text-slate-500">
                공고문에서 공급 유형별 자격을 찾아 조건으로 옮기세요. 확인을 마친 '원문 확인 항목'은 지워야 판정이 '적격'이 될 수 있어요.
                청년·신혼부부처럼 특별공급을 유형별로 나누려면 [+ 공급 유형 추가]로 유형을 만들고 '마감 기준'에 특별공급을 고르면 돼요.
              </p>
            </div>

            {draft.map((c, i) => (
              <div key={i} className="card p-4">
                <div className="mb-3 flex flex-wrap items-center gap-2">
                  <input className="input w-56 py-1 font-semibold" value={c.name} onChange={(e) => updateCat(i, { name: e.target.value })} />
                  <label className="text-xs text-slate-500">마감 기준</label>
                  <select className="input w-auto py-1 text-xs" value={c.base_code ?? ""} onChange={(e) => updateCat(i, { base_code: e.target.value })}>
                    {apiCats.map((a) => (
                      <option key={a.code} value={a.code}>{a.name} ({fmtDate(a.deadline, true)})</option>
                    ))}
                  </select>
                  <select className="input w-auto py-1 text-xs" value=""
                    onChange={(e) => {
                      const t = TEMPLATES.find((x) => x.name === e.target.value);
                      if (t && confirm(`'${t.name}' 예시 조건으로 바꿀까요? 숫자는 공고문 기준으로 고쳐 주세요.`))
                        updateCat(i, { rules: t.rules.map((r) => ({ ...r })) });
                    }}>
                    <option value="">템플릿으로 채우기…</option>
                    {TEMPLATES.map((t) => <option key={t.name} value={t.name}>{t.name}</option>)}
                  </select>
                  {draft.length > 1 && (
                    <button className="ml-auto text-xs text-red-600" onClick={() => setDraft(draft.filter((_, k) => k !== i))}>유형 삭제</button>
                  )}
                </div>

                <div className="text-xs font-medium text-slate-500">필수 조건 (모두 만족해야 적격)</div>
                <ul className="mt-1 divide-y divide-slate-100">
                  {c.rules.map((r, j) => {
                    const meta = fieldMap[r.field];
                    return (
                      <li key={j} className="flex flex-wrap items-center gap-2 py-2">
                        <select className="input w-44 py-1" value={r.field} onChange={(e) => changeField(i, j, e.target.value)}>
                          {fields.map((f) => <option key={f.field} value={f.field}>{f.label}</option>)}
                        </select>
                        {meta && (
                          <>
                            <select className="input w-20 py-1" value={r.op} onChange={(e) => changeOp(i, j, e.target.value)}>
                              {meta.ops.map((o) => <option key={o} value={o}>{OP_LABEL[o] ?? o}</option>)}
                            </select>
                            <ValueEditor meta={meta} rule={r} set={(v) => updateRule(i, j, { value: v })} />
                          </>
                        )}
                        <button className="ml-auto text-xs text-slate-400 hover:text-red-600"
                          onClick={() => updateCat(i, { rules: c.rules.filter((_, k) => k !== j) })}>삭제</button>
                      </li>
                    );
                  })}
                </ul>
                <button className="mt-1 text-xs font-medium text-brand-700"
                  onClick={() => updateCat(i, { rules: [...c.rules, { field: "age", op: "between", value: [19, 39] }] })}>
                  + 조건 추가
                </button>

                <div className="mt-4 text-xs font-medium text-slate-500">원문 확인 항목 (남아 있으면 '원문 확인 필요')</div>
                <ul className="mt-1 flex flex-col gap-1">
                  {c.unparsed_conditions.map((t, j) => (
                    <li key={j} className="flex items-center gap-2">
                      <input className="input flex-1 py-1 text-xs" value={t}
                        onChange={(e) => updateCat(i, { unparsed_conditions: c.unparsed_conditions.map((x, k) => (k === j ? e.target.value : x)) })} />
                      <button className="shrink-0 rounded border border-emerald-300 px-2 py-1 text-[11px] text-emerald-700 hover:bg-emerald-50"
                        onClick={() => updateCat(i, { unparsed_conditions: c.unparsed_conditions.filter((_, k) => k !== j) })}>
                        확인함 · 지우기
                      </button>
                    </li>
                  ))}
                </ul>
                <button className="mt-1 text-xs font-medium text-brand-700"
                  onClick={() => updateCat(i, { unparsed_conditions: [...c.unparsed_conditions, ""] })}>+ 원문 확인 항목 추가</button>
              </div>
            ))}

            <button className="btn-ghost w-fit"
              onClick={() => setDraft([...draft, {
                code: `CUSTOM_${Date.now() % 100000}`, name: "새 공급 유형", base_code: apiCats[0]?.code,
                rules: [], priority_rules: [], unparsed_conditions: [],
              }])}>
              + 공급 유형 추가
            </button>

            <div className="card sticky bottom-0 flex flex-wrap items-center gap-2 p-3">
              <input className="input min-w-[200px] flex-1" placeholder="메모 (예: 공고문 12쪽 소득·자산 기준 확인)" value={note} onChange={(e) => setNote(e.target.value)} />
              {data.override && <button disabled={busy} className="btn-ghost text-red-700" onClick={revert}>API 기본값으로 되돌리기</button>}
              <button disabled={busy} className="btn-primary" onClick={save}>{busy ? "저장 중…" : "저장하고 다시 매칭"}</button>
              {msg && <p className={`w-full text-sm ${msg.ok ? "text-emerald-700" : "text-red-700"}`}>{msg.text}</p>}
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
