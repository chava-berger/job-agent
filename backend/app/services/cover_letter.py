"""Cover letters in three tones, 150-200 words, grounded in the profile."""

import re

from pydantic import BaseModel

from app.llm import LLM
from app.schemas import Keyword, ProfileData
from app.services.grounding import strip_ungrounded_sentences, violations
from app.services.matching import keyword_in_profile
from app.services.textutil import normalize, profile_text

MIN_WORDS, MAX_WORDS = 150, 200

TONES = {
    "professional": "professional and polished: clear, courteous, measured",
    "friendly": "warm and friendly: personable and approachable, still respectful",
    "confident": "confident and direct: assertive about fit and value, never arrogant",
}


class CoverLetter(BaseModel):
    greeting: str
    paragraphs: list[str]
    closing: str


SYSTEM = """You write short cover letters for job applications.
Hard rules:
- Use ONLY facts from the candidate profile. Never invent skills, tools, numbers, employers, degrees or achievements.
- If the job asks for something the profile lacks, do not claim it; focus on what the profile does contain.
- Body (the paragraphs) must be 150-200 words in total, in 3 short paragraphs.
- Do not include the candidate's signature or contact details; they are added separately.
- Write in the requested language and tone. No placeholders like [Company]."""


def word_count(text: str) -> int:
    return len(re.findall(r"\S+", text))


def body_words(letter: CoverLetter) -> int:
    return sum(word_count(p) for p in letter.paragraphs)


def generate_cover_letter(profile: ProfileData, job_title: str, company: str, description: str,
                          keywords: list[Keyword], tone: str, lang: str,
                          llm: LLM | None) -> tuple[CoverLetter, list[str], str]:
    if llm is not None:
        letter, warnings = _llm_letter(profile, job_title, company, description, keywords, tone, lang, llm)
        method = "ai"
    else:
        letter, warnings = _template_letter(profile, job_title, company, keywords, tone, lang), [
            "נוצר במצב בסיסי (ללא בינה מלאכותית) מתבנית קבועה. כדאי לערוך לפני שליחה."]
        method = "heuristic"
    n = body_words(letter)
    if not MIN_WORDS <= n <= MAX_WORDS:
        warnings.append(f"אורך המכתב {n} מילים (היעד 150-200).")
    return letter, warnings, method


def _llm_letter(profile, job_title, company, description, keywords, tone, lang, llm):
    ptext = profile_text(profile)
    ptext_norm = normalize(ptext)
    job_ctx = f"{job_title} {company}"  # numbers/names from the job itself are allowed (e.g. "Python 3")
    base_prompt = (
        f"Language: {'Hebrew' if lang == 'he' else 'English'}\nTone: {TONES[tone]}\n"
        f"Company: {company or '(not given)'}\nRole: {job_title or '(not given)'}\n\n"
        f"<job_description>\n{description}\n</job_description>\n\n"
        f"<candidate_profile>\n{profile.model_dump_json(indent=1)}\n</candidate_profile>"
    )
    feedback = ""
    letter: CoverLetter | None = None
    for _attempt in range(2):
        letter = llm.structured(purpose=f"cover_letter_{tone}", model=llm.writing_model, system=SYSTEM,
                                prompt=base_prompt + feedback, output=CoverLetter, max_tokens=6000)
        body = " ".join(letter.paragraphs)
        problems = violations(body, ptext, keywords, ptext_norm, allowed_extra=job_ctx)
        n = body_words(letter)
        if not problems and MIN_WORDS <= n <= MAX_WORDS:
            return letter, []
        feedback = "\n\nYour previous draft had problems. Fix them:\n"
        if problems:
            feedback += "- It mentioned facts not in the profile (" + "; ".join(problems) + "). Remove them.\n"
        if not MIN_WORDS <= n <= MAX_WORDS:
            feedback += f"- Body was {n} words; it must be 150-200 words.\n"

    # last resort: drop the ungrounded sentences
    warnings: list[str] = []
    cleaned = []
    for p in letter.paragraphs:
        text, removed = strip_ungrounded_sentences(p, ptext, keywords, ptext_norm, allowed_extra=job_ctx)
        if removed:
            warnings.append(f"הוסרו {len(removed)} משפטים עם פרטים שלא מופיעים בפרופיל.")
        if text:
            cleaned.append(text)
    letter.paragraphs = cleaned
    return letter, warnings


# ------------------------------------------------------------------ offline template

def _template_letter(profile: ProfileData, job_title: str, company: str, keywords: list[Keyword],
                     tone: str, lang: str) -> CoverLetter:
    text_norm = normalize(profile_text(profile))
    matched = [k.term for k in keywords if keyword_in_profile(k.term, text_norm)][:5]
    latest = profile.experience[0] if profile.experience else None
    skills = ", ".join(matched or profile.skills[:5])
    role = job_title or ("התפקיד" if lang == "he" else "the role")
    org = company or ("החברה" if lang == "he" else "your company")
    summary = profile.summary.strip()
    bullets = [b for e in profile.experience[:2] for b in e.bullets[:2]]

    if lang == "he":
        greeting = "שלום רב,"
        opening = {
            "professional": f"ברצוני להגיש את מועמדותי לתפקיד {role} ב{org}.",
            "friendly": f"שמחתי מאוד לראות את המשרה של {role} ב{org}, וארצה להציג את עצמי.",
            "confident": f"אני מגיש/ה את מועמדותי לתפקיד {role} ב{org}, ומשוכנע/ת שאוכל לתרום מהיום הראשון.",
        }[tone]
        p1 = opening + (f" {summary}" if summary else "")
        p2 = (f"בתפקידי האחרון כ{latest.title} ב{latest.company} " if latest else "בניסיון שלי ") + \
             (f"צברתי ניסיון ב{skills}. " if skills else "") + \
             " ".join(f"{b.rstrip('.')}." for b in bullets)
        p3 = {
            "professional": "אשמח להזדמנות לשוחח ולהרחיב על הניסיון שלי ועל האופן שבו אוכל לתרום לצוות. תודה על הזמן והתשומת לב.",
            "friendly": "אשמח מאוד להיפגש ולספר עוד, ולשמוע על הצוות ועל האתגרים שלכם. תודה רבה על תשומת הלב!",
            "confident": "אשמח לקבוע שיחה ולהראות כיצד הניסיון שלי מתאים בדיוק לצרכים שלכם. תודה על הזמן.",
        }[tone]
        closing = "בברכה,"
    else:
        greeting = "Dear Hiring Team,"
        opening = {
            "professional": f"I am writing to apply for the {role} position at {org}.",
            "friendly": f"I was excited to see the {role} opening at {org} and would love to introduce myself.",
            "confident": f"I am applying for the {role} position at {org}, and I am confident I can contribute from day one.",
        }[tone]
        p1 = opening + (f" {summary}" if summary else "")
        p2 = (f"In my most recent role as {latest.title} at {latest.company}, " if latest else "In my experience, ") + \
             (f"I worked with {skills}. " if skills else "") + \
             " ".join(f"{b.rstrip('.')}." for b in bullets)
        p3 = {
            "professional": "I would welcome the opportunity to discuss how my experience can support your team. Thank you for your time and consideration.",
            "friendly": "I would really enjoy the chance to talk, learn more about your team, and share more about my work. Thank you so much for your consideration!",
            "confident": "I would like to schedule a conversation to show how my background matches what you need. Thank you for your time.",
        }[tone]
        closing = "Sincerely,"
    # Grow the middle paragraph with more real facts from the profile until the body reaches the target length.
    extra = [b for e in profile.experience for b in e.bullets if b not in bullets]
    if profile.education:
        ed = profile.education[0]
        extra.append((f"בנוסף, למדתי {ed.degree}" + (f" ב{ed.institution}" if ed.institution else ""))
                     if lang == "he" else
                     f"I also hold a {ed.degree}" + (f" from {ed.institution}" if ed.institution else ""))
    if profile.languages:
        langs = ", ".join(x.name for x in profile.languages)
        extra.append(f"שפות: {langs}" if lang == "he" else f"Languages: {langs}")
    paragraphs = [p1.strip(), p2.strip(), p3]
    for item in extra:
        if sum(word_count(p) for p in paragraphs) >= MIN_WORDS:
            break
        candidate = f"{paragraphs[1]} {item.rstrip('.')}."
        if sum(word_count(p) for p in [paragraphs[0], candidate, p3]) > MAX_WORDS:
            break
        paragraphs[1] = candidate
    return CoverLetter(greeting=greeting, paragraphs=paragraphs, closing=closing)
