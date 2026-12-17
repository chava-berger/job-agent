from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.deps import get_llm, load_profile, require_profile
from app.llm import LLM
from app.models import Document, Profile
from app.routers.serializers import document_out
from app.schemas import DocumentOut, ProfileData, ProfileOut, ProfileUpdate, TranslateRequest
from app.services.resume_parser import parse_resume
from app.services.text_extract import UnsupportedFileError, extract_text
from app.services.textutil import detect_language
from app.services.translate import translate_profile

router = APIRouter(prefix="/api/profile", tags=["profile"])


def _out(p: Profile | None) -> ProfileOut:
    if p is None:
        return ProfileOut(data=ProfileData(), language="he", source_filename=None, updated_at=None)
    return ProfileOut(data=ProfileData.model_validate(p.data), language=p.language,
                      source_filename=p.source_filename, updated_at=p.updated_at,
                      extraction_method=p.extraction_method)


@router.get("", response_model=ProfileOut)
def get_profile(db: Session = Depends(get_db)):
    return _out(load_profile(db))


@router.post("/upload", response_model=ProfileOut)
async def upload_resume(file: UploadFile = File(...), db: Session = Depends(get_db),
                        llm: LLM | None = Depends(get_llm)):
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"הקובץ גדול מ-{get_settings().max_upload_mb}MB")
    try:
        text = extract_text(file.filename or "", data)
    except UnsupportedFileError as e:
        raise HTTPException(400, str(e)) from e
    profile_data, method = parse_resume(text, llm)

    p = load_profile(db) or Profile(id=1)
    p.data = profile_data.model_dump()
    p.raw_text = text
    p.language = detect_language(text)
    p.source_filename = file.filename
    p.extraction_method = method
    db.add(p)
    db.commit()
    return _out(p)


@router.put("", response_model=ProfileOut)
def update_profile(body: ProfileUpdate, db: Session = Depends(get_db)):
    p = load_profile(db) or Profile(id=1, extraction_method="manual")
    p.data = body.data.model_dump()
    p.language = body.language
    db.add(p)
    db.commit()
    return _out(p)


@router.post("/translate", response_model=DocumentOut)
def translate(body: TranslateRequest, db: Session = Depends(get_db), llm: LLM | None = Depends(get_llm)):
    p, data = require_profile(db)
    if llm is None:
        raise HTTPException(503, "תרגום דורש מפתח AI (ANTHROPIC_API_KEY או GEMINI_API_KEY).")
    if body.target_language == p.language:
        raise HTTPException(400, "הפרופיל כבר בשפה הזו.")
    translated, warnings = translate_profile(data, body.target_language, llm)
    doc = Document(job_id=None, kind="resume", language=body.target_language, title="קו\"ח מתורגם"
                   if body.target_language == "he" else "Translated resume",
                   content=translated.model_dump(), warnings=warnings, method="ai")
    db.add(doc)
    db.commit()
    return document_out(doc)
