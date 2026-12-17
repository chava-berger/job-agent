"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, type Health, type ProfileOut } from "@/lib/api";

export default function Home() {
  const [health, setHealth] = useState<Health | null>(null);
  const [profile, setProfile] = useState<ProfileOut | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api.health().then(setHealth).catch(() => setError("השרת לא זמין. ודאו ש-FastAPI רץ על פורט 8000."));
    api.getProfile().then(setProfile).catch(() => {});
  }, []);

  const hasProfile = !!profile?.updated_at;
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">שלום! מה עושים היום?</h1>
      {error && <div className="card border-red-200 bg-red-50 text-red-700">{error}</div>}
      {health && !health.ai && (
        <div className="card border-amber-200 bg-amber-50 text-sm text-amber-800">
          המערכת רצה במצב בסיסי, בלי AI: החילוץ והמסמכים מבוססים על כללים פשוטים. כדי להפעיל כתיבה חכמה יש להגדיר
          <code className="mx-1">GEMINI_API_KEY</code> או <code className="mx-1">ANTHROPIC_API_KEY</code> בקובץ <code>backend/.env</code>.
        </div>
      )}
      <div className="grid gap-4 md:grid-cols-2">
        <Link href="/profile" className="card hover:border-[#3c5a85]">
          <div className="text-sm text-slate-500">שלב 1</div>
          <div className="text-lg font-semibold">{hasProfile ? "עריכת הפרופיל" : "העלאת קו\"ח"}</div>
          <p className="mt-1 text-sm text-slate-600">הפרופיל הוא מקור האמת היחיד: כל מסמך נבנה רק מהפרטים שבו.</p>
        </Link>
        <Link href="/preferences" className="card hover:border-[#3c5a85]">
          <div className="text-sm text-slate-500">שלב 2</div>
          <div className="text-lg font-semibold">העדפות ומקורות</div>
          <p className="mt-1 text-sm text-slate-600">איזה תפקידים, איפה, ומאילו חברות לסרוק (Comeet, Greenhouse, Lever).</p>
        </Link>
        <Link href="/board" className={`card hover:border-[#3c5a85] ${hasProfile ? "" : "pointer-events-none opacity-50"}`}>
          <div className="text-sm text-slate-500">שלב 3</div>
          <div className="text-lg font-semibold">לוח משרות</div>
          <p className="mt-1 text-sm text-slate-600">משרות חדשות ממוינות לפי ציון, עם סיבות בעד ונגד ומסמכים מוכנים.</p>
        </Link>
        <Link href="/tailor" className={`card hover:border-[#3c5a85] ${hasProfile ? "" : "pointer-events-none opacity-50"}`}>
          <div className="text-sm text-slate-500">בכל זמן</div>
          <div className="text-lg font-semibold">התאמה ידנית למשרה</div>
          <p className="mt-1 text-sm text-slate-600">מדביקים תיאור משרה ומקבלים ציון, קו&quot;ח מותאם ומכתב מקדים.</p>
        </Link>
      </div>
    </div>
  );
}
