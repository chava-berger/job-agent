"use client";

import { useEffect, useState } from "react";
import { appsApi, searchApi, type QueueSummary } from "@/lib/api";

/** Daily limit, submit mode and the global pause switch. */
export default function QueueBanner({ refreshKey }: { refreshKey?: number }) {
  const [s, setS] = useState<QueueSummary | null>(null);
  useEffect(() => { appsApi.summary().then(setS).catch(() => {}); }, [refreshKey]);
  if (!s) return null;

  async function togglePause() {
    const prefs = await searchApi.getPreferences();
    await searchApi.savePreferences({ ...prefs, applications_paused: !s!.paused });
    if (s!.paused) await appsApi.process();
    setS({ ...s!, paused: !s!.paused });
  }

  return (
    <div className={`card flex flex-wrap items-center gap-4 text-sm ${s.paused ? "border-amber-300 bg-amber-50" : ""}`}>
      <span>הוגשו היום: <b>{s.sent_today}</b> מתוך {s.daily_limit}</span>
      <span className={`chip ${s.mode === "live" ? "bg-green-100 text-green-800" : "bg-slate-100 text-slate-700"}`}>
        {s.mode === "live" ? "מצב הגשה אמיתי" : "מצב בדיקה: הטופס ממולא ולא נשלח (SUBMIT_MODE=dry_run)"}
      </span>
      {s.auto_apply && <span className="chip bg-amber-100 text-amber-800">הגשה אוטומטית פעילה (בלי אישור לכל בקשה)</span>}
      <button className={`${s.paused ? "btn-primary" : "btn-ghost"} ms-auto`} onClick={togglePause}>
        {s.paused ? "חידוש הגשות" : "השהיית כל ההגשות"}
      </button>
    </div>
  );
}
