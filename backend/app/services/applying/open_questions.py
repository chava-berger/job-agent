"""Open-ended motivation / fit questions in application forms, answered by the AI per job.

"Why are you a good fit for this role?", "Why do you want to work at X?" and the like are written from the
profile and the job only, checked by the same grounding guardrails as resumes and letters (no numbers or
skills that aren't in the profile), and kept per application: they never go to the answer bank, because a
"why this company" answer must not be reused for another company. Personal details (salary, visa, notice
period, availability, ...) are never generated; they stay with the user.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from app.llm import LLM
from app.schemas import Keyword, ProfileData
from app.services.grounding import strip_ungrounded_sentences, violations
from app.services.textutil import detect_language, normalize, profile_text

P = lambda rx: re.compile(rx, re.I)  # noqa: E731

OPEN_RX = P(
    r"\bwhy\b|motivat|interest(ed|s)? (you|in)|excite|attract|draws? you|passion|"
    r"(good|great|right|strong) (fit|match|candidate)|\bfit for\b|suit(ed|able) for|qualif(y|ies|ied) you|"
    r"tell us (about yourself|why|what)|about yourself|what (would|will|can) you (bring|contribute)|"
    r"what makes you|describe (your|why)|למה|מדוע|מה מושך|מה מעניין|מה גורם|מה מביא|"
    r"(במה|איך|כיצד) (אתה|את) מתאימ|מה הופך אות|ספר(י)? (לנו )?על עצמך|ספר(י)? לנו|מה תתרום|מה תתרמי|מוטיבציה"
)
# Anything that asks for a personal fact or a commitment stays with the user, even if phrased with "why".
PERSONAL_RX = P(
    r"leav(e|ing)|left your|gap|fired|terminat|salary|compensation|pay\b|expected|expectation|notice|start date|when can you|availab|visa|sponsor|"
    r"authori[sz]ed|citizen|relocat|commut|years of|how many|gender|pronoun|age\b|birth|veteran|disabilit|"
    r"ethnic|race|address|phone|e-?mail|linkedin|github|website|reference|referr|how did you hear|"
    r"source|military|army|clearance|criminal|id number|passport|שכר|ציפיות|הודעה מוקדמת|זמינות|תאריך|"
    r"ויזה|אזרחות|רילוקיישן|מגורים|כתובת|גיל|מין|שירות צבאי|צבא|סיווג|ממליצ|איך שמעת|כמה שנ|תעודת זהות"
)
OPEN_KINDS = {"text", "textarea"}


def is_open_question(label: str, kind: str) -> bool:
    if kind not in OPEN_KINDS or not label.strip():
        return False
    return bool(OPEN_RX.search(label)) and not PERSONAL_RX.search(label)


class OpenAnswer(BaseModel):
    answer: str = Field(description="The answer text, first person, ready to paste into the form")


SYSTEM = """You answer open-ended questions in job application forms on behalf of the candidate.

Rules:
- Write in the first person, as the candidate, in the requested language.
- Use ONLY facts from the candidate profile. Never invent employers, projects, numbers, years, skills or tools.
- Connect the candidate's real experience to what the job description asks for. Mention the company only by
  what the job description says about it; do not claim knowledge of the company beyond that.
- Be specific and sincere, no clichés, no flattery. Plain text, no headings or bullet points.
- Length: 60-140 words for a textarea, one or two sentences (max 40 words) for a single-line field.
"""


def generate(question: str, kind: str, job_title: str, company: str, description: str,
             profile: ProfileData, keywords: list[Keyword], llm: LLM | None) -> tuple[str | None, list[str]]:
    """Return (answer, warnings). None when there is no AI, or nothing grounded survived."""
    if llm is None:
        return None, ["אין מפתח AI, לכן השאלה הפתוחה נשארה לך"]
    lang = detect_language(question)
    ptext = profile_text(profile)
    ptext_norm = normalize(ptext)
    job_ctx = f"{job_title} {company} {description}"  # facts quoted from the job itself are fine
    prompt = (
        f"Language: {'Hebrew' if lang == 'he' else 'English'}\nField type: {kind}\n"
        f"Question: {question}\n\nCompany: {company or '(not given)'}\nRole: {job_title or '(not given)'}\n\n"
        f"<job_description>\n{description[:6000]}\n</job_description>\n\n"
        f"<candidate_profile>\n{profile.model_dump_json(indent=1)}\n</candidate_profile>"
    )
    feedback = ""
    text = ""
    for _attempt in range(2):
        text = llm.structured(purpose="open_question", model=llm.writing_model, system=SYSTEM,
                              prompt=prompt + feedback, output=OpenAnswer, max_tokens=2000).answer.strip()
        problems = violations(text, ptext, keywords, ptext_norm, allowed_extra=job_ctx)
        if not problems and text:
            return text, []
        feedback = ("\n\nYour previous answer mentioned facts not in the profile (" + "; ".join(problems)
                    + "). Rewrite it using only profile facts.")
    cleaned, removed = strip_ungrounded_sentences(text, ptext, keywords, ptext_norm, allowed_extra=job_ctx)
    if not cleaned:
        return None, ["התשובה שנוצרה כללה פרטים שלא מופיעים בפרופיל, לכן השאלה נשארה לך"]
    return cleaned, [f"הוסרו {len(removed)} משפטים עם פרטים שלא מופיעים בפרופיל"] if removed else []
