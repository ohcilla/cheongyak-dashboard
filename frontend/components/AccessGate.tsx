"use client";

import { useEffect, useState } from "react";
import { API, getAccessCode, setAccessCode } from "@/lib/api";

/** 서버에 ACCESS_CODE가 설정돼 있으면, 처음 한 번 접근 코드를 받아 이 기기에 저장한다. */
export default function AccessGate({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState<"checking" | "need" | "ok">("checking");
  const [code, setCode] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [slow, setSlow] = useState(false);

  async function verify(c: string): Promise<boolean> {
    const r = await fetch(`${API}/api/auth/check`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: c }),
    });
    return r.ok;
  }

  useEffect(() => {
    let alive = true;
    const t = setTimeout(() => alive && setSlow(true), 4000);
    (async () => {
      try {
        const r = await fetch(`${API}/api/auth/required`, { cache: "no-store" });
        const { required } = await r.json();
        if (!alive) return;
        if (!required) return setState("ok");
        const saved = getAccessCode();
        setState(saved && (await verify(saved)) ? "ok" : "need");
      } catch {
        if (alive) setState("ok"); // 서버 연결 실패는 각 화면이 안내한다
      } finally {
        clearTimeout(t);
      }
    })();
    const onNeed = () => setState("need");
    window.addEventListener("access-code-required", onNeed);
    return () => {
      alive = false;
      clearTimeout(t);
      window.removeEventListener("access-code-required", onNeed);
    };
  }, []);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      if (await verify(code.trim())) {
        setAccessCode(code.trim());
        window.location.reload();
      } else setErr("접근 코드가 맞지 않아요.");
    } catch {
      setErr("서버에 연결할 수 없어요. 잠시 뒤 다시 시도하세요.");
    } finally {
      setBusy(false);
    }
  }

  if (state === "checking")
    return (
      <div className="flex min-h-[60vh] flex-col items-center justify-center gap-2 text-sm text-slate-500">
        <div>불러오는 중…</div>
        {slow && <div className="text-xs">서버가 잠들어 있었다면 깨어나는 데 1분쯤 걸려요.</div>}
      </div>
    );
  if (state === "need")
    return (
      <div className="flex min-h-[70vh] items-center justify-center px-4">
        <form onSubmit={submit} className="card w-full max-w-sm p-6">
          <h1 className="text-lg font-bold">접근 코드 입력</h1>
          <p className="mt-1 text-sm text-slate-500">이 기기에서 처음 한 번만 입력하면 돼요.</p>
          <input type="password" autoFocus className="input mt-4" placeholder="접근 코드" value={code}
            onChange={(e) => setCode(e.target.value)} />
          {err && <p className="mt-2 text-sm text-red-700">{err}</p>}
          <button disabled={busy || !code.trim()} className="btn-primary mt-4 w-full">{busy ? "확인 중…" : "들어가기"}</button>
        </form>
      </div>
    );
  return <>{children}</>;
}
