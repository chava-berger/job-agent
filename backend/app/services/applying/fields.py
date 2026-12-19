"""Decide what to put in each form field. Pure logic, no browser, so it is easy to test.

Order: the application's own answers -> the answer bank -> profile facts (name, email, ...) -> files.
Open motivation/fit questions ("why do you want to work here?") are answered by the AI per application
(`open_answer` callback) and never taken from the answer bank. A required field with no confident answer is
reported as missing; the submission then stops and the application goes back to the approval queue.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from collections.abc import Callable

from app.schemas import ProfileData
from app.services.applying.open_questions import is_open_question
from app.services.textutil import normalize


@dataclass
class FormField:
    ref: str  # selector used by the driver
    kind: str  # text | email | tel | url | number | textarea | select | radio | checkbox | file
    label: str
    name: str = ""
    required: bool = False
    options: list[str] = field(default_factory=list)  # select/radio option labels
    option_values: list[str] = field(default_factory=list)  # radio: value attribute of each option
    value: str = ""  # current value (pre-filled fields are left alone)


@dataclass
class FillContext:
    profile: ProfileData
    answers: dict[str, str]  # normalized question -> answer (application + bank)
    resume_path: str
    letter_path: str | None
    letter_text: str
    app_answer_keys: set[str] = field(default_factory=set)  # keys answered on this application (not the bank)
    open_answer: Callable[[FormField], str | None] | None = None  # AI answer for open motivation questions


@dataclass
class Decision:
    field: FormField
    value: str | None  # None = leave empty
    source: str  # profile | answer | file | letter | skip


def question_key(label: str) -> str:
    return normalize(re.sub(r"[*✱:]+\s*$", "", label.strip()))[:512]


P = lambda rx: re.compile(rx, re.I)  # noqa: E731
RULES: list[tuple[str, re.Pattern]] = [
    ("first_name", P(r"first.?name|given.?name|שם פרטי")),
    ("last_name", P(r"last.?name|family.?name|surname|שם משפחה")),
    ("full_name", P(r"^(your )?name$|full.?name|^שם( מלא)?$|candidate name")),
    ("email", P(r"e-?mail|אימייל|דוא\"?ל|מייל")),
    ("phone", P(r"phone|mobile|cell|טלפון|נייד")),
    ("linkedin", P(r"linkedin|לינקדאין")),
    ("github", P(r"github")),
    ("website", P(r"website|portfolio|personal (site|url)|אתר")),
    ("location", P(r"^(current )?(location|city)|address|עיר|מקום מגורים|מיקום")),
    ("current_company", P(r"current (company|employer)|^company$|^org(anization)?$|חברה נוכחית|מקום עבודה נוכחי")),
    ("current_title", P(r"current (job )?title|^title$|תפקיד נוכחי")),
]
COVER_TEXT_RX = P(r"cover.?letter|additional information|anything else|comments|מכתב|הערות|מידע נוסף")
COVER_FILE_RX = P(r"cover")
RESUME_FILE_RX = P(r"resume|\bcv\b|curriculum|קורות|קו\"ח")
YES = {"yes", "true", "כן", "1", "agree", "i agree", "מסכים", "מסכימה"}


def _link(profile: ProfileData, needle: str) -> str:
    return next((u for u in profile.contact.links if needle in u.lower()), "")


def profile_value(key: str, p: ProfileData) -> str:
    parts = p.contact.full_name.split()
    latest = p.experience[0] if p.experience else None
    current = latest if latest and normalize(latest.end) in {"", "present", "current", "היום", "כיום", "הווה", "today"} else None
    return {
        "first_name": parts[0] if parts else "",
        "last_name": " ".join(parts[1:]) if len(parts) > 1 else "",
        "full_name": p.contact.full_name,
        "email": p.contact.email,
        "phone": p.contact.phone,
        "linkedin": _link(p, "linkedin"),
        "github": _link(p, "github"),
        "website": next((u for u in p.contact.links if "linkedin" not in u.lower() and "github" not in u.lower()), ""),
        "location": p.contact.location,
        "current_company": current.company if current else "",
        "current_title": current.title if current else "",
    }.get(key, "")


def match_option(answer: str, options: list[str]) -> str | None:
    a = normalize(answer)
    if not a:
        return None
    for o in options:
        if normalize(o) == a:
            return o
    for o in options:
        if a in normalize(o) or normalize(o) in a:
            return o
    return None


def decide(f: FormField, ctx: FillContext) -> Decision:
    hay = f"{f.label} {f.name}".strip()
    key = question_key(f.label)

    # files
    if f.kind == "file":
        if COVER_FILE_RX.search(hay):
            return Decision(f, ctx.letter_path, "file") if ctx.letter_path else Decision(f, None, "skip")
        if RESUME_FILE_RX.search(hay) or not hay:
            return Decision(f, ctx.resume_path, "file")
        return Decision(f, None, "skip")

    # open motivation/fit questions: this application's own answer, else the AI. Never the answer bank.
    if is_open_question(f.label, f.kind) and not COVER_TEXT_RX.search(f.label):
        if key and key in ctx.app_answer_keys:
            return _typed(f, ctx.answers[key], "answer")
        value = ctx.open_answer(f) if ctx.open_answer else None
        return Decision(f, value, "ai") if value else Decision(f, None, "skip")

    # explicit answers win
    if key and key in ctx.answers:
        return _typed(f, ctx.answers[key], "answer")

    # profile facts
    if f.kind == "email":
        return _typed(f, ctx.profile.contact.email, "profile")
    if f.kind == "tel":
        return _typed(f, ctx.profile.contact.phone, "profile")
    for rule, rx in RULES:
        if rx.search(f.label) or (not f.label and rx.search(f.name)):
            v = profile_value(rule, ctx.profile)
            if v:
                return _typed(f, v, "profile")
            break

    if f.kind == "textarea" and COVER_TEXT_RX.search(hay) and ctx.letter_text:
        return Decision(f, ctx.letter_text, "letter")
    return Decision(f, None, "skip")


def _typed(f: FormField, value: str, source: str) -> Decision:
    if f.kind in ("select", "radio"):
        opt = match_option(value, f.options)
        return Decision(f, opt, source) if opt else Decision(f, None, "skip")
    if f.kind == "checkbox":
        return Decision(f, "yes" if normalize(value) in YES else "no", source)
    return Decision(f, value or None, source if value else "skip")


def plan(fields: list[FormField], ctx: FillContext) -> tuple[list[Decision], list[str]]:
    """Return what to fill, and the labels of required questions we can't answer."""
    decisions, missing = [], []
    for f in fields:
        if f.value and f.kind not in ("file", "checkbox", "radio"):
            continue  # pre-filled by the site
        d = decide(f, ctx)
        if d.value is None and f.required:
            missing.append(f.label or f.name or f.ref)
        elif f.kind == "checkbox" and f.required and d.value != "yes":
            missing.append(f.label or f.name or f.ref)
        decisions.append(d)
    return decisions, list(dict.fromkeys(missing))
