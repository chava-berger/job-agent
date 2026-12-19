import logging

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.background import spawn
from app.db import SessionLocal, get_db
from app.llm import build_llm
from app.models import Application, Document, Job, JobSource, Notification, Preferences, ScanRun
from app.schemas import BoardJob, NotificationOut, ScanRunOut, SearchPreferences, SourceIn, SourceOut
from app.services import connectors
from app.services.connectors import CONNECTORS, ConnectorError, check_identifier, normalize_identifier
from app.services.applications import after_scan
from app.services.discovery import mark_removed
from app.services.notify import send_daily_digest
from app.services.scan import ScanInProgress, _scan_lock, load_preferences, run_scan

router = APIRouter(prefix="/api", tags=["search"])
log = logging.getLogger(__name__)


# ------------------------------------------------------------------ preferences

@router.get("/preferences", response_model=SearchPreferences)
def get_preferences(db: Session = Depends(get_db)):
    return load_preferences(db)


@router.put("/preferences", response_model=SearchPreferences)
def put_preferences(body: SearchPreferences, db: Session = Depends(get_db)):
    row = db.get(Preferences, 1) or Preferences(id=1)
    row.data = body.model_dump()
    db.add(row)
    db.commit()
    return body


# ------------------------------------------------------------------ sources

def _normalized(body: SourceIn) -> tuple[str, str]:
    ident, token = normalize_identifier(body.kind, body.identifier, body.token)
    try:
        check_identifier(ident, token)
    except ConnectorError as e:
        raise HTTPException(422, str(e)) from e
    return ident, token


def _source_out(s: JobSource) -> SourceOut:
    return SourceOut(id=s.id, kind=s.kind, name=s.name, identifier=s.identifier, token=s.token, enabled=s.enabled,
                     origin=s.origin or "manual", last_scan_at=s.last_scan_at, last_error=s.last_error or "")


def _get_source(db: Session, source_id: int) -> JobSource:
    s = db.get(JobSource, source_id)
    if s is None:
        raise HTTPException(404, "המקור לא נמצא")
    return s


@router.get("/sources", response_model=list[SourceOut])
def list_sources(db: Session = Depends(get_db)):
    return [_source_out(s) for s in db.scalars(select(JobSource).order_by(JobSource.id)).all()]


@router.post("/sources", response_model=SourceOut, status_code=201)
def add_source(body: SourceIn, db: Session = Depends(get_db)):
    ident, token = _normalized(body)
    s = JobSource(**{**body.model_dump(), "identifier": ident, "token": token})
    db.add(s)
    db.commit()
    return _source_out(s)


@router.put("/sources/{source_id}", response_model=SourceOut)
def update_source(source_id: int, body: SourceIn, db: Session = Depends(get_db)):
    s = _get_source(db, source_id)
    ident, token = _normalized(body)
    for k, v in {**body.model_dump(), "identifier": ident, "token": token}.items():
        setattr(s, k, v)
    db.commit()
    return _source_out(s)


@router.delete("/sources/{source_id}", status_code=204)
def delete_source(source_id: int, db: Session = Depends(get_db)):
    src = _get_source(db, source_id)
    mark_removed(db, src)  # so automatic discovery does not add it back
    db.delete(src)
    db.commit()
    return Response(status_code=204)


@router.post("/sources/{source_id}/test")
def test_source(source_id: int, db: Session = Depends(get_db)):
    s = _get_source(db, source_id)
    try:
        jobs = CONNECTORS[s.kind].fetch(s.identifier, s.token, s.name, connectors.http_get_json)
    except ConnectorError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # noqa: BLE001
        log.exception("testing source %s failed", s.id)
        raise HTTPException(400, f"שגיאה לא צפויה: {e.__class__.__name__}: {e}") from e
    return {"count": len(jobs), "sample": [j.title for j in jobs[:5]]}


# ------------------------------------------------------------------ scans

def _run_out(r: ScanRun) -> ScanRunOut:
    return ScanRunOut(id=r.id, trigger=r.trigger, started_at=r.started_at, finished_at=r.finished_at,
                      stats=r.stats or {}, errors=r.errors or [])


def _background_scan(discover_now: bool = False) -> None:
    with SessionLocal() as db:
        try:
            llm = build_llm(db)
            run = run_scan(db, llm, trigger="manual", force_web_discovery=discover_now)
            after_scan(db, run, llm)
        except ScanInProgress:
            pass


@router.post("/scan", status_code=202)
def start_scan(discover_now: bool = False):
    """discover_now: run the web search for new boards even if it ran in the last DISCOVERY_WEB_MIN_HOURS."""
    if _scan_lock.locked():
        raise HTTPException(409, "סריקה כבר רצה כרגע")
    spawn(_background_scan, discover_now, name="scan")
    return {"status": "started"}


@router.get("/scan/runs", response_model=list[ScanRunOut])
def scan_runs(limit: int = Query(10, ge=1, le=50), db: Session = Depends(get_db)):
    runs = db.scalars(select(ScanRun).order_by(ScanRun.id.desc()).limit(limit)).all()
    return [_run_out(r) for r in runs]


# ------------------------------------------------------------------ board

@router.post("/board/reset")
def reset_board(db: Session = Depends(get_db)):
    """Delete all jobs, applications, documents and scan history. Sources, profile and answer bank stay.

    Holds the scan, submission and auto-apply locks while it runs, so none of them can start halfway through
    (checking `locked()` first and resetting after left a window where a scan could begin in between).
    """
    from app.services.applications import _auto_lock, _submit_lock
    from app.services.applications import reset_board as do_reset
    busy = {_scan_lock: "סריקה רצה כרגע. נסו שוב כשתסתיים.",
            _submit_lock: "יש הגשה שרצה כרגע. נסו שוב בעוד דקה.",
            _auto_lock: "ההגשה האוטומטית מכינה מסמכים כרגע. נסו שוב בעוד דקה."}
    held = []
    try:
        for lock, message in busy.items():
            if not lock.acquire(blocking=False):
                raise HTTPException(409, message)
            held.append(lock)
        return do_reset(db)
    finally:
        for lock in held:
            lock.release()


@router.get("/board", response_model=list[BoardJob])
def board(status: Literal["new", "interested", "not_relevant", "all"] = "new", show_hidden: bool = False,
          db: Session = Depends(get_db)):
    prefs = load_preferences(db)
    q = select(Job).where(Job.source != "manual")
    if status != "all":
        q = q.where(Job.status == status)
    jobs = db.scalars(q).all()
    if not show_hidden:
        jobs = [j for j in jobs if not j.filtered_out and (j.score is None or j.score >= prefs.min_score)]
    jobs.sort(key=lambda j: (j.score is None, -(j.score or 0), -(j.id)))
    doc_ids: dict[int, list[int]] = {}
    app_status: dict[int, str] = {}
    if jobs:
        for a in db.scalars(select(Application).where(Application.job_id.in_([j.id for j in jobs]))).all():
            app_status[a.job_id] = a.status
        for d in db.scalars(select(Document).where(Document.job_id.in_([j.id for j in jobs]))).all():
            doc_ids.setdefault(d.job_id, []).append(d.id)
        from app.services.applications import sent_before
        for j in jobs:
            if j.id not in app_status and sent_before(db, j):
                app_status[j.id] = "sent_before"
    return [BoardJob(id=j.id, title=j.title, company=j.company, url=j.url, location=j.location,
                     work_mode=j.work_mode, employment_type=j.employment_type, source=j.source,
                     posted_at=j.posted_at, created_at=j.created_at, status=j.status, score=j.score,
                     pros=j.pros or [], cons=j.cons or [], score_method=j.score_method,
                     filtered_out=j.filtered_out, document_ids=doc_ids.get(j.id, []),
                     application_status=app_status.get(j.id, "")) for j in jobs[:300]]


# ------------------------------------------------------------------ digest

@router.post("/digest", response_model=NotificationOut)
def digest_now(db: Session = Depends(get_db)):
    n = send_daily_digest(db, force=True)
    return NotificationOut.model_validate(n, from_attributes=True)


@router.get("/notifications", response_model=list[NotificationOut])
def notifications(db: Session = Depends(get_db)):
    rows = db.scalars(select(Notification).order_by(Notification.id.desc()).limit(20)).all()
    return [NotificationOut.model_validate(n, from_attributes=True) for n in rows]
