"use client";

import { useEffect, useState } from "react";
import { appsApi, type Answer } from "@/lib/api";

/** Saved answers to screening questions ("Do you need a visa?"), reused in every application form. */
export default function AnswerBankSection() {
  const [rows, setRows] = useState<Answer[]>([]);
  const [q, setQ] = useState("");
  const [a, setA] = useState("");
  useEffect(() => { appsApi.answers().then(setRows).catch(() => {}); }, []);

  async function add() {
    const saved = await appsApi.saveAnswer(q, a);
    setRows((rs) => [...rs.filter((r) => r.id !== saved.id), saved]);
    setQ(""); setA("");
  }

  return (
    <section className="card space-y-3">
      <div className="text-lg font-semibold">תשובות שמורות לשאלות בטפסים</div>
      <p className="text-sm text-slate-600">כשטופס שואל שאלה שאין לה תשובה בפרופיל, ההגשה נעצרת ומחכה לתשובה שלכם. התשובות נשמרות כאן לפעמים הבאות.</p>
      {rows.length > 0 && (
        <div className="overflow-x-auto"><table className="w-full text-sm">
          <tbody>{rows.map((r) => (
            <tr key={r.id} className="border-t border-slate-100">
              <td className="py-1.5">{r.question}</td><td className="font-medium">{r.answer}</td>
              <td className="text-left"><button className="text-xs text-red-600 hover:underline"
                onClick={async () => { await appsApi.deleteAnswer(r.id); setRows(rows.filter((x) => x.id !== r.id)); }}>מחיקה</button></td>
            </tr>
          ))}</tbody>
        </table></div>
      )}
      <div className="grid items-end gap-3 md:grid-cols-[2fr_1fr_auto]">
        <div><label className="label">שאלה (כפי שמופיעה בטופס)</label><input className="input" value={q} onChange={(e) => setQ(e.target.value)} /></div>
        <div><label className="label">תשובה</label><input className="input" value={a} onChange={(e) => setA(e.target.value)} /></div>
        <button className="btn-ghost" disabled={!q.trim() || !a.trim()} onClick={add}>+ הוספה</button>
      </div>
    </section>
  );
}
