"""In-process scheduler: scans at SCAN_TIMES and a daily digest at DIGEST_TIME.

Runs inside the API process, which is enough for one user on one machine. The plan's Redis worker
can replace this later without changing the scan service.
"""

import logging
import os
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from app.config import get_settings
from app.db import SessionLocal
from app.llm import build_llm
from app.services.applications import after_scan, auto_apply, process_approved
from app.services.notify import send_daily_digest
from app.services.scan import ScanInProgress, run_scan

log = logging.getLogger(__name__)


def scheduled_scan() -> None:
    with SessionLocal() as db:
        try:
            llm = build_llm(db)
            after_scan(db, run_scan(db, llm, trigger="schedule"), llm)
        except ScanInProgress:
            log.info("skipping scheduled scan: one is already running")
        except Exception:
            log.exception("scheduled scan failed")


def scheduled_digest() -> None:
    with SessionLocal() as db:
        try:
            send_daily_digest(db)
        except Exception:
            log.exception("daily digest failed")


def scheduled_submissions() -> None:
    """Approved applications waiting on the pause or the daily limit go out when they lift.

    With auto-apply on, this also approves the next found jobs as today's capacity frees up.
    """
    with SessionLocal() as db:
        try:
            auto_apply(db, build_llm(db))  # fills today's remaining capacity, e.g. after midnight or an unpause
            process_approved(db)
        except Exception:
            log.exception("processing approved applications failed")


def _cron(hhmm: str, tz: str) -> CronTrigger:
    h, m = hhmm.strip().split(":")
    return CronTrigger(hour=int(h), minute=int(m), timezone=tz)


_lock_file = None  # kept open for the life of the process: the OS releases the lock when it exits


def _single_instance(path: Path) -> bool:
    """True if this process may run the scheduler.

    With several uvicorn workers (or two servers on one data folder) each process would otherwise run every
    scan, digest and submission round. An exclusive file lock lets exactly one of them do it.
    """
    global _lock_file
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a+")  # noqa: SIM115 - must stay open while the process lives
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return False
    _lock_file = f
    return True


def start_scheduler() -> BackgroundScheduler | None:
    s = get_settings()
    if not s.scheduler_enabled:
        return None
    if not _single_instance(Path(s.data_dir) / "scheduler.lock"):
        log.info("scheduler not started here: another process on this data folder already runs it")
        return None
    sched = BackgroundScheduler(timezone=s.timezone)
    for t in [x for x in s.scan_times.split(",") if x.strip()]:
        sched.add_job(scheduled_scan, _cron(t, s.timezone), id=f"scan-{t.strip()}", coalesce=True,
                      max_instances=1, misfire_grace_time=3600)
    if s.digest_time.strip():
        sched.add_job(scheduled_digest, _cron(s.digest_time, s.timezone), id="digest", coalesce=True,
                      misfire_grace_time=3600)
    sched.add_job(scheduled_submissions, "interval", minutes=15, id="submissions", coalesce=True, max_instances=1)
    sched.start()
    log.info("scheduler started: scans at %s, digest at %s (%s)", s.scan_times, s.digest_time, s.timezone)
    return sched
