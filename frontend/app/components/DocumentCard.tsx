"use client";

import { useState } from "react";
import { api, type DocumentOut } from "@/lib/api";

export default function DocumentCard({ doc, onChange, onDelete }: {
  doc: DocumentOut; onChange?: (d: DocumentOut) => void; onDelete?: (id: number) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [paragraphs, setParagraphs] = useState<string[]>((doc.content.paragraphs as string[]) ?? []);
  const [version, setVersion] = useState(0);
  const [error, setError] = useState("");
  const isLetter = doc.kind === "cover_letter";
  const words = paragraphs.join(" ").split(/\s+/).filter(Boolean).length;

  async function save() {
    setError("");
    try {
      const updated = await api.updateDocument(doc.id, { ...doc.content, paragraphs: paragraphs.filter((p) => p.trim()) });
      onChange?.(updated);
      setEditing(false);
      setVersion((v) => v + 1);
    } catch (e) { setError((e as Error).message); }
  }

  async function remove() {
    await api.deleteDocument(doc.id);
    onDelete?.(doc.id);
  }

  return (
    <section className="card space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="font-semibold">{doc.title}</div>
          <div className="text-xs text-slate-500">
            {doc.language === "he" ? "עברית" : "English"}
            {doc.tone && ` · טון: ${({ professional: "מקצועי", friendly: "ידידותי", confident: "בטוח בעצמו" } as Record<string, string>)[doc.tone]}`}
            {` · ${doc.method === "claude" ? "נכתב עם Claude" : doc.method === "edited" ? "נערך ידנית" : "מצב בסיסי"}`}
            {isLetter && ` · ${words} מילים`}
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          {isLetter && !editing && <button className="btn-ghost" onClick={() => setEditing(true)}>עריכה</button>}
          <a className="btn-ghost" href={api.exportUrl(doc.id, "pdf")}>PDF</a>
          <a className="btn-ghost" href={api.exportUrl(doc.id, "docx")}>Word</a>
          {onDelete && <button className="btn-ghost text-red-600" onClick={remove}>מחיקה</button>}
        </div>
      </div>
      {doc.warnings.length > 0 && (
        <ul className="list-disc space-y-0.5 rounded-lg bg-amber-50 p-3 ps-7 text-xs text-amber-800">
          {doc.warnings.map((w, i) => <li key={i}>{w}</li>)}
        </ul>
      )}
      {error && <div className="text-sm text-red-600">{error}</div>}
      {editing ? (
        <div className="space-y-2">
          {paragraphs.map((p, i) => (
            <textarea key={i} className="input min-h-24" value={p}
                      dir={doc.language === "he" ? "rtl" : "ltr"}
                      onChange={(e) => setParagraphs(paragraphs.map((x, j) => (j === i ? e.target.value : x)))} />
          ))}
          <div className="flex gap-2">
            <button className="btn-primary" onClick={save}>שמירה</button>
            <button className="btn-ghost" onClick={() => setEditing(false)}>ביטול</button>
          </div>
        </div>
      ) : (
        <iframe key={version} title={doc.title} src={api.exportUrl(doc.id, "html")}
                className="h-[520px] w-full rounded-lg border border-slate-200 bg-white" />
      )}
    </section>
  );
}
