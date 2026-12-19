"""Application lifecycle: queue -> approval -> submission (Playwright) -> tracking.

By default nothing is submitted without an explicit approval of that specific application. With the
opt-in `auto_apply` preference, found jobs are queued and approved automatically (`auto_apply`). Either
way the daily limit, the global pause and SUBMIT_MODE are checked again right before each submission,
and forms with unanswered required questions or a CAPTCHA stop as needs_input / manual for the user.
"""

from __future__ import annotations

import logging
import re
import threading
from datetime import datetime, time, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, object_session

from app.config import get_settings
from app.llm import LLM, build_llm
from app.models import AnswerBank, Application, Document, Job, MatchReport, Notification, Profile, ScanRun, SentHistory
from app.schemas import ProfileData
from app.services import export
from app.services.applying import browser
from app.services.applying import open_questions
from app.services.applying.browser import friendly
from app.services.applying.fields import FillContext, question_key
from app.services.documents import create_cover_letter, create_resume, job_keywords
from app.services.scan import load_preferences
from app.services.search import in_israel
from app.services.textutil import normalize

log = logging.getLogger(__name__)
_submit_lock = threading.Lock()
_auto_lock = threading.Lock()  # a scan's auto-apply and the 15-minute job must not enqueue the same job twice
SENT_STATUSES = ("sent", "viewed", "interview", "rejected", "offer", "withdrawn")
# may have been sent: kept out of every automatic retry, and remembered across a full reset like a real send
MAYBE_SENT = (*SENT_STATUSES, "unconfirmed")
UNCONFIRMED_NOTE = "לחצנו על שליחה אבל לא זוהה אישור. ייתכן שהטופס נשלח."
AUTO_NOTE = "אושר אוטומטית"


class ApplicationError(RuntimeError):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def log_event(app: Application, status: str, note: str = "") -> None:
    app.status = status
    app.history = [*(app.history or []), {"at": _now().isoformat(), "status": status, "note": note}]


def data_dir() -> Path:
    return Path(get_settings().data_dir)


def screenshots_dir() -> Path:
    return data_dir() / "screenshots"


# ------------------------------------------------------------------ queue

def enqueue(db: Session, job: Job, llm: LLM | None, mark_interested: bool = True) -> Application:
    existing = db.scalars(select(Application).where(Application.job_id == job.id)).first()
    if existing is not None:
        return existing
    p = db.get(Profile, 1)
    if p is None:
        raise ApplicationError("אין פרופיל. העלו קו\"ח קודם.")
    profile = ProfileData.model_validate(p.data)
    prefs = load_preferences(db)
    docs = db.scalars(select(Document).where(Document.job_id == job.id).order_by(Document.id.desc())).all()
    resume = next((d for d in docs if d.kind == "resume"), None) or create_resume(db, job, p, profile, None, llm)
    letter = next((d for d in docs if d.kind == "cover_letter"), None) or \
        create_cover_letter(db, job, p, profile, prefs.auto_documents_tone, None, llm)
    app = Application(job_id=job.id, resume_doc_id=resume.id, letter_doc_id=letter.id, answers={}, missing=[],
                      filled=[], screenshots=[], history=[])
    log_event(app, "pending", "נוסף לתור האישור")
    if mark_interested:  # a manual "apply" moves the job to "interested"; auto-apply leaves the board as is
        job.status = "interested"
    db.add(app)
    try:
        db.commit()
    except IntegrityError:  # another thread queued this job meanwhile
        db.rollback()
        existing = db.scalars(select(Application).where(Application.job_id == job.id)).first()
        if existing is None:
            raise
        return existing
    return app


def _today_start() -> datetime:
    tz = ZoneInfo(get_settings().timezone)
    return datetime.combine(datetime.now(tz).date(), time.min, tzinfo=tz).astimezone(timezone.utc)


def sent_today(db: Session) -> int:
    """Applications the app itself sent today (live mode, including "may have been sent").

    One rule for the current table and for the history kept across a full reset: applications the user
    marked as submitted by hand don't use up the app's daily limit.
    """
    live = db.scalar(select(func.count()).select_from(Application)
                     .where(Application.submitted_at >= _today_start(), Application.mode == "live")) or 0
    history = db.scalar(select(func.count()).select_from(SentHistory)
                        .where(SentHistory.submitted_at >= _today_start(),
                               func.coalesce(SentHistory.mode, "") != "manual")) or 0
    return live + history


def sent_before(db: Session, job: Job) -> bool:
    """True if this job got a real application before the last full reset."""
    conds = [SentHistory.dedupe_key == job.dedupe_key] if job.dedupe_key else []
    if job.url:
        conds.append(SentHistory.url == job.url)
    if not conds:
        return False
    from sqlalchemy import or_
    return db.scalar(select(func.count()).select_from(SentHistory).where(or_(*conds))) > 0


def role_key(company: str, title: str) -> str:
    """Company + title without the location: one role posted in several cities is still one role."""
    return f"{normalize(company or '')}|{normalize(title or '')}"


def same_role_applied(db: Session, job: Job) -> bool:
    """True if another job for the same company + title was already handled, or was sent before the last reset.

    For a job with no application yet, any other application counts (declined too: the user already decided
    about this role). For a job that has its own application (an approved or tested one about to be sent),
    only another one that is sent, may have been sent, or is about to be sent counts, so that of two
    duplicates exactly one goes out.
    """
    key = role_key(job.company, job.title)
    q = (select(Job.id, Job.company, Job.title).join(Application, Application.job_id == Job.id)
         .where(Job.id != job.id))
    has_own = db.scalar(select(func.count()).select_from(Application).where(Application.job_id == job.id))
    if has_own:
        q = q.where(Application.status.in_((*MAYBE_SENT, "approved", "submitting")))
    rows = db.execute(q).all()
    if any(role_key(c, t) == key for _, c, t in rows):
        return True
    hist = db.execute(select(SentHistory.company, SentHistory.title)).all()
    return any(role_key(c, t) == key for c, t in hist)


def approved_today(db: Session) -> int:
    """Applications approved today in any mode (dry_run included), whatever happened to them after."""
    return db.scalar(select(func.count()).select_from(Application)
                     .where(Application.approved_at >= _today_start())) or 0


def remember_answers(db: Session, answers: dict[str, str]) -> None:
    for q, a in answers.items():
        key = question_key(q)
        if not key or not a.strip() or open_questions.is_open_question(q, "textarea"):
            continue  # motivation answers are company-specific: never reuse them
        row = db.scalars(select(AnswerBank).where(AnswerBank.key == key)).first()
        if row is None:
            db.add(AnswerBank(key=key, question=q.strip(), answer=a.strip()))
        else:
            row.answer = a.strip()


def approve(db: Session, app: Application, answers: dict[str, str], remember: bool,
            confirm_resend: bool = False) -> Application:
    if app.status == "unconfirmed" and not confirm_resend:
        raise ApplicationError("ייתכן שהבקשה כבר נשלחה (לחצנו על שליחה ולא זוהה אישור). בדקו את צילום המסך. "
                               "אם בטוח שלא נשלחה, בחרו 'לא נשלח, לשלוח שוב'.")
    if app.status not in ("pending", "needs_input", "tested", "failed", "manual", "unconfirmed"):
        raise ApplicationError("אפשר לאשר רק בקשה שממתינה לאישור")
    clean = {q: a for q, a in answers.items() if a and a.strip()}
    app.answers = {**(app.answers or {}), **clean}
    if remember:
        remember_answers(db, clean)
    resend = app.status == "unconfirmed"
    if resend:  # the user checked: it was not sent, so it doesn't count toward today's limit either
        app.submitted_at = None
        app.submit_clicked_at = None
        db.flush()
    prefs = load_preferences(db)
    if get_settings().submit_mode == "live" and sent_today(db) >= prefs.daily_application_limit:
        db.rollback()
        raise ApplicationError(f"הגעתם למגבלת ההגשות היומית ({prefs.daily_application_limit}).")
    app.approved_at = _now()
    app.missing = []
    app.error = ""
    log_event(app, "approved", "אושר לשליחה חוזרת (המשתמש אישר שלא נשלח)" if resend else "אושר להגשה")
    db.commit()
    return app


def decline(db: Session, app: Application) -> Application:
    if app.status in ("sent", "viewed", "interview", "rejected", "offer", "submitting"):
        raise ApplicationError("הבקשה כבר נשלחה")
    log_event(app, "declined", "נדחה בתור האישור")
    app.job.status = "not_relevant"
    db.commit()
    return app


def auto_apply(db: Session, llm: LLM | None) -> dict:
    """Queue and approve found jobs when auto-apply is on.

    Eligible: jobs from scans that passed the hard filters, not marked "not relevant", never queued before,
    and (optionally) with score >= auto_apply_min_score. Best scores first. In live mode, applications that
    were only tested in dry_run are approved again first, so switching SUBMIT_MODE to live sends them. Only as many as today's
    remaining capacity are prepared, so documents aren't generated for jobs that can't be sent yet;
    the rest are picked up on later runs.
    """
    if not _auto_lock.acquire(blocking=False):
        return {"approved": 0, "remaining": 0, "error": "", "skipped": "already running"}
    try:
        return _auto_apply(db, llm)
    finally:
        _auto_lock.release()


def auto_eligible(job: Job, prefs) -> bool:
    """Auto-submission only goes to jobs that pass the filters and, with israel_only, are located in Israel."""
    if job is None or job.status == "not_relevant" or (job.filtered_out or ""):
        return False
    if prefs.israel_only and not in_israel(job.location):
        return False
    if (db := object_session(job)) is not None and (sent_before(db, job) or same_role_applied(db, job)):
        return False
    return prefs.auto_apply_min_score is None or (job.score or 0) >= prefs.auto_apply_min_score


def _auto_apply(db: Session, llm: LLM | None) -> dict:
    prefs = load_preferences(db)
    stats = {"approved": 0, "remaining": 0, "error": ""}
    if not prefs.auto_apply or prefs.applications_paused:
        return stats
    if db.get(Profile, 1) is None:
        stats["error"] = "אין פרופיל"
        return stats
    live = get_settings().submit_mode == "live"
    waiting = db.scalar(select(func.count()).select_from(Application)
                        .where(Application.status.in_(("approved", "submitting")))) or 0
    if live:
        used = sent_today(db) + waiting
    else:
        # In dry_run nothing is "sent"; count today's approvals so the 15-minute job doesn't keep preparing
        # documents (LLM calls) for more and more jobs. These test runs don't use up live capacity.
        used = max(approved_today(db), waiting)
    capacity = max(0, prefs.daily_application_limit - used)

    # After switching to live: forms that were only tested in dry_run go first. Their documents are ready.
    tested = []
    if live:
        tested = [a for a in db.scalars(select(Application).where(Application.status == "tested")).all()
                  if auto_eligible(a.job, prefs)]
        tested.sort(key=lambda a: (-(a.job.score or 0), a.id))
    for app in tested:
        if stats["approved"] >= capacity:
            break
        if same_role_applied(db, app.job):  # its twin in another city was just approved
            continue
        app.approved_at = _now()
        app.error = ""
        log_event(app, "approved", f"{AUTO_NOTE} להגשה אמיתית (נבדק קודם במצב בדיקה)")
        db.commit()
        stats["approved"] += 1
    capacity -= stats["approved"]

    queued = select(Application.job_id)
    q = select(Job).where(Job.source != "manual", func.coalesce(Job.filtered_out, "") == "", Job.status != "not_relevant",
                          Job.id.not_in(queued))
    jobs = [j for j in db.scalars(q).all() if auto_eligible(j, prefs)]
    jobs.sort(key=lambda j: (-(j.score or 0), j.id))
    roles: set[str] = set()
    unique = []
    for j in jobs:  # the same role in several cities: only the best-scored one
        if (k := role_key(j.company, j.title)) not in roles:
            roles.add(k)
            unique.append(j)
    jobs = unique
    new_approved = 0
    for job in jobs[:max(0, capacity)]:
        try:
            app = enqueue(db, job, llm, mark_interested=False)
        except Exception as e:  # noqa: BLE001 - LLM/profile problems: stop, retry on the next run
            log.warning("auto-apply: preparing %s failed: %s", job.id, e)
            stats["error"] = f"הכנת מסמכים ל-{job.title} נכשלה: {e}"
            db.rollback()
            break
        if app.status != "pending":
            continue
        app.approved_at = _now()
        log_event(app, "approved", f"{AUTO_NOTE} (הגשה אוטומטית)")
        db.commit()
        stats["approved"] += 1
        new_approved += 1
    stats["remaining"] = max(0, len(jobs) - new_approved) + max(0, len(tested) - (stats["approved"] - new_approved))
    log.info("auto-apply: %s", stats)
    return stats


def after_scan(db: Session, run, llm: LLM | None) -> None:
    """Auto-apply step that follows every scan (manual or scheduled); submission happens right after."""
    try:
        res = auto_apply(db, llm)
    except Exception as e:  # noqa: BLE001 - never fail the scan because of this step
        log.exception("auto-apply failed")
        db.rollback()
        res = {"approved": 0, "remaining": 0, "error": f"{e.__class__.__name__}: {e}"}
    if load_preferences(db).auto_apply:
        run.stats = {**(run.stats or {}), "auto_apply": res}
        if res["error"]:
            run.errors = [*(run.errors or []), f"הגשה אוטומטית: {res['error']}"]
        db.commit()
    if res["approved"]:
        process_approved(db)


# ------------------------------------------------------------------ submission

def process_approved(db: Session) -> list[int]:
    """Submit every approved application, respecting pause and the daily limit. Returns processed ids."""
    if not _submit_lock.acquire(blocking=False):
        return []
    try:
        done = []
        while True:
            prefs = load_preferences(db)
            if prefs.applications_paused:
                break
            live = get_settings().submit_mode == "live"
            if live and sent_today(db) >= prefs.daily_application_limit:
                break
            app = db.scalars(select(Application).where(Application.status == "approved")
                             .order_by(Application.approved_at)).first()
            if app is None:
                break
            auto = any(AUTO_NOTE in (h.get("note") or "") for h in (app.history or []))
            if auto and not auto_eligible(app.job, prefs):  # filtered since it was auto-approved
                log_event(app, "declined", "בוטל: המשרה לא עומדת יותר בסינון (למשל לא בישראל)")
                db.commit()
                continue
            submit(db, app)
            done.append(app.id)
        return done
    finally:
        _submit_lock.release()


def _export_files(db: Session, app: Application, name: str) -> tuple[str, str | None, str]:
    folder = data_dir() / "applications" / str(app.id)
    folder.mkdir(parents=True, exist_ok=True)
    base = re.sub(r"[^\w\- ]+", "", name).strip() or "Candidate"

    def write(doc: Document, label: str) -> str:
        html = export.resume_html(doc.content, doc.language) if doc.kind == "resume" \
            else export.cover_letter_html(doc.content, doc.language)
        try:
            path = folder / f"{base} - {label}.pdf"
            path.write_bytes(export.html_to_pdf(html))
        except (OSError, ImportError):  # no pango: fall back to Word
            path = folder / f"{base} - {label}.docx"
            data = export.resume_docx(doc.content, doc.language) if doc.kind == "resume" \
                else export.cover_letter_docx(doc.content, doc.language)
            path.write_bytes(data)
        return str(path)

    resume = db.get(Document, app.resume_doc_id) if app.resume_doc_id else None
    letter = db.get(Document, app.letter_doc_id) if app.letter_doc_id else None
    if resume is None:
        raise ApplicationError("חסר קו\"ח לבקשה")
    letter_text = ""
    letter_path = None
    if letter is not None:
        c = letter.content
        letter_text = "\n\n".join([c.get("greeting", ""), *c.get("paragraphs", []),
                                   f"{c.get('closing', '')}\n{c.get('signature', '')}"]).strip()
        letter_path = write(letter, "Cover Letter" if letter.language == "en" else "מכתב מקדים")
    return write(resume, "Resume" if resume.language == "en" else "קורות חיים"), letter_path, letter_text


def submit(db: Session, app: Application) -> Application:
    s = get_settings()
    live = s.submit_mode == "live"
    log_event(app, "submitting", "מילוי הטופס" + ("" if live else " (בדיקה בלבד, בלי שליחה)"))
    app.submit_clicked_at = None
    db.commit()

    def before_submit() -> None:  # persisted before the click, so a crash right after it is never re-sent
        app.submit_clicked_at = _now()
        db.commit()

    job = app.job
    try:
        p = db.get(Profile, 1)
        profile = ProfileData.model_validate(p.data)
        resume_path, letter_path, letter_text = _export_files(db, app, profile.contact.full_name)
        bank = {r.key: r.answer for r in db.scalars(select(AnswerBank)).all()}
        own = {question_key(q): a for q, a in (app.answers or {}).items()}
        ctx = FillContext(profile=profile, answers={**bank, **own}, resume_path=resume_path, letter_path=letter_path,
                          letter_text=letter_text, app_answer_keys=set(own),
                          open_answer=_open_answerer(db, app, profile))
        if not job.url:
            raise ApplicationError("למשרה אין קישור להגשה")
        result = browser.run_form(job.url, job.source, ctx, screenshots_dir(), f"app{app.id}-{int(_now().timestamp())}",
                                  live=live, headless=s.playwright_headless,
                                  executable_path=s.playwright_executable_path, timeout_s=s.submit_timeout_seconds,
                                  before_submit=before_submit if live else None)
    except ApplicationError as e:
        app.error = str(e)
        log_event(app, "failed", str(e))
        db.commit()
        return app
    except Exception as e:  # browser not installed, etc. Never leave an application stuck in "submitting".
        log.exception("submission crashed")
        app.error = friendly_error(e)
        if app.submit_clicked_at is not None:
            _mark_unconfirmed(app, app.error)
        else:
            log_event(app, "failed", app.error)
        db.commit()
        return app

    app.mode = "live" if live else "dry_run"
    app.filled = result.filled
    app.screenshots = [*(app.screenshots or []), *result.screenshots]
    app.missing = result.missing
    app.error = result.error
    if result.status == "failed" and app.submit_clicked_at is not None:
        result.status = "unconfirmed"
    if result.status == "sent":
        app.submitted_at = _now()
        log_event(app, "sent", "נשלח")
    elif result.status == "unconfirmed":
        _mark_unconfirmed(app, result.error)
    elif result.status == "dry_run_ok":
        log_event(app, "tested", "הטופס מולא בהצלחה במצב בדיקה ולא נשלח")
    elif result.status == "needs_input":
        log_event(app, "needs_input", "שאלות בלי תשובה: " + "; ".join(result.missing))
    elif result.status == "manual":
        log_event(app, "manual", result.error)
    else:
        log_event(app, "failed", result.error)
    db.commit()
    return app


def friendly_error(e: Exception) -> str:
    return friendly(f"{e.__class__.__name__}: {e}")


def _mark_unconfirmed(app: Application, error: str) -> None:
    """Counted like a send (daily limit, never auto-retried) until the user says otherwise."""
    app.submitted_at = app.submit_clicked_at or _now()
    app.mode = "live"
    app.error = error or UNCONFIRMED_NOTE
    log_event(app, "unconfirmed", UNCONFIRMED_NOTE)


def _open_answerer(db: Session, app: Application, profile: ProfileData):
    """AI answers for open motivation/fit questions, generated once per application and kept on it."""
    llm_holder: dict = {}

    def answer(f) -> str | None:
        saved = (app.ai_answers or {}).get(f.label)
        if saved and saved.get("answer"):
            return saved["answer"]
        if "llm" not in llm_holder:
            llm_holder["llm"] = build_llm(db)
            llm_holder["kw"] = job_keywords(db, app.job, profile, llm_holder["llm"])[0]
        try:
            text, warnings = open_questions.generate(f.label, f.kind, app.job.title, app.job.company,
                                                     app.job.description, profile, llm_holder["kw"], llm_holder["llm"])
        except Exception as e:  # noqa: BLE001 - leave the question to the user
            log.warning("open question answer failed: %s", e)
            text, warnings = None, [f"יצירת התשובה נכשלה: {e}"]
        app.ai_answers = {**(app.ai_answers or {}), f.label: {"answer": text or "", "warnings": warnings}}
        return text

    return answer


def set_status(db: Session, app: Application, status: str, note: str) -> Application:
    allowed_from = {"sent", "viewed", "interview", "rejected", "offer", "withdrawn", "manual", "failed", "tested",
                    "unconfirmed"}
    if app.status not in allowed_from:
        raise ApplicationError("אפשר לעדכן סטטוס רק אחרי שליחה (או לסמן שהוגש ידנית)")
    if status == "sent" and app.submitted_at is None:
        app.submitted_at = _now()
        app.mode = app.mode or "manual"
    if status == "sent":
        app.error = ""
    log_event(app, status, note)
    db.commit()
    return app


def reset_board(db: Session) -> dict:
    """Start over: delete every job (scanned and manual), every application, their documents, scan history and digests.

    Kept: profile, preferences, sources, answer bank. Jobs that already got a real application are written to
    SentHistory first, so the next scan never applies to them again.
    """
    apps = db.scalars(select(Application)).all()
    kept_sent = 0
    for a in apps:
        if a.status in MAYBE_SENT and a.job is not None:
            db.add(SentHistory(dedupe_key=a.job.dedupe_key or "", url=a.job.url or "", company=a.job.company,
                               title=a.job.title, status=a.status, mode=a.mode or "", submitted_at=a.submitted_at))
            kept_sent += 1
    for a in apps:
        db.delete(a)
    db.flush()
    docs = db.scalars(select(Document).where(Document.job_id.is_not(None))).all()
    for d in docs:
        db.delete(d)
    db.flush()
    for m in db.scalars(select(MatchReport)).all():
        db.delete(m)
    jobs = db.scalars(select(Job)).all()
    for j in jobs:
        db.delete(j)
    runs = db.scalars(select(ScanRun)).all()
    for r in runs:
        db.delete(r)
    for n in db.scalars(select(Notification)).all():
        db.delete(n)
    db.commit()
    return {"jobs": len(jobs), "applications": len(apps), "documents": len(docs), "scans": len(runs),
            "kept_sent": kept_sent}
