"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { api, appsApi, searchApi, type BoardJob, type DocumentOut, type JobStatus, type ScanRun } from "@/lib/api";
import DocumentCard from "@/app/components/DocumentCard";

const TABS: { value: JobStatus; label: string }[] = [
  { value: "new", label: "חדשות" }, { value: "interested", label: "מעניין" }, { value: "not_relevant", label: "לא מתאים" },
];
const MODE: Record<string, string> = { remote: "מהבית", hybrid: "היברידי", onsite: "מהמשרד" };

export default function BoardPage() {
  const [tab, setTab] = useState<JobStatus>("new");
  const [showHidden, setShowHidden] = useState(false);
  const [jobs, setJobs] = useState<BoardJob[] | null>(null);
  const [run, setRun] = useState<ScanRun | null>(null);
  const [scanning, setScanning] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(() => {
    searchApi.board(tab, showHidden).then(setJobs).catch((e) => setError(e.message));
    searchApi.scanRuns().then((r) => setRun(r[0] ?? null)).catch(() => {});
  }, [tab, showHidden]);
  useEffect(load, [load]);

  async function scan() {
    setError(""); setScanning(true);
    try {
      const before = run?.id ?? 0;
      await searchApi.startScan();
      let done = false;
      for (let i = 0; i < 120 && !done; i++) {  // poll up to ~4 minutes
        await new Promise((r) => setTimeout(r, 2000));
        const latest = (await searchApi.scanRuns())[0];
        if (latest && latest.id > before && latest.finished_at) { setRun(latest); done = true; }
      }
      if (!done) setError("הסריקה עדיין לא הסתיימה אחרי 4 דקות. בדקי את הלוג של ה-backend.");
      load();
    } catch (e) { setError((e as Error).message); }
    finally { setScanning(false); }
  }

  async function setStatus(job: BoardJob, status: JobStatus) {
    await searchApi.setStatus(job.id, status);
    setJobs((js) => js!.filter((j) => j.id !== job.id));
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold">לוח משרות</h1>
        <button className="btn-primary" disabled={scanning} onClick={scan}>{scanning ? "סורק..." : "סריקה עכשיו"}</button>
      </div>
      {run && <ScanSummary run={run} />}
      {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}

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
              ? <>עדיין אין מקורות לסריקה. <Link className="text-blue-700 underline" href="/preferences">מוסיפים מקור בעמוד העדפות ומקורות</Link> ולוחצים על 'סריקה עכשיו'.</>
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
      סריקה אחרונה: {new Date(run.started_at).toLocaleString("he-IL")}
      {!run.finished_at && " (רצה כרגע)"} · {s.sources ?? 0} מקורות, {s.fetched ?? 0} משרות נמשכו: {s.new ?? 0} חדשות,{" "}
      {s.duplicates ?? 0} כבר קיימות, {s.filtered ?? 0} סוננו
      {s.low_score !== undefined && <>, {s.low_score} עם ציון נמוך, {s.visible ?? 0} מוצגות</>}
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
