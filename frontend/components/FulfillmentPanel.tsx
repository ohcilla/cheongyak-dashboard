import Link from "next/link";
import type { Evaluation, RuleItem } from "@/lib/types";
import { STATUS_LABEL, fmtDate, showRule, showValue } from "@/lib/format";

const RESULT = {
  PASS: { label: "충족", cls: "bg-emerald-50 text-emerald-700 border-emerald-200" },
  FAIL: { label: "미충족", cls: "bg-red-50 text-red-700 border-red-200" },
  REVIEW: { label: "원문 확인 필요", cls: "bg-amber-50 text-amber-800 border-amber-200" },
};

function Gauge({ value, status }: { value: number; status: string }) {
  const r = 42;
  const c = 2 * Math.PI * r;
  const color = status === "ELIGIBLE" ? "#16a34a" : status === "NEEDS_REVIEW" ? "#d97706" : "#dc2626";
  return (
    <svg viewBox="0 0 110 110" className="h-28 w-28 shrink-0" role="img" aria-label={`충족률 ${value}%`}>
      <circle cx="55" cy="55" r={r} fill="none" stroke="#e5e7eb" strokeWidth="10" />
      <circle
        cx="55" cy="55" r={r} fill="none" stroke={color} strokeWidth="10" strokeLinecap="round"
        strokeDasharray={`${(c * value) / 100} ${c}`} transform="rotate(-90 55 55)"
      />
      <text x="55" y="54" textAnchor="middle" fontSize="20" fontWeight="700" fill="#111827">{Math.round(value)}%</text>
      <text x="55" y="72" textAnchor="middle" fontSize="10" fill="#6b7280">충족률</text>
    </svg>
  );
}

function Item({ it }: { it: RuleItem }) {
  const r = RESULT[it.result];
  return (
    <li className="flex items-start justify-between gap-3 border-b border-slate-100 py-2 last:border-0">
      <div className="min-w-0">
        <div className="text-sm font-medium text-slate-800">
          {it.label}
          {it.is_estimated && (
            <span className="ml-1.5 rounded border border-sky-200 bg-sky-50 px-1 py-0.5 text-[10px] font-medium text-sky-700">추정치</span>
          )}
        </div>
        <div className="text-xs text-slate-500">
          {it.field ? (
            <>내 값 {showValue(it.field, it.value)} · 기준 {showRule(it.field, it.op, it.target)}</>
          ) : (
            it.note
          )}
          {it.reason && <span className="text-amber-700"> · {it.reason}</span>}
        </div>
      </div>
      <span className={`shrink-0 rounded-full border px-2 py-0.5 text-[11px] font-medium ${r.cls}`}>{r.label}</span>
    </li>
  );
}

type Props = { ev: Evaluation | null; noticeId?: string; override?: { updated_at: string; note: string | null } | null; readOnly?: boolean };

export default function FulfillmentPanel({ ev, noticeId, override, readOnly }: Props) {
  if (!ev) return <div className="card p-4 text-sm text-slate-500">판정 정보가 없습니다.</div>;
  const rep = ev.categories.find((c) => c.code === ev.representative) ?? ev.categories[0];
  const others = ev.categories.filter((c) => c.code !== rep?.code);
  return (
    <section className="card p-4">
      <div className="mb-3 flex items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-slate-800">자격 충족률</h3>
        {noticeId && !readOnly && (
          <Link href={`/rules?notice=${encodeURIComponent(noticeId)}`} className="text-xs font-medium text-brand-700 hover:underline">
            {override ? "자격 기준 수정" : "공고문 보고 기준 입력"} →
          </Link>
        )}
      </div>
      {override && (
        <p className="mb-3 rounded-md bg-emerald-50 px-2 py-1 text-xs text-emerald-800">
          공고문을 보고 직접 입력한 기준으로 판정했어요 · {fmtDate(override.updated_at, true)}
          {override.note && ` · ${override.note}`}
        </p>
      )}
      <div className="flex items-center gap-4">
        <Gauge value={ev.fulfillment_score} status={rep?.status ?? ev.status} />
        <div className="min-w-0 text-sm">
          <div className="text-slate-500">대표 공급 유형</div>
          <div className="font-semibold text-slate-900">{rep?.name}</div>
          <div className="mt-1 flex flex-wrap gap-1">
            <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs">{STATUS_LABEL[rep?.status ?? ""] ?? rep?.status}</span>
            {rep?.priority_badges.map((b) => (
              <span key={b} className="rounded bg-brand-50 px-1.5 py-0.5 text-xs text-brand-700">우선공급 · {b}</span>
            ))}
          </div>
        </div>
      </div>
      <ul className="mt-3">{rep?.items.map((it, i) => <Item key={i} it={it} />)}</ul>
      {others.length > 0 && (
        <div className="mt-3 border-t border-slate-100 pt-3">
          <div className="mb-1 text-xs font-medium text-slate-500">다른 공급 유형</div>
          <ul className="space-y-1">
            {others.map((c) => (
              <li key={c.code} className="flex justify-between text-sm">
                <span>{c.name}</span>
                <span className="text-slate-500">
                  {STATUS_LABEL[c.status]} · {c.pass_count}/{c.total_count}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
