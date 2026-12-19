import hmac
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.background import recover_interrupted
from app.db import init_db
from app.llm import LLMError
from app.routers import applications, documents, jobs, profile, search
from app.scheduler import start_scheduler

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    recover_interrupted()
    scheduler = start_scheduler()
    yield
    if scheduler is not None:
        scheduler.shutdown(wait=False)


app = FastAPI(title="Job Agent API", version="0.3.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=get_settings().cors_origin_list, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def require_api_token(request: Request, call_next):
    """With API_TOKEN set, refuse /api requests without it (the health check stays open for monitoring)."""
    token = get_settings().api_token
    path = request.url.path
    if token and path.startswith("/api/") and path != "/api/health" and request.method != "OPTIONS":
        given = request.headers.get("x-api-token") or ""
        auth = request.headers.get("authorization") or ""
        if auth.lower().startswith("bearer "):
            given = given or auth[7:]
        if not hmac.compare_digest(given.encode(), token.encode()):
            return JSONResponse(status_code=401, content={"detail": "נדרש טוקן גישה (API_TOKEN)."})
    return await call_next(request)


@app.exception_handler(LLMError)
async def llm_error(_: Request, exc: LLMError):
    return JSONResponse(status_code=502, content={"detail": str(exc)})


FIELD_LABELS = {
    "roles": "תפקידים", "locations": "מיקומים", "work_modes": "אופן עבודה", "employment_types": "סוג משרה",
    "seniority": "רמת ניסיון", "min_salary": "שכר מינימלי", "include_companies": "חברות מועדפות",
    "exclude_companies": "חברות לחסימה", "israel_only": "רק ישראל", "exclude_keywords": "מילים בכותרת", "min_score": "ציון מינימלי",
    "daily_application_limit": "מגבלת הגשות ליום", "auto_documents_min_score": "ציון להכנת מסמכים",
    "auto_documents_tone": "טון המכתב", "view": "תצוגה", "limit": "כמות", "status": "סטטוס", "description": "תיאור המשרה", "identifier": "מזהה", "name": "שם",
}


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError):
    """Keep pydantic's errors, and add one readable Hebrew line the UI can show as-is."""
    parts = []
    for e in exc.errors():
        loc = [str(x) for x in e.get("loc", []) if x not in ("body", "query", "path")]
        field = next((FIELD_LABELS[x] for x in loc if x in FIELD_LABELS), ".".join(loc) or "בקשה")
        parts.append(f"{field}: {e.get('msg', '')}")
    return JSONResponse(status_code=422, content={"detail": "ערך לא תקין. " + "; ".join(dict.fromkeys(parts)),
                                                  "errors": jsonable_encoder(exc.errors())})


@app.get("/api/health")
def health():
    s = get_settings()
    provider = s.active_provider()
    models = ({"writing": s.gemini_writing_model, "scoring": s.gemini_scoring_model} if provider == "gemini"
              else {"writing": s.llm_writing_model, "scoring": s.llm_scoring_model})
    return {"status": "ok", "ai": provider is not None, "provider": provider, "models": models}


app.include_router(profile.router)
app.include_router(jobs.router)
app.include_router(documents.router)
app.include_router(search.router)
app.include_router(applications.router)
