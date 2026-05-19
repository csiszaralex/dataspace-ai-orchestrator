import type { Metadata } from "next";
import type { ReactNode } from "react";

export const metadata: Metadata = {
  title: "PTX AI Orchestrator",
  description: "Adattér orkesztrációs ágens demo",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="hu">
      <body
        style={{
          fontFamily: "system-ui, sans-serif",
          margin: 0,
          padding: "2rem",
          maxWidth: "720px",
          marginInline: "auto",
        }}
      >
        {children}
      </body>
    </html>
  );
}
