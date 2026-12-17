from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_llm, require_profile
from app.llm import LLM
from app.models import Document, Job, MatchReport
from app.routers.serializers import document_out
from app.schemas import (CoverLetterRequest, DocumentOut, JobIn, JobOut, Keyword, MatchReportOut, ProfileData,
                         TailorRequest)
from app.services.cover_letter import generate_cover_letter
from app.services.keywords import extract_keywords
from app.services.matching import score_match
from app.services.tailoring import tailor_resume
from app.services.textutil import detect_language
from app.services.translate import translate_profile

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


def _job_out(j: Job) -> JobOut:
    return JobOut(id=j.id, title=j.title, company=j.company, url=j.url, language=j.language, created_at=j.created_at)


def _get_job(db: Session, job_id: int) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "המשרה לא נמצאה")
    return job


@router.post("", response_model=JobOut, status_code=201)
def create_job(body: JobIn, db: Session = Depends(get_db)):
    job = Job(title=body.title.strip(), company=body.company.strip(), url=body.url.strip(),
              description=body.description.strip(), language=detect_language(body.description))
    db.add(job)
    db.commit()
    return _job_out(job)


@router.get("", response_model=list[JobOut])
def list_jobs(db: Session = Depends(get_db)):
    return [_job_out(j) for j in db.scalars(select(Job).order_by(Job.id.desc())).all()]


@router.get("/{job_id}", response_model=JobOut)
def get_job(job_id: int, db: Session = Depends(get_db)):
    return _job_out(_get_job(db, job_id))


def _keywords(db: Session, job: Job, profile: ProfileData, llm: LLM | None) -> tuple[list[Keyword], str]:
    """Reuse keywords from the latest match report, so the job is analysed once."""
    latest = db.scalars(select(MatchReport).where(MatchReport.job_id == job.id)
                        .order_by(MatchReport.id.desc())).first()
    if latest and latest.report.get("keywords"):
        return [Keyword.model_validate(k) for k in latest.report["keywords"]], latest.method
    return extract_keywords(job.description, profile.skills, llm)


@router.post("/{job_id}/match", response_model=MatchReportOut)
def match(job_id: int, db: Session = Depends(get_db), llm: LLM | None = Depends(get_llm)):
    job = _get_job(db, job_id)
    _, profile = require_profile(db)
    keywords, method = extract_keywords(job.description, profile.skills, llm)
    res = score_match(profile, keywords, job.language)
    report = MatchReport(job_id=job.id, score=res.score, method=method, report={
        "keywords": [k.model_dump() for k in keywords], "matched": res.matched, "missing": res.missing,
        "skills_gap": res.skills_gap, "suggestions": res.suggestions})
    db.add(report)
    db.commit()
    return MatchReportOut(job_id=job.id, score=res.score, matched_keywords=res.matched,
                          missing_keywords=res.missing, skills_gap=res.skills_gap,
                          suggestions=res.suggestions, method=method)


def _profile_in(lang: str, profile_lang: str, profile: ProfileData, llm: LLM | None) -> tuple[ProfileData, str, list[str]]:
    if lang == profile_lang:
        return profile, lang, []
    if llm is None:
        return profile, profile_lang, ["השפה המבוקשת שונה משפת הפרופיל ואין חיבור ל-Claude לתרגום, "
                                       "לכן המסמך נוצר בשפת הפרופיל."]
    translated, warnings = translate_profile(profile, lang, llm)
    return translated, lang, warnings


@router.post("/{job_id}/resume", response_model=DocumentOut, status_code=201)
def tailored_resume(job_id: int, body: TailorRequest, db: Session = Depends(get_db),
                    llm: LLM | None = Depends(get_llm)):
    job = _get_job(db, job_id)
    p, profile = require_profile(db)
    lang = body.language or job.language
    source, lang, warnings = _profile_in(lang, p.language, profile, llm)
    keywords, _ = _keywords(db, job, profile, llm)
    tailored, w2, method = tailor_resume(source, job.title, job.description, keywords, lang, llm)
    title = f"קו\"ח: {job.title or 'משרה'}" if lang == "he" else f"Resume: {job.title or 'job'}"
    if job.company:
        title += f" @ {job.company}"
    doc = Document(job_id=job.id, kind="resume", language=lang, title=title, content=tailored.model_dump(),
                   warnings=warnings + w2, method=method)
    db.add(doc)
    db.commit()
    return document_out(doc)


@router.post("/{job_id}/cover-letter", response_model=DocumentOut, status_code=201)
def cover_letter(job_id: int, body: CoverLetterRequest, db: Session = Depends(get_db),
                 llm: LLM | None = Depends(get_llm)):
    job = _get_job(db, job_id)
    p, profile = require_profile(db)
    lang = body.language or job.language
    source, lang, warnings = _profile_in(lang, p.language, profile, llm)
    keywords, _ = _keywords(db, job, profile, llm)
    letter, w2, method = generate_cover_letter(source, job.title, job.company, job.description, keywords,
                                               body.tone, lang, llm)
    content = {
        **letter.model_dump(),
        "signature": source.contact.full_name,
        "contact_line": [x for x in [source.contact.email, source.contact.phone] if x],
        "date": date.today().strftime("%d/%m/%Y"),
        "company": job.company,
        "job_title": job.title,
    }
    title = (f"מכתב מקדים: {job.title or 'משרה'}" if lang == "he" else f"Cover letter: {job.title or 'job'}")
    doc = Document(job_id=job.id, kind="cover_letter", language=lang, tone=body.tone, title=title,
                   content=content, warnings=warnings + w2, method=method)
    db.add(doc)
    db.commit()
    return document_out(doc)


@router.get("/{job_id}/documents", response_model=list[DocumentOut])
def job_documents(job_id: int, db: Session = Depends(get_db)):
    _get_job(db, job_id)
    docs = db.scalars(select(Document).where(Document.job_id == job_id).order_by(Document.id.desc())).all()
    return [document_out(d) for d in docs]
