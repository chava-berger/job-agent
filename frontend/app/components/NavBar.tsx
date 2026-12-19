"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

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

/** Inline links on wide screens; a menu button on phones, where eight links don't fit in one row. */
export default function NavBar() {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [prevPath, setPrevPath] = useState(pathname);
  if (prevPath !== pathname) {  // close the phone menu after navigating
    setPrevPath(pathname);
    setOpen(false);
  }

  const link = (n: (typeof NAV)[number], extra: string) => {
    const active = n.href === "/" ? pathname === "/" : pathname.startsWith(n.href);
    return (
      <Link key={n.href} href={n.href} aria-current={active ? "page" : undefined}
            className={`${extra} text-sm ${active ? "font-semibold text-slate-900" : "text-slate-600 hover:text-slate-900"}`}>
        {n.label}
      </Link>
    );
  };

  return (
    <header className="border-b border-slate-200 bg-white">
      <nav className="mx-auto flex max-w-5xl items-center gap-6 px-4 py-3 md:px-6">
        <span className="font-bold text-[#3c5a85]">סוכן חיפוש עבודה</span>
        <div className="hidden flex-wrap items-center gap-x-6 gap-y-1 lg:flex">{NAV.map((n) => link(n, ""))}</div>
        <button type="button" className="btn-ghost ms-auto lg:hidden" aria-expanded={open} aria-controls="mobile-nav"
                onClick={() => setOpen((o) => !o)}>
          {open ? "סגירה" : "תפריט"}
        </button>
      </nav>
      {open && (
        <div id="mobile-nav" className="mx-auto flex max-w-5xl flex-col border-t border-slate-100 px-4 py-2 lg:hidden">
          {NAV.map((n) => link(n, "py-2"))}
        </div>
      )}
    </header>
  );
}
