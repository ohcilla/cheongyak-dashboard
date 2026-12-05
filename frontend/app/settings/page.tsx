"use client";

import { useEffect, useState } from "react";
import { api, post, put } from "@/lib/api";
import { fmtDate } from "@/lib/format";

type Pref = {
  web_push_enabled: boolean;
  email_enabled: boolean;
  delivery_mode: "IMMEDIATE" | "DAILY_DIGEST";
  digest_time: string;
  quiet_hours_start: string | null;
  quiet_hours_end: string | null;
  email: string | null;
};
type Log = { log_id: string; event_type: string; channel: string; status: string; message: string; created_at: string };

const EVENT_LABEL: Record<string, string> = {
  NEW_MATCH: "새 공고", CORRECTION: "정정", INELIGIBLE_CHANGE: "부적격 전환", CANCELLATION: "취소",
  BACKFILL_SUMMARY: "가입 요약", DAILY_DIGEST: "하루 요약", DEADLINE_SOON: "마감 임박",
};
const STATUS_LABEL: Record<string, string> = { SENT: "발송", BATCHED: "요약 대기", QUEUED: "대기", FAILED: "실패(재시도)" };
type MailStatus = { configured: boolean; deadline_alert_days: number };

export default function Settings() {
  const [p, setP] = useState<Pref | null>(null);
  const [logs, setLogs] = useState<Log[]>([]);
  const [saved, setSaved] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [mail, setMail] = useState<MailStatus | null>(null);
  const [testMsg, setTestMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [testing, setTesting] = useState(false);

  const loadLogs = () => api<Log[]>("/api/notifications").then(setLogs);
  useEffect(() => {
    api<Pref>("/api/preferences").then(setP).catch((e) => setErr(e.message));
    loadLogs().catch(() => {});
    api<MailStatus>("/api/notifications/email-status").then(setMail).catch(() => {});
  }, []);

  async function sendTest() {
    if (!p) return;
    setTesting(true);
    setTestMsg(null);
    try {
      await save();
      const r = await post<{ to: string }>("/api/notifications/test-email", { email: p.email });
      setTestMsg({ ok: true, text: `${r.to} 로 보냈어요. 1~2분 안에 메일함(스팸함 포함)을 확인하세요.` });
    } catch (e: any) {
      setTestMsg({ ok: false, text: e.message });
    } finally {
      setTesting(false);
    }
  }

  async function save() {
    if (!p) return;
    const body = { ...p, quiet_hours_start: p.quiet_hours_start || null, quiet_hours_end: p.quiet_hours_end || null };
    await put("/api/preferences", body);
    setSaved(true);
    setTimeout(() => setSaved(false), 2000);
  }

  if (err) return <div className="card m-6 p-4 text-sm text-red-700">{err}</div>;
  if (!p) return <div className="p-6 text-sm text-slate-500">불러오는 중…</div>;
  const t = (s: string | null) => (s ? s.slice(0, 5) : "");

  return (
    <div className="mx-auto max-w-3xl px-4 py-8">
      <h1 className="text-xl font-bold">알림 설정</h1>
      <section className="card mt-4 flex flex-col gap-4 p-5">
        <div>
          <div className="field-label">알림 수단</div>
          <div className="flex flex-wrap gap-3 text-sm">
            <label className="flex items-center gap-2"><input type="checkbox" checked={p.web_push_enabled} onChange={(e) => setP({ ...p, web_push_enabled: e.target.checked })} />웹 푸시</label>
            <label className="flex items-center gap-2"><input type="checkbox" checked={p.email_enabled} onChange={(e) => setP({ ...p, email_enabled: e.target.checked })} />이메일</label>
          </div>
          {p.email_enabled && (
            <div className="mt-2 flex flex-col gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <input type="email" className="input max-w-sm" placeholder="받을 이메일 주소" value={p.email ?? ""} onChange={(e) => setP({ ...p, email: e.target.value })} />
                <button className="btn-ghost text-sm" disabled={testing || !p.email} onClick={sendTest}>
                  {testing ? "보내는 중…" : "테스트 메일 보내기"}
                </button>
              </div>
              {testMsg && <p className={`text-sm ${testMsg.ok ? "text-emerald-700" : "text-red-700"}`}>{testMsg.text}</p>}
              {mail && !mail.configured && (
                <p className="rounded-lg bg-amber-50 p-2 text-xs text-amber-800">
                  서버에 메일 발송 키(RESEND_API_KEY)가 없어 지금은 발송 기록만 남습니다.
                </p>
              )}
              {mail?.configured && (
                <p className="text-xs text-slate-500">
                  새 매칭·정정·취소 메일과, 지원 가능한 공고의 접수 마감 {mail.deadline_alert_days}일 전(아침 알림 시각 이후)에 마감 임박 메일을 한 번 보냅니다.
                </p>
              )}
            </div>
          )}
        </div>
        <div>
          <div className="field-label">발송 방식</div>
          <div className="flex flex-wrap gap-3 text-sm">
            <label className="flex items-center gap-2"><input type="radio" checked={p.delivery_mode === "IMMEDIATE"} onChange={() => setP({ ...p, delivery_mode: "IMMEDIATE" })} />즉시</label>
            <label className="flex items-center gap-2"><input type="radio" checked={p.delivery_mode === "DAILY_DIGEST"} onChange={() => setP({ ...p, delivery_mode: "DAILY_DIGEST" })} />하루 1회 요약</label>
            {p.delivery_mode === "DAILY_DIGEST" && (
              <input type="time" className="input w-32" value={t(p.digest_time)} onChange={(e) => setP({ ...p, digest_time: e.target.value })} />
            )}
          </div>
        </div>
        <div>
          <div className="field-label">방해 금지 시간대</div>
          <div className="flex items-center gap-2 text-sm">
            <input type="time" className="input w-32" value={t(p.quiet_hours_start)} onChange={(e) => setP({ ...p, quiet_hours_start: e.target.value || null })} />
            ~
            <input type="time" className="input w-32" value={t(p.quiet_hours_end)} onChange={(e) => setP({ ...p, quiet_hours_end: e.target.value || null })} />
          </div>
        </div>
        <p className="rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
          부적격 전환·공고 취소·마감 임박 알림은 요약 설정과 관계없이 바로 보냅니다(방해 금지 시간대에는 끝난 뒤 발송). 마감 임박 알림은 아래 &lsquo;하루 1회 요약&rsquo; 시각(기본 오전 8시) 이후에 보냅니다.
        </p>
        <div className="flex items-center justify-end gap-3">
          {saved && <span className="text-sm text-emerald-700">저장했습니다</span>}
          <button className="btn-primary" onClick={save}>저장</button>
        </div>
      </section>

      <section className="card mt-4 p-5">
        <div className="mb-2 flex items-center justify-between">
          <h2 className="font-semibold">알림 기록</h2>
          <button className="btn-ghost text-xs" onClick={loadLogs}>새로고침</button>
        </div>
        <p className="mb-3 text-xs text-slate-500">이메일은 실제로 발송되고, 웹 푸시는 아직 기록만 남깁니다. 실패한 메일은 30분마다 최대 3번 다시 보냅니다.</p>
        {logs.length === 0 ? (
          <p className="text-sm text-slate-500">아직 알림이 없습니다.</p>
        ) : (
          <table className="w-full text-sm">
            <tbody>
              {logs.map((l) => (
                <tr key={l.log_id} className="border-t border-slate-100">
                  <td className="py-1.5 pr-2 text-xs text-slate-500">{fmtDate(l.created_at, true)}</td>
                  <td className="py-1.5 pr-2"><span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs">{EVENT_LABEL[l.event_type] ?? l.event_type}</span></td>
                  <td className="py-1.5 pr-2">{l.message}</td>
                  <td className="py-1.5 pr-2 text-xs text-slate-500">{l.channel === "EMAIL" ? "이메일" : "웹 푸시"}</td>
                  <td className="py-1.5 text-right text-xs">{STATUS_LABEL[l.status] ?? l.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
