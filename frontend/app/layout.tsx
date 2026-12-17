import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";

export const metadata: Metadata = { title: "סוכן חיפוש עבודה", description: "קו\"ח ומכתב מקדים מותאמים לכל משרה" };

const NAV = [
  { href: "/", label: "ראשי" },
  { href: "/profile", label: "הפרופיל שלי" },
  { href: "/board", label: "לוח משרות" },
  { href: "/queue", label: "תור אישור" },
  { href: "/applications", label: "הגשות" },
  { href: "/preferences", label: "העדפות ומקורות" },
  { href: "/tailor", label: "התאמה ידנית" },
  { href: "/documents", label: "מסמכים" },
];

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="he" dir="rtl">
      <body className="min-h-screen">
        <header className="border-b border-slate-200 bg-white">
          <nav className="mx-auto flex max-w-5xl items-center gap-6 px-6 py-3">
            <span className="font-bold text-[#3c5a85]">סוכן חיפוש עבודה</span>
            {NAV.map((n) => (
              <Link key={n.href} href={n.href} className="text-sm text-slate-600 hover:text-slate-900">{n.label}</Link>
            ))}
          </nav>
        </header>
        <main className="mx-auto max-w-5xl px-6 py-8">{children}</main>
      </body>
    </html>
  );
}
