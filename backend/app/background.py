"""Run long work (scans, form submissions) outside the request lifecycle.

Starlette's BackgroundTasks keep the server from shutting down until they finish, so a `--reload` triggered
mid-scan (or mid-submission, which can wait on a browser for minutes) left uvicorn stuck in
"Waiting for background tasks to complete": the old worker never exited and the new one never started,
so every request hung. Daemon threads don't block shutdown; whatever they leave half-done is recovered on
the next startup (`recover_interrupted`).
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from typing import Callable

log = logging.getLogger(__name__)

INLINE = False  # tests run the work synchronously


def spawn(fn: Callable, *args, name: str = "job") -> None:
    if INLINE:
        fn(*args)
        return

    def run() -> None:
        try:
            fn(*args)
        except Exception:  # noqa: BLE001
            log.exception("background %s failed", name)

    threading.Thread(target=run, name=name, daemon=True).start()


def recover_interrupted() -> None:
    """Close out work a previous process left mid-way (it was stopped or reloaded)."""
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models import Application, ScanRun
    from app.services.applications import log_event

    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        for run in db.scalars(select(ScanRun).where(ScanRun.finished_at.is_(None))).all():
            run.finished_at = now
            run.errors = [*(run.errors or []), "הסריקה הופסקה (השרת הופעל מחדש לפני שהסתיימה)."]
        for app in db.scalars(select(Application).where(Application.status == "submitting")).all():
            if app.submit_clicked_at is not None:
                # the click on "submit" already happened: sending again could apply twice
                app.submitted_at = app.submit_clicked_at
                app.error = "השרת הופעל מחדש מיד אחרי הלחיצה על שליחה. ייתכן שהטופס נשלח. בדקו באתר המשרה."
                log_event(app, "unconfirmed", "השרת הופעל מחדש אחרי הלחיצה על שליחה")
                continue
            app.error = "ההגשה הופסקה כי השרת הופעל מחדש. היא תנוסה שוב."
            log_event(app, "approved", "הוחזר לתור ההגשה אחרי הפעלה מחדש של השרת")
        db.commit()
