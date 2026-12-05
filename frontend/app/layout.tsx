import type { Metadata } from "next";
import "leaflet/dist/leaflet.css";
import "./globals.css";
import Nav from "@/components/Nav";
import AccessGate from "@/components/AccessGate";

export const metadata: Metadata = {
  title: "청약 매칭 대시보드",
  description: "사회초년생 맞춤형 청약 자동 매칭 및 입지 시각화 대시보드 (MVP)",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ko">
      <body className="flex min-h-full flex-col">
        <Nav />
        <main className="flex-1">
          <AccessGate>{children}</AccessGate>
        </main>
      </body>
    </html>
  );
}
