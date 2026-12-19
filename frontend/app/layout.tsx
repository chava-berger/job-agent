import type { Metadata } from "next";
import NavBar from "./components/NavBar";
import "./globals.css";

export const metadata: Metadata = { title: "סוכן חיפוש עבודה", description: "קו\"ח ומכתב מקדים מותאמים לכל משרה" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="he" dir="rtl">
      <body className="min-h-screen">
        <NavBar />
        <main className="mx-auto max-w-5xl px-4 py-6 md:px-6 md:py-8">{children}</main>
      </body>
    </html>
  );
}
