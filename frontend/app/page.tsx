"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import NoticeDetail from "@/components/NoticeDetail";
import { ApiError, api } from "@/lib/api";
import type { MatchSummary } from "@/lib/types";
import { HOUSING_TYPE, dday, fmtDate } from "@/lib/format";

const BADGE_CLS: Record<string, string> = {
  NEW: "bg-brand-600 text-white",
  정정: "bg-orange-100 text-orange-800",
  "원문 확인 필요": "bg-amber-100 text-amber-800",
};

export default function Dashboard() {
  const router = useRouter();
  const [items, setItems] = useState<MatchSummary[] | null>(null);
  const [lastSynced, setLastSynced] = useState<string | null>(null);
  const [stale, setStale] = useState<string[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [welcome, setWelcome] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const r = await api<{ items: MatchSummary[]; last_synced_at: string | null }>("/api/matches");
      setItems(r.items);
      setLastSynced(r.last_synced_at);
      setSelected((cur) => cur ?? (typeof window !== "undefined" && window.innerWidth >= 768 ? r.items[0]?.match_id ?? null : null));
      const src = await api<{ source_type: string; stale: boolean }[]>("/api/sources");
      setStale(src.filter((s) => s.stale).map((s) => (s.source_type === "APPLYHOME_API" ? "청약홈" : s.source_type)));
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) router.replace("/onboarding");
      else setErr((e as Error).message);
    }
  }, [router]);

  useEffect(() => {
    refresh();
    const n = sessionStorage.getItem("backfill_count");
    if (n !== null) {
      setWelcome(`등록을 마쳤어요. 현재 신청 가능한 공고 ${n}건을 찾았습니다.`);
      sessionStorage.removeItem("backfill_count");
    }
  }, [refresh]);

  if (err) return <div className="mx-auto mt-10 max-w-lg card p-6 text-sm text-red-700">{err}</div>;
  if (!items) return <div className="p-6 text-sm text-slate-500">불러오는 중…</div>;

  return (
    <div className="mx-auto max-w-[1400px]">
      {welcome && (
        <div className="mx-4 mt-3 flex items-center justify-between rounded-lg border border-brand-100 bg-brand-50 px-3 py-2 text-sm text-brand-700">
          {welcome}
          <button onClick={() => setWelcome(null)} aria-label="닫기">×</button>
        </div>
      )}
      {stale.length > 0 && (
        <div className="mx-4 mt-3 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900">
          일부 공급처({stale.join(", ")})의 공고 정보가 최신이 아닐 수 있습니다. 마지막 갱신: {fmtDate(lastSynced, true)}
        </div>
      )}
      <div className="flex md:h-[calc(100vh-57px)]">
        {/* 좌측 리스트 */}
        <aside
          className={`${selected ? "hidden md:flex" : "flex"} w-full flex-col border-r border-slate-200 bg-white md:w-[28%] md:min-w-[280px]`}
        >
          <div className="border-b border-slate-200 px-4 py-3">
            <div className="text-sm font-semibold text-slate-800">지원 가능한 공고 {items.length}건</div>
            <div className="text-xs text-slate-500">내 자격 정보로 자동 선별했습니다</div>
          </div>
          {items.length === 0 ? (
            <div className="p-5 text-sm text-slate-600">
              <p className="font-medium">현재 조건에 맞는 접수 중인 공고가 없습니다.</p>
              <p className="mt-1">새 공고가 등록되면 알려드립니다.</p>
              <p className="mt-3 text-xs text-slate-500">마지막 공고 확인: {fmtDate(lastSynced, true)}</p>
              <div className="mt-3 flex gap-2">
                <Link href="/profile" className="btn-ghost">내 자격 정보 점검</Link>
                <Link href="/history" className="btn-ghost">지난 공고 보기</Link>
              </div>
            </div>
          ) : (
            <ul className="flex-1 overflow-y-auto">
              {items.map((m) => (
                <li key={m.match_id}>
                  <button
                    onClick={() => setSelected(m.match_id)}
                    className={`w-full border-b border-slate-100 px-4 py-3 text-left hover:bg-slate-50 ${
                      selected === m.match_id ? "bg-brand-50" : ""
                    }`}
                  >
                    <div className="mb-1 flex flex-wrap gap-1">
                      {m.badges.map((b) => (
                        <span key={b} className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${BADGE_CLS[b] ?? "bg-slate-100"}`}>{b}</span>
                      ))}
                    </div>
                    <div className="text-sm font-medium text-slate-900">{m.title}</div>
                    <div className="mt-0.5 text-xs text-slate-500">
                      {HOUSING_TYPE[m.housing_type]} · 마감 {fmtDate(m.effective_deadline)}{" "}
                      <span className="font-semibold text-brand-700">{dday(m.effective_deadline)}</span>
                    </div>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </aside>

        {/* 우측 상세 */}
        <section className={`${selected ? "block" : "hidden md:block"} flex-1 overflow-y-auto`}>
          {selected ? (
            <NoticeDetail key={selected} matchId={selected} onChanged={refresh} onBack={() => setSelected(null)} />
          ) : (
            <div className="flex h-full flex-col items-center justify-center gap-3 p-10 text-sm text-slate-500">
              {items.length === 0 ? (
                <>
                  <p>최근 마감된 공고는 이력에서 볼 수 있습니다.</p>
                  <Link href="/history" className="btn-ghost">지난 공고 이력</Link>
                </>
              ) : (
                <p>왼쪽에서 공고를 선택하세요.</p>
              )}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
