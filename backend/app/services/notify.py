"""Daily digest: built from today's new, relevant jobs; stored in the app and sent by email / Telegram."""

from __future__ import annotations

import logging
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.models import Job, Notification
from app.services.scan import load_preferences

log = logging.getLogger(__name__)
MAX_ITEMS = 10


def digest_jobs(db: Session, since: datetime, min_score: int) -> list[Job]:
    jobs = db.scalars(select(Job).where(Job.created_at >= since, Job.source != "manual", Job.filtered_out == "",
                                        Job.status == "new", Job.score >= min_score)).all()
    return sorted(jobs, key=lambda j: -(j.score or 0))[:MAX_ITEMS]


def build_digest(jobs: list[Job], app_url: str) -> tuple[str, str]:
    if not jobs:
        return "אין משרות חדשות היום", "לא נמצאו היום משרות חדשות שעוברות את הסינון ואת ציון הסף."
    title = f"נמצאו {len(jobs)} משרות חדשות" if len(jobs) > 1 else "נמצאה משרה חדשה אחת"
    lines = []
    for j in jobs:
        where = f" · {j.location}" if j.location else ""
        lines.append(f"{j.score} · {j.title} @ {j.company}{where}\n{j.url}")
    body = "\n\n".join(lines) + f"\n\nללוח המשרות: {app_url}/board"
    return title, body


def send_email(s: Settings, subject: str, body: str) -> None:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = s.smtp_from or s.smtp_user
    msg["To"] = s.digest_email_to
    msg.set_content(body)
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20) as smtp:
        smtp.starttls()
        if s.smtp_user:
            smtp.login(s.smtp_user, s.smtp_password)
        smtp.send_message(msg)


def send_telegram(s: Settings, subject: str, body: str) -> None:
    r = httpx.post(f"https://api.telegram.org/bot{s.telegram_bot_token}/sendMessage",
                   json={"chat_id": s.telegram_chat_id, "text": f"{subject}\n\n{body}",
                         "disable_web_page_preview": True}, timeout=20)
    r.raise_for_status()


def send_daily_digest(db: Session, force: bool = False) -> Notification | None:
    s = get_settings()
    prefs = load_preferences(db)
    if not prefs.digest_enabled and not force:
        return None
    jobs = digest_jobs(db, datetime.now(timezone.utc) - timedelta(hours=24), prefs.min_score)
    subject, body = build_digest(jobs, s.app_url)
    n = Notification(kind="daily_digest", title=subject, body=body, channels=["app"], errors=[])
    if jobs or force:  # don't spam external channels with "nothing today"
        senders = []
        if s.smtp_host and s.digest_email_to:
            senders.append(("email", send_email))
        if s.telegram_bot_token and s.telegram_chat_id:
            senders.append(("telegram", send_telegram))
        for name, send in senders:
            try:
                send(s, subject, body)
                n.channels = [*n.channels, name]
            except Exception as e:  # delivery problems must not lose the digest
                log.exception("digest via %s failed", name)
                n.errors = [*n.errors, f"{name}: {e.__class__.__name__}"]
    db.add(n)
    db.commit()
    return n
