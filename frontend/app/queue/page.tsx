"use client";

import { useCallback, useEffect, useState } from "react";
import { APP_STATUS_LABEL, appsApi, searchApi, type Application, type DocumentOut } from "@/lib/api";
import DocumentCard from "@/app/components/DocumentCard";
import QueueBanner from "@/app/components/QueueBanner";

const ACTIVE = new Set(["approved", "submitting"]);

export default function QueuePage() {
  const [apps, setApps] = useState<Application[] | null>(null);
  const [tick, setTick] = useState(0);
  const [error, setError] = useState("");

  const load = useCallback(() => {
    appsApi.list("queue").then(setApps).catch((e) => setError(e.message));
  }, []);
  useEffect(load, [load, tick]);

  // poll while something is being submitted
  useEffect(() => {
    if (!apps?.some((a) => ACTIVE.has(a.status))) return;
    const t = setTimeout(() => setTick((x) => x + 1), 2500);
    return () => clearTimeout(t);
  }, [apps]);

  const replace = (a: Application) => setApps((xs) => xs!.map((x) => (x.id === a.id ? a : x)));

  return (
    <div className="space-y-5">
      <h1 className="text-2xl font-bold">תור אישור</h1>
      <p className="text-sm text-slate-600">
        בקשה נשלחת אחרי אישור שלך, או לבד כשהגשה אוטומטית פעילה בהעדפות. בכל הגשה המערכת ממלאת את הטופס באתר המשרה ושומרת צילום מסך.
        כאן מחכות בקשות לאישור ובקשות שנעצרו בגלל שאלה בלי תשובה או CAPTCHA.
      </p>
      <QueueBanner refreshKey={tick} />
      {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}
      {apps?.length === 0 && <div className="card text-sm text-slate-600">התור ריק. מוסיפים משרות מלוח המשרות בכפתור &quot;להגשה&quot;.</div>}
      {apps?.map((a) => <QueueItem key={a.id} app={a} onChange={replace} onRemove={(id) => setApps((xs) => xs!.filter((x) => x.id !== id))} onKick={() => setTick((x) => x + 1)} />)}
    </div>
  );
}

function QueueItem({ app, onChange, onRemove, onKick }: {
  app: Application; onChange: (a: Application) => void; onRemove: (id: number) => void; onKick: () => void;
}) {
  const [docs, setDocs] = useState<DocumentOut[]>([]);
  const [showDocs, setShowDocs] = useState(false);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const busyStatus = ACTIVE.has(app.status);

  async function toggleDocs() {
    setShowDocs(!showDocs);
    if (!docs.length) {
      const ids = [app.resume_doc_id, app.letter_doc_id].filter((x): x is number => !!x);
      setDocs(await Promise.all(ids.map((id) => searchApi.getDocument(id))));
    }
  }

  async function approve(confirmResend = false) {
    setBusy(true); setError("");
    try { onChange(await appsApi.approve(app.id, answers, confirmResend)); onKick(); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function decline() {
    await appsApi.decline(app.id);
    onRemove(app.id);
  }

  async function markSent() {
    onChange(await appsApi.setStatus(app.id, "sent", "הוגש ידנית"));
    onRemove(app.id);
  }

  const missingAnswered = app.missing.every((q) => answers[q]?.trim());
  const unconfirmed = app.status === "unconfirmed";
  const statusColor = app.status === "failed" ? "bg-red-100 text-red-800" : app.status === "needs_input" || app.status === "manual" || unconfirmed
    ? "bg-amber-100 text-amber-800" : app.status === "tested" ? "bg-blue-100 text-blue-800" : "bg-slate-100 text-slate-700";
  const last = app.screenshots[app.screenshots.length - 1];

  return (
    <section className="card space-y-3">
      <div className="flex flex-wrap items-start gap-4">
        <div className="grid h-12 w-12 shrink-0 place-items-center rounded-full border-2 border-[#3c5a85] text-lg font-bold text-[#3c5a85]">{app.score ?? "–"}</div>
        <div className="min-w-0 flex-1">
          <a href={app.job_url} target="_blank" rel="noreferrer" className="font-semibold hover:underline">{app.job_title}</a>
          <div className="text-sm text-slate-600">{app.company} · {app.source}</div>
          <span className={`chip mt-1 ${statusColor}`}>{APP_STATUS_LABEL[app.status]}</span>
          <div className="mt-2 grid gap-1 text-xs md:grid-cols-2">
            <ul className="text-green-800">{app.pros.map((p) => <li key={p}>+ {p}</li>)}</ul>
            <ul className="text-amber-800">{app.cons.map((c) => <li key={c}>− {c}</li>)}</ul>
          </div>
        </div>
        <div className="flex shrink-0 flex-col gap-2">
          {!unconfirmed && (
            <button className="btn-primary" disabled={busy || busyStatus || !missingAnswered} onClick={() => approve()}>
              {busyStatus ? "מגיש..." : app.status === "pending" ? "אישור והגשה" : "אישור ושליחה שוב"}
            </button>
          )}
          <button className="btn-ghost" onClick={toggleDocs}>{showDocs ? "הסתרת מסמכים" : "צפייה ועריכה"}</button>
          <button className="btn-ghost text-red-600" disabled={busyStatus} onClick={decline}>דחייה</button>
        </div>
      </div>

      {app.error && !unconfirmed && <div className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{app.error}</div>}

      {app.missing.length > 0 && (
        <div className="space-y-2 rounded-lg bg-amber-50 p-3">
          <div className="text-sm font-medium text-amber-900">הטופס שואל שאלות שאין להן תשובה בפרופיל. התשובות יישמרו גם לפעם הבאה.</div>
          {app.missing.map((q) => (
            <div key={q}>
              <label className="label">{q}</label>
              <input className="input" value={answers[q] ?? ""} onChange={(e) => setAnswers({ ...answers, [q]: e.target.value })} />
            </div>
          ))}
        </div>
      )}

      {Object.values(app.ai_answers ?? {}).some((v) => v.answer) && (
        <div className="space-y-2 rounded-lg bg-slate-50 p-3">
          <div className="text-sm font-medium">תשובות שה-AI כתב לשאלות הפתוחות בטופס (אפשר לערוך, נשמר רק לבקשה הזאת)</div>
          {Object.entries(app.ai_answers).filter(([, v]) => v.answer).map(([q, v]) => (
            <div key={q}>
              <label className="label">{q}</label>
              <textarea className="input min-h-24" value={answers[q] ?? app.answers[q] ?? v.answer}
                        onChange={(e) => setAnswers({ ...answers, [q]: e.target.value })} />
              {v.warnings.map((w, i) => <div key={i} className="text-xs text-amber-700">{w}</div>)}
            </div>
          ))}
        </div>
      )}

      {unconfirmed && (
        <div className="space-y-2 rounded-lg bg-amber-50 p-3 text-sm">
          <div className="font-medium text-amber-900">
            המערכת לחצה על &quot;שליחה&quot; אבל לא זיהתה אישור. ייתכן שהבקשה כבר נשלחה. בדקו את צילום המסך או את המייל שלכם לפני שממשיכים.
          </div>
          <div className="flex flex-wrap gap-2">
            <button className="btn-primary" disabled={busy} onClick={markSent}>נשלח, להעביר למעקב</button>
            <button className="btn-ghost" disabled={busy} onClick={() => approve(true)}>לא נשלח, לשלוח שוב</button>
          </div>
        </div>
      )}

      {(app.status === "manual" || app.status === "tested") && (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <a className="btn-ghost" href={app.job_url} target="_blank" rel="noreferrer">פתיחת עמוד המשרה</a>
          <button className="btn-ghost" onClick={markSent}>הגשתי ידנית, להעביר למעקב</button>
        </div>
      )}

      {app.filled.length > 0 && (
        <details className="text-sm">
          <summary className="cursor-pointer text-slate-600">מה מולא בטופס ({app.filled.length} שדות)</summary>
          <div className="mt-2 overflow-x-auto"><table className="mt-2 w-full text-xs">
            <tbody>{app.filled.map((f, i) => (
              <tr key={i} className="border-t border-slate-100"><td className="py-1 font-medium">{f.label}</td><td>{f.value}</td><td className="text-slate-400">{f.source}</td></tr>
            ))}</tbody>
          </table></div>
        </details>
      )}
      {last && (
        <a href={appsApi.screenshotUrl(app.id, last)} target="_blank" rel="noreferrer">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={appsApi.screenshotUrl(app.id, last)} alt="צילום מסך של הטופס" className="max-h-64 rounded-lg border border-slate-200" />
        </a>
      )}
      {error && <div className="text-sm text-red-600">{error}</div>}
      {showDocs && docs.map((d) => <DocumentCard key={d.id} doc={d} />)}
    </section>
  );
}
