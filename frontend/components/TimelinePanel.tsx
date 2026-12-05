import type { Step } from "@/lib/types";
import { dday, fmtDate, parseKst } from "@/lib/format";

export default function TimelinePanel({ steps, eligible }: { steps: Step[]; eligible: string[] }) {
  const now = new Date();
  const items = steps.filter((s) => s.start).map((s) => ({ ...s, t: parseKst(s.start!) }));
  const nextIdx = items.findIndex((s) => (s.end ? parseKst(s.end) : s.t) >= now);

  return (
    <section className="card p-4">
      <h3 className="mb-3 text-sm font-semibold text-slate-800">청약 일정</h3>
      <ol className="relative ml-2 border-l-2 border-slate-200">
        {items.map((s, i) => {
          const mine = s.kind === "APPLY" && s.category && eligible.includes(s.category);
          const past = nextIdx === -1 || i < nextIdx;
          const current = i === nextIdx;
          return (
            <li key={i} className="relative mb-3 pl-5 last:mb-0">
              <span
                className={`absolute -left-[7px] top-1.5 h-3 w-3 rounded-full border-2 border-white ${
                  current ? "bg-brand-600 ring-4 ring-brand-100" : past ? "bg-slate-300" : mine ? "bg-brand-500" : "bg-slate-400"
                }`}
              />
              <div className="flex items-baseline justify-between gap-2">
                <div className={`text-sm ${past ? "text-slate-400" : "text-slate-800"} ${mine ? "font-semibold" : ""}`}>
                  {s.label}
                  {mine && <span className="ml-1.5 rounded bg-brand-600 px-1.5 py-0.5 text-[10px] font-medium text-white">내 접수일</span>}
                  {s.kind === "APPLY" && !mine && <span className="ml-1.5 text-[11px] text-slate-400">해당 없음</span>}
                </div>
                <div className={`shrink-0 text-xs ${current ? "font-semibold text-brand-700" : "text-slate-500"}`}>
                  {current && <span className="mr-1">{dday(s.start)}</span>}
                  {fmtDate(s.start, s.kind === "APPLY" || s.kind === "WINNER")}
                  {s.end && s.kind !== "APPLY" && ` ~ ${fmtDate(s.end)}`}
                  {s.end && s.kind === "APPLY" && ` ~ ${fmtDate(s.end, true).split(" ")[1]}`}
                </div>
              </div>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
