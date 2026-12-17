from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_llm, require_profile
from app.llm import LLM
from app.models import Document, Job, MatchReport
from app.routers.serializers import document_out
from app.schemas import (CoverLetterRequest, DocumentOut, JobIn, JobOut, JobStatusUpdate, MatchReportOut,
                         TailorRequest)
from app.services.documents import create_cover_letter, create_resume
from app.services.keywords import extract_keywords
from app.services.matching import score_match
from app.services.textutil import detect_language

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


@router.post("/{job_id}/resume", response_model=DocumentOut, status_code=201)
def tailored_resume(job_id: int, body: TailorRequest, db: Session = Depends(get_db),
                    llm: LLM | None = Depends(get_llm)):
    job = _get_job(db, job_id)
    p, profile = require_profile(db)
    return document_out(create_resume(db, job, p, profile, body.language, llm))


@router.post("/{job_id}/cover-letter", response_model=DocumentOut, status_code=201)
def cover_letter(job_id: int, body: CoverLetterRequest, db: Session = Depends(get_db),
                 llm: LLM | None = Depends(get_llm)):
    job = _get_job(db, job_id)
    p, profile = require_profile(db)
    return document_out(create_cover_letter(db, job, p, profile, body.tone, body.language, llm))


@router.get("/{job_id}/documents", response_model=list[DocumentOut])
def job_documents(job_id: int, db: Session = Depends(get_db)):
    _get_job(db, job_id)
    docs = db.scalars(select(Document).where(Document.job_id == job_id).order_by(Document.id.desc())).all()
    return [document_out(d) for d in docs]


@router.patch("/{job_id}/status", response_model=JobOut)
def set_status(job_id: int, body: JobStatusUpdate, db: Session = Depends(get_db)):
    job = _get_job(db, job_id)
    job.status = body.status
    db.commit()
    return _job_out(job)
