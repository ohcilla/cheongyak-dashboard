"use client";

import { useEffect, useState } from "react";
import { api, post } from "@/lib/api";
import SchedulerCard from "@/components/SchedulerCard";

type CollectStatus = {
  service_key_set: boolean;
  kakao_rest_key_set: boolean;
  last: null | { ok: boolean; at: string; error?: string; [k: string]: unknown };
};

const NOTICES = [
  { id: "SAMPLE-2026-0001", name: "마곡 공공분양(청년 특공·일반)" },
  { id: "SAMPLE-2026-0002", name: "영등포 청년안심주택" },
  { id: "SAMPLE-2026-0003", name: "송파 민영 아파트" },
  { id: "SAMPLE-2026-0004", name: "검단 신혼·생애최초(페르소나 부적격)" },
];

export default function Demo() {
  const [log, setLog] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<CollectStatus | null>(null);
  const [days, setDays] = useState(30);

  const loadStatus = () => api<CollectStatus>("/api/admin/collect/status").then(setStatus).catch(() => {});
  useEffect(() => {
    loadStatus();
  }, []);

  async function run(label: string, fn: () => Promise<unknown>) {
    setBusy(true);
    try {
      const r = await fn();
      setLog((l) => [`✓ ${label} → ${JSON.stringify(r)}`, ...l]);
    } catch (e: any) {
      setLog((l) => [`✗ ${label} → ${e.message}`, ...l]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto max-w-3xl px-4 py-8">
      <h1 className="text-xl font-bold">데모 도구</h1>
      <p className="mt-1 text-sm text-slate-600">
        발표·테스트용으로 수집 이벤트를 흉내 냅니다. 실행한 뒤 대시보드와 알림 기록에서 결과를 확인하세요.
      </p>

      <SchedulerCard />

      <section className="card mt-4 p-5">
        <h2 className="mb-1 font-semibold">실제 공고 가져오기 (청약홈 API)</h2>
        <p className="mb-3 text-sm text-slate-500">최근 모집공고가 난 APT 분양 공고를 가져와 저장하고 내 자격과 매칭합니다.</p>
        {status && (
          <ul className="mb-3 space-y-1 text-sm">
            <li>{status.service_key_set ? "✅" : "⚠️"} 공공데이터포털 인증키 {status.service_key_set ? "설정됨" : "없음 — backend/.env에 DATA_GO_KR_SERVICE_KEY를 넣고 백엔드를 다시 켜세요"}</li>
            <li>{status.kakao_rest_key_set ? "✅" : "ℹ️"} 카카오 REST API 키 {status.kakao_rest_key_set ? "설정됨 (정확한 위치·주변 시설 계산)" : "없음 (시·도 대표 위치로 표시, 주변 시설 없음)"}</li>
            {status.last && (
              <li className={status.last.ok ? "text-slate-600" : "text-red-700"}>
                마지막 수집: {status.last.at.slice(0, 16).replace("T", " ")} · {status.last.ok ? "성공" : `실패 — ${status.last.error}`}
              </li>
            )}
          </ul>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <label className="text-sm text-slate-600">최근</label>
          <input type="number" min={1} max={120} value={days} onChange={(e) => setDays(Number(e.target.value) || 30)} className="input w-20" />
          <span className="text-sm text-slate-600">일 안에 공고된 것</span>
          <button disabled={busy || !status?.service_key_set} className="btn-primary"
            onClick={() => run(`청약홈 공고 가져오기(최근 ${days}일)`, () => post(`/api/admin/collect/applyhome?days=${days}`)).then(loadStatus)}>
            가져오기
          </button>
          <button disabled={busy || !status?.kakao_rest_key_set} className="btn-ghost"
            title="이미 저장된 실제 공고의 위치와 주변 시설을 지금 방식으로 다시 계산합니다"
            onClick={() => run("실제 공고 위치 다시 계산", () => post("/api/admin/relocate"))}>
            위치 다시 계산
          </button>
        </div>
        <p className="mt-2 text-xs text-slate-500">
          결과의 new는 새로 저장한 공고, corrected는 정정으로 감지한 공고, skipped는 이미 마감돼 건너뛴 공고, relocated는 위치를 고친 공고 수입니다. errors에는 정확한 위치를 못 찾아 대략 위치로 표시한 공고도 나와요. 공고가 많으면 1~2분 걸릴 수 있어요.
        </p>
      </section>

      <section className="card mt-4 p-5">
        <h2 className="mb-3 font-semibold">정정·취소 공고 (샘플 공고용)</h2>
        <ul className="flex flex-col gap-3">
          {NOTICES.map((n) => (
            <li key={n.id} className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3 last:border-0">
              <span className="text-sm">{n.name}</span>
              <div className="flex flex-wrap gap-1">
                <button disabled={busy} className="btn-ghost text-xs" onClick={() => run(`${n.name} 접수일 2일 연기`, () => post(`/api/demo/notices/${n.id}/correct`, { kind: "deadline" }))}>접수일 연기</button>
                <button disabled={busy} className="btn-ghost text-xs" onClick={() => run(`${n.name} 분양가 3% 인상`, () => post(`/api/demo/notices/${n.id}/correct`, { kind: "price" }))}>분양가 인상</button>
                <button disabled={busy} className="btn-ghost text-xs" onClick={() => run(`${n.name} 소득 기준 100%로 강화`, () => post(`/api/demo/notices/${n.id}/correct`, { kind: "income_rule" }))}>소득 기준 강화</button>
                <button disabled={busy} className="btn-ghost text-xs text-red-700" onClick={() => run(`${n.name} 취소`, () => post(`/api/demo/notices/${n.id}/cancel`))}>공고 취소</button>
              </div>
            </li>
          ))}
        </ul>
      </section>

      <section className="card mt-4 flex flex-wrap gap-2 p-5">
        <button disabled={busy} className="btn-ghost" onClick={() => run("새 공고 등록", () => post("/api/demo/new-notice"))}>새 공고 등록</button>
        <button disabled={busy} className="btn-ghost" onClick={() => run("하루 요약 발송", () => post("/api/demo/digest"))}>하루 요약 발송</button>
        <button disabled={busy} className="btn-ghost text-red-700"
          onClick={() => confirm("모든 데이터(프로필 포함)를 지우고 샘플 공고로 되돌릴까요?") && run("초기화", () => post("/api/demo/reset?samples=true"))}>
          전체 초기화 (샘플 포함)
        </button>
        <button disabled={busy} className="btn-ghost text-red-700"
          onClick={() => confirm("모든 데이터(프로필 포함)를 지우고 공고 없이 비울까요? 이후 '가져오기'로 실제 공고만 채울 수 있어요.") && run("초기화(샘플 없음)", () => post("/api/demo/reset?samples=false"))}>
          전체 초기화 (실제 공고만 쓰기)
        </button>
      </section>

      {log.length > 0 && (
        <pre className="card mt-4 max-h-64 overflow-auto whitespace-pre-wrap p-4 text-xs text-slate-700">{log.join("\n")}</pre>
      )}
    </div>
  );
}
