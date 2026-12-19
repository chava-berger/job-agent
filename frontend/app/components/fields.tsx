"use client";

import { useState } from "react";

export function splitList(v: string) {
  return v.split(",").map((s) => s.trim()).filter(Boolean);
}

/** Comma-separated list input, parsed when the user leaves the field. */
export function ListInput({ label, value, onChange, placeholder, dir }: {
  label: string; value: string[]; onChange: (v: string[]) => void; placeholder?: string; dir?: "ltr";
}) {
  const [text, setText] = useState(value.join(", "));
  const joined = value.join(", ");
  const [prev, setPrev] = useState(joined);
  if (prev !== joined) {  // the value changed from outside (e.g. loaded or reset): show it
    setPrev(joined);
    setText(joined);
  }
  return (
    <div>
      <label className="label">{label}</label>
      <input className="input" dir={dir} value={text} placeholder={placeholder}
             onChange={(e) => setText(e.target.value)} onBlur={() => onChange(splitList(text))} />
    </div>
  );
}

export function CheckGroup<T extends string>({ label, options, value, onChange }: {
  label: string; options: { value: T; label: string }[]; value: T[]; onChange: (v: T[]) => void;
}) {
  return (
    <div>
      <div className="label">{label} <span className="text-slate-400">(בלי סימון = הכול)</span></div>
      <div className="flex flex-wrap gap-2">
        {options.map((o) => {
          const on = value.includes(o.value);
          return (
            <button key={o.value} type="button"
                    className={`chip border ${on ? "border-[#3c5a85] bg-[#3c5a85] text-white" : "border-slate-300 bg-white text-slate-700"}`}
                    onClick={() => onChange(on ? value.filter((v) => v !== o.value) : [...value, o.value])}>
              {o.label}
            </button>
          );
        })}
      </div>
    </div>
  );
}
