"""Create tailored resume / cover letter documents for a job (used by the API and by scans)."""

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.llm import LLM
from app.models import Document, Job, MatchReport, Profile
from app.schemas import Keyword, ProfileData
from app.services.cover_letter import generate_cover_letter
from app.services.keywords import extract_keywords
from app.services.tailoring import tailor_resume
from app.services.translate import translate_profile


def job_keywords(db: Session, job: Job, profile: ProfileData, llm: LLM | None) -> tuple[list[Keyword], str]:
    """Reuse keywords from the latest match report, so the job is analysed once."""
    latest = db.scalars(select(MatchReport).where(MatchReport.job_id == job.id)
                        .order_by(MatchReport.id.desc())).first()
    if latest and latest.report.get("keywords"):
        return [Keyword.model_validate(k) for k in latest.report["keywords"]], latest.method
    return extract_keywords(job.description, profile.skills, llm)


def profile_in(lang: str, profile_lang: str, profile: ProfileData,
               llm: LLM | None) -> tuple[ProfileData, str, list[str]]:
    if lang == profile_lang:
        return profile, lang, []
    if llm is None:
        return profile, profile_lang, ["השפה המבוקשת שונה משפת הפרופיל ואין מפתח AI לתרגום, "
                                       "לכן המסמך נוצר בשפת הפרופיל."]
    translated, warnings = translate_profile(profile, lang, llm)
    return translated, lang, warnings


def create_resume(db: Session, job: Job, p: Profile, profile: ProfileData, lang: str | None,
                  llm: LLM | None) -> Document:
    source, lang, warnings = profile_in(lang or job.language, p.language, profile, llm)
    keywords, _ = job_keywords(db, job, profile, llm)
    tailored, w2, method = tailor_resume(source, job.title, job.description, keywords, lang, llm)
    title = f"קו\"ח: {job.title or 'משרה'}" if lang == "he" else f"Resume: {job.title or 'job'}"
    if job.company:
        title += f" @ {job.company}"
    doc = Document(job_id=job.id, kind="resume", language=lang, title=title, content=tailored.model_dump(),
                   warnings=warnings + w2, method=method)
    db.add(doc)
    db.commit()
    return doc


def create_cover_letter(db: Session, job: Job, p: Profile, profile: ProfileData, tone: str, lang: str | None,
                        llm: LLM | None) -> Document:
    source, lang, warnings = profile_in(lang or job.language, p.language, profile, llm)
    keywords, _ = job_keywords(db, job, profile, llm)
    letter, w2, method = generate_cover_letter(source, job.title, job.company, job.description, keywords,
                                               tone, lang, llm)
    content = {
        **letter.model_dump(),
        "signature": source.contact.full_name,
        "contact_line": [x for x in [source.contact.email, source.contact.phone] if x],
        "date": date.today().strftime("%d/%m/%Y"),
        "company": job.company,
        "job_title": job.title,
    }
    title = (f"מכתב מקדים: {job.title or 'משרה'}" if lang == "he" else f"Cover letter: {job.title or 'job'}")
    doc = Document(job_id=job.id, kind="cover_letter", language=lang, tone=tone, title=title,
                   content=content, warnings=warnings + w2, method=method)
    db.add(doc)
    db.commit()
    return doc
