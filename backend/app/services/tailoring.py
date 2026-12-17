"""Tailor the resume to a job: reorder and rephrase, never add facts."""

from pydantic import BaseModel, Field

from app.llm import LLM
from app.schemas import Keyword, ProfileData
from app.services.grounding import violations
from app.services.matching import keyword_in_profile
from app.services.textutil import normalize, profile_text


class TailoredRole(BaseModel):
    index: int = Field(description="0-based index of the role in the input experience list")
    bullets: list[str]


class TailoredResumeLLM(BaseModel):
    headline: str
    summary: str
    experience: list[TailoredRole]
    skills: list[str] = Field(description="Skills from the profile only, most relevant to the job first")


SYSTEM = """You tailor a resume to a specific job description for an ATS-friendly resume.
Hard rules (violations make the resume unusable):
- Use ONLY facts present in the profile. Never add skills, tools, numbers, employers, titles, dates or achievements.
- You may rephrase, reorder, shorten and merge existing bullets, and mirror the job's wording ONLY where the
  profile already states that same fact.
- skills: choose from the profile's skills list only; put the ones the job asks for first.
- headline: a short professional title built from the profile's own titles.
- summary: 2-3 sentences, based only on the profile.
- Write in the requested output language. Keep bullets concise (max ~25 words), starting with an action verb."""


def tailor_resume(profile: ProfileData, job_title: str, description: str, keywords: list[Keyword],
                  lang: str, llm: LLM | None) -> tuple[ProfileData, list[str], str]:
    if llm is not None:
        return (*_tailor_llm(profile, job_title, description, keywords, lang, llm), "ai")
    return (*_tailor_heuristic(profile, keywords), "heuristic")


def _tailor_heuristic(profile: ProfileData, keywords: list[Keyword]) -> tuple[ProfileData, list[str]]:
    terms = [k.term for k in keywords]

    def hits(text: str) -> int:
        n = normalize(text)
        return sum(keyword_in_profile(t, n) for t in terms)

    out = profile.model_copy(deep=True)
    for role in out.experience:
        role.bullets = sorted(role.bullets, key=lambda b: -hits(b))
    out.skills = sorted(out.skills, key=lambda s: -hits(s))
    warnings = ["נוצר במצב בסיסי (ללא בינה מלאכותית): סדר הבולטים והכישורים הותאם למשרה, הניסוח לא שונה."]
    return out, warnings


def _tailor_llm(profile, job_title, description, keywords, lang, llm) -> tuple[ProfileData, list[str]]:
    lang_name = "Hebrew" if lang == "he" else "English"
    roles = "\n".join(
        f"[{i}] {r.title} @ {r.company} ({r.start}-{r.end})\n" + "\n".join(f"  - {b}" for b in r.bullets)
        for i, r in enumerate(profile.experience)
    )
    prompt = (
        f"Output language: {lang_name}\n\n"
        f"<job title=\"{job_title}\">\n{description}\n</job>\n\n"
        f"<ats_keywords>{', '.join(k.term for k in keywords)}</ats_keywords>\n\n"
        f"<profile>\nHeadline: {profile.headline}\nSummary: {profile.summary}\n"
        f"Skills: {', '.join(profile.skills)}\n\nExperience:\n{roles}\n</profile>"
    )
    result = llm.structured(purpose="tailor_resume", model=llm.writing_model, system=SYSTEM, prompt=prompt,
                            output=TailoredResumeLLM, max_tokens=12000)
    return assemble_tailored(profile, result, keywords)


def assemble_tailored(profile: ProfileData, result: TailoredResumeLLM,
                      keywords: list[Keyword]) -> tuple[ProfileData, list[str]]:
    """Build the final resume from the profile; take only grounded text from the model."""
    warnings: list[str] = []
    ptext = profile_text(profile)
    ptext_norm = normalize(ptext)
    out = profile.model_copy(deep=True)

    # summary / headline
    if result.summary.strip():
        if v := violations(result.summary, ptext, keywords, ptext_norm):
            warnings.append("התקציר המותאם נדחה (" + "; ".join(v) + "), נשאר התקציר המקורי.")
        else:
            out.summary = result.summary.strip()
    if result.headline.strip() and not violations(result.headline, ptext, keywords, ptext_norm):
        out.headline = result.headline.strip()

    # bullets, role by role; titles/companies/dates always come from the profile
    by_index = {r.index: r for r in result.experience}
    for i, role in enumerate(out.experience):
        tailored = by_index.get(i)
        if not tailored or not tailored.bullets:
            continue
        source = " ".join([role.title, role.company, role.start, role.end, *role.bullets])
        new_bullets: list[str] = []
        for b in tailored.bullets[: max(len(role.bullets) + 1, 1)]:
            if v := violations(b, source, keywords, ptext_norm):
                warnings.append(f"בולט הוסר בתפקיד \"{role.title}\" ({'; '.join(v)}).")
            elif b.strip():
                new_bullets.append(b.strip())
        if new_bullets:
            role.bullets = new_bullets

    # skills: only from the profile, model's order first
    profile_skills = {normalize(s): s for s in profile.skills}
    ordered: list[str] = []
    for s in result.skills:
        key = normalize(s)
        if key in profile_skills and profile_skills[key] not in ordered:
            ordered.append(profile_skills[key])
        elif key not in profile_skills:
            warnings.append(f"כישור \"{s}\" לא נמצא בפרופיל ולא נוסף.")
    ordered += [s for s in profile.skills if s not in ordered]
    out.skills = ordered
    return out, warnings
