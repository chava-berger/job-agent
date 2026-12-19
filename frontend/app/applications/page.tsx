"use client";

import { useEffect, useState } from "react";
import { APP_STATUS_LABEL, appsApi, type Application, type TrackStatus } from "@/lib/api";
import QueueBanner from "@/app/components/QueueBanner";

const COLUMNS: { key: string; label: string; statuses: string[] }[] = [
  { key: "ready", label: "מוכן", statuses: ["pending", "approved", "submitting", "unconfirmed", "needs_input", "tested", "manual", "failed"] },
  { key: "sent", label: "נשלח", statuses: ["sent"] },
  { key: "viewed", label: "נצפה", statuses: ["viewed"] },
  { key: "interview", label: "ראיון", statuses: ["interview"] },
  { key: "rejected", label: "נדחה", statuses: ["rejected", "withdrawn"] },
  { key: "offer", label: "הצעה", statuses: ["offer"] },
];
const MOVES: TrackStatus[] = ["sent", "viewed", "interview", "rejected", "offer", "withdrawn"];

export default function ApplicationsPage() {
  const [apps, setApps] = useState<Application[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { appsApi.list("all").then((a) => setApps(a.filter((x) => x.status !== "declined"))).catch((e) => setError(e.message)); }, []);

  async function move(a: Application, status: TrackStatus) {
    try {
      const u = await appsApi.setStatus(a.id, status);
      setApps((xs) => xs!.map((x) => (x.id === u.id ? u : x)));
    } catch (e) { setError((e as Error).message); }
  }

  return (
    <div className="space-y-5">
      <h1 className="text-2xl font-bold">לוח הגשות</h1>
      <QueueBanner />
      {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}
      <div className="grid gap-3 md:grid-cols-3 lg:grid-cols-6">
        {COLUMNS.map((col) => {
          const items = (apps ?? []).filter((a) => col.statuses.includes(a.status));
          return (
            <div key={col.key} className="space-y-2 rounded-xl bg-slate-100 p-2">
              <div className="px-1 text-sm font-semibold">{col.label} <span className="text-slate-400">({items.length})</span></div>
              {items.map((a) => (
                <div key={a.id} className="space-y-1 rounded-lg bg-white p-2 text-xs shadow-sm">
                  <a href={a.job_url} target="_blank" rel="noreferrer" className="block font-medium hover:underline">{a.job_title}</a>
                  <div className="text-slate-500">{a.company}</div>
                  {col.key === "ready" && <div className="text-slate-500">{APP_STATUS_LABEL[a.status]}</div>}
                  {a.submitted_at && <div className="text-slate-400">נשלח: {new Date(a.submitted_at).toLocaleDateString("he-IL")}{a.mode === "manual" ? " (ידני)" : ""}</div>}
                  {a.screenshots.length > 0 && (
                    <a className="text-[#3c5a85] hover:underline" target="_blank" rel="noreferrer"
                       href={appsApi.screenshotUrl(a.id, a.screenshots[a.screenshots.length - 1])}>צילום מסך</a>
                  )}
                  {Object.values(a.ai_answers ?? {}).some((v) => v.answer) && (
                    <details>
                      <summary className="cursor-pointer text-slate-600">תשובות AI</summary>
                      {Object.entries(a.ai_answers).filter(([, v]) => v.answer).map(([q, v]) => (
                        <div key={q} className="mt-1"><div className="font-medium">{q}</div>
                          <div className="whitespace-pre-wrap text-slate-600">{a.answers[q] ?? v.answer ?? "לא נוצרה תשובה"}</div></div>
                      ))}
                    </details>
                  )}
                  {col.key !== "ready" && (
                    <select className="input !py-1 !text-xs" value="" onChange={(e) => e.target.value && move(a, e.target.value as TrackStatus)}>
                      <option value="">העברה ל...</option>
                      {MOVES.filter((m) => m !== a.status).map((m) => <option key={m} value={m}>{APP_STATUS_LABEL[m]}</option>)}
                    </select>
                  )}
                </div>
              ))}
            </div>
          );
        })}
      </div>
    </div>
  );
}
