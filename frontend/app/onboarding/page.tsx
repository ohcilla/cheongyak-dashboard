"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { EMPTY_PROFILE, STEPS, StepFields, missingRequired } from "@/components/ProfileForm";
import { api, post } from "@/lib/api";
import type { Profile } from "@/lib/types";

export default function Onboarding() {
  const router = useRouter();
  const [p, setP] = useState<Profile>(EMPTY_PROFILE);
  const [i, setI] = useState(0);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [agreed, setAgreed] = useState(false);

  useEffect(() => {
    api("/api/me").then(() => router.replace("/profile")).catch(() => {});
  }, [router]);

  async function fillDemo() {
    setP(await api<Profile>("/api/demo-persona"));
  }

  async function submit() {
    const miss = missingRequired(p);
    if (miss.length) return setErr(`필수 항목을 입력하세요: ${miss.join(", ")}`);
    setBusy(true);
    setErr(null);
    try {
      const r = await post<{ backfill_count: number }>("/api/onboarding", p);
      alertDone(r.backfill_count);
      router.replace("/");
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  }

  function alertDone(n: number) {
    sessionStorage.setItem("backfill_count", String(n));
  }

  const step = STEPS[i];
  const last = i === STEPS.length - 1;
  return (
    <div className="mx-auto max-w-2xl px-4 py-8">
      <h1 className="text-xl font-bold">자격 정보 등록</h1>
      <p className="mt-1 text-sm text-slate-600">한 번만 입력하면, 지원 가능한 공고만 골라서 보여드립니다.</p>

      <ol className="mt-5 flex gap-1">
        {STEPS.map((s, k) => (
          <li key={s.title} className="flex-1">
            <button onClick={() => setI(k)}
              className={`h-1.5 w-full rounded-full ${k <= i ? "bg-brand-600" : "bg-slate-200"}`} aria-label={s.title} />
            <div className={`mt-1 text-[11px] ${k === i ? "font-semibold text-brand-700" : "text-slate-400"}`}>{s.title}</div>
          </li>
        ))}
      </ol>

      <section className="card mt-5 p-5">
        <div className="mb-4 flex items-start justify-between gap-3">
          <div>
            <h2 className="font-semibold">{i + 1}. {step.title}</h2>
            <p className="text-sm text-slate-500">{step.desc}</p>
          </div>
          {i === 0 && <button className="btn-ghost shrink-0 text-xs" onClick={fillDemo}>예시 페르소나로 채우기</button>}
        </div>
        <StepFields step={step} p={p} setP={setP} />
        {last && (
          <label className="mt-5 flex items-start gap-2 rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
            <input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} className="mt-0.5" />
            <span>
              (필수) 위 정보를 청약 자격 사전 판별과 알림 목적으로만 수집·이용하는 데 동의합니다. 1년 이상 이용하지 않으면 안내 후
              파기하며, 마케팅·제3자 제공은 하지 않습니다.
            </span>
          </label>
        )}
      </section>

      {err && <p className="mt-3 text-sm text-red-700">{err}</p>}

      <div className="mt-4 flex justify-between">
        <button className="btn-ghost" disabled={i === 0} onClick={() => setI(i - 1)}>이전</button>
        {last ? (
          <button className="btn-primary" disabled={busy || !agreed} onClick={submit}>{busy ? "저장 중…" : "완료하고 공고 보기"}</button>
        ) : (
          <button className="btn-primary" onClick={() => setI(i + 1)}>다음</button>
        )}
      </div>
    </div>
  );
}
