import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.db import init_db
from app.llm import LLMError
from app.routers import applications, documents, jobs, profile, search
from app.scheduler import start_scheduler

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    scheduler = start_scheduler()
    yield
    if scheduler is not None:
        scheduler.shutdown(wait=False)


app = FastAPI(title="Job Agent API", version="0.3.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=get_settings().cors_origin_list, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(LLMError)
async def llm_error(_: Request, exc: LLMError):
    return JSONResponse(status_code=502, content={"detail": str(exc)})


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
