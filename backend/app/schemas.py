"""Pydantic schemas. `ProfileData` is the single source of truth for every generated document."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

Lang = Literal["he", "en"]
Tone = Literal["professional", "friendly", "confident"]


class ContactInfo(BaseModel):
    full_name: str = ""
    email: str = ""
    phone: str = ""
    location: str = ""
    links: list[str] = Field(default_factory=list)


class Experience(BaseModel):
    title: str = ""
    company: str = ""
    location: str = ""
    start: str = ""
    end: str = ""
    bullets: list[str] = Field(default_factory=list)


class Education(BaseModel):
    degree: str = ""
    institution: str = ""
    start: str = ""
    end: str = ""
    details: str = ""


class LanguageSkill(BaseModel):
    name: str = ""
    level: str = ""


class ProfileData(BaseModel):
    contact: ContactInfo = Field(default_factory=ContactInfo)
    headline: str = ""
    summary: str = ""
    experience: list[Experience] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    languages: list[LanguageSkill] = Field(default_factory=list)


class ProfileOut(BaseModel):
    data: ProfileData
    language: Lang
    source_filename: str | None
    updated_at: datetime | None
    extraction_method: str | None = None


class ProfileUpdate(BaseModel):
    data: ProfileData
    language: Lang = "he"


class JobIn(BaseModel):
    title: str = ""
    company: str = ""
    description: str = Field(min_length=30)
    url: str = ""


class JobOut(BaseModel):
    id: int
    title: str
    company: str
    url: str
    language: Lang
    created_at: datetime


class Keyword(BaseModel):
    term: str
    importance: Literal["required", "preferred"] = "required"


class MatchReportOut(BaseModel):
    job_id: int
    score: int
    matched_keywords: list[str]
    missing_keywords: list[str]
    skills_gap: list[str]
    suggestions: list[str]
    method: str


class TailorRequest(BaseModel):
    language: Lang | None = None  # default: language of the job description


class CoverLetterRequest(BaseModel):
    tone: Tone = "professional"
    language: Lang | None = None


class DocumentOut(BaseModel):
    id: int
    job_id: int | None
    kind: Literal["resume", "cover_letter"]
    language: Lang
    tone: str | None
    title: str
    content: dict
    warnings: list[str]
    method: str
    created_at: datetime


class DocumentUpdate(BaseModel):
    content: dict


class TranslateRequest(BaseModel):
    target_language: Lang


# ------------------------------------------------------------------ phase 2: search

WorkMode = Literal["remote", "hybrid", "onsite"]
EmploymentType = Literal["full_time", "part_time", "contract", "internship", "temporary"]
Seniority = Literal["entry", "junior", "mid", "senior", "lead", "manager"]
SourceKind = Literal["comeet", "greenhouse", "lever"]
JobStatus = Literal["new", "interested", "not_relevant"]


class SearchPreferences(BaseModel):
    roles: list[str] = Field(default_factory=list, description="Desired job titles / role keywords")
    locations: list[str] = Field(default_factory=list, description="Accepted cities/regions; empty = anywhere")
    work_modes: list[WorkMode] = Field(default_factory=list, description="Empty = any")
    employment_types: list[EmploymentType] = Field(default_factory=list, description="Empty = any")
    seniority: list[Seniority] = Field(default_factory=list, description="Empty = any")
    min_salary: int | None = Field(default=None, ge=0, description="Monthly ILS; only applied when a job states a salary")
    include_companies: list[str] = Field(default_factory=list, description="If set, only these companies")
    exclude_companies: list[str] = Field(default_factory=list)
    exclude_keywords: list[str] = Field(default_factory=list, description="Titles containing these are skipped")
    min_score: int | None = Field(default=50, ge=0, le=100, description="Jobs below this score are hidden by default")
    daily_application_limit: int | None = Field(default=10, ge=0, le=100)
    applications_paused: bool = False
    auto_apply: bool = False  # submit found jobs without per-application approval (still limited/pausable)
    auto_apply_min_score: int | None = Field(default=None, ge=0, le=100)  # None = every job that passed the filters
    auto_documents_min_score: int | None = Field(default=None, ge=0, le=100,
                                                 description="Prepare resume + letter automatically above this score")
    auto_documents_tone: Tone = "professional"
    digest_enabled: bool = True
    israel_only: bool = True  # keep only jobs located in Israel or at an Israeli company
    discover_catalog: bool = True  # find boards of known companies automatically
    discover_web: bool = True  # Gemini + Google Search for boards matching the roles

    @field_validator("min_salary", "auto_documents_min_score", "auto_apply_min_score", mode="before")
    @classmethod
    def _optional_int(cls, v):
        """Number inputs can send "", null or a decimal: treat empty as unset and round decimals."""
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        if isinstance(v, str):
            v = v.replace(",", "").strip()
        try:
            return round(float(v))
        except (TypeError, ValueError):
            return v  # let pydantic report it

    @field_validator("min_score", "daily_application_limit", mode="before")
    @classmethod
    def _required_int(cls, v):
        if v is None or (isinstance(v, str) and not v.strip()):
            return None  # falls back to the default below
        if isinstance(v, str):
            v = v.strip()
        try:
            return round(float(v))
        except (TypeError, ValueError):
            return v

    def model_post_init(self, _ctx) -> None:
        if self.min_score is None:
            self.min_score = 50
        if self.daily_application_limit is None:
            self.daily_application_limit = 10


class SourceIn(BaseModel):
    kind: SourceKind
    name: str = Field(min_length=1)
    identifier: str = Field(min_length=1)
    token: str = ""
    enabled: bool = True


class SourceOut(SourceIn):
    id: int
    origin: str = "manual"  # manual | catalog | web
    last_scan_at: datetime | None
    last_error: str


class BoardJob(BaseModel):
    id: int
    title: str
    company: str
    url: str
    location: str
    work_mode: str
    employment_type: str
    source: str
    posted_at: datetime | None
    created_at: datetime
    status: JobStatus
    score: int | None
    pros: list[str]
    cons: list[str]
    score_method: str
    filtered_out: str
    document_ids: list[int]
    application_status: str = ""  # status of this job's application, if any


class JobStatusUpdate(BaseModel):
    status: JobStatus


class ScanRunOut(BaseModel):
    id: int
    trigger: str
    started_at: datetime
    finished_at: datetime | None
    stats: dict
    errors: list


class NotificationOut(BaseModel):
    id: int
    kind: str
    title: str
    body: str
    channels: list
    errors: list
    created_at: datetime



# ------------------------------------------------------------------ phase 3: applications

AppStatus = Literal["pending", "approved", "submitting", "unconfirmed", "needs_input", "tested", "manual", "failed", "sent", "viewed",
                    "interview", "rejected", "offer", "declined", "withdrawn"]
PIPELINE_STATUSES = ("sent", "viewed", "interview", "rejected", "offer", "withdrawn")


class ApplicationOut(BaseModel):
    id: int
    job_id: int
    job_title: str
    company: str
    job_url: str
    source: str
    score: int | None
    pros: list[str]
    cons: list[str]
    status: AppStatus
    resume_doc_id: int | None
    letter_doc_id: int | None
    answers: dict
    ai_answers: dict = {}  # open question -> {answer, warnings}, written by the AI for this job
    missing: list[str]
    filled: list[dict]
    screenshots: list[str]
    mode: str
    error: str
    history: list[dict]
    approved_at: datetime | None
    submitted_at: datetime | None
    created_at: datetime


class ApplicationCreate(BaseModel):
    job_id: int


class ApproveRequest(BaseModel):
    answers: dict[str, str] = Field(default_factory=dict, description="Answers to missing questions")
    remember: bool = True  # save answers to the answer bank for next time
    # required to send again an application whose earlier "submit" click was not confirmed (it may have gone out)
    confirm_resend: bool = False


class StatusUpdate(BaseModel):
    status: Literal["sent", "viewed", "interview", "rejected", "offer", "withdrawn"]
    note: str = ""


class AnswerOut(BaseModel):
    id: int
    question: str
    answer: str


class AnswerIn(BaseModel):
    question: str = Field(min_length=1)
    answer: str


class QueueSummary(BaseModel):
    paused: bool
    daily_limit: int
    sent_today: int
    mode: str
    auto_apply: bool = False
