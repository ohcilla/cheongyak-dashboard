"use client";

import { useState } from "react";
import { Circle, CircleMarker, MapContainer, TileLayer, Tooltip } from "react-leaflet";
import type { Poi } from "@/lib/types";
import { POI_STYLE } from "@/lib/poi";


type Props = {
  lat: number;
  lng: number;
  title: string;
  priceLabel: string;
  pois: Poi[];
  height?: string;
};

export default function NoticeMap({ lat, lng, title, priceLabel, pois, height = "100%" }: Props) {
  const present = Array.from(new Set(pois.map((p) => p.category)));
  const [legendOpen, setLegendOpen] = useState(() => typeof window === "undefined" || window.innerWidth >= 768);
  const [on, setOn] = useState<Record<string, boolean>>(() => Object.fromEntries(present.map((c) => [c, true])));

  return (
    <div className="relative h-full w-full" style={{ height }}>
      <MapContainer key={`${lat},${lng}`} center={[lat, lng]} zoom={15} scrollWheelZoom className="h-full w-full rounded-xl">
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        {/* 도보 10분(약 800m) 반경 */}
        <Circle center={[lat, lng]} radius={800} pathOptions={{ color: "#1948a8", weight: 1, fillOpacity: 0.04, dashArray: "4 4" }} />
        {pois
          .filter((p) => on[p.category])
          .map((p) => {
            const st = POI_STYLE[p.category] ?? { label: p.category, color: "#64748b" };
            return (
              <CircleMarker
                key={p.name}
                center={[p.lat, p.lng]}
                radius={p.is_promoted_highlight ? 11 : 9}
                pathOptions={{ color: "#fff", weight: 3, fillColor: st.color, fillOpacity: 1 }}
              >
                <Tooltip direction="top" offset={[0, -6]} permanent={p.is_promoted_highlight}>
                  <span className="text-xs">
                    {p.is_promoted_highlight && "★ "}
                    {p.name}
                    {p.walking_minutes != null && ` · 도보 ${p.walking_minutes}분`}
                  </span>
                </Tooltip>
              </CircleMarker>
            );
          })}
        <CircleMarker center={[lat, lng]} radius={11} pathOptions={{ color: "#fff", weight: 3, fillColor: "#111827", fillOpacity: 1 }}>
          <Tooltip direction="right" offset={[10, 0]} permanent>
            <div className="text-xs">
              <div className="font-semibold">{title.replace("[샘플] ", "")}</div>
              <div className="text-slate-600">{priceLabel}</div>
            </div>
          </Tooltip>
        </CircleMarker>
      </MapContainer>

      <div className="absolute right-3 top-3 z-[500] flex flex-col gap-1 rounded-lg border border-slate-200 bg-white/95 p-2 text-xs shadow-sm">
        <button className="text-left font-semibold text-slate-700" onClick={() => setLegendOpen(!legendOpen)}>
          주변 시설 {legendOpen ? "▴" : "▾"}
        </button>
        {legendOpen && present.map((c) => (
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
