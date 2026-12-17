"use client";

import { useState } from "react";
import { api, TONES, type DocumentOut, type JobOut, type Lang, type MatchReport, type Tone } from "@/lib/api";
import DocumentCard from "@/app/components/DocumentCard";

export default function TailorPage() {
  const [form, setForm] = useState({ title: "", company: "", url: "", description: "" });
  const [job, setJob] = useState<JobOut | null>(null);
  const [report, setReport] = useState<MatchReport | null>(null);
  const [tone, setTone] = useState<Tone>("professional");
  const [lang, setLang] = useState<Lang | "">("");
  const [docs, setDocs] = useState<DocumentOut[]>([]);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  async function run<T>(label: string, fn: () => Promise<T>) {
    setBusy(label); setError("");
    try { return await fn(); } catch (e) { setError((e as Error).message); } finally { setBusy(""); }
  }

  async function analyze() {
    await run("analyze", async () => {
      const j = await api.createJob(form);
      setJob(j); setDocs([]); setLang(j.language);
      setReport(await api.match(j.id));
    });
  }

  const generateResume = () => run("resume", async () => {
    const d = await api.tailorResume(job!.id, lang || undefined);
    setDocs((x) => [d, ...x]);
  });
  const generateLetter = () => run("letter", async () => {
    const d = await api.coverLetter(job!.id, tone, lang || undefined);
    setDocs((x) => [d, ...x]);
  });

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">התאמה למשרה</h1>

      <section className="card space-y-4">
        <div className="grid gap-3 md:grid-cols-3">
          <Input label="שם התפקיד" value={form.title} onChange={(v) => setForm({ ...form, title: v })} />
          <Input label="חברה" value={form.company} onChange={(v) => setForm({ ...form, company: v })} />
          <Input label="קישור למשרה (לא חובה)" value={form.url} dir="ltr" onChange={(v) => setForm({ ...form, url: v })} />
        </div>
        <div>
          <label className="label">תיאור המשרה (הדביקו את הטקסט המלא)</label>
          <textarea className="input min-h-48" value={form.description}
                    onChange={(e) => setForm({ ...form, description: e.target.value })} />
        </div>
        <button className="btn-primary" disabled={!!busy || form.description.trim().length < 30} onClick={analyze}>
          {busy === "analyze" ? "מנתח..." : "ניתוח התאמה"}
        </button>
      </section>

      {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}

      {report && job && (
        <section className="card space-y-4">
          <div className="flex items-center gap-4">
            <ScoreRing score={report.score} />
            <div>
              <div className="text-lg font-semibold">ציון התאמה</div>
              <div className="text-sm text-slate-500">{report.method === "claude" ? "מילות המפתח זוהו בעזרת Claude" : "ניתוח בסיסי לפי מילות מפתח"}</div>
            </div>
          </div>
          <Chips title="מופיע בפרופיל" items={report.matched_keywords} cls="bg-green-100 text-green-800" />
          <Chips title="חסר בפרופיל" items={report.missing_keywords} cls="bg-slate-100 text-slate-700" />
          <Chips title="פער כישורים (דרישות חובה)" items={report.skills_gap} cls="bg-amber-100 text-amber-800" />
          {report.suggestions.length > 0 && (
            <ul className="list-disc space-y-1 ps-5 text-sm text-slate-700">{report.suggestions.map((s) => <li key={s}>{s}</li>)}</ul>
          )}

          <div className="flex flex-wrap items-end gap-3 border-t border-slate-100 pt-4">
            <div>
              <label className="label">שפת המסמכים</label>
              <select className="input" value={lang} onChange={(e) => setLang(e.target.value as Lang)}>
                <option value="he">עברית</option><option value="en">English</option>
              </select>
            </div>
            <button className="btn-primary" disabled={!!busy} onClick={generateResume}>
              {busy === "resume" ? "מכין קו\"ח..." : "קו\"ח מותאם"}
            </button>
            <div>
              <label className="label">טון המכתב</label>
              <select className="input" value={tone} onChange={(e) => setTone(e.target.value as Tone)}>
                {TONES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
              </select>
            </div>
            <button className="btn-primary" disabled={!!busy} onClick={generateLetter}>
              {busy === "letter" ? "כותב מכתב..." : "מכתב מקדים"}
            </button>
          </div>
        </section>
      )}

      {docs.map((d) => (
        <DocumentCard key={d.id} doc={d} onChange={(nd) => setDocs((x) => x.map((y) => (y.id === nd.id ? nd : y)))} />
      ))}
    </div>
  );
}

function Input({ label, value, onChange, dir }: { label: string; value: string; onChange: (v: string) => void; dir?: "ltr" }) {
  return (
    <div>
      <label className="label">{label}</label>
      <input className="input" value={value} dir={dir} onChange={(e) => onChange(e.target.value)} />
    </div>
  );
}

function Chips({ title, items, cls }: { title: string; items: string[]; cls: string }) {
  if (!items.length) return null;
  return (
    <div>
      <div className="label">{title}</div>
      <div className="flex flex-wrap gap-1.5">{items.map((i) => <span key={i} className={`chip ${cls}`}>{i}</span>)}</div>
    </div>
  );
}

function ScoreRing({ score }: { score: number }) {
  const color = score >= 75 ? "#2f855a" : score >= 50 ? "#b7791f" : "#c53030";
  return (
    <div className="grid h-16 w-16 place-items-center rounded-full text-xl font-bold"
         style={{ background: `conic-gradient(${color} ${score * 3.6}deg, #e2e8f0 0)` }}>
      <div className="grid h-12 w-12 place-items-center rounded-full bg-white" style={{ color }}>{score}</div>
    </div>
  );
}
