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
      <body className="app">{children}</body>
    </html>
  );
}
