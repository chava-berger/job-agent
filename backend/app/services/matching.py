"""Match score between the profile and a job: 0-100, matched/missing keywords, skills gap."""

from dataclasses import dataclass, field

from app.schemas import Keyword, ProfileData
from app.services.textutil import normalize, profile_text, term_in_text

WEIGHTS = {"required": 2, "preferred": 1}

SYNONYMS = {
    "postgres": ["postgresql"], "postgresql": ["postgres"], "js": ["javascript"], "javascript": ["js"],
    "k8s": ["kubernetes"], "kubernetes": ["k8s"], "golang": ["go"], "node": ["node.js", "nodejs"],
    "node.js": ["nodejs", "node"], "excel": ["אקסל"], "אקסל": ["excel"], "english": ["אנגלית"],
    "אנגלית": ["english"], "hebrew": ["עברית"], "עברית": ["hebrew"], "priority": ["פריוריטי"],
    "פריוריטי": ["priority"], "ci/cd": ["cicd", "ci cd"],
}


@dataclass
class MatchResult:
    score: int
    matched: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    skills_gap: list[str] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)


def keyword_in_profile(term: str, text_norm: str) -> bool:
    if term_in_text(term, text_norm):
        return True
    return any(term_in_text(s, text_norm) for s in SYNONYMS.get(normalize(term), []))


def score_match(profile: ProfileData, keywords: list[Keyword], lang: str = "he") -> MatchResult:
    text_norm = normalize(profile_text(profile))
    if not keywords:
        msg = ("לא זוהו מילות מפתח בתיאור המשרה." if lang == "he"
               else "No keywords were found in the job description.")
        return MatchResult(score=0, suggestions=[msg])

    total = matched_w = 0
    res = MatchResult(score=0)
    for kw in keywords:
        w = WEIGHTS.get(kw.importance, 1)
        total += w
        if keyword_in_profile(kw.term, text_norm):
            matched_w += w
            res.matched.append(kw.term)
        else:
            res.missing.append(kw.term)
            if kw.importance == "required":
                res.skills_gap.append(kw.term)
    res.score = round(100 * matched_w / total) if total else 0
    res.suggestions = _suggestions(profile, res, lang)
    return res


def _suggestions(profile: ProfileData, res: MatchResult, lang: str) -> list[str]:
    he = lang == "he"
    out: list[str] = []
    if res.missing:
        sample = ", ".join(res.missing[:6])
        out.append(
            f"אם יש ניסיון אמיתי עם: {sample}, כדאי להוסיף אותו לפרופיל כדי שייכלל במסמכים. אם אין, לא מוסיפים."
            if he else
            f"If you genuinely have experience with: {sample}, add it to your profile so it can be used. If not, leave it out."
        )
    if res.skills_gap:
        out.append(
            f"דרישות חובה שלא מופיעות בפרופיל: {', '.join(res.skills_gap[:6])}. כדאי להתייחס אליהן רק אם יש ידע רלוונטי."
            if he else
            f"Required items missing from your profile: {', '.join(res.skills_gap[:6])}."
        )
    if not profile.summary:
        out.append("אין תקציר בפרופיל. תקציר של 2-3 שורות משפר את ההתאמה." if he
                   else "Your profile has no summary. A 2-3 line summary improves matching.")
    if any(not e.bullets for e in profile.experience):
        out.append("יש תפקידים בלי תיאור הישגים. בולטים קצרים עם תוצאות מדידות עוזרים." if he
                   else "Some roles have no bullets. Short, measurable bullets help.")
    if res.score >= 75:
        out.append("התאמה גבוהה. שווה להגיש." if he else "Strong match. Worth applying.")
    return out
