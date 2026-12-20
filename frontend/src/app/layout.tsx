import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "AI Caption Editor",
  description: "Local Apple Silicon Tamil, Tanglish and English AI Caption Editor",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased">{children}</body>
    </html>
  );
}
