"use client";

import { useEffect, useState } from "react";
import {
  EMPLOYMENT_TYPES, SENIORITY, SOURCE_KINDS, TONES, WORK_MODES, searchApi,
  type SearchPreferences, type SourceIn, type SourceOut, type Tone,
} from "@/lib/api";
import { CheckGroup, ListInput } from "@/app/components/fields";
import AnswerBankSection from "@/app/components/AnswerBank";

const toInt = (v: string): number | null => (v.trim() === "" || Number.isNaN(Number(v)) ? null : Math.round(Number(v)));
const clamp = (n: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, n));

const blankSource = (): SourceIn => ({ kind: "greenhouse", name: "", identifier: "", token: "", enabled: true });

export default function PreferencesPage() {
  const [prefs, setPrefs] = useState<SearchPreferences | null>(null);
  const [sources, setSources] = useState<SourceOut[]>([]);
  const [draft, setDraft] = useState<SourceIn>(blankSource());
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [testing, setTesting] = useState<number | null>(null);

  useEffect(() => {
    searchApi.getPreferences().then(setPrefs).catch((e) => setMsg({ ok: false, text: e.message }));
    searchApi.listSources().then(setSources).catch(() => {});
  }, []);

  if (!prefs) return <div className="text-slate-500">טוען...</div>;
  const set = <K extends keyof SearchPreferences>(k: K, v: SearchPreferences[K]) => setPrefs({ ...prefs, [k]: v });

  async function save() {
    try {
      setPrefs(await searchApi.savePreferences(prefs!));
      setMsg({ ok: true, text: "ההעדפות נשמרו. הן יחולו על משרות חדשות מהסריקה הבאה." });
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  }

  async function addSource() {
    try {
      const s = await searchApi.addSource(draft);
      setSources([...sources, s]);
      setDraft(blankSource());
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  }

  async function test(id: number) {
    setTesting(id); setMsg(null);
    try {
      const r = await searchApi.testSource(id);
      setMsg({ ok: true, text: `נמצאו ${r.count} משרות. לדוגמה: ${r.sample.join(" · ") || "אין"}` });
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    finally { setTesting(null); }
  }

  async function toggle(s: SourceOut) {
    const updated = await searchApi.updateSource(s.id, { ...s, enabled: !s.enabled });
    setSources(sources.map((x) => (x.id === s.id ? updated : x)));
  }

  async function remove(id: number) {
    await searchApi.deleteSource(id);
    setSources(sources.filter((x) => x.id !== id));
  }

  const kind = SOURCE_KINDS.find((k) => k.value === draft.kind)!;

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold">העדפות חיפוש</h1>
        <button className="btn-primary" onClick={save}>שמירה</button>
      </div>
      {msg && <div className={`card text-sm ${msg.ok ? "border-green-200 bg-green-50 text-green-800" : "border-red-200 bg-red-50 text-red-700"}`}>{msg.text}</div>}

      <section className="card grid gap-4 md:grid-cols-2">
        <ListInput label="תפקידים מבוקשים (מופרדים בפסיק)" value={prefs.roles} onChange={(v) => set("roles", v)}
                   placeholder="מפתח Backend, Backend Developer" />
        <ListInput label="מיקומים (ריק = כל מקום)" value={prefs.locations} onChange={(v) => set("locations", v)}
                   placeholder="ירושלים, תל אביב" />
        <CheckGroup label="אופן עבודה" options={WORK_MODES} value={prefs.work_modes} onChange={(v) => set("work_modes", v)} />
        <CheckGroup label="סוג משרה" options={EMPLOYMENT_TYPES} value={prefs.employment_types} onChange={(v) => set("employment_types", v)} />
        <CheckGroup label="רמת ניסיון" options={SENIORITY} value={prefs.seniority} onChange={(v) => set("seniority", v)} />
        <div>
          <label className="label">שכר חודשי מינימלי בש&quot;ח (רק כשהמשרה מציינת שכר)</label>
          <input className="input" type="number" min={0} step={500} value={prefs.min_salary ?? ""}
                 onChange={(e) => set("min_salary", toInt(e.target.value))} />
        </div>
        <ListInput label="רק החברות האלה (ריק = כל החברות)" value={prefs.include_companies} onChange={(v) => set("include_companies", v)} />
        <ListInput label="חברות לחסימה" value={prefs.exclude_companies} onChange={(v) => set("exclude_companies", v)} />
        <ListInput label="מילים בכותרת שמסננות משרה" value={prefs.exclude_keywords} onChange={(v) => set("exclude_keywords", v)}
                   placeholder="Senior, מכירות" />
        <div>
          <label className="label">ציון מינימלי להצגה בלוח: {prefs.min_score}</label>
          <input type="range" min={0} max={100} step={5} className="w-full" value={prefs.min_score}
                 onChange={(e) => set("min_score", Number(e.target.value))} />
        </div>
      </section>

      <section className="card grid gap-4 md:grid-cols-3">
        <div className="md:col-span-3 text-lg font-semibold">אוטומציה וסיכום יומי</div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={prefs.auto_documents_min_score !== null}
                 onChange={(e) => set("auto_documents_min_score", e.target.checked ? 75 : null)} />
          להכין קו&quot;ח ומכתב אוטומטית למשרות טובות
        </label>
        {prefs.auto_documents_min_score !== null && (
          <>
            <div>
              <label className="label">מציון</label>
              <input className="input" type="number" min={0} max={100} step={1} value={prefs.auto_documents_min_score ?? ""}
                     onChange={(e) => set("auto_documents_min_score", clamp(toInt(e.target.value) ?? 0, 0, 100))} />
            </div>
            <div>
              <label className="label">טון המכתב</label>
              <select className="input" value={prefs.auto_documents_tone}
                      onChange={(e) => set("auto_documents_tone", e.target.value as Tone)}>
                {TONES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
              </select>
            </div>
          </>
        )}
        <div>
          <label className="label">מגבלת הגשות ליום</label>
          <input className="input" type="number" min={0} max={100} step={1} value={prefs.daily_application_limit}
                 onChange={(e) => set("daily_application_limit", clamp(toInt(e.target.value) ?? 0, 0, 100))} />
        </div>
        <label className="flex items-center gap-2 text-sm md:col-span-2">
          <input type="checkbox" checked={prefs.applications_paused} onChange={(e) => set("applications_paused", e.target.checked)} />
          השהיית כל ההגשות
        </label>
        <div className="space-y-2 rounded-lg border border-amber-200 bg-amber-50 p-3 md:col-span-3">
          <label className="flex items-center gap-2 text-sm font-semibold">
            <input type="checkbox" checked={prefs.auto_apply} onChange={(e) => set("auto_apply", e.target.checked)} />
            הגשה אוטומטית לכל המשרות שנמצאו, בלי אישור לכל בקשה
          </label>
          <p className="text-xs text-slate-600">
            אחרי כל סריקה המערכת מכינה קו&quot;ח ומכתב ומגישה למשרות שעברו את הסינון, מהציון הגבוה לנמוך, עד מגבלת ההגשות
            היומית. משרות שנשארו יוגשו בימים הבאים. טופס עם שאלת חובה שאין לה תשובה, או עם CAPTCHA, נעצר ומחכה לך
            בתור האישור. &quot;השהיית כל ההגשות&quot; עוצרת גם את זה. הגשה אמיתית קורית רק כש-SUBMIT_MODE=live בקובץ ‎.env.
          </p>
          {prefs.auto_apply && (
            <div className="max-w-xs">
              <label className="label">רק ממשרות עם ציון (ריק = כל המשרות)</label>
              <input className="input" type="number" min={0} max={100} step={1} value={prefs.auto_apply_min_score ?? ""}
                     onChange={(e) => { const v = toInt(e.target.value); set("auto_apply_min_score", v === null ? null : clamp(v, 0, 100)); }} />
            </div>
          )}
        </div>
        <label className="flex items-center gap-2 text-sm md:col-span-3">
          <input type="checkbox" checked={prefs.digest_enabled} onChange={(e) => set("digest_enabled", e.target.checked)} />
          לשלוח סיכום יומי של משרות חדשות (מייל או טלגרם מוגדרים בקובץ ‎.env)
        </label>
        <label className="flex items-center gap-2 text-sm md:col-span-3">
          <input type="checkbox" checked={prefs.israel_only} onChange={(e) => set("israel_only", e.target.checked)} />
          רק משרות שהמיקום שלהן בישראל. משרות מחוץ לישראל, וגם Remote בלי ציון ישראל, מסוננות (גם בחברות ישראליות)
        </label>
        <div className="space-y-2 md:col-span-3">
          <div className="text-sm font-semibold">גילוי מקורות אוטומטי</div>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={prefs.discover_catalog} onChange={(e) => set("discover_catalog", e.target.checked)} />
            לזהות לבד את לוחות המשרות של חברות טק מוכרות בישראל (חינם, דרך Greenhouse ו-Lever)
          </label>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={prefs.discover_web} onChange={(e) => set("discover_web", e.target.checked)} />
            לחפש ברשת משרות שמתאימות לתפקידים ולמיקומים שלי (Gemini + Google Search, עד פעם ביום. דורש GEMINI_API_KEY. יש מכסה יומית חינמית ומעליה יש חיוב)
          </label>
        </div>
      </section>

      <AnswerBankSection />

      <section className="card space-y-4">
        <div className="text-lg font-semibold">מקורות משרות</div>
        <p className="text-sm text-slate-600">
          מקורות נוספים לבד כשהגילוי האוטומטי פועל, ואפשר להוסיף גם ידנית. מקור שנמחק לא יתווסף שוב אוטומטית.
          המערכת קוראת מהם רק דרך ממשקי המשרות הפומביים שהחברות עצמן מפרסמות.
        </p>
        {sources.length > 0 && (
          <div className="overflow-x-auto"><table className="w-full text-sm">
            <thead><tr className="text-right text-xs text-slate-500"><th className="py-1">חברה</th><th>מקור</th><th>מזהה</th><th>סריקה אחרונה</th><th></th></tr></thead>
            <tbody>
              {sources.map((s) => (
                <tr key={s.id} className={`border-t border-slate-100 ${s.enabled ? "" : "opacity-50"}`}>
                  <td className="py-2 font-medium">
                    {s.name}
                    {s.origin !== "manual" && (
                      <span className="ms-2 rounded bg-slate-100 px-1.5 py-0.5 text-xs font-normal text-slate-600">
                        {s.origin === "web" ? "נמצא ברשת" : "קטלוג"}
                      </span>
                    )}
                  </td>
                  <td>{s.kind}</td>
                  <td dir="ltr" className="text-right">{s.identifier}</td>
                  <td className="text-xs">
                    {s.last_scan_at ? new Date(s.last_scan_at).toLocaleString("he-IL") : "עוד לא"}
                    {s.last_error && <div className="text-red-600">{s.last_error}</div>}
                  </td>
                  <td className="whitespace-nowrap"><div className="flex justify-end gap-3">
                    <button className="text-xs text-[#3c5a85] hover:underline" disabled={testing === s.id} onClick={() => test(s.id)}>
                      {testing === s.id ? "בודק..." : "בדיקה"}
                    </button>
                    <button className="text-xs text-slate-600 hover:underline" onClick={() => toggle(s)}>{s.enabled ? "השבתה" : "הפעלה"}</button>
                    <button className="text-xs text-red-600 hover:underline" onClick={() => remove(s.id)}>מחיקה</button></div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table></div>
        )}
        <div className="grid items-end gap-3 rounded-lg bg-slate-50 p-3 md:grid-cols-5">
          <div>
            <label className="label">מקור</label>
            <select className="input" value={draft.kind} onChange={(e) => setDraft({ ...draft, kind: e.target.value as SourceIn["kind"] })}>
              {SOURCE_KINDS.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}
            </select>
          </div>
          <div>
            <label className="label">שם החברה</label>
            <input className="input" value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
          </div>
          <div>
            <label className="label" title={kind.idHelp}>מזהה</label>
            <input className="input" dir="ltr" placeholder={kind.idHelp} value={draft.identifier}
                   onChange={(e) => setDraft({ ...draft, identifier: e.target.value })} />
          </div>
          <div>
            <label className="label">טוקן {kind.needsToken ? "(חובה ב-Comeet)" : "(לא נדרש)"}</label>
            <input className="input" dir="ltr" disabled={!kind.needsToken} value={draft.token}
                   onChange={(e) => setDraft({ ...draft, token: e.target.value })} />
          </div>
          <button className="btn-primary justify-center" disabled={!draft.name || !draft.identifier || (kind.needsToken && !draft.token)}
                  onClick={addSource}>+ הוספת מקור</button>
        </div>
      </section>
    </div>
  );
}
