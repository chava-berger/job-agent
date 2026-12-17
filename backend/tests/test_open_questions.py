from app.schemas import ContactInfo, Experience, Keyword, ProfileData
from app.services.applying import open_questions as oq
from app.services.applying.fields import FillContext, FormField, plan, question_key

PROFILE = ProfileData(contact=ContactInfo(full_name="דנה כהן", email="d@example.com", phone="050-1111111"),
                      skills=["Python", "Docker"],
                      experience=[Experience(title="מפתחת Backend", company="אלפא", start="2020", end="היום",
                                             bullets=["פיתוח שירותים ב-Python"])])


def test_classification():
    yes = ["Why do you want to work at Acme?", "Why are you a good fit for this role?",
           "What excites you about this position?", "Tell us about yourself", "למה את חושבת שאת מתאימה לתפקיד?",
           "מדוע את רוצה לעבוד אצלנו בחברה?", "What would you bring to the team?", "במה את מתאימה לתפקיד?"]
    no = ["What are your salary expectations?", "Why are you leaving your current job?", "Notice period",
          "Are you authorized to work in Israel?", "How did you hear about us?", "First name",
          "כמה שנות ניסיון יש לך?", "ציפיות שכר", "LinkedIn profile", "האם יש לך תואר מתאים?"]
    assert all(oq.is_open_question(q, "textarea") for q in yes), [q for q in yes if not oq.is_open_question(q, "textarea")]
    assert not any(oq.is_open_question(q, "textarea") for q in no), [q for q in no if oq.is_open_question(q, "textarea")]
    assert not oq.is_open_question("Why do you want to work here?", "select")


def _ctx(answers=None, own=(), open_answer=None):
    return FillContext(profile=PROFILE, answers=answers or {}, resume_path="/r.pdf", letter_path=None,
                       letter_text="LETTER", app_answer_keys=set(own), open_answer=open_answer)


def test_plan_uses_ai_for_open_questions_and_never_the_bank():
    why = FormField(ref="#w", kind="textarea", label="Why do you want to work at Acme?", required=True)
    visa = FormField(ref="#v", kind="text", label="Do you need visa sponsorship?", required=True)
    key = question_key(why.label)
    asked = []
    ai = lambda f: asked.append(f.label) or "תשובה של AI"  # noqa: E731
    # a bank answer (from another company) is ignored for open questions; personal ones stay with the user
    decisions, missing = plan([why, visa], _ctx(answers={key: "answer for OtherCo"}, open_answer=ai))
    assert decisions[0].value == "תשובה של AI" and decisions[0].source == "ai" and asked == [why.label]
    assert missing == ["Do you need visa sponsorship?"]
    # the user's own edit on this application wins over the AI
    decisions, _ = plan([why], _ctx(answers={key: "my edit"}, own=[key], open_answer=ai))
    assert decisions[0].value == "my edit" and decisions[0].source == "answer"
    # no AI answer -> the required question is missing, as before
    _, missing = plan([why], _ctx(open_answer=lambda f: None))
    assert missing == [why.label]
    # cover-letter style fields still get the letter
    d, _ = plan([FormField(ref="#c", kind="textarea", label="Cover letter")], _ctx(open_answer=ai))
    assert d[0].source == "letter"


class FakeLLM:
    writing_model = "w"

    def __init__(self, replies):
        self.replies, self.prompts = list(replies), []

    def structured(self, *, purpose, model, system, prompt, output, max_tokens=8000):
        self.prompts.append(prompt)
        return output(answer=self.replies.pop(0))


def test_generate_is_grounded():
    kws = [Keyword(term="Python"), Keyword(term="Kubernetes")]
    llm = FakeLLM(["יש לי 12 שנות ניסיון ב-Kubernetes.", "אני מפתחת Backend באלפא ועובדת עם Python ו-Docker."])
    text, warnings = oq.generate("למה את מתאימה לתפקיד?", "textarea", "Backend Developer", "Acme",
                                 "We use Python", PROFILE, kws, llm)
    assert text.startswith("אני מפתחת") and warnings == [] and len(llm.prompts) == 2
    assert "Hebrew" in llm.prompts[0] and "previous answer" in llm.prompts[1]
    assert oq.generate("Why us?", "textarea", "", "", "", PROFILE, kws, None)[0] is None


def test_open_answers_are_kept_on_the_application(profile_client, monkeypatch, tmp_path):
    from app.config import get_settings
    from app.db import SessionLocal
    from app.models import AnswerBank
    from app.services import applications as svc
    from app.services.applying import browser
    from tests.test_applying import _scanned_job
    monkeypatch.setattr(get_settings(), "data_dir", str(tmp_path))
    gen = []
    monkeypatch.setattr(svc.open_questions, "generate",
                        lambda q, kind, t, c, d, p, k, llm: gen.append(q) or (f"AI: {q} @ {c}", []))
    why = FormField(ref="#w", kind="textarea", label="Why do you want to work here?", required=True)

    def fake_run(url, source, ctx, shots_dir, prefix, live, **kw):
        decisions, missing = plan([why], ctx)
        return browser.FillResult(status="dry_run_ok", missing=missing,
                                  filled=[{"label": d.field.label, "value": d.value, "source": d.source} for d in decisions])
    monkeypatch.setattr(browser, "run_form", fake_run)

    c = profile_client
    job_id = _scanned_job(c, monkeypatch)
    app = c.post("/api/applications", json={"job_id": job_id}).json()
    c.post(f"/api/applications/{app['id']}/approve", json={})
    a = c.get(f"/api/applications/{app['id']}").json()
    assert a["status"] == "tested" and a["filled"][0]["source"] == "ai"
    assert a["ai_answers"][why.label]["answer"].startswith("AI: Why do you want")

    # re-running reuses the saved answer; the user's edit wins and is not stored in the answer bank
    c.post(f"/api/applications/{app['id']}/approve", json={"answers": {why.label: "my own words"}, "remember": True})
    a = c.get(f"/api/applications/{app['id']}").json()
    assert a["filled"][0]["value"] == "my own words" and len(gen) == 1
    with SessionLocal() as db:
        assert db.query(AnswerBank).count() == 0
