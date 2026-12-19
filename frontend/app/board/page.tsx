"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { APP_STATUS_LABEL, api, appsApi, searchApi, type BoardJob, type DocumentOut, type JobStatus, type ScanRun } from "@/lib/api";
import DocumentCard from "@/app/components/DocumentCard";

const TABS: { value: JobStatus; label: string }[] = [
  { value: "new", label: "חדשות" }, { value: "interested", label: "מעניין" }, { value: "not_relevant", label: "לא מתאים" },
];
const MODE: Record<string, string> = { remote: "מהבית", hybrid: "היברידי", onsite: "מהמשרד" };

export default function BoardPage() {
  const [tab, setTab] = useState<JobStatus>("new");
  const [showHidden, setShowHidden] = useState(false);
  const [jobs, setJobs] = useState<BoardJob[] | null>(null);
  const [run, setRun] = useState<ScanRun | null>(null);  // last finished scan
  const [live, setLive] = useState<ScanRun | null>(null);  // scan running right now
  const [scanning, setScanning] = useState(false);
  const [error, setError] = useState("");

  const loadRuns = useCallback(async () => {
    const runs = await searchApi.scanRuns();
    setRun(runs.find((r) => r.finished_at) ?? null);
    const running = runs[0] && !runs[0].finished_at ? runs[0] : null;
    setLive(running);
    return running;
  }, []);

  const load = useCallback(() => {
    searchApi.board(tab, showHidden).then(setJobs).catch((e) => setError(e.message));
    loadRuns().catch(() => {});
  }, [tab, showHidden, loadRuns]);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- loading data from the API is what this effect is for
  useEffect(load, [load]);

  /** Follow a running scan (started here, by the scheduler, or before a page reload) until it finishes. */
  const follow = useCallback(async () => {
    setScanning(true);
    try {
      for (let i = 0; i < 450; i++) {  // up to ~15 minutes; the first scan with discovery can be long
        await new Promise((r) => setTimeout(r, 2000));
        if (!(await loadRuns())) { load(); return; }
      }
      setError("הסריקה עדיין רצה אחרי 15 דקות. אפשר להמשיך לעבוד, הנתונים יתעדכנו כשתסתיים.");
    } finally { setScanning(false); }
  }, [loadRuns, load]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- polls the API while a scan runs
    if (live && !scanning) follow();
  }, [live, scanning, follow]);

  async function scan(discoverNow = false) {
    setError("");
    try {
      await searchApi.startScan(discoverNow);
      await new Promise((r) => setTimeout(r, 500));
      await loadRuns();
      follow();
    } catch (e) { setError((e as Error).message); }
  }

  const [notice, setNotice] = useState("");
  async function reset() {
    if (!window.confirm("למחוק את כל המשרות מכל המקומות (לוח, תור, מעקב הגשות, מסמכים והיסטוריית סריקות) ולהתחיל סריקה חדשה מאפס? המקורות, הפרופיל ומאגר התשובות נשמרים. אי אפשר לבטל.")) return;
    setError(""); setNotice("");
    try {
      const r = await searchApi.resetBoard();
      setNotice(`נמחקו ${r.jobs} משרות, ${r.applications} בקשות ו-${r.documents} מסמכים.` +
        (r.kept_sent ? ` ${r.kept_sent} משרות שכבר הוגשו אליהן נשמרו ברשימה פנימית כדי שלא יוגשו שוב.` : "") +
        " סריקה חדשה התחילה.");
      setRun(null);
      load();
      await scan();
    } catch (e) { setError((e as Error).message); }
  }

  async function setStatus(job: BoardJob, status: JobStatus) {
    await searchApi.setStatus(job.id, status);
    setJobs((js) => js!.filter((j) => j.id !== job.id));
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold">לוח משרות</h1>
        <div className="flex gap-2">
          <button className="btn-ghost text-red-700" disabled={scanning} onClick={reset}>מחיקת הכול וסריקה מאפס</button>
          <button className="btn-ghost" disabled={scanning} onClick={() => scan(true)}
                  title="מחפש ברשת לוחות משרות חדשים לפני הסריקה, גם אם החיפוש כבר רץ היום">סריקה + חיפוש מקורות ברשת</button>
          <button className="btn-primary" disabled={scanning} onClick={() => scan()}>{scanning ? "סורק..." : "סריקה עכשיו"}</button>
        </div>
      </div>
      {live && <LiveScan run={live} />}
      {run && <ScanSummary run={run} />}
      {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}
      {notice && <div className="card border-green-200 bg-green-50 text-sm text-green-800">{notice}</div>}

      <div className="flex flex-wrap items-center gap-2">
        {TABS.map((t) => (
          <button key={t.value} className={tab === t.value ? "btn-primary" : "btn-ghost"} onClick={() => setTab(t.value)}>{t.label}</button>
        ))}
        <label className="ms-auto flex items-center gap-2 text-sm text-slate-600">
          <input type="checkbox" checked={showHidden} onChange={(e) => setShowHidden(e.target.checked)} />
          להציג גם משרות שסוננו או עם ציון נמוך
        </label>
      </div>

      {jobs?.length === 0 && (
        <div className="card text-sm text-slate-600">
          אין כאן משרות.{" "}
          {tab === "new" && !showHidden && run && (run.stats.filtered || run.stats.low_score)
            ? "חלק מהמשרות הוסתרו (סוננו או קיבלו ציון נמוך). סמני 'להציג גם משרות שסוננו' כדי לראות אותן."
            : tab === "new" && (!run || !run.stats.sources)
              ? <>עדיין אין מקורות לסריקה. לוחצים על &apos;סריקה עכשיו&apos; והמערכת תמצא מקורות לבד (אם הגילוי האוטומטי פעיל ב<Link className="text-blue-700 underline" href="/preferences">העדפות ומקורות</Link>), או מוסיפים מקור ידנית.</>
              : null}
        </div>
      )}
      {jobs?.map((j) => <JobRow key={j.id} job={j} onStatus={(s) => setStatus(j, s)} />)}
    </div>
  );
}

function ScanSummary({ run }: { run: ScanRun }) {
  const s = run.stats;
  const [open, setOpen] = useState(false);
  return (
    <div className="text-sm text-slate-600">
      סריקה אחרונה: {new Date(run.started_at).toLocaleString("he-IL")} · {s.sources ?? 0} מקורות, {s.fetched ?? 0} משרות נמשכו: {s.new ?? 0} חדשות,{" "}
      {s.duplicates ?? 0} כבר קיימות, {s.filtered ?? 0} סוננו
      {s.low_score !== undefined && <>, {s.low_score} עם ציון נמוך, {s.visible ?? 0} מוצגות</>}
      {s.discovery && <DiscoveryLine d={s.discovery} />}
      {s.auto_apply && (
        <div className="text-xs text-slate-500">
          הגשה אוטומטית: {s.auto_apply.approved} אושרו להגשה, {s.auto_apply.remaining} ממתינות לימים הבאים ·{" "}
          <Link className="text-blue-700 underline" href="/applications">להגשות</Link>
        </div>
      )}
      {(s.per_source?.length ?? 0) > 0 && (
        <button className="ms-2 text-blue-700 underline" onClick={() => setOpen(!open)}>{open ? "הסתרת פירוט" : "פירוט לפי מקור"}</button>
      )}
      {open && (
        <ul className="mt-1 space-y-0.5">
          {s.per_source!.map((d, i) => (
            <li key={i} className={d.error ? "text-red-600" : ""}>
              {d.name} ({d.kind}): {d.error || `${d.fetched} נמשכו, ${d.new} חדשות, ${d.duplicates} כבר קיימות`}
            </li>
          ))}
        </ul>
      )}
      {run.errors.length > 0 && <div className="mt-1 text-red-600">{run.errors.join(" · ")}</div>}
    </div>
  );
}

function LiveScan({ run }: { run: ScanRun }) {
  const s = run.stats;
  const text = s.phase === "discover" ? "מחפש מקורות חדשים..."
    : s.phase === "score" ? `מסנן ומדרג ${s.new ?? 0} משרות חדשות...`
    : s.phase === "fetch" ? `מושך משרות: ${s.per_source?.length ?? 0} מתוך ${s.sources_total ?? "?"} מקורות, ${s.fetched ?? 0} משרות עד עכשיו`
    : "הסריקה התחילה...";
  return <div className="card border-blue-200 bg-blue-50 text-sm text-blue-900">סריקה רצה עכשיו: {text}</div>;
}

function DiscoveryLine({ d }: { d: NonNullable<ScanRun["stats"]["discovery"]> }) {
  const parts: string[] = [];
  if (d.catalog) parts.push(`קטלוג: נבדקו ${d.catalog.probed} חברות, נוספו ${d.catalog.found} מקורות` +
    (d.catalog.errors ? `, ${d.catalog.errors} שגיאות רשת` : ""));
  if (d.web) {
    if (d.web.ran) parts.push(d.web.error ? "חיפוש ברשת נכשל" : `חיפוש ברשת: נוספו ${d.web.found} מקורות`);
    else if (d.web.skipped) parts.push(`חיפוש ברשת לא רץ (${d.web.skipped})`);
  }
  if (!parts.length) return null;
  return <div className="text-xs text-slate-500">גילוי מקורות: {parts.join(" · ")}</div>;
}

function JobRow({ job, onStatus }: { job: BoardJob; onStatus: (s: JobStatus) => void }) {
  const [open, setOpen] = useState(false);
  const [docs, setDocs] = useState<DocumentOut[]>([]);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const color = job.score === null ? "#94a3b8" : job.score >= 75 ? "#2f855a" : job.score >= 50 ? "#b7791f" : "#c53030";

  async function expand() {
    setOpen(!open);
    if (!open && job.document_ids.length && !docs.length) {
      setDocs(await Promise.all(job.document_ids.map((id) => searchApi.getDocument(id))));
    }
  }

  const [queued, setQueued] = useState(false);
  async function enqueue() {
    setBusy("queue"); setError("");
    try { await appsApi.create(job.id); setQueued(true); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(""); }
  }

  async function make(kind: "resume" | "letter") {
    setBusy(kind); setError("");
    try {
      const d = kind === "resume" ? await api.tailorResume(job.id) : await api.coverLetter(job.id, "professional");
      setDocs((x) => [d, ...x]); setOpen(true);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(""); }
  }

  return (
    <section className={`card space-y-3 ${job.filtered_out ? "opacity-60" : ""}`}>
      <div className="flex items-start gap-4">
        <div className="grid h-12 w-12 shrink-0 place-items-center rounded-full border-2 text-lg font-bold" style={{ borderColor: color, color }}>
          {job.score ?? "–"}
        </div>
        <div className="min-w-0 flex-1">
          <a href={job.url} target="_blank" rel="noreferrer" className="font-semibold hover:underline">{job.title}</a>
          <div className="text-sm text-slate-600">
            {job.company}{job.location && ` · ${job.location}`}{job.work_mode && ` · ${MODE[job.work_mode] ?? job.work_mode}`}
            <span className="text-slate-400"> · {job.source}</span>
          </div>
          {job.filtered_out && <div className="mt-1 text-xs text-red-600">סונן: {job.filtered_out}</div>}
          {job.application_status && (
            <span className="chip mt-1 bg-blue-50 text-blue-800">{job.application_status === "sent_before" ? "כבר הוגש בעבר" : `בקשה: ${APP_STATUS_LABEL[job.application_status as keyof typeof APP_STATUS_LABEL]}`}</span>
          )}
          <div className="mt-2 grid gap-1 text-xs md:grid-cols-2">
            <ul className="space-y-0.5 text-green-800">{job.pros.map((p) => <li key={p}>+ {p}</li>)}</ul>
            <ul className="space-y-0.5 text-amber-800">{job.cons.map((c) => <li key={c}>− {c}</li>)}</ul>
          </div>
        </div>
        <div className="flex shrink-0 flex-col gap-2">
          {job.status !== "interested" && <button className="btn-ghost text-green-700" onClick={() => onStatus("interested")}>מעניין</button>}
          {job.status !== "not_relevant" && <button className="btn-ghost text-slate-600" onClick={() => onStatus("not_relevant")}>לא מתאים</button>}
        </div>
      </div>
      <div className="flex flex-wrap gap-2 border-t border-slate-100 pt-3">
        <button className="btn-ghost" onClick={expand}>{open ? "הסתרת מסמכים" : `מסמכים (${job.document_ids.length + docs.filter((d) => !job.document_ids.includes(d.id)).length})`}</button>
        <button className="btn-ghost" disabled={!!busy} onClick={() => make("resume")}>{busy === "resume" ? "מכין..." : "קו\"ח מותאם"}</button>
        <button className="btn-ghost" disabled={!!busy} onClick={() => make("letter")}>{busy === "letter" ? "כותב..." : "מכתב מקדים"}</button>
        {queued ? <a className="btn-ghost text-green-700" href="/queue">בתור האישור ←</a>
          : <button className="btn-primary" disabled={!!busy} onClick={enqueue}>{busy === "queue" ? "מכין..." : "להגשה"}</button>}
      </div>
      {error && <div className="text-sm text-red-600">{error}</div>}
      {open && docs.map((d) => <DocumentCard key={d.id} doc={d} />)}
    </section>
  );
}
