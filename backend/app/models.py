from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Profile(Base):
    """Single-user for now: the app always works with profile id=1."""

    __tablename__ = "profile"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    language: Mapped[str] = mapped_column(String(2), default="he")
    raw_text: Mapped[str] = mapped_column(Text, default="")
    source_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    extraction_method: Mapped[str | None] = mapped_column(String(32), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Job(Base):
    __tablename__ = "job"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(255), default="")
    company: Mapped[str] = mapped_column(String(255), default="")
    url: Mapped[str] = mapped_column(String(1024), default="")
    description: Mapped[str] = mapped_column(Text)
    language: Mapped[str] = mapped_column(String(2), default="he")
    source: Mapped[str] = mapped_column(String(32), default="manual")  # manual | comeet | greenhouse | lever
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    # --- phase 2: scanned jobs ---
    source_id: Mapped[int | None] = mapped_column(ForeignKey("job_source.id", ondelete="SET NULL"), nullable=True)
    external_id: Mapped[str] = mapped_column(String(128), default="")
    dedupe_key: Mapped[str | None] = mapped_column(String(512), nullable=True, unique=True, index=True)
    location: Mapped[str] = mapped_column(String(255), default="")
    work_mode: Mapped[str] = mapped_column(String(16), default="")  # remote | hybrid | onsite | ""
    employment_type: Mapped[str] = mapped_column(String(32), default="")  # full_time | part_time | contract | ...
    seniority: Mapped[str] = mapped_column(String(32), default="")
    department: Mapped[str] = mapped_column(String(255), default="")
    salary_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    salary_max: Mapped[int | None] = mapped_column(Integer, nullable=True)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="new")  # new | interested | not_relevant
    filtered_out: Mapped[str] = mapped_column(String(255), default="")  # reason a hard filter removed it
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pros: Mapped[list] = mapped_column(JSON, default=list)
    cons: Mapped[list] = mapped_column(JSON, default=list)
    score_method: Mapped[str] = mapped_column(String(16), default="")

    match_reports: Mapped[list["MatchReport"]] = relationship(back_populates="job", cascade="all, delete-orphan")
    documents: Mapped[list["Document"]] = relationship(back_populates="job", cascade="all, delete-orphan")


class MatchReport(Base):
    __tablename__ = "match_report"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("job.id", ondelete="CASCADE"))
    score: Mapped[int] = mapped_column(Integer)
    report: Mapped[dict] = mapped_column(JSON, default=dict)
    method: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    job: Mapped[Job] = relationship(back_populates="match_reports")


class Document(Base):
    """A generated resume version or cover letter, tied to a job."""

    __tablename__ = "document"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("job.id", ondelete="CASCADE"), nullable=True)
    kind: Mapped[str] = mapped_column(String(16))  # resume | cover_letter
    language: Mapped[str] = mapped_column(String(2))
    tone: Mapped[str | None] = mapped_column(String(16), nullable=True)
    title: Mapped[str] = mapped_column(String(255), default="")
    content: Mapped[dict] = mapped_column(JSON, default=dict)
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    method: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    job: Mapped[Job | None] = relationship(back_populates="documents")


class LLMUsage(Base):
    """One row per Claude API call, for cost tracking."""

    __tablename__ = "llm_usage"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    purpose: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(64))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Preferences(Base):
    """Search preferences (single row, id=1)."""

    __tablename__ = "preferences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class JobSource(Base):
    """A company careers board to scan: Comeet, Greenhouse or Lever."""

    __tablename__ = "job_source"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))  # comeet | greenhouse | lever
    name: Mapped[str] = mapped_column(String(255))  # company display name
    identifier: Mapped[str] = mapped_column(String(255))  # greenhouse board token / lever slug / comeet company uid
    token: Mapped[str] = mapped_column(String(255), default="")  # comeet careers-api token (public, per company)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    origin: Mapped[str] = mapped_column(String(16), default="manual")  # manual | catalog | web
    last_scan_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ScanRun(Base):
    __tablename__ = "scan_run"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trigger: Mapped[str] = mapped_column(String(16))  # schedule | manual
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
    errors: Mapped[list] = mapped_column(JSON, default=list)


class Notification(Base):
    """Daily digests and other messages; shown in the UI and optionally sent by email / Telegram."""

    __tablename__ = "notification"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))  # daily_digest
    title: Mapped[str] = mapped_column(String(255))
    body: Mapped[str] = mapped_column(Text)
    channels: Mapped[list] = mapped_column(JSON, default=list)  # where it was delivered
    errors: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Application(Base):
    """One application to one job. Nothing is submitted before the user approves it."""

    __tablename__ = "application"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("job.id", ondelete="CASCADE"), unique=True)
    # pending -> approved -> submitting -> sent | unconfirmed | needs_input | manual | failed
    # unconfirmed: "submit" was clicked but no confirmation was seen; it is never re-sent without an explicit ok
    # pipeline after sent: viewed | interview | rejected | offer ; user can also decline (declined) or withdraw
    status: Mapped[str] = mapped_column(String(16), default="pending")
    resume_doc_id: Mapped[int | None] = mapped_column(ForeignKey("document.id", ondelete="SET NULL"), nullable=True)
    letter_doc_id: Mapped[int | None] = mapped_column(ForeignKey("document.id", ondelete="SET NULL"), nullable=True)
    answers: Mapped[dict] = mapped_column(JSON, default=dict)  # question label -> answer, for this application
    ai_answers: Mapped[dict] = mapped_column(JSON, default=dict)  # open question label -> {answer, warnings}
    missing: Mapped[list] = mapped_column(JSON, default=list)  # questions the form asked that we couldn't answer
    filled: Mapped[list] = mapped_column(JSON, default=list)  # [{label, value, source}] what was put in the form
    screenshots: Mapped[list] = mapped_column(JSON, default=list)  # file names under data/screenshots
    mode: Mapped[str] = mapped_column(String(16), default="")  # dry_run | live
    error: Mapped[str] = mapped_column(Text, default="")
    history: Mapped[list] = mapped_column(JSON, default=list)  # [{at, status, note}]
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # set right before the click on "submit" in live mode: after a crash it means "may have been sent"
    submit_clicked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    job: Mapped[Job] = relationship()


class AnswerBank(Base):
    """Answers to screening questions, reused across applications (e.g. "Do you need a visa?")."""

    __tablename__ = "answer_bank"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(512), unique=True, index=True)  # normalized question
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class DiscoveryProbe(Base):
    """Remembers what automatic discovery already checked, so it does not re-probe or re-add removed boards."""

    __tablename__ = "discovery_probe"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(255), unique=True)  # "catalog:<company>" or "<kind>:<identifier>"
    status: Mapped[str] = mapped_column(String(16))  # found | not_found | removed | error
    kind: Mapped[str] = mapped_column(String(16), default="")
    identifier: Mapped[str] = mapped_column(String(255), default="")
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SentHistory(Base):
    """Jobs that already got a real application, kept after a full reset so they are never applied to twice."""

    __tablename__ = "sent_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dedupe_key: Mapped[str] = mapped_column(String(512), default="", index=True)
    url: Mapped[str] = mapped_column(String(1024), default="")
    company: Mapped[str] = mapped_column(String(255), default="")
    title: Mapped[str] = mapped_column(String(255), default="")
    status: Mapped[str] = mapped_column(String(16), default="sent")
    mode: Mapped[str] = mapped_column(String(16), default="")  # live | manual ("" = recorded before this column)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
