import io
import os

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["GEMINI_API_KEY"] = ""
os.environ["SCHEDULER_ENABLED"] = "false"
os.environ["DISCOVERY_ENABLED"] = "false"  # tests opt in explicitly

import pytest
from docx import Document as DocxDocument
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from app import background
from app import db as db_module

background.INLINE = True  # scans and submissions run synchronously in tests
from app.deps import get_llm
from app.main import app

HE_RESUME = """ישראל ישראלי
מפתח Backend
israel@example.com | 050-1234567 | github.com/israel

תקציר
מפתח Backend עם 4 שנות ניסיון בפיתוח שירותים ב-Python ו-PostgreSQL.

ניסיון תעסוקתי
מפתח Backend, חברת אלפא 2021 - היום
• פיתוח שירותי API ב-Python ו-FastAPI
• שיפור ביצועי שאילתות PostgreSQL ב-40%
• עבודה עם Docker בסביבת ענן AWS
מפתח Junior, חברת בטא 2019 - 2021
• תחזוקת מערכת פנימית ב-Django
• כתיבת בדיקות אוטומטיות

השכלה
תואר ראשון במדעי המחשב, האוניברסיטה הפתוחה 2015 - 2019

כישורים
Python, FastAPI, Django, PostgreSQL, Docker, AWS, Git

שפות
עברית - שפת אם, אנגלית - רמה גבוהה
"""

HE_JOB = """דרוש/ה מפתח/ת Backend לחברת סטארטאפ בתל אביב.
דרישות:
- 3 שנות ניסיון לפחות בפיתוח ב-Python
- ניסיון עם PostgreSQL ו-Docker
- ניסיון עם Kubernetes
- אנגלית ברמה גבוהה
- ניסיון עם Kafka - יתרון
"""


def make_docx(text: str) -> bytes:
    d = DocxDocument()
    for line in text.split("\n"):
        d.add_paragraph(line)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


@pytest.fixture()
def client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    db_module.engine = engine
    db_module.SessionLocal.configure(bind=engine)
    db_module.init_db()
    app.dependency_overrides[get_llm] = lambda: None
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture()
def profile_client(client):
    r = client.post("/api/profile/upload", files={"file": ("cv.docx", make_docx(HE_RESUME),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document")})
    assert r.status_code == 200, r.text
    return client
