"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { STEPS, StepFields, missingRequired } from "@/components/ProfileForm";
import { ApiError, api, put } from "@/lib/api";
import type { Profile } from "@/lib/types";
import { parseKst } from "@/lib/format";

type Summary = { newly_eligible: string[]; no_longer_eligible: string[] };

function monthsAgo(s?: string | null) {
  if (!s) return null;
  const d = parseKst(s);
  const n = new Date();
  return (n.getFullYear() - d.getFullYear()) * 12 + n.getMonth() - d.getMonth();
}

export default function ProfilePage() {
  const router = useRouter();
  const [p, setP] = useState<Profile | null>(null);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<Profile>("/api/me")
      .then(({ user_id, ...rest }) => setP(rest))
      .catch((e) => (e instanceof ApiError && e.status === 404 ? router.replace("/onboarding") : setErr(e.message)));
  }, [router]);

  async function save() {
    if (!p) return;
    const miss = missingRequired(p);
    if (miss.length) return setErr(`필수 항목을 입력하세요: ${miss.join(", ")}`);
    setBusy(true);
    setErr(null);
    try {
      const r = await put<{ summary: Summary }>("/api/me", p);
      setSummary(r.summary);
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  }

  if (!p) return <div className="p-6 text-sm text-slate-500">{err ?? "불러오는 중…"}</div>;
  const depAge = monthsAgo(p.deposit_count_confirmed_at);
  const balAge = monthsAgo(p.deposit_balance_confirmed_at);

  return (
    <div className="mx-auto max-w-3xl px-4 py-8">
      <h1 className="text-xl font-bold">내 자격 정보</h1>
      <p className="mt-1 text-sm text-slate-600">
        이사·결혼·소득 구간 변경처럼 실제로 바뀐 것만 수정하세요. 나이·기간·납입 횟수는 자동으로 계산됩니다.
      </p>

      {summary && (
        <div className="mt-4 rounded-xl border border-brand-100 bg-brand-50 p-4 text-sm">
          <div className="font-semibold text-brand-700">
            저장했습니다. 새로 지원 가능해진 공고 {summary.newly_eligible.length}건, 더 이상 지원할 수 없는 공고{" "}
            {summary.no_longer_eligible.length}건
          </div>
          {summary.newly_eligible.length > 0 && <div className="mt-1">+ {summary.newly_eligible.join(", ")}</div>}
          {summary.no_longer_eligible.length > 0 && <div className="mt-1 text-red-700">− {summary.no_longer_eligible.join(", ")}</div>}
        </div>
      )}

      {((depAge != null && depAge >= 6) || (balAge != null && balAge >= 6)) && (
        <div className="mt-4 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900">
          납입 횟수·예치금을 확인한 지 6개월이 넘었습니다. 청약홈에서 다시 확인해 갱신하면 판정이 더 정확해집니다.
        </div>
      )}

      <div className="mt-5 flex flex-col gap-4">
        {STEPS.map((s) => (
          <section key={s.title} className="card p-5">
            <h2 className="font-semibold">{s.title}</h2>
            <p className="mb-4 text-sm text-slate-500">{s.desc}</p>
            <StepFields step={s} p={p} setP={setP} />
          </section>
        ))}
      </div>

      {err && <p className="mt-3 text-sm text-red-700">{err}</p>}
      <div className="sticky bottom-0 mt-4 flex justify-end border-t border-slate-200 bg-[#f5f6f8] py-3">
        <button className="btn-primary" disabled={busy} onClick={save}>{busy ? "저장 중…" : "저장하고 다시 매칭"}</button>
      </div>
    </div>
  );
}
