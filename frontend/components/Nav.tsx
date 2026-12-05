"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/", label: "대시보드" },
  { href: "/history", label: "지난 공고 이력" },
  { href: "/profile", label: "내 자격 정보" },
  { href: "/settings", label: "알림 설정" },
  { href: "/rules", label: "자격 기준 입력" },
  { href: "/demo", label: "데모 도구" },
];

export default function Nav() {
  const path = usePathname();
  return (
    <header className="sticky top-0 z-[1000] border-b border-slate-200 bg-white">
      <div className="mx-auto flex max-w-[1400px] items-center gap-6 overflow-x-auto px-4 py-3">
        <Link href="/" className="shrink-0 text-base font-bold text-brand-700">
          청약 매칭
        </Link>
        <nav className="flex gap-1">
          {LINKS.map((l) => {
            const on = l.href === "/" ? path === "/" : path.startsWith(l.href);
            return (
              <Link
                key={l.href}
                href={l.href}
                className={`shrink-0 rounded-md px-3 py-1.5 text-sm ${
                  on ? "bg-brand-50 font-semibold text-brand-700" : "text-slate-600 hover:bg-slate-100"
                }`}
              >
                {l.label}
              </Link>
            );
          })}
        </nav>
      </div>
    </header>
  );
}
