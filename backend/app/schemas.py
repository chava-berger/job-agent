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
