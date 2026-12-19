"""End-to-end flow without Claude (heuristic mode)."""

import io

from docx import Document as DocxDocument
from pypdf import PdfReader

from tests.conftest import HE_JOB


def test_health(client):
    r = client.get("/api/health")
    assert r.json()["status"] == "ok"
    assert r.json()["ai"] is False


def test_upload_extracts_profile(profile_client):
    p = profile_client.get("/api/profile").json()
    d = p["data"]
    assert p["language"] == "he"
    assert p["extraction_method"] == "heuristic"
    assert d["contact"]["full_name"] == "ישראל ישראלי"
    assert d["contact"]["email"] == "israel@example.com"
    assert "050-1234567" in d["contact"]["phone"]
    assert "Python" in d["skills"] and "PostgreSQL" in d["skills"]
    assert len(d["experience"]) == 2
    first = d["experience"][0]
    assert first["start"] == "2021" and first["end"] == "היום"
    assert any("FastAPI" in b for b in first["bullets"])
    assert d["education"][0]["degree"].startswith("תואר ראשון")
    assert {lang["name"] for lang in d["languages"]} == {"עברית", "אנגלית"}


def test_reject_unsupported_file(client):
    r = client.post("/api/profile/upload", files={"file": ("cv.png", b"\x89PNG....", "image/png")})
    assert r.status_code == 400


def test_edit_profile(profile_client):
    p = profile_client.get("/api/profile").json()
    p["data"]["summary"] = "תקציר חדש"
    r = profile_client.put("/api/profile", json={"data": p["data"], "language": "he"})
    assert r.status_code == 200
    assert profile_client.get("/api/profile").json()["data"]["summary"] == "תקציר חדש"


def _job(client):
    r = client.post("/api/jobs", json={"title": "מפתח/ת Backend", "company": "סטארטאפ", "description": HE_JOB})
    assert r.status_code == 201
    assert r.json()["language"] == "he"
    return r.json()["id"]


def test_match_report(profile_client):
    job_id = _job(profile_client)
    r = profile_client.post(f"/api/jobs/{job_id}/match").json()
    assert 0 < r["score"] < 100
    assert "Kubernetes" in r["missing_keywords"]
    assert "Kubernetes" in r["skills_gap"]
    assert "Kafka" in r["missing_keywords"] and "Kafka" not in r["skills_gap"]  # "יתרון" = preferred
    assert {"Python", "PostgreSQL", "Docker"} <= set(r["matched_keywords"])
    assert r["suggestions"]


def test_requires_profile(client):
    job_id = _job(client)
    assert client.post(f"/api/jobs/{job_id}/match").status_code == 409


def test_resume_and_letter_export(profile_client):
    job_id = _job(profile_client)
    resume = profile_client.post(f"/api/jobs/{job_id}/resume", json={}).json()
    assert resume["kind"] == "resume" and resume["language"] == "he"
    assert "Kubernetes" not in str(resume["content"])  # never adds missing skills

    for tone in ("professional", "friendly", "confident"):
        letter = profile_client.post(f"/api/jobs/{job_id}/cover-letter", json={"tone": tone}).json()
        assert letter["tone"] == tone
        assert letter["content"]["signature"] == "ישראל ישראלי"
        assert "Kubernetes" not in " ".join(letter["content"]["paragraphs"])

    pdf = profile_client.get(f"/api/documents/{resume['id']}/export?format=pdf")
    assert pdf.status_code == 200 and pdf.content[:5] == b"%PDF-"
    text = "".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf.content)).pages)
    assert "PostgreSQL" in text

    docx = profile_client.get(f"/api/documents/{letter['id']}/export?format=docx")
    assert docx.status_code == 200
    doc = DocxDocument(io.BytesIO(docx.content))
    assert any("ישראל ישראלי" in p.text for p in doc.paragraphs)
    assert 'w:bidi' in doc.paragraphs[0]._p.xml  # RTL paragraphs

    html = profile_client.get(f"/api/documents/{resume['id']}/export?format=html").text
    assert 'dir="rtl"' in html

    docs = profile_client.get(f"/api/jobs/{job_id}/documents").json()
    assert len(docs) == 4


def test_edit_document(profile_client):
    job_id = _job(profile_client)
    letter = profile_client.post(f"/api/jobs/{job_id}/cover-letter", json={}).json()
    content = letter["content"]
    content["paragraphs"] = ["פסקה ערוכה"]
    r = profile_client.put(f"/api/documents/{letter['id']}", json={"content": content}).json()
    assert r["content"]["paragraphs"] == ["פסקה ערוכה"]
    assert r["method"] == "edited"


def test_translate_needs_ai(profile_client):
    r = profile_client.post("/api/profile/translate", json={"target_language": "en"})
    assert r.status_code == 503


def test_corrupt_files_are_rejected_not_crash(client):
    for name, data in (("cv.pdf", b"%PDF-1.4 truncated"), ("cv.docx", b"PK\x03\x04junk"), ("cv.pdf", b"MZ\x00binary")):
        r = client.post("/api/profile/upload", files={"file": (name, data, "application/octet-stream")})
        assert r.status_code == 400, (name, r.status_code)
        assert "detail" in r.json()


def test_heuristic_parser_finds_city_in_contact_line():
    from app.services.resume_parser import parse_resume_heuristic as parse
    assert parse("Dana Cohen\ndana@example.com | 050-1234567 | Tel Aviv\n").contact.location == "Tel Aviv"
    assert parse("A B\nHaifa, Israel | a@b.com\n").contact.location == "Haifa, Israel"
    assert parse("ישראל ישראלי\nisrael@example.com | 050-1234567 | ירושלים\n").contact.location == "ירושלים"
    assert parse("ישראל ישראלי\nisrael@example.com | 050-1234567\n").contact.location == ""  # a name is not a place
