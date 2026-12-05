"use client";

import { useCallback, useEffect, useState } from "react";
import NoticeDetail from "@/components/NoticeDetail";
import { api, post } from "@/lib/api";
import type { MatchSummary } from "@/lib/types";
import { DECISION_LABEL, dday, fmtDate } from "@/lib/format";

type Tabs = { applied: MatchSummary[]; closed: MatchSummary[]; cancelled: MatchSummary[] };
const TAB_LABEL: Record<keyof Tabs, string> = { applied: "신청한 공고", closed: "마감·숨김 공고", cancelled: "취소된 공고" };

function nextStep(m: MatchSummary, kind: string) {
  return m.schedule_timeline.steps.find((s) => s.kind === kind)?.start ?? null;
}

export default function History() {
  const [tabs, setTabs] = useState<Tabs | null>(null);
  const [tab, setTab] = useState<keyof Tabs>("applied");
  const [open, setOpen] = useState<{ id: string; version?: number } | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(() => api<Tabs>("/api/matches?scope=history").then(setTabs).catch((e) => setErr(e.message)), []);
  useEffect(() => {
    load();
  }, [load]);

  async function openItem(m: MatchSummary) {
    // 열람 당시 버전 기준으로 연다
    const d = await api(`/api/matches/${m.match_id}`);
    setOpen({ id: m.match_id, version: d.match.viewed_notice_version ?? d.notice.current_version });
  }

  async function undismiss(m: MatchSummary) {
    await post(`/api/matches/${m.match_id}/decision`, { action: "UNDISMISS" });
    load();
  }

  if (err) return <div className="card m-6 p-4 text-sm text-red-700">{err}</div>;
  if (!tabs) return <div className="p-6 text-sm text-slate-500">불러오는 중…</div>;

  if (open)
    return (
      <div className="mx-auto max-w-5xl">
        <button className="btn-ghost m-4 mb-0" onClick={() => setOpen(null)}>← 이력 목록</button>
        <NoticeDetail matchId={open.id} version={open.version} />
      </div>
    );

  const list = tabs[tab];
  return (
    <div className="mx-auto max-w-3xl px-4 py-8">
      <h1 className="text-xl font-bold">지난 공고 이력</h1>
      <div className="mt-4 flex gap-1 border-b border-slate-200">
        {(Object.keys(TAB_LABEL) as (keyof Tabs)[]).map((k) => (
          <button key={k} onClick={() => setTab(k)}
            className={`-mb-px border-b-2 px-3 py-2 text-sm ${tab === k ? "border-brand-600 font-semibold text-brand-700" : "border-transparent text-slate-500"}`}>
            {TAB_LABEL[k]} {tabs[k].length}
          </button>
        ))}
      </div>
      {list.length === 0 ? (
        <p className="py-10 text-center text-sm text-slate-500">해당하는 공고가 없습니다.</p>
      ) : (
        <ul className="mt-3 flex flex-col gap-2">
          {list.map((m) => (
            <li key={m.match_id} className="card flex items-center justify-between gap-3 p-4">
              <button className="min-w-0 text-left" onClick={() => openItem(m)}>
                <div className="text-sm font-medium text-slate-900">{m.title}</div>
                <div className="mt-0.5 text-xs text-slate-500">
                  {DECISION_LABEL[m.decision_state]}
                  {tab === "applied" && (
                    <>
                      {" "}· 당첨자 발표 {fmtDate(nextStep(m, "WINNER"))} <b className="text-brand-700">{dday(nextStep(m, "WINNER"))}</b>
                      {" "}· 계약 {fmtDate(nextStep(m, "CONTRACT"))} {dday(nextStep(m, "CONTRACT"))}
                    </>
                  )}
                  {tab === "closed" && <> · 마감 {fmtDate(m.effective_deadline, true)}</>}
                  {tab === "cancelled" && <> · 취소일 {fmtDate(m.cancelled_at)}</>}
                </div>
              </button>
              {m.can_undismiss && <button className="btn-ghost shrink-0 text-xs" onClick={() => undismiss(m)}>숨김 해제</button>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
