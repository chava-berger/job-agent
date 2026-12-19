"""Turn raw resume text into a structured `ProfileData`.

With an AI provider: structured extraction (no invention, original language kept).
Without: a best-effort heuristic section splitter; the user fixes the rest in the profile editor.
"""

import re

from app.llm import LLM
from app.schemas import ContactInfo, Education, Experience, LanguageSkill, ProfileData
from app.services.textutil import normalize

SYSTEM = """You extract resumes into a structured profile.
Rules:
- Copy facts exactly as written. Never invent, infer or embellish anything (no new skills, numbers, dates, titles).
- Keep the resume's original language (Hebrew stays Hebrew, English stays English).
- Leave a field empty if it is not in the resume.
- Split experience descriptions into short bullet strings, one achievement or duty each, without bullet symbols.
- skills: individual skills/tools/technologies mentioned anywhere in the resume, deduplicated."""


def parse_resume(text: str, llm: LLM | None) -> tuple[ProfileData, str]:
    if llm is not None:
        data = llm.structured(
            purpose="resume_parse",
            model=llm.writing_model,
            system=SYSTEM,
            prompt=f"<resume>\n{text}\n</resume>",
            output=ProfileData,
            max_tokens=16000,
        )
        return data, "ai"
    return parse_resume_heuristic(text), "heuristic"


# ---------------------------------------------------------------- heuristic fallback

SECTION_ALIASES = {
    "summary": ["summary", "profile", "about", "about me", "objective", "תקציר", "פרופיל", "פרופיל אישי", "אודות", "על עצמי", "תמצית"],
    "experience": ["experience", "work experience", "professional experience", "employment", "employment history",
                   "ניסיון", "ניסיון תעסוקתי", "ניסיון מקצועי", "ניסיון בעבודה", "תעסוקה"],
    "education": ["education", "academic background", "השכלה", "לימודים", "השכלה אקדמית"],
    "skills": ["skills", "technical skills", "core skills", "tools", "technologies", "כישורים", "מיומנויות", "כלים", "ידע טכני", "כישורים טכניים"],
    "languages": ["languages", "שפות"],
}

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE_RE = re.compile(r"(?:\+?972[-\s]?|0)(?:[23489]|5\d|7\d)[-\s]?\d{3}[-\s]?\d{4}|\+?\d[\d\s-]{8,}\d")
LINK_RE = re.compile(r"(?:https?://|www\.)\S+|(?:linkedin\.com|github\.com)/\S+", re.I)
DATE_RANGE_RE = re.compile(
    r"((?:\d{1,2}[/.])?(?:19|20)\d{2})\s*[-–—]\s*((?:\d{1,2}[/.])?(?:19|20)\d{2}|present|current|today|היום|כיום|הווה)",
    re.I,
)
BULLET_RE = re.compile(r"^\s*[•\-*▪●◦·–]\s*")


def _section_of(line: str) -> str | None:
    key = re.sub(r"[:\-–|]+$", "", line.strip().lower()).strip()
    if len(key) > 40:
        return None
    for section, aliases in SECTION_ALIASES.items():
        if key in aliases:
            return section
    return None


def parse_resume_heuristic(text: str) -> ProfileData:
    lines = [ln.strip() for ln in text.split("\n")]
    contact = ContactInfo()
    if m := EMAIL_RE.search(text):
        contact.email = m.group(0)
    if m := PHONE_RE.search(text):
        contact.phone = m.group(0).strip()
    contact.links = list(dict.fromkeys(m.group(0).rstrip(".,") for m in LINK_RE.finditer(text)))

    sections: dict[str, list[str]] = {"header": []}
    current = "header"
    for ln in lines:
        if not ln:
            continue
        sec = _section_of(ln)
        if sec:
            current = sec
            sections.setdefault(sec, [])
            continue
        sections.setdefault(current, []).append(ln)

    contact.location = _find_location(sections["header"])
    header = [ln for ln in sections["header"] if not EMAIL_RE.search(ln) and not PHONE_RE.search(ln)]
    if header:
        contact.full_name = header[0][:80]
    headline = header[1][:120] if len(header) > 1 else ""

    profile = ProfileData(contact=contact, headline=headline)
    profile.summary = " ".join(sections.get("summary", []))
    profile.experience = _parse_experience(sections.get("experience", []))
    profile.education = _parse_education(sections.get("education", []))
    profile.skills = _split_list(sections.get("skills", []))
    profile.languages = [LanguageSkill(name=n.split("-")[0].split("(")[0].strip(), level=_level(n))
                         for n in _split_list(sections.get("languages", []))]
    return profile


def _find_location(header: list[str]) -> str:
    """The city in the contact line, e.g. "dana@x.com | 050-1234567 | Tel Aviv" or "Haifa, Israel".

    Only lines that carry contact details are read, and a part must start with a known place name, so a
    name like "ישראל ישראלי" is not mistaken for the country.
    """
    from app.services.search import ISRAEL_PLACES  # local import: search imports the LLM layer

    for ln in header[:8]:
        if not (EMAIL_RE.search(ln) or PHONE_RE.search(ln) or "|" in ln):
            continue
        for part in re.split(r"\s*[|•·;]\s*|\s+-\s+|\t", ln):
            part = part.strip(" ,")
            if not part or len(part) > 40 or EMAIL_RE.search(part) or PHONE_RE.search(part) or LINK_RE.search(part):
                continue
            key = normalize(part)
            places = set(ISRAEL_PLACES)
            if key in places or any(key.startswith(a + " ") and key[len(a) + 1:] in places for a in places):
                return part
    return ""


def _split_list(lines: list[str]) -> list[str]:
    items: list[str] = []
    for ln in lines:
        ln = BULLET_RE.sub("", ln)
        if ":" in ln and len(ln.split(":", 1)[0]) < 30:
            ln = ln.split(":", 1)[1]
        items += [p.strip() for p in re.split(r"[,;|•·]", ln) if p.strip()]
    return list(dict.fromkeys(items))


def _level(s: str) -> str:
    m = re.search(r"[-(]\s*([^)]+)\)?", s)
    return m.group(1).strip() if m else ""


def _parse_experience(lines: list[str]) -> list[Experience]:
    out: list[Experience] = []
    cur: Experience | None = None
    for ln in lines:
        m = DATE_RANGE_RE.search(ln)
        if m and not BULLET_RE.match(ln):
            cur = Experience(start=m.group(1), end=m.group(2))
            rest = (ln[: m.start()] + ln[m.end():]).strip(" ,|-–")
            parts = [p.strip() for p in re.split(r"\s[|,–-]\s|,|\|", rest) if p.strip()]
            if parts:
                cur.title = parts[0]
            if len(parts) > 1:
                cur.company = parts[1]
            out.append(cur)
        elif cur is None:
            cur = Experience(title=ln)
            out.append(cur)
        elif not cur.title:
            cur.title = ln
        elif not cur.company and not BULLET_RE.match(ln) and len(ln) < 60 and not cur.bullets:
            cur.company = ln
        else:
            cur.bullets.append(BULLET_RE.sub("", ln))
    return out


def _parse_education(lines: list[str]) -> list[Education]:
    out: list[Education] = []
    cur: Education | None = None
    for ln in lines:
        m = DATE_RANGE_RE.search(ln) or re.search(r"\b((?:19|20)\d{2})\b", ln)
        is_bullet = bool(BULLET_RE.match(ln))
        if cur is None or (m and not is_bullet):
            cur = Education()
            out.append(cur)
            if m:
                groups = m.groups()
                cur.start, cur.end = (groups[0], groups[1]) if len(groups) > 1 else ("", groups[0])
                ln = (ln[: m.start()] + ln[m.end():]).strip(" ,|-–")
            parts = [p.strip() for p in re.split(r",|\||\s[–-]\s", ln) if p.strip()]
            cur.degree = parts[0] if parts else ""
            cur.institution = parts[1] if len(parts) > 1 else ""
        elif not cur.institution and not is_bullet:
            cur.institution = ln
        else:
            cur.details = (cur.details + " " + BULLET_RE.sub("", ln)).strip()
    return out
