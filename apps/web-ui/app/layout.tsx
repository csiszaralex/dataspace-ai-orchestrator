import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";

export const metadata: Metadata = {
  title: "PTX AI Orchestrator",
  description: "Adattér orkesztrációs ágens demo",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="hu">
      <body className="app">
        {children}
        <footer className="muted">BME Diplomamunka 2026 — az ágens javasol, nem hajt végre; írás csak jóváhagyás után, a mandátum keretében (DS4Skills UC-16).</footer>
      </body>
    </html>
  );
}
