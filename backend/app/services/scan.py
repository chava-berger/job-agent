"""Scan all enabled sources: fetch, dedupe, filter, score, and optionally prepare documents."""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.llm import LLM, LLMError
from app.models import Application, Job, JobSource, Preferences, Profile, ScanRun
from app.schemas import ProfileData, SearchPreferences
from app.services import connectors
from app.services.connectors import CONNECTORS, ConnectorError, Fetch, RawJob
from app.services.discovery import run_discovery
from app.services.documents import create_cover_letter, create_resume
from app.services.company_catalog import CATALOG
from app.services.search import ISRAEL_REASON, hard_filter, in_israel, score_heuristic, score_with_ai
from app.services.textutil import detect_language, normalize

log = logging.getLogger(__name__)
_scan_lock = threading.Lock()


class ScanInProgress(RuntimeError):
    pass


def load_preferences(db: Session) -> SearchPreferences:
    row = db.get(Preferences, 1)
    return SearchPreferences.model_validate(row.data) if row else SearchPreferences()


def israeli_sources(db: Session) -> set[int]:
    """Sources that count as Israeli companies: in the built-in catalog of Israeli companies, or with at least
    one job located in Israel (an Israeli office). Their jobs abroad or "Remote" are kept."""
    catalog = {normalize(e["name"]) for e in CATALOG}
    out = {s.id for s in db.scalars(select(JobSource)).all()
           if s.origin == "catalog" or normalize(s.name) in catalog}
    for sid, loc in db.execute(select(Job.source_id, Job.location).where(Job.source_id.is_not(None))).all():
        if sid not in out and in_israel(loc):
            out.add(sid)
    return out


def refilter_israel(db: Session, prefs: SearchPreferences, israeli: set[int], skip: set[int] = frozenset()) -> int:
    """Apply (or lift) the Israel-only rule to jobs already on the board. Jobs with an application are left."""
    applied = select(Application.job_id)
    jobs = db.scalars(select(Job).where(Job.source_id.is_not(None), Job.id.not_in(applied),
                                        func.coalesce(Job.filtered_out, "").in_(("", ISRAEL_REASON)))).all()
    changed = 0
    for job in jobs:
        if job.id in skip:
            continue
        fails = prefs.israel_only and job.source_id not in israeli and not in_israel(job.location)
        new = ISRAEL_REASON if fails else ""
        if (job.filtered_out or "") != new:
            job.filtered_out = new
            changed += 1
    db.commit()
    return changed


def dedupe_key(company: str, title: str, location: str) -> str:
    return "|".join(normalize(x) for x in (company, title, location))[:512]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def run_scan(db: Session, llm: LLM | None, trigger: str = "manual", get: Fetch | None = None,
             force_web_discovery: bool = False, discovery_kw: dict | None = None) -> ScanRun:
    if not _scan_lock.acquire(blocking=False):
        raise ScanInProgress("סריקה כבר רצה כרגע")
    try:
        run = ScanRun(trigger=trigger)
        db.add(run)
        db.commit()
        try:
            return _run(db, run, llm, get or connectors.http_get_json,
                        {"force": force_web_discovery, **(discovery_kw or {})})
        except Exception as e:  # noqa: BLE001 - never leave a run "in progress" forever
            log.exception("scan %s crashed", run.id)
            db.rollback()
            run.errors = [*(run.errors or []), f"הסריקה נכשלה: {e.__class__.__name__}: {e}"]
            run.finished_at = _now()
            db.commit()
            return run
    finally:
        _scan_lock.release()


def _run(db: Session, run: ScanRun, llm: LLM | None, get: Fetch, discovery_kw: dict) -> ScanRun:
    settings = get_settings()
    prefs = load_preferences(db)
    p = db.get(Profile, 1)
    profile = ProfileData.model_validate(p.data) if p else None
    run.stats = {"phase": "discover"}
    db.commit()
    try:
        discovery = run_discovery(db, prefs, profile.headline if profile else "", get, **discovery_kw)
    except Exception as e:  # noqa: BLE001 - discovery problems must not block scanning known sources
        log.exception("discovery failed")
        db.rollback()
        discovery = {"error": f"{e.__class__.__name__}: {e}"}

    def progress(phase: str) -> None:  # live progress for the board while a long scan runs
        run.stats = {**stats, "phase": phase, "per_source": list(stats["per_source"])}
        db.commit()

    stats: dict = {"discovery": discovery, "sources": 0, "fetched": 0, "new": 0, "duplicates": 0, "filtered": 0, "scored": 0,
                   "ai_scored": 0, "documents": 0, "visible": 0, "low_score": 0, "per_source": []}
    errors: list[str] = []
    web = discovery.get("web") or {}
    if web.get("error"):
        errors.append(f"חיפוש מקורות ברשת נכשל: {web['error']}")
    cat = discovery.get("catalog") or {}
    if cat.get("errors") and not cat.get("found"):
        errors.append(f"גילוי מהקטלוג: {cat['errors']} בדיקות נכשלו בשגיאת רשת מול Greenhouse/Lever. "
                      "בדקו חיבור לאינטרנט, וננסה שוב בסריקה הבאה.")
    if discovery.get("error"):
        errors.append(f"גילוי מקורות נכשל: {discovery['error']}")
    new_jobs: list[tuple[Job, RawJob]] = []
    seen_keys: set[str] = set()

    sources = db.scalars(select(JobSource).where(JobSource.enabled.is_(True))).all()
    stats["sources_total"] = len(sources)
    progress("fetch")
    if not sources:
        errors.append("אין מקורות פעילים. הפעילו גילוי אוטומטי או הוסיפו מקור בעמוד 'העדפות ומקורות'.")
    for src in sources:
        stats["sources"] += 1
        detail = {"name": src.name, "kind": src.kind, "fetched": 0, "new": 0, "duplicates": 0, "error": ""}
        stats["per_source"].append(detail)
        connector = CONNECTORS.get(src.kind)
        try:
            if connector is None:
                raise ConnectorError(f"סוג מקור לא מוכר: {src.kind}")
            raws = connector.fetch(src.identifier, src.token, src.name, get)
            src.last_error = ""
        except Exception as e:  # noqa: BLE001 - one broken source must not stop the others
            msg = str(e) if isinstance(e, ConnectorError) else f"שגיאה לא צפויה: {e.__class__.__name__}: {e}"
            if not isinstance(e, ConnectorError):
                log.exception("source %s (%s %s) failed", src.name, src.kind, src.identifier)
            src.last_error = msg
            detail["error"] = msg
            errors.append(f"{src.name}: {msg}")
            raws = []
        log.info("source %s (%s %s): fetched %d", src.name, src.kind, src.identifier, len(raws))
        src.last_scan_at = _now()
        stats["fetched"] += len(raws)
        detail["fetched"] = len(raws)
        if not raws and not detail["error"]:
            errors.append(f"{src.name}: המקור החזיר 0 משרות. בדקו שהמזהה נכון ושיש לחברה משרות פתוחות.")
        for raw in raws:
            if not raw.title:
                continue
            key = dedupe_key(raw.company, raw.title, raw.location)
            existing = db.scalars(select(Job).where(Job.dedupe_key == key)).first()
            if existing is not None or key in seen_keys:
                stats["duplicates"] += 1
                detail["duplicates"] += 1
                if existing is not None:
                    existing.last_seen_at = _now()
                continue
            seen_keys.add(key)
            job = Job(title=raw.title, company=raw.company, url=raw.url, description=raw.description or raw.title,
                      language=detect_language(f"{raw.title}\n{raw.description}"), source=src.kind,
                      source_id=src.id, external_id=raw.external_id, dedupe_key=key, location=raw.location,
                      work_mode=raw.work_mode, employment_type=raw.employment_type, seniority=raw.seniority,
                      department=raw.department, salary_min=raw.salary_min, salary_max=raw.salary_max,
                      posted_at=raw.posted_at, last_seen_at=_now(), status="new")
            db.add(job)
            new_jobs.append((job, raw))
            detail["new"] += 1
        db.commit()
        progress("fetch")
    stats["new"] = len(new_jobs)
    progress("score")

    israeli = israeli_sources(db)
    stats["israel_refiltered"] = refilter_israel(db, prefs, israeli, skip={j.id for j, _ in new_jobs})
    passed: list[Job] = []
    for job, raw in new_jobs:
        reason = hard_filter(job, prefs, raw.extra.get("salary_currency"), israeli_company=job.source_id in israeli)
        if reason:
            job.filtered_out = reason
            stats["filtered"] += 1
        else:
            passed.append(job)
    if profile is None:
        errors.append("אין פרופיל, לכן המשרות לא קיבלו ציון. העלו קו\"ח.")
    else:
        for job in passed:
            job.score, job.pros, job.cons = score_heuristic(job, profile, prefs)
            job.score_method = "heuristic"
            stats["scored"] += 1
        if llm is not None:
            best = sorted(passed, key=lambda j: -(j.score or 0))[: settings.max_ai_scores_per_scan]
            for job in best:
                try:
                    job.score, job.pros, job.cons = score_with_ai(job, profile, prefs, llm)
                    job.score_method = "ai"
                    stats["ai_scored"] += 1
                except LLMError as e:
                    errors.append(f"ציון AI נכשל עבור {job.title}: {e}")
                    break  # same failure would repeat for every job (bad key, quota)
    for job in passed:
        if job.score is not None and job.score < prefs.min_score:
            stats["low_score"] += 1
        else:
            stats["visible"] += 1
    db.commit()

    if profile is not None and p is not None and prefs.auto_documents_min_score is not None:
        eligible = sorted((j for j in passed if (j.score or 0) >= prefs.auto_documents_min_score),
                          key=lambda j: -(j.score or 0))[: settings.max_auto_documents_per_scan]
        for job in eligible:
            try:
                create_resume(db, job, p, profile, None, llm)
                create_cover_letter(db, job, p, profile, prefs.auto_documents_tone, None, llm)
                stats["documents"] += 2
            except LLMError as e:
                errors.append(f"הכנת מסמכים נכשלה עבור {job.title}: {e}")
                break

    run.stats = stats
    run.errors = errors
    run.finished_at = _now()
    db.commit()
    log.info("scan %s finished: %s", run.id, stats)
    return run
