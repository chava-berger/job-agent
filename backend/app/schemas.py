"""Pydantic schemas. `ProfileData` is the single source of truth for every generated document."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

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
    min_salary: int | None = Field(default=None, description="Monthly ILS; only applied when a job states a salary")
    include_companies: list[str] = Field(default_factory=list, description="If set, only these companies")
    exclude_companies: list[str] = Field(default_factory=list)
    exclude_keywords: list[str] = Field(default_factory=list, description="Titles containing these are skipped")
    min_score: int = Field(default=50, ge=0, le=100, description="Jobs below this score are hidden by default")
    auto_documents_min_score: int | None = Field(default=None, ge=0, le=100,
                                                 description="Prepare resume + letter automatically above this score")
    auto_documents_tone: Tone = "professional"
    digest_enabled: bool = True


class SourceIn(BaseModel):
    kind: SourceKind
    name: str = Field(min_length=1)
    identifier: str = Field(min_length=1)
    token: str = ""
    enabled: bool = True


class SourceOut(SourceIn):
    id: int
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
