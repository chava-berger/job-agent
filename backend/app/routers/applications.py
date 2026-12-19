from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.background import spawn
from app.config import get_settings
from app.db import SessionLocal, get_db
from app.deps import get_llm
from app.llm import build_llm
from app.llm import LLM
from app.models import AnswerBank, Application, Job
from app.schemas import (AnswerIn, AnswerOut, ApplicationCreate, ApplicationOut, ApproveRequest, QueueSummary,
                         StatusUpdate)
from app.services import applications as svc
from app.services.applying.fields import question_key
from app.services.scan import load_preferences

router = APIRouter(prefix="/api", tags=["applications"])

QUEUE_STATUSES = ("pending", "approved", "submitting", "unconfirmed", "needs_input", "tested", "manual", "failed")


def _out(a: Application) -> ApplicationOut:
    j = a.job
    return ApplicationOut(id=a.id, job_id=j.id, job_title=j.title, company=j.company, job_url=j.url, source=j.source,
                          score=j.score, pros=j.pros or [], cons=j.cons or [], status=a.status,
                          resume_doc_id=a.resume_doc_id, letter_doc_id=a.letter_doc_id, answers=a.answers or {},
                          ai_answers=a.ai_answers or {},
                          missing=a.missing or [], filled=a.filled or [], screenshots=a.screenshots or [],
                          mode=a.mode or "", error=a.error or "", history=a.history or [],
                          approved_at=a.approved_at, submitted_at=a.submitted_at, created_at=a.created_at)


def _get(db: Session, app_id: int) -> Application:
    a = db.get(Application, app_id)
    if a is None:
        raise HTTPException(404, "הבקשה לא נמצאה")
    return a


def _process_in_background() -> None:
    with SessionLocal() as db:
        svc.auto_apply(db, build_llm(db))  # no-op unless auto-apply is on
        svc.process_approved(db)


@router.get("/applications/summary", response_model=QueueSummary)
def summary(db: Session = Depends(get_db)):
    prefs = load_preferences(db)
    return QueueSummary(paused=prefs.applications_paused, daily_limit=prefs.daily_application_limit,
                        sent_today=svc.sent_today(db), mode=get_settings().submit_mode,
                        auto_apply=prefs.auto_apply)


@router.get("/applications", response_model=list[ApplicationOut])
def list_applications(view: Literal["all", "queue", "tracking"] = "all", db: Session = Depends(get_db)):
    q = select(Application).order_by(Application.id.desc())
    if view == "queue":
        q = q.where(Application.status.in_(QUEUE_STATUSES))
    elif view == "tracking":
        q = q.where(Application.status.not_in((*QUEUE_STATUSES, "declined")))
    return [_out(a) for a in db.scalars(q).all()]


@router.post("/applications", response_model=ApplicationOut, status_code=201)
def create_application(body: ApplicationCreate, db: Session = Depends(get_db), llm: LLM | None = Depends(get_llm)):
    job = db.get(Job, body.job_id)
    if job is None:
        raise HTTPException(404, "המשרה לא נמצאה")
    try:
        return _out(svc.enqueue(db, job, llm))
    except svc.ApplicationError as e:
        raise HTTPException(409, str(e)) from e


@router.get("/applications/{app_id}", response_model=ApplicationOut)
def get_application(app_id: int, db: Session = Depends(get_db)):
    return _out(_get(db, app_id))


@router.post("/applications/{app_id}/approve", response_model=ApplicationOut)
def approve(app_id: int, body: ApproveRequest, db: Session = Depends(get_db)):
    a = _get(db, app_id)
    try:
        svc.approve(db, a, body.answers, body.remember, confirm_resend=body.confirm_resend)
    except svc.ApplicationError as e:
        raise HTTPException(409, str(e)) from e
    spawn(_process_in_background, name="submissions")
    return _out(a)


@router.post("/applications/{app_id}/decline", response_model=ApplicationOut)
def decline(app_id: int, db: Session = Depends(get_db)):
    try:
        return _out(svc.decline(db, _get(db, app_id)))
    except svc.ApplicationError as e:
        raise HTTPException(409, str(e)) from e


@router.post("/applications/{app_id}/status", response_model=ApplicationOut)
def update_status(app_id: int, body: StatusUpdate, db: Session = Depends(get_db)):
    try:
        return _out(svc.set_status(db, _get(db, app_id), body.status, body.note))
    except svc.ApplicationError as e:
        raise HTTPException(409, str(e)) from e


@router.post("/applications/process", status_code=202)
def process():
    spawn(_process_in_background, name="submissions")
    return {"status": "started"}


@router.get("/applications/{app_id}/screenshots/{name}")
def screenshot(app_id: int, name: str, db: Session = Depends(get_db)):
    a = _get(db, app_id)
    if name not in (a.screenshots or []):
        raise HTTPException(404, "צילום המסך לא נמצא")
    path = svc.screenshots_dir() / name
    if not path.is_file():
        raise HTTPException(404, "צילום המסך לא נמצא")
    return FileResponse(path, media_type="image/png")


# ------------------------------------------------------------------ answer bank

@router.get("/answers", response_model=list[AnswerOut])
def list_answers(db: Session = Depends(get_db)):
    return [AnswerOut(id=r.id, question=r.question, answer=r.answer)
            for r in db.scalars(select(AnswerBank).order_by(AnswerBank.question)).all()]


@router.post("/answers", response_model=AnswerOut, status_code=201)
def upsert_answer(body: AnswerIn, db: Session = Depends(get_db)):
    svc.remember_answers(db, {body.question: body.answer})
    db.commit()
    row = db.scalars(select(AnswerBank).where(AnswerBank.key == question_key(body.question))).first()
    return AnswerOut(id=row.id, question=row.question, answer=row.answer)


@router.delete("/answers/{answer_id}", status_code=204)
def delete_answer(answer_id: int, db: Session = Depends(get_db)):
    row = db.get(AnswerBank, answer_id)
    if row is None:
        raise HTTPException(404, "התשובה לא נמצאה")
    db.delete(row)
    db.commit()
    return Response(status_code=204)
