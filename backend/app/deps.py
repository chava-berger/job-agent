from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from app.db import get_db
from app.llm import LLM, build_llm
from app.models import Profile
from app.schemas import ProfileData


def get_llm(db: Session = Depends(get_db)) -> LLM | None:
    return build_llm(db)


def load_profile(db: Session) -> Profile | None:
    return db.get(Profile, 1)


def require_profile(db: Session) -> tuple[Profile, ProfileData]:
    p = load_profile(db)
    if p is None:
        raise HTTPException(409, "אין עדיין פרופיל. העלו קו\"ח או מלאו פרופיל קודם.")
    data = ProfileData.model_validate(p.data)
    if not data.contact.full_name and not data.experience:
        raise HTTPException(409, "הפרופיל ריק. מלאו לפחות שם וניסיון.")
    return p, data
