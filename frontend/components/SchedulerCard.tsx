"use client";

import { useCallback, useEffect, useState } from "react";
import { api, post } from "@/lib/api";
import { fmtDate, parseKst } from "@/lib/format";

type Job = { next_run: string | null; last_run: string | null; last_ok: boolean | null; last_message: string | null };
type Snap = {
  enabled: boolean;
  running: boolean;
  interval_min: number;
  collect_days: number;
  service_key_set: boolean;
  jobs: { collect: Job; tick: Job };
  source: null | {
    last_success_at: string | null;
    last_attempt_at: string | null;
    consecutive_failures: number;
    last_error: string | null;
    stale: boolean;
  };
};

function when(s: string | null) {
  return s ? fmtDate(s, true) : "-";
}

function mins(s: string | null) {
  if (!s) return "";
  const diff = Math.round((parseKst(s).getTime() - Date.now()) / 60000);
  return diff <= 0 ? "곧" : `${diff}분 뒤`;
}

export default function SchedulerCard() {
  const [s, setS] = useState<Snap | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => api<Snap>("/api/admin/scheduler").then((x) => { setS(x); setErr(null); }).catch((e) => setErr(e.message)), []);

  useEffect(() => {
    load();
    const t = setInterval(load, 10000); // 10초마다 상태 갱신
    return () => clearInterval(t);
  }, [load]);

  async function act(fn: () => Promise<unknown>) {
    setBusy(true);
    try {
      await fn();
      await load();
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  }

  if (err && !s) return <section className="card mt-4 p-5 text-sm text-red-700">스케줄러 상태를 불러오지 못했어요: {err}</section>;
  if (!s) return null;
  const c = s.jobs.collect, t = s.jobs.tick, src = s.source;

  return (
    <section className="card mt-4 p-5">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="font-semibold">자동 수집 스케줄러</h2>
          <p className="text-sm text-slate-500">
            백엔드가 켜져 있는 동안 {s.interval_min}분마다 최근 {s.collect_days}일 공고를 가져오고, 1분마다 마감·알림을 처리해요.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${s.running ? "bg-emerald-100 text-emerald-800" : "bg-slate-200 text-slate-600"}`}>
            {s.running ? "● 실행 중" : "○ 꺼짐"}
          </span>
          <button disabled={busy} className="btn-ghost text-xs"
            onClick={() => act(() => post("/api/admin/scheduler", { enabled: !s.running }))}>
            {s.running ? "끄기" : "켜기"}
          </button>
          <button disabled={busy || !s.running || !s.service_key_set} className="btn-primary text-xs"
            onClick={() => act(() => post("/api/admin/scheduler/run-now"))}>
            지금 수집
          </button>
        </div>
      </div>

      {!s.service_key_set && (
        <p className="mb-3 rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-900">
          backend/.env에 DATA_GO_KR_SERVICE_KEY가 없어서 자동 수집은 건너뛰어요. 마감·알림 처리는 계속 돌아요.
        </p>
      )}

      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-xs text-slate-500">
            <th className="pb-1 font-medium">작업</th>
            <th className="pb-1 font-medium">다음 실행</th>
            <th className="pb-1 font-medium">마지막 실행</th>
            <th className="pb-1 font-medium">결과</th>
          </tr>
        </thead>
        <tbody>
          {[["공고 수집", c], ["마감·알림 처리", t]].map(([label, j]) => {
            const job = j as Job;
            return (
              <tr key={label as string} className="border-t border-slate-100 align-top">
                <td className="py-2 pr-2 font-medium">{label as string}</td>
                <td className="py-2 pr-2 text-xs text-slate-600">{s.running ? `${when(job.next_run)} (${mins(job.next_run)})` : "-"}</td>
                <td className="py-2 pr-2 text-xs text-slate-600">{when(job.last_run)}</td>
                <td className={`py-2 text-xs ${job.last_ok === false ? "text-red-700" : "text-slate-700"}`}>
                  {job.last_ok === false ? "⚠️ " : ""}{job.last_message ?? "아직 실행 전"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>

      {src && (
        <div className={`mt-3 rounded-md px-3 py-2 text-xs ${src.stale ? "bg-red-50 text-red-800" : "bg-slate-50 text-slate-600"}`}>
          청약홈 수집 상태: 마지막 성공 {when(src.last_success_at)}
          {src.consecutive_failures > 0 && ` · 연속 실패 ${src.consecutive_failures}회`}
          {src.stale && " · 대시보드에 '최신이 아닐 수 있음' 경고가 표시돼요"}
          {src.last_error && <div className="mt-1">최근 오류: {src.last_error}</div>}
        </div>
      )}
      <p className="mt-2 text-[11px] text-slate-400">
        켜기/끄기는 백엔드를 다시 켜면 .env의 SCHEDULER_ENABLED 값(기본 켜짐)으로 돌아가요. 수집 간격은 COLLECT_INTERVAL_MIN으로 바꿀 수 있어요.
      </p>
    </section>
  );
}
