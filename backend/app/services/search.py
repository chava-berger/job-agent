"""Hard filters from the search preferences, then a 0-100 score with reasons for and against."""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from app.llm import LLM
from app.models import Job
from app.schemas import ProfileData, SearchPreferences
from app.services.keywords import extract_keywords_heuristic
from app.services.matching import score_match
from app.services.textutil import normalize, term_in_text

CITY_ALIASES = [
    ["tel aviv", "tel-aviv", "תל אביב", "תל-אביב", "tlv"], ["jerusalem", "ירושלים"], ["haifa", "חיפה"],
    ["herzliya", "herzelia", "הרצליה"], ["petah tikva", "petach tikva", "petah tikva", "פתח תקווה", "פתח תקוה"],
    ["ramat gan", "רמת גן"], ["bnei brak", "bnei-brak", "בני ברק"], ["beit shemesh", "בית שמש"],
    ["modiin", "modi'in", "מודיעין"], ["rehovot", "רחובות"], ["netanya", "נתניה"], ["raanana", "ra'anana", "רעננה"],
    ["beer sheva", "be'er sheva", "beersheba", "באר שבע"], ["holon", "חולון"], ["rishon lezion", "ראשון לציון"],
    ["kfar saba", "כפר סבא"], ["hod hasharon", "הוד השרון"], ["yokneam", "יקנעם"], ["caesarea", "קיסריה"],
    ["lod", "לוד"], ["airport city", "איירפורט סיטי"], ["ashdod", "אשדוד"], ["ashkelon", "אשקלון"],
    ["yavne", "יבנה"], ["or yehuda", "אור יהודה"], ["rosh haayin", "rosh ha'ayin", "ראש העין"],
    ["kiryat gat", "קרית גת", "קריית גת"], ["nazareth", "נצרת"], ["karmiel", "כרמיאל"], ["eilat", "אילת"],
    ["givatayim", "גבעתיים"], ["bat yam", "בת ים"], ["kfar yona", "כפר יונה"], ["migdal haemek", "מגדל העמק"],
    ["israel", "ישראל", "il"],
]
# "il" is left out: as a word it is also the Illinois abbreviation ("Chicago, IL").
ISRAEL_PLACES = [a for group in CITY_ALIASES for a in group if a != "il"]
ISRAEL_REASON = "המשרה לא בישראל"
OLD_ISRAEL_REASONS = ("לא בישראל ולא בחברה ישראלית",)  # earlier wording, still stored on old jobs


def in_israel(location: str | None) -> bool:
    loc = normalize(location or "")
    return bool(loc) and any(term_in_text(a, loc) for a in ISRAEL_PLACES)
LABELS = {"remote": "מהבית", "hybrid": "היברידי", "onsite": "מהמשרד", "full_time": "משרה מלאה",
          "part_time": "משרה חלקית", "contract": "פרילנס/חוזה", "internship": "סטודנט/התמחות", "temporary": "זמנית",
          "entry": "ללא ניסיון", "junior": "ג'וניור", "mid": "ביניים", "senior": "בכיר", "lead": "ראש צוות",
          "manager": "ניהול"}


def _aliases(place: str) -> list[str]:
    p = normalize(place)
    for group in CITY_ALIASES:
        if any(normalize(a) == p or normalize(a) in p for a in group):
            return group
    return [place]


def _company_in(company: str, names: list[str]) -> bool:
    c = normalize(company)
    return any(normalize(n) and (normalize(n) == c or normalize(n) in c) for n in names)


def role_matches(title: str, roles: list[str]) -> str | None:
    t = normalize(title)
    for role in roles:
        words = [w for w in normalize(role).split() if len(w) > 1]
        if words and (term_in_text(role, t) or all(term_in_text(w, t) for w in words)):
            return role
    return None


def hard_filter(job: Job, prefs: SearchPreferences, salary_currency: str | None = None) -> str:
    """Return the reason the job is excluded, or "" if it passes."""
    if prefs.israel_only and not in_israel(job.location):
        return ISRAEL_REASON
    if prefs.exclude_companies and _company_in(job.company, prefs.exclude_companies):
        return "חברה ברשימת החסימה"
    if prefs.include_companies and not _company_in(job.company, prefs.include_companies):
        return "החברה לא ברשימת החברות המועדפות"
    title_n = normalize(job.title)
    for kw in prefs.exclude_keywords:
        if term_in_text(kw, title_n):
            return f"הכותרת מכילה \"{kw}\""
    if prefs.roles and not role_matches(job.title, prefs.roles):
        return "התפקיד לא תואם לתפקידים שהוגדרו"
    if prefs.work_modes and job.work_mode and job.work_mode not in prefs.work_modes:
        return f"אופן עבודה: {LABELS.get(job.work_mode, job.work_mode)}"
    remote_ok = job.work_mode == "remote" and (not prefs.work_modes or "remote" in prefs.work_modes)
    if prefs.locations and job.location and not remote_ok:
        loc = normalize(job.location)
        if not any(term_in_text(a, loc) for place in prefs.locations for a in _aliases(place)):
            return f"מיקום: {job.location}"
    if prefs.employment_types and job.employment_type and job.employment_type not in prefs.employment_types:
        return f"סוג משרה: {LABELS.get(job.employment_type, job.employment_type)}"
    if prefs.seniority and job.seniority and job.seniority not in prefs.seniority:
        return f"רמת ניסיון: {LABELS.get(job.seniority, job.seniority)}"
    top = job.salary_max or job.salary_min
    if prefs.min_salary and top and (salary_currency in (None, "", "ILS")) and top < prefs.min_salary:
        return f"שכר מקסימלי {top:,} נמוך מהמינימום"
    return ""


# ------------------------------------------------------------------ scoring

class JobScore(BaseModel):
    score: int = Field(description="0-100 fit of this candidate for this job")
    pros: list[str] = Field(description="2-4 short reasons for, in Hebrew")
    cons: list[str] = Field(description="0-4 short reasons against, in Hebrew")


SYSTEM = """You assess how well a candidate fits a job, for a personal job-search assistant.
Score 0-100: 80+ strong fit worth applying, 60-79 reasonable, 40-59 stretch, below 40 poor fit.
Judge from the candidate's real experience and skills only; missing required skills and seniority gaps lower the score.
Write pros and cons in Hebrew, short (under 12 words each), concrete (name the skill or requirement)."""


def score_heuristic(job: Job, profile: ProfileData, prefs: SearchPreferences) -> tuple[int, list[str], list[str]]:
    keywords = extract_keywords_heuristic(job.description or job.title, profile.skills)
    m = score_match(profile, keywords, "he")
    role = role_matches(job.title, prefs.roles) if prefs.roles else None
    title_score = 100 if role else (50 if not prefs.roles else 0)
    if not keywords:
        score = title_score
    else:
        score = round(0.7 * m.score + 0.3 * title_score)
    pros, cons = [], []
    if role:
        pros.append(f"הכותרת תואמת: {role}")
    if m.matched:
        pros.append("כישורים תואמים: " + ", ".join(m.matched[:5]))
    if job.work_mode and (not prefs.work_modes or job.work_mode in prefs.work_modes):
        pros.append(f"אופן עבודה: {LABELS.get(job.work_mode, job.work_mode)}")
    if m.skills_gap:
        cons.append("דרישות שלא בפרופיל: " + ", ".join(m.skills_gap[:5]))
    elif m.missing:
        cons.append("חסר (יתרון): " + ", ".join(m.missing[:5]))
    if job.seniority in ("senior", "lead", "manager") and len(profile.experience) <= 1:
        cons.append(f"המשרה ברמת {LABELS[job.seniority]}")
    return max(0, min(100, score)), pros, cons


def score_with_ai(job: Job, profile: ProfileData, prefs: SearchPreferences, llm: LLM) -> tuple[int, list[str], list[str]]:
    roles = "; ".join(f"{e.title} @ {e.company} ({e.start}-{e.end})" for e in profile.experience)
    prompt = (
        f"<candidate>\nHeadline: {profile.headline}\nSummary: {profile.summary}\nRoles: {roles}\n"
        f"Skills: {', '.join(profile.skills)}\nEducation: {'; '.join(e.degree for e in profile.education)}\n"
        f"Wanted roles: {', '.join(prefs.roles)}\n</candidate>\n\n"
        f"<job title=\"{job.title}\" company=\"{job.company}\" location=\"{job.location}\">\n"
        f"{(job.description or '')[:6000]}\n</job>"
    )
    r = llm.structured(purpose="job_score", model=llm.scoring_model, system=SYSTEM, prompt=prompt,
                       output=JobScore, max_tokens=2000)
    clean = lambda xs: [re.sub(r"\s+", " ", x).strip() for x in xs if x and x.strip()][:4]  # noqa: E731
    return max(0, min(100, int(r.score))), clean(r.pros), clean(r.cons)
