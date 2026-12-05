"use client";

import { useEffect, useRef, useState } from "react";
import type { Poi } from "@/lib/types";
import { KAKAO_MAP_KEY, POI_STYLE } from "@/lib/poi";

declare global {
  interface Window {
    kakao: any;
  }
}

type Props = {
  lat: number;
  lng: number;
  title: string;
  priceLabel: string;
  pois: Poi[];
  onError: (reason: string) => void;
};

let sdkPromise: Promise<void> | null = null;

/** 카카오맵 SDK를 한 번만 불러온다. 키·도메인 문제면 401로 스크립트 로딩이 실패한다. */
function loadKakaoSdk(): Promise<void> {
  if (typeof window === "undefined") return Promise.reject(new Error("ssr"));
  if (window.kakao?.maps?.LatLng) return Promise.resolve();
  if (sdkPromise) return sdkPromise;
  sdkPromise = new Promise<void>((resolve, reject) => {
    const s = document.createElement("script");
    s.src = `https://dapi.kakao.com/v2/maps/sdk.js?appkey=${encodeURIComponent(KAKAO_MAP_KEY)}&autoload=false`;
    s.async = true;
    const timer = setTimeout(() => reject(new Error("시간 초과")), 8000);
    s.onload = () => {
      if (!window.kakao?.maps) {
        clearTimeout(timer);
        reject(new Error("SDK 응답 이상"));
        return;
      }
      window.kakao.maps.load(() => {
        clearTimeout(timer);
        resolve();
      });
    };
    s.onerror = () => {
      clearTimeout(timer);
      reject(new Error("SDK 로딩 실패"));
    };
    document.head.appendChild(s);
  }).catch((e) => {
    sdkPromise = null; // 다음 시도에서 다시 불러올 수 있게
    throw e;
  });
  return sdkPromise;
}

function esc(s: string) {
  return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);
}

function poiHtml(p: Poi) {
  const st = POI_STYLE[p.category] ?? { label: p.category, color: "#64748b", glyph: "·" };
  const size = p.is_promoted_highlight ? 30 : 24;
  const text = `${p.is_promoted_highlight ? "★ " : ""}${esc(p.name)}${p.walking_minutes != null ? ` · 도보 ${p.walking_minutes}분` : ""}`;
  // 카카오 기본 지도 아이콘과 헷갈리지 않게: 글자가 들어간 원 + 흰 테두리 + 그림자
  return `<div class="kpoi" style="position:relative;cursor:pointer">
    <div style="width:${size}px;height:${size}px;border-radius:50%;background:${st.color};border:3px solid #fff;
      box-shadow:0 2px 6px rgba(0,0,0,.45);display:flex;align-items:center;justify-content:center;
      color:#fff;font-size:${p.is_promoted_highlight ? 13 : 11}px;font-weight:700;box-sizing:border-box">${st.glyph}</div>
    <div class="kpoi-label" style="position:absolute;left:50%;bottom:${size + 4}px;transform:translateX(-50%);white-space:nowrap;
      background:#fff;border:1px solid #cbd5e1;border-radius:6px;padding:2px 6px;font-size:11px;color:#1e293b;
      box-shadow:0 1px 2px rgba(0,0,0,.15);${p.is_promoted_highlight ? "" : "display:none"}">${text}</div>
  </div>`;
}

export default function KakaoMap({ lat, lng, title, priceLabel, pois, onError }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const overlays = useRef<Record<string, any[]>>({});
  const mapRef = useRef<any>(null);
  const present = Array.from(new Set(pois.map((p) => p.category)));
  const [on, setOn] = useState<Record<string, boolean>>(() => Object.fromEntries(present.map((c) => [c, true])));
  const [legendOpen, setLegendOpen] = useState(() => typeof window === "undefined" || window.innerWidth >= 768);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    let cancelled = false;
    loadKakaoSdk()
      .then(() => {
        if (cancelled || !box.current) return;
        const { maps } = window.kakao;
        const center = new maps.LatLng(lat, lng);
        const map = new maps.Map(box.current, { center, level: 4 });
        mapRef.current = map;
        map.addControl(new maps.ZoomControl(), maps.ControlPosition.LEFT);

        // 도보 10분(약 800m) 반경
        new maps.Circle({
          map, center, radius: 800, strokeWeight: 1, strokeColor: "#1948a8", strokeOpacity: 0.8,
          strokeStyle: "dash", fillColor: "#1948a8", fillOpacity: 0.04,
        });

        const byCat: Record<string, any[]> = {};
        for (const p of pois) {
          const el = document.createElement("div");
          el.innerHTML = poiHtml(p);
          const node = el.firstElementChild as HTMLElement;
          const label = node.querySelector(".kpoi-label") as HTMLElement;
          if (!p.is_promoted_highlight) {
            let pinned = false; // 클릭(터치)하면 이름표 고정, 다시 누르면 해제
            node.addEventListener("mouseenter", () => (label.style.display = "block"));
            node.addEventListener("mouseleave", () => !pinned && (label.style.display = "none"));
            node.addEventListener("click", (e) => {
              e.stopPropagation();
              pinned = !pinned;
              label.style.display = pinned ? "block" : "none";
            });
          }
          const ov = new maps.CustomOverlay({
            position: new maps.LatLng(p.lat, p.lng), content: node, zIndex: p.is_promoted_highlight ? 3 : 2, clickable: true,
          });
          ov.setMap(map);
          (byCat[p.category] ??= []).push(ov);
        }
        overlays.current = byCat;

        // 단지 위치 점: 카카오 기본 앵커(가운데)로 좌표에 정확히 맞춘다
        const dot = document.createElement("div");
        dot.style.cssText = "width:24px;height:24px;border-radius:50%;background:#111827;border:3px solid #fff;" +
          "box-shadow:0 1px 4px rgba(0,0,0,.4);box-sizing:border-box";
        new maps.CustomOverlay({ position: center, content: dot, zIndex: 4 }).setMap(map);
        // 단지 이름표: 왼쪽 끝을 좌표에 두고 점 오른쪽으로 띄운다
        const tag = document.createElement("div");
        tag.innerHTML = `<div style="margin-left:20px;background:#fff;border:1px solid #cbd5e1;border-radius:8px;padding:4px 8px;
          font-size:12px;box-shadow:0 1px 3px rgba(0,0,0,.15);white-space:nowrap">
            <div style="font-weight:600;color:#111827">${esc(title.replace("[샘플] ", ""))}</div>
            <div style="color:#475569">${esc(priceLabel)}</div></div>`;
        new maps.CustomOverlay({ position: center, content: tag.firstElementChild, zIndex: 4, xAnchor: 0, yAnchor: 0.5 }).setMap(map);
        setReady(true);
      })
      .catch((e: Error) => {
        if (!cancelled) onError(e.message);
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lat, lng]);

  // 레이어 토글
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    for (const [cat, list] of Object.entries(overlays.current)) {
      for (const ov of list) ov.setMap(on[cat] ? map : null);
    }
  }, [on, ready]);

  // 컨테이너 크기가 바뀌면(모바일 회전 등) 지도 다시 그리기
  useEffect(() => {
    if (!box.current || !ready) return;
    const ro = new ResizeObserver(() => mapRef.current?.relayout());
    ro.observe(box.current);
    return () => ro.disconnect();
  }, [ready]);

  return (
    <div className="relative h-full w-full">
      <div ref={box} className="h-full w-full rounded-xl" />
      {!ready && (
        <div className="absolute inset-0 flex items-center justify-center rounded-xl bg-slate-100 text-sm text-slate-500">
          카카오맵 불러오는 중…
        </div>
      )}
      <div className="absolute right-3 top-3 z-10 flex flex-col gap-1 rounded-lg border border-slate-200 bg-white/95 p-2 text-xs shadow-sm">
        <button className="text-left font-semibold text-slate-700" onClick={() => setLegendOpen(!legendOpen)}>
          주변 시설 {legendOpen ? "▴" : "▾"}
        </button>
        {legendOpen &&
          present.map((c) => (
            <label key={c} className="flex cursor-pointer items-center gap-2">
              <input type="checkbox" checked={!!on[c]} onChange={(e) => setOn({ ...on, [c]: e.target.checked })} />
              <span className="inline-block h-2.5 w-2.5 rounded-full" style={{ background: POI_STYLE[c]?.color }} />
              {POI_STYLE[c]?.label ?? c}
            </label>
          ))}
        {legendOpen && <div className="mt-1 border-t border-slate-200 pt-1 text-[11px] text-slate-500">점선 원: 반경 800m(도보 약 10분)</div>}
      </div>
    </div>
  );
}
