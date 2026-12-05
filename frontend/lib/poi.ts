export const POI_STYLE: Record<string, { label: string; color: string; glyph: string }> = {
  SUBWAY: { label: "지하철역", color: "#2f6fe4", glyph: "역" },
  PARK: { label: "공원·녹지", color: "#1f9d55", glyph: "공" },
  SCHOOL: { label: "학교", color: "#d97706", glyph: "학" },
  HOSPITAL: { label: "병원", color: "#dc2626", glyph: "병" },
  COMMERCIAL: { label: "상업시설", color: "#7c3aed", glyph: "상" },
};

export const KAKAO_MAP_KEY = process.env.NEXT_PUBLIC_KAKAO_MAP_KEY ?? "";
