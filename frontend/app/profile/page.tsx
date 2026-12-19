"use client";

import { useEffect, useRef, useState } from "react";
import { api, emptyProfile, type Education, type Experience, type Lang, type ProfileData } from "@/lib/api";

const blankRole = (): Experience => ({ title: "", company: "", location: "", start: "", end: "", bullets: [] });
const blankEdu = (): Education => ({ degree: "", institution: "", start: "", end: "", details: "" });

export default function ProfilePage() {
  const [data, setData] = useState<ProfileData>(emptyProfile());
  const [lang, setLang] = useState<Lang>("he");
  const [meta, setMeta] = useState<{ file: string | null; method: string | null }>({ file: null, method: null });
  const [busy, setBusy] = useState<"" | "upload" | "save">("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    api.getProfile().then((p) => {
      setData(p.data);
      setLang(p.language);
      setMeta({ file: p.source_filename, method: p.extraction_method });
    }).catch((e) => setMsg({ ok: false, text: e.message }));
  }, []);

  async function upload(file: File) {
    setBusy("upload"); setMsg(null);
    try {
      const p = await api.uploadResume(file);
      setData(p.data); setLang(p.language);
      setMeta({ file: p.source_filename, method: p.extraction_method });
      setMsg({ ok: true, text: "הקובץ נקרא. כדאי לעבור על הפרטים ולתקן לפני השמירה." });
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    finally { setBusy(""); }
  }

  async function save() {
    setBusy("save"); setMsg(null);
    try {
      await api.saveProfile(data, lang);
      setMsg({ ok: true, text: "הפרופיל נשמר." });
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    finally { setBusy(""); }
  }

  const set = <K extends keyof ProfileData>(k: K, v: ProfileData[K]) => setData((d) => ({ ...d, [k]: v }));
  const setContact = (k: keyof ProfileData["contact"], v: string | string[]) =>
    setData((d) => ({ ...d, contact: { ...d.contact, [k]: v } }));
  const setRole = (i: number, patch: Partial<Experience>) =>
    set("experience", data.experience.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  const setEdu = (i: number, patch: Partial<Education>) =>
    set("education", data.education.map((r, j) => (j === i ? { ...r, ...patch } : r)));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold">הפרופיל שלי</h1>
        <div className="flex gap-2">
          <input ref={fileRef} type="file" accept=".pdf,.docx,.txt" className="hidden"
                 onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} />
          <button className="btn-ghost" disabled={!!busy} onClick={() => fileRef.current?.click()}>
            {busy === "upload" ? "קורא את הקובץ..." : "העלאת קו\"ח (PDF / DOCX)"}
          </button>
          <button className="btn-primary" disabled={!!busy} onClick={save}>{busy === "save" ? "שומר..." : "שמירה"}</button>
        </div>
      </div>
      {meta.file && (
        <p className="text-sm text-slate-500">
          מקור: {meta.file} · {meta.method === "ai" ? "חולץ בעזרת AI" : meta.method === "heuristic" ? "חולץ במצב בסיסי, מומלץ לבדוק כל שדה" : "נערך ידנית"}
        </p>
      )}
      {msg && <div className={`card text-sm ${msg.ok ? "border-green-200 bg-green-50 text-green-800" : "border-red-200 bg-red-50 text-red-700"}`}>{msg.text}</div>}

      <section className="card grid gap-4 md:grid-cols-2">
        <Field label="שם מלא" value={data.contact.full_name} onChange={(v) => setContact("full_name", v)} />
        <Field label="כותרת מקצועית" value={data.headline} onChange={(v) => set("headline", v)} />
        <Field label="אימייל" value={data.contact.email} onChange={(v) => setContact("email", v)} dir="ltr" />
        <Field label="טלפון" value={data.contact.phone} onChange={(v) => setContact("phone", v)} dir="ltr" />
        <Field label="מיקום" value={data.contact.location} onChange={(v) => setContact("location", v)} />
        <ListField label="קישורים (מופרדים בפסיק)" dir="ltr" value={data.contact.links.join(", ")}
                   onCommit={(v) => setContact("links", splitList(v))} />
        <div>
          <label className="label">שפת הפרופיל</label>
          <select className="input" value={lang} onChange={(e) => setLang(e.target.value as Lang)}>
            <option value="he">עברית</option><option value="en">English</option>
          </select>
        </div>
        <div className="md:col-span-2">
          <label className="label">תקציר</label>
          <textarea className="input min-h-20" value={data.summary} onChange={(e) => set("summary", e.target.value)} />
        </div>
      </section>

      <section className="card space-y-4">
        <SectionHead title="ניסיון תעסוקתי" onAdd={() => set("experience", [...data.experience, blankRole()])} />
        {data.experience.map((r, i) => (
          <div key={i} className="space-y-3 rounded-lg border border-slate-200 p-4">
            <div className="grid gap-3 md:grid-cols-4">
              <Field label="תפקיד" value={r.title} onChange={(v) => setRole(i, { title: v })} />
              <Field label="חברה" value={r.company} onChange={(v) => setRole(i, { company: v })} />
              <Field label="התחלה" value={r.start} onChange={(v) => setRole(i, { start: v })} />
              <Field label="סיום" value={r.end} onChange={(v) => setRole(i, { end: v })} />
            </div>
            <div>
              <label className="label">הישגים ותחומי אחריות (שורה לכל בולט)</label>
              <textarea className="input min-h-24" value={r.bullets.join("\n")}
                        onChange={(e) => setRole(i, { bullets: e.target.value.split("\n") })}
                        onBlur={() => setRole(i, { bullets: r.bullets.map((b) => b.trim()).filter(Boolean) })} />
            </div>
            <RemoveButton onClick={() => set("experience", data.experience.filter((_, j) => j !== i))} />
          </div>
        ))}
      </section>

      <section className="card space-y-4">
        <SectionHead title="השכלה" onAdd={() => set("education", [...data.education, blankEdu()])} />
        {data.education.map((ed, i) => (
          <div key={i} className="space-y-3 rounded-lg border border-slate-200 p-4">
            <div className="grid gap-3 md:grid-cols-4">
              <Field label="תואר / תעודה" value={ed.degree} onChange={(v) => setEdu(i, { degree: v })} />
              <Field label="מוסד" value={ed.institution} onChange={(v) => setEdu(i, { institution: v })} />
              <Field label="התחלה" value={ed.start} onChange={(v) => setEdu(i, { start: v })} />
              <Field label="סיום" value={ed.end} onChange={(v) => setEdu(i, { end: v })} />
            </div>
            <Field label="פרטים נוספים" value={ed.details} onChange={(v) => setEdu(i, { details: v })} />
            <RemoveButton onClick={() => set("education", data.education.filter((_, j) => j !== i))} />
          </div>
        ))}
      </section>

      <section className="card grid gap-4 md:grid-cols-2">
        <ListField label="כישורים (מופרדים בפסיק)" multiline value={data.skills.join(", ")}
                   onCommit={(v) => set("skills", splitList(v))} />
        <ListField label="שפות (למשל: עברית - שפת אם, אנגלית - גבוהה)" multiline
                   value={data.languages.map((l) => (l.level ? `${l.name} - ${l.level}` : l.name)).join(", ")}
                   onCommit={(v) => set("languages", splitList(v).map((s) => {
                     const [name, ...level] = s.split("-");
                     return { name: name.trim(), level: level.join("-").trim() };
                   }))} />
      </section>
    </div>
  );
}

function splitList(v: string) {
  return v.split(",").map((s) => s.trim()).filter(Boolean);
}

/** Free-text field for comma-separated lists: parsed when the user leaves the field. */
function ListField({ label, value, onCommit, dir, multiline }: { label: string; value: string; onCommit: (v: string) => void; dir?: "ltr" | "rtl"; multiline?: boolean }) {
  const [text, setText] = useState(value);
  const [prev, setPrev] = useState(value);
  if (prev !== value) {  // the value changed from outside: show it
    setPrev(value);
    setText(value);
  }
  const props = { className: `input ${multiline ? "min-h-20" : ""}`, dir, value: text,
    onChange: (e: { target: { value: string } }) => setText(e.target.value), onBlur: () => onCommit(text) };
  return (
    <div>
      <label className="label">{label}</label>
      {multiline ? <textarea {...props} /> : <input {...props} />}
    </div>
  );
}

function Field({ label, value, onChange, dir }: { label: string; value: string; onChange: (v: string) => void; dir?: "ltr" | "rtl" }) {
  return (
    <div>
      <label className="label">{label}</label>
      <input className="input" value={value} dir={dir} onChange={(e) => onChange(e.target.value)} />
    </div>
  );
}

function SectionHead({ title, onAdd }: { title: string; onAdd: () => void }) {
  return (
    <div className="flex items-center justify-between">
      <h2 className="text-lg font-semibold">{title}</h2>
      <button className="btn-ghost" onClick={onAdd}>+ הוספה</button>
    </div>
  );
}

function RemoveButton({ onClick }: { onClick: () => void }) {
  return <button className="text-xs text-red-600 hover:underline" onClick={onClick}>הסרה</button>;
}
