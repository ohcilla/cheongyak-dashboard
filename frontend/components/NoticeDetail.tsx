"use client";

import dynamic from "next/dynamic";
import { useCallback, useEffect, useState } from "react";
import { api, post } from "@/lib/api";
import type { Detail } from "@/lib/types";
import { KAKAO_MAP_KEY } from "@/lib/poi";
import { DECISION_LABEL, HOUSING_TYPE, TRIGGER_LABEL, STATUS_LABEL, dday, fmtDate, won } from "@/lib/format";
import FulfillmentPanel from "./FulfillmentPanel";
import TimelinePanel from "./TimelinePanel";

const mapLoading = () => (
  <div className="flex h-full items-center justify-center rounded-xl bg-slate-100 text-sm text-slate-500">지도 불러오는 중…</div>
);
const NoticeMap = dynamic(() => import("./NoticeMap"), { ssr: false, loading: mapLoading });
const KakaoMap = dynamic(() => import("./KakaoMap"), { ssr: false, loading: mapLoading });

/** 카카오 키가 있으면 카카오맵, 없거나 로딩에 실패하면 OpenStreetMap */
function MapView(props: { lat: number; lng: number; title: string; priceLabel: string; pois: Detail["pois"] }) {
  const [kakaoFailed, setKakaoFailed] = useState<string | null>(null);
  if (KAKAO_MAP_KEY && !kakaoFailed) return <KakaoMap {...props} onError={setKakaoFailed} />;
  return (
    <div className="relative h-full">
      <NoticeMap {...props} />
      {kakaoFailed && (
        <div className="absolute bottom-2 left-2 z-[500] max-w-[80%] rounded-md border border-amber-300 bg-amber-50 px-2 py-1 text-[11px] text-amber-900">
          카카오맵을 불러오지 못해 OpenStreetMap으로 표시합니다({kakaoFailed}). JavaScript SDK 도메인 등록과 카카오맵 사용 설정을 확인하세요.
        </div>
      )}
    </div>
  );
}

function showChange(v: unknown): string {
  if (v === null || v === undefined) return "-";
  if (typeof v === "string") return /^\d{4}-\d\d-\d\dT/.test(v) ? fmtDate(v, true) : v;
  if (typeof v === "object" && v && "items" in (v as any)) {
    const p = v as { items: { area: string; min: number; max: number }[] };
    return p.items.map((i) => `${i.area} ${won(i.min)}~${won(i.max)}`).join(", ");
  }
  return "변경됨";
}

type Props = { matchId: string; version?: number; onChanged?: () => void; onBack?: () => void };

export default function NoticeDetail({ matchId, version, onChanged, onBack }: Props) {
  const [d, setD] = useState<Detail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [showHistory, setShowHistory] = useState(false);

  const load = useCallback(async () => {
    setErr(null);
    try {
      const detail = await api<Detail>(`/api/matches/${matchId}${version ? `?version=${version}` : ""}`);
      setD(detail);
      if (!detail.read_only) {
        // 변경 내용을 먼저 받아 둔 뒤 '열람함'으로 기록한다 (viewed_notice_version 갱신)
        const r = await post<{ decision_state: string }>(`/api/matches/${matchId}/view`);
        setD({ ...detail, match: { ...detail.match, decision_state: r.decision_state, badges: [] } });
        onChanged?.();
      }
    } catch (e: any) {
      setErr(e.message);
    }
  }, [matchId, version, onChanged]);

  useEffect(() => {
    setD(null);
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [matchId, version]);

  async function decide(action: string) {
    setBusy(true);
    try {
      await post(`/api/matches/${matchId}/decision`, { action });
      const detail = await api<Detail>(`/api/matches/${matchId}`);
      setD({ ...detail, changes_since_viewed: d?.changes_since_viewed ?? {} });
      onChanged?.();
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  }

  if (err) return <div className="card m-4 p-4 text-sm text-red-700">{err}</div>;
  if (!d) return <div className="p-6 text-sm text-slate-500">불러오는 중…</div>;

  const n = d.notice;
  const prices = n.price_summary.items;
  const lo = Math.min(...prices.map((p) => p.min));
  const hi = Math.max(...prices.map((p) => p.max));
  const priceLabel = `${won(lo)} ~ ${won(hi)}${n.price_summary.unit.includes("보증금") ? " (보증금)" : ""}`;
  const changes = Object.values(d.changes_since_viewed);
  const state = d.match.decision_state;

  return (
    <div className="flex flex-col gap-4 p-4">
      {onBack && (
        <button onClick={onBack} className="btn-ghost w-fit md:hidden">← 목록</button>
      )}

      {d.read_only && (
        <div className="rounded-lg border border-slate-300 bg-slate-50 px-3 py-2 text-sm text-slate-700">
          v{n.shown_version} 기준 읽기 전용 화면입니다. {n.current_version > n.shown_version && `최신은 v${n.current_version}입니다.`}
        </div>
      )}

      {/* 상단 요약 헤더 */}
      <section className="card p-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-1.5 text-xs">
              <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-700">{HOUSING_TYPE[n.housing_type]}</span>
              <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-700">{STATUS_LABEL[d.match.eligibility_status]}</span>
              {n.is_corrected && <span className="rounded bg-orange-100 px-1.5 py-0.5 text-orange-800">정정 공고 v{n.current_version}</span>}
              {n.status === "CANCELLED" && <span className="rounded bg-red-100 px-1.5 py-0.5 text-red-700">취소됨</span>}
              <span className="text-slate-400">· {DECISION_LABEL[state]}</span>
            </div>
            <h1 className="mt-1 text-lg font-bold text-slate-900 md:text-xl">{n.title}</h1>
            <div className="mt-1 text-sm text-slate-600">
              {n.address} · 총 {n.total_units.toLocaleString()}세대 · {priceLabel}
            </div>
            <div className="mt-1 text-xs text-slate-400">
              {n.source_url && (
                <a className="underline" href={n.source_url} target="_blank" rel="noreferrer">원문 공고</a>
              )}{" "}
              · 마지막 갱신 {fmtDate(n.last_synced_at, true)}
            </div>
          </div>
          {!d.read_only && n.status !== "CANCELLED" && (
            <div className="flex shrink-0 flex-wrap gap-2">
              {(state === "VIEWED" || state === "NOTIFIED") && (
                <>
                  <button disabled={busy} className="btn-primary" onClick={() => decide("APPLY_INTENDED")}>신청 예정</button>
                  <button disabled={busy} className="btn-ghost" onClick={() => decide("DISMISS")}>패스</button>
                </>
              )}
              {state === "APPLY_INTENDED" && (
                <>
                  <button disabled={busy} className="btn-primary" onClick={() => decide("APPLIED")}>✓ 신청 완료</button>
                  <button disabled={busy} className="btn-ghost" onClick={() => decide("CANCEL_INTENT")}>신청 예정 취소</button>
                </>
              )}
              {state === "APPLIED" && <span className="rounded-lg bg-emerald-50 px-3 py-2 text-sm font-medium text-emerald-700">신청 완료</span>}
              {state === "DISMISSED" && <button disabled={busy} className="btn-ghost" onClick={() => decide("UNDISMISS")}>숨김 해제</button>}
            </div>
          )}
        </div>
        {d.match.effective_deadline && (
          <div className="mt-3 text-sm">
            <span className="font-semibold text-brand-700">{dday(d.match.effective_deadline)}</span>
            <span className="text-slate-600"> · 내가 지원 가능한 접수 마감 {fmtDate(d.match.effective_deadline, true)}</span>
          </div>
        )}
      </section>

      {/* 정정 하이라이트 배너 */}
      {changes.length > 0 && (
        <section className="rounded-xl border border-orange-300 bg-orange-50 p-4">
          <div className="mb-2 text-sm font-semibold text-orange-900">
            {d.read_only ? `v${n.shown_version} 이후 바뀐 내용` : "마지막으로 본 뒤 바뀐 내용"}
          </div>
          <ul className="space-y-1 text-sm">
            {changes.map((c) => (
              <li key={c.label} className="text-orange-900">
                <span className="font-medium">{c.label}</span>:{" "}
                <span className="text-orange-700 line-through">{showChange(c.before)}</span> → <span className="font-semibold">{showChange(c.after)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {n.has_unparsed_conditions && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
          일부 세부 조건은 공고문 원문을 확인해야 합니다.
        </div>
      )}

      {/* 지도 */}
      <section className="card h-[40vh] min-h-[280px] overflow-hidden p-0 md:h-[420px]">
        <MapView lat={n.lat} lng={n.lng} title={n.title} priceLabel={priceLabel} pois={d.pois} />
      </section>

      {/* 하단 2열 */}
      <div className="grid gap-4 lg:grid-cols-2">
        <FulfillmentPanel ev={d.evaluation} noticeId={n.notice_id} override={d.rules_override} readOnly={d.read_only} />
        <div className="flex flex-col gap-4">
          <TimelinePanel steps={n.schedule_timeline.steps} eligible={d.match.eligible_categories} />
          <section className="card p-4">
            <h3 className="mb-2 text-sm font-semibold text-slate-800">분양 정보</h3>
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-xs text-slate-500">
                  <th className="pb-1 font-medium">면적</th>
                  <th className="pb-1 font-medium">가격 범위 ({n.price_summary.unit})</th>
                </tr>
              </thead>
              <tbody>
                {prices.map((p) => (
                  <tr key={p.area} className="border-t border-slate-100">
                    <td className="py-1.5">{p.area}</td>
                    <td className="py-1.5">{won(p.min)} ~ {won(p.max)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </div>
      </div>

      {/* 판정 이력 */}
      <section className="card p-4">
        <button className="text-sm font-semibold text-slate-800" onClick={() => setShowHistory(!showHistory)}>
          판정 이력 {d.evaluation_history.length}건 {showHistory ? "▲" : "▼"}
        </button>
        {showHistory && (
          <table className="mt-2 w-full text-sm">
            <tbody>
              {d.evaluation_history.map((h, i) => (
                <tr key={i} className="border-t border-slate-100">
                  <td className="py-1.5 text-slate-500">{fmtDate(h.evaluated_at, true)}</td>
                  <td className="py-1.5">{TRIGGER_LABEL[h.trigger] ?? h.trigger}</td>
                  <td className="py-1.5">v{h.notice_version}</td>
                  <td className="py-1.5">{STATUS_LABEL[h.status]}</td>
                  <td className="py-1.5 text-right">{Math.round(h.score)}%</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <p className="text-xs leading-relaxed text-slate-500">{d.disclaimer}</p>
    </div>
  );
}
