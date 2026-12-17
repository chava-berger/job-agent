"""Claude-mode flow with a fake LLM (no network, no key)."""

from app.deps import get_llm
from app.main import app
from app.schemas import ContactInfo, Experience, Keyword, ProfileData
from app.services.cover_letter import CoverLetter
from app.services.keywords import JobKeywords
from app.services.tailoring import TailoredResumeLLM, TailoredRole
from tests.conftest import HE_JOB, make_docx

WORDS = "מילה " * 55


class FakeLLM:
    writing_model = "fake-writer"
    scoring_model = "fake-scorer"

    def __init__(self):
        self.calls: list[str] = []
        self.letters = 0

    def structured(self, *, purpose, model, system, prompt, output, max_tokens=8000):
        self.calls.append(purpose)
        if output is ProfileData:
            return ProfileData(contact=ContactInfo(full_name="דנה כהן", email="d@example.com"),
                               skills=["Python", "Docker"],
                               experience=[Experience(title="מפתחת", company="אלפא", start="2020", end="היום",
                                                      bullets=["פיתוח ב-Python"])])
        if output is JobKeywords:
            return JobKeywords(keywords=[Keyword(term="Python"), Keyword(term="Kubernetes")])
        if output is TailoredResumeLLM:
            return TailoredResumeLLM(headline="מפתחת Backend", summary="מפתחת עם ניסיון ב-Python.",
                                     experience=[TailoredRole(index=0, bullets=["פיתוח שירותים ב-Python"])],
                                     skills=["Python", "Docker"])
        if output is CoverLetter:
            self.letters += 1
            if self.letters == 1:  # first draft invents Kubernetes and is too short -> must be retried
                return CoverLetter(greeting="שלום", paragraphs=["יש לי ניסיון ב-Kubernetes."], closing="תודה")
            return CoverLetter(greeting="שלום", paragraphs=[WORDS, WORDS, WORDS[:200]], closing="בברכה")
        raise AssertionError(output)


def test_claude_mode(client):
    fake = FakeLLM()
    app.dependency_overrides[get_llm] = lambda: fake
    r = client.post("/api/profile/upload", files={"file": ("cv.docx", make_docx("שורה " * 20), "x")})
    assert r.json()["extraction_method"] == "claude"
    job = client.post("/api/jobs", json={"title": "Backend", "company": "X", "description": HE_JOB}).json()

    m = client.post(f"/api/jobs/{job['id']}/match").json()
    assert m["score"] == 50 and m["missing_keywords"] == ["Kubernetes"] and m["method"] == "claude"

    res = client.post(f"/api/jobs/{job['id']}/resume", json={}).json()
    assert res["content"]["summary"] == "מפתחת עם ניסיון ב-Python."
    assert res["method"] == "claude"

    letter = client.post(f"/api/jobs/{job['id']}/cover-letter", json={"tone": "friendly"}).json()
    assert fake.letters == 2
    assert "Kubernetes" not in " ".join(letter["content"]["paragraphs"])
    assert letter["warnings"] == []
    # keywords were extracted once (by /match) and reused
    assert fake.calls.count("job_keywords") == 1
