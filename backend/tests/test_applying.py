"""Form filling: planning logic, a real browser against local forms, and the approval flow."""

import os
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from app.schemas import ContactInfo, Experience, ProfileData
from app.services.applying import browser
from app.services.applying.fields import FillContext, FormField, plan, question_key

PROFILE = ProfileData(contact=ContactInfo(full_name="ישראל ישראלי", email="israel@example.com", phone="050-1234567",
                                          links=["https://www.linkedin.com/in/israel", "https://github.com/israel"]),
                      experience=[Experience(title="Backend Developer", company="Alpha", start="2021", end="היום")])


def ctx(tmp_path: Path, answers=None) -> FillContext:
    resume = tmp_path / "resume.pdf"
    resume.write_bytes(b"%PDF-1.4 test")
    return FillContext(profile=PROFILE, answers={question_key(k): v for k, v in (answers or {}).items()},
                       resume_path=str(resume), letter_path=None, letter_text="Dear team, ...")


def test_plan_maps_profile_and_reports_missing(tmp_path):
    fields = [FormField(ref="a", kind="text", label="First Name *", required=True),
              FormField(ref="b", kind="text", label="Last Name *", required=True),
              FormField(ref="c", kind="email", label="Email", required=True),
              FormField(ref="d", kind="file", label="Resume/CV", required=True),
              FormField(ref="e", kind="text", label="LinkedIn Profile"),
              FormField(ref="f", kind="text", label="Current company"),
              FormField(ref="g", kind="select", label="Require visa sponsorship? *", required=True, options=["Yes", "No"]),
              FormField(ref="h", kind="textarea", label="Additional information"),
              FormField(ref="i", kind="text", label="Favourite colour")]
    decisions, missing = plan(fields, ctx(tmp_path))
    values = {d.field.ref: d.value for d in decisions}
    assert values["a"] == "ישראל" and values["b"] == "ישראלי" and values["c"] == "israel@example.com"
    assert values["d"].endswith("resume.pdf")
    assert values["e"] == "https://www.linkedin.com/in/israel" and values["f"] == "Alpha"
    assert values["h"].startswith("Dear team") and values["i"] is None
    assert missing == ["Require visa sponsorship? *"]

    decisions, missing = plan(fields, ctx(tmp_path, {"Require visa sponsorship?": "no"}))
    assert missing == [] and {d.field.ref: d.value for d in decisions}["g"] == "No"


# ------------------------------------------------------------------ real browser on local forms

EXE = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH") or ("/opt/pw-browsers/chromium" if Path("/opt/pw-browsers/chromium").exists() else "")


def _browser_available() -> bool:
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            p.chromium.launch(executable_path=EXE or None).close()
        return True
    except Exception:
        return False


needs_browser = pytest.mark.skipif(not _browser_available(), reason="no Playwright browser installed")


class Handler(SimpleHTTPRequestHandler):
    def do_POST(self):  # any submit lands on a thank-you page, except /error (a validation error page)
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        body = b"<html><body><h1>Thank you for applying!</h1></body></html>"
        if self.path.startswith("/error"):
            body = b"<html><body><h1>Please fix the errors below</h1></body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def form_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=str(Path(__file__).parent / "forms")))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def run(url, c, tmp_path, live, source="greenhouse"):
    return browser.run_form(url, source, c, tmp_path / "shots", "t", live=live, executable_path=EXE, timeout_s=20)


@needs_browser
def test_greenhouse_form_needs_answer_then_submits(form_server, tmp_path):
    r = run(f"{form_server}/greenhouse.html", ctx(tmp_path), tmp_path, live=True)
    assert r.status == "needs_input"
    assert any("visa" in m for m in r.missing)
    assert r.screenshots and (tmp_path / "shots" / r.screenshots[0]).exists()

    c = ctx(tmp_path, {"Will you now or in the future require visa sponsorship?": "No"})
    dry = run(f"{form_server}/greenhouse.html", c, tmp_path, live=False)
    assert dry.status == "dry_run_ok"
    filled = {f["label"]: f["value"] for f in dry.filled}
    assert filled["First Name *"] == "ישראל" and filled["Resume/CV *"] == "resume.pdf"

    sent = run(f"{form_server}/greenhouse.html", c, tmp_path, live=True)
    assert sent.status == "sent", sent.error
    assert any("submitted" in s for s in sent.screenshots)


@needs_browser
def test_lever_form_with_radio_question(form_server, tmp_path):
    c = ctx(tmp_path, {"Are you able to work from our Tel Aviv office 3 days a week?": "yes"})
    r = run(f"{form_server}/lever.html", c, tmp_path, live=True, source="manual")
    assert r.status == "sent", (r.error, r.missing)
    filled = {f["label"]: f["value"] for f in r.filled}
    assert filled["Full name ✱"] == "ישראל ישראלי" and filled["Current company"] == "Alpha"
    assert filled["Additional information"].startswith("Dear team")


@needs_browser
def test_captcha_requires_manual_submission(form_server, tmp_path):
    r = run(f"{form_server}/captcha.html", ctx(tmp_path), tmp_path, live=True)
    assert r.status == "manual" and "CAPTCHA" in r.error


def test_lever_apply_url():
    assert browser.apply_url("lever", "https://jobs.lever.co/acme/123") == "https://jobs.lever.co/acme/123/apply"
    assert browser.apply_url("greenhouse", "https://x/y") == "https://x/y"


# ------------------------------------------------------------------ approval flow through the API

def _scanned_job(client, monkeypatch):
    from app.services import connectors
    from tests import fixtures_sources as fx
    from tests.test_search import PREFS
    monkeypatch.setattr(connectors, "http_get_json", fx.fake_get)
    client.put("/api/preferences", json={**PREFS, "daily_application_limit": 1})
    client.post("/api/sources", json={"kind": "greenhouse", "identifier": "acme", "name": "Acme"})
    client.post("/api/sources", json={"kind": "lever", "identifier": "beta", "name": "Beta"})
    client.post("/api/scan")
    return client.get("/api/board").json()[0]["id"]


def test_approval_flow(profile_client, monkeypatch, tmp_path):
    from app.config import get_settings
    client = profile_client
    monkeypatch.setattr(get_settings(), "data_dir", str(tmp_path))
    monkeypatch.setattr(get_settings(), "submit_mode", "live")
    calls = []

    def fake_run(url, source, c, shots_dir, prefix, live, **kw):
        calls.append((url, live, dict(c.answers)))
        shots_dir.mkdir(parents=True, exist_ok=True)
        (shots_dir / f"{prefix}.png").write_bytes(b"png")
        if question_key("Visa?") not in c.answers:
            return browser.FillResult(status="needs_input", missing=["Visa?"], screenshots=[f"{prefix}.png"])
        return browser.FillResult(status="sent", filled=[{"label": "Email", "value": "x", "source": "profile"}],
                                  screenshots=[f"{prefix}.png"])
    monkeypatch.setattr(browser, "run_form", fake_run)

    job_id = _scanned_job(client, monkeypatch)
    app = client.post("/api/applications", json={"job_id": job_id}).json()
    assert app["status"] == "pending" and app["resume_doc_id"] and app["letter_doc_id"]
    assert calls == []  # nothing is submitted before approval
    assert client.post("/api/applications", json={"job_id": job_id}).json()["id"] == app["id"]  # idempotent

    client.post(f"/api/applications/{app['id']}/approve", json={})
    a = client.get(f"/api/applications/{app['id']}").json()
    assert a["status"] == "needs_input" and a["missing"] == ["Visa?"]

    client.post(f"/api/applications/{app['id']}/approve", json={"answers": {"Visa?": "No"}})
    a = client.get(f"/api/applications/{app['id']}").json()
    assert a["status"] == "sent" and a["submitted_at"] and a["mode"] == "live"
    assert [h["status"] for h in a["history"]] == ["pending", "approved", "submitting", "needs_input",
                                                   "approved", "submitting", "sent"]
    assert client.get("/api/answers").json()[0]["answer"] == "No"  # remembered for next time
    shot = client.get(f"/api/applications/{a['id']}/screenshots/{a['screenshots'][-1]}")
    assert shot.status_code == 200
    assert client.get(f"/api/applications/{a['id']}/screenshots/..%2F..%2Fetc%2Fpasswd").status_code == 404

    # tracking board statuses
    client.post(f"/api/applications/{a['id']}/status", json={"status": "interview"})
    tracking = client.get("/api/applications?view=tracking").json()
    assert tracking[0]["status"] == "interview"
    assert client.get("/api/applications/summary").json()["sent_today"] == 1

    # daily limit (1) reached: a second approval is refused
    other = next(j["id"] for j in client.get("/api/board").json() if j["id"] != job_id)
    app2 = client.post("/api/applications", json={"job_id": other}).json()
    r = client.post(f"/api/applications/{app2['id']}/approve", json={})
    assert r.status_code == 409 and "מגבלת" in r.json()["detail"]


def test_pause_and_decline(profile_client, monkeypatch, tmp_path):
    from app.config import get_settings
    client = profile_client
    monkeypatch.setattr(get_settings(), "data_dir", str(tmp_path))
    monkeypatch.setattr(browser, "run_form", lambda *a, **k: browser.FillResult(status="dry_run_ok"))
    job_id = _scanned_job(client, monkeypatch)
    prefs = client.get("/api/preferences").json()
    client.put("/api/preferences", json={**prefs, "applications_paused": True})

    app = client.post("/api/applications", json={"job_id": job_id}).json()
    client.post(f"/api/applications/{app['id']}/approve", json={})
    assert client.get(f"/api/applications/{app['id']}").json()["status"] == "approved"  # waits while paused

    client.put("/api/preferences", json={**prefs, "applications_paused": False})
    client.post("/api/applications/process")
    a = client.get(f"/api/applications/{app['id']}").json()
    assert a["status"] == "tested" and a["mode"] == "dry_run"  # default mode never clicks submit

    a = client.post(f"/api/applications/{app['id']}/decline").json()
    assert a["status"] == "declined"
    assert job_id in [j["id"] for j in client.get("/api/board?status=not_relevant").json()]


def _auto_setup(client, monkeypatch, tmp_path, calls, **prefs):
    from app.config import get_settings
    from app.services import connectors
    from tests import fixtures_sources as fx
    from tests.test_search import PREFS
    monkeypatch.setattr(get_settings(), "data_dir", str(tmp_path))
    monkeypatch.setattr(get_settings(), "submit_mode", "live")
    monkeypatch.setattr(connectors, "http_get_json", fx.fake_get)

    def fake_run(url, source, c, shots_dir, prefix, live, **kw):
        calls.append(url)
        if "greenhouse" in url:  # a form with an unanswered required question
            return browser.FillResult(status="needs_input", missing=["Visa?"])
        return browser.FillResult(status="sent")
    monkeypatch.setattr(browser, "run_form", fake_run)
    # capacity tests use the fixture's "Remote" lever job; the Israel-only rule has its own test
    client.put("/api/preferences", json={**PREFS, "israel_only": False, **prefs})
    client.post("/api/sources", json={"kind": "greenhouse", "identifier": "acme", "name": "Acme"})
    client.post("/api/sources", json={"kind": "lever", "identifier": "beta", "name": "Beta"})


def test_auto_apply_off_by_default(profile_client, monkeypatch, tmp_path):
    calls = []
    _auto_setup(profile_client, monkeypatch, tmp_path, calls)
    profile_client.post("/api/scan")
    assert calls == [] and profile_client.get("/api/applications").json() == []
    assert "auto_apply" not in profile_client.get("/api/scan/runs").json()[0]["stats"]


def test_auto_apply_submits_found_jobs_within_limit(profile_client, monkeypatch, tmp_path):
    from app.db import SessionLocal
    from app.services import applications as svc
    c = profile_client
    calls = []
    _auto_setup(c, monkeypatch, tmp_path, calls, auto_apply=True, daily_application_limit=1)
    c.post("/api/scan")
    run = c.get("/api/scan/runs").json()[0]
    passed = run["stats"]["new"] - run["stats"]["filtered"]
    assert passed == 2  # the two filtered jobs are never applied to
    assert run["stats"]["auto_apply"] == {"approved": 1, "remaining": 1, "error": ""}
    apps = list({a["id"]: a for a in c.get("/api/applications?view=tracking").json()
                 + c.get("/api/applications").json()}.values())
    assert len(apps) == 1 and len(calls) == 1 and apps[0]["status"] == "sent"
    assert apps[0]["history"][1]["note"].startswith("אושר אוטומטית")
    board = {j["id"]: j for j in c.get("/api/board").json()}  # auto-applied jobs stay on the "new" tab
    assert board[apps[0]["job_id"]]["application_status"] == "sent"

    with SessionLocal() as db:  # limit reached: nothing more today
        assert svc.auto_apply(db, None)["approved"] == 0
    prefs = c.get("/api/preferences").json()
    c.put("/api/preferences", json={**prefs, "applications_paused": True, "daily_application_limit": 5})
    with SessionLocal() as db:  # paused: nothing
        assert svc.auto_apply(db, None)["approved"] == 0
    c.put("/api/preferences", json={**prefs, "daily_application_limit": 5})
    with SessionLocal() as db:
        assert svc.auto_apply(db, None) == {"approved": 1, "remaining": 0, "error": ""}
        svc.process_approved(db)
    apps = {a["id"]: a for a in c.get("/api/applications?view=tracking").json() + c.get("/api/applications").json()}
    assert sorted(a["status"] for a in apps.values()) == ["needs_input", "sent"]  # the form question waits for the user


def test_auto_apply_min_score(profile_client, monkeypatch, tmp_path):
    calls = []
    _auto_setup(profile_client, monkeypatch, tmp_path, calls, auto_apply=True, auto_apply_min_score=101 - 1)
    profile_client.post("/api/scan")
    res = profile_client.get("/api/scan/runs").json()[0]["stats"]["auto_apply"]
    board = profile_client.get("/api/board?status=all").json()
    assert res["approved"] == sum(1 for j in board if (j["score"] or 0) >= 100)


def test_auto_apply_dry_run_respects_daily_limit(profile_client, monkeypatch, tmp_path):
    """In dry_run nothing counts as "sent", but the daily limit must still cap how many jobs get prepared."""
    from app.config import get_settings
    from app.db import SessionLocal
    from app.services import applications as svc
    calls = []
    _auto_setup(profile_client, monkeypatch, tmp_path, calls, auto_apply=True, daily_application_limit=1)
    monkeypatch.setattr(get_settings(), "submit_mode", "dry_run")
    profile_client.post("/api/scan")
    for _ in range(3):  # the 15-minute job
        with SessionLocal() as db:
            svc.auto_apply(db, None)
            svc.process_approved(db)
    apps = {a["id"] for a in profile_client.get("/api/applications").json()}
    assert len(apps) == 1 and len(calls) == 1


def test_switching_to_live_sends_jobs_tested_in_dry_run(profile_client, monkeypatch, tmp_path):
    """dry_run tests used to block live mode: the jobs were already 'queued' and today's capacity was spent."""
    from app.config import get_settings
    c = profile_client
    calls = []
    _auto_setup(c, monkeypatch, tmp_path, calls, auto_apply=True, daily_application_limit=2)
    monkeypatch.setattr(get_settings(), "submit_mode", "dry_run")

    def fake_run(url, source, ctx, shots_dir, prefix, live, **kw):
        calls.append((url, live))
        return browser.FillResult(status="sent" if live else "dry_run_ok")
    monkeypatch.setattr(browser, "run_form", fake_run)
    c.post("/api/scan")
    assert sorted(a["status"] for a in c.get("/api/applications").json()) == ["tested", "tested"]

    monkeypatch.setattr(get_settings(), "submit_mode", "live")
    assert c.post("/api/applications/process").status_code in (200, 202)  # the banner's "resume" / 15-min job
    apps = c.get("/api/applications?view=tracking").json()
    assert sorted(a["status"] for a in apps) == ["sent", "sent"]
    assert [live for _, live in calls] == [False, False, True, True]
    assert c.get("/api/applications/summary").json()["sent_today"] == 2



def test_auto_apply_only_to_jobs_in_israel(profile_client, monkeypatch, tmp_path):
    """With israel_only, auto-submission skips jobs outside Israel even at an Israeli company (Remote)."""
    calls = []
    _auto_setup(profile_client, monkeypatch, tmp_path, calls, auto_apply=True, israel_only=True,
                daily_application_limit=10)
    profile_client.post("/api/scan")
    apps = profile_client.get("/api/applications").json() + profile_client.get("/api/applications?view=tracking").json()
    jobs = {j["id"]: j for j in profile_client.get("/api/board?status=all&show_hidden=true").json()}
    assert apps and all("Tel Aviv" in jobs[a["job_id"]]["location"] for a in apps)
    assert not any("lever" in u for u in calls)  # the Remote job was not submitted


def test_concurrent_auto_apply_does_not_duplicate(profile_client, monkeypatch, tmp_path):
    """A scan's auto-apply and the 15-minute job used to race: UNIQUE constraint failed: application.job_id."""
    import threading

    from app.db import SessionLocal
    from app.services import applications as svc
    calls = []
    _auto_setup(profile_client, monkeypatch, tmp_path, calls, daily_application_limit=10)
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "submit_mode", "dry_run")
    profile_client.post("/api/scan")  # auto_apply off: jobs found, nothing queued
    prefs = profile_client.get("/api/preferences").json()
    profile_client.put("/api/preferences", json={**prefs, "auto_apply": True})
    errors, results = [], []
    barrier = threading.Barrier(4)

    def run():
        barrier.wait()
        try:
            with SessionLocal() as db:
                results.append(svc.auto_apply(db, None))
        except Exception as e:  # noqa: BLE001
            errors.append(e)
    threads = [threading.Thread(target=run) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == [] and all(r["error"] == "" for r in results)
    assert sum(r["approved"] for r in results) == 2
    with SessionLocal() as db:
        from app.models import Application
        assert db.query(Application).count() == 2


def test_enqueue_handles_unique_race(profile_client, monkeypatch, tmp_path):
    from app.db import SessionLocal
    from app.models import Application, Job
    from app.services import applications as svc
    calls = []
    _auto_setup(profile_client, monkeypatch, tmp_path, calls)
    profile_client.post("/api/scan")
    with SessionLocal() as db, SessionLocal() as other:
        job = db.query(Job).filter(Job.filtered_out == "").first()
        first = svc.enqueue(other, other.get(Job, job.id), None)  # another thread wins the race...
        real_scalars = db.scalars
        calls_n = {"n": 0}

        def blind_scalars(stmt, *a, **kw):  # ...after this session already checked "no application yet"
            calls_n["n"] += 1
            if calls_n["n"] == 1:
                return real_scalars(stmt.where(Application.id < 0), *a, **kw)
            return real_scalars(stmt, *a, **kw)
        monkeypatch.setattr(db, "scalars", blind_scalars)
        second = svc.enqueue(db, job, None)
        assert second.id == first.id


def test_reset_deletes_everything_and_never_resubmits(profile_client, monkeypatch, tmp_path):
    calls = []
    c = profile_client
    _auto_setup(c, monkeypatch, tmp_path, calls, auto_apply=True, daily_application_limit=10)
    assert c.post("/api/jobs", json={"title": "ידנית", "company": "X", "description": "משרה שהוספתי ידנית. " * 10}).status_code == 201
    c.post("/api/scan")
    sent = [a for a in c.get("/api/applications?view=tracking").json() if a["status"] == "sent"]
    assert sent and c.get("/api/applications").json()
    sent_job_ids = {a["job_id"] for a in sent}
    sent_urls = {j["url"] for j in c.get("/api/board?status=all&show_hidden=true").json() if j["id"] in sent_job_ids}
    n_calls = len(calls)

    r = c.post("/api/board/reset").json()
    assert r["jobs"] > 0 and r["kept_sent"] == len(sent) and r["scans"] >= 1
    assert c.get("/api/board?status=all&show_hidden=true").json() == []
    assert c.get("/api/applications").json() == []
    assert c.get("/api/applications?view=tracking").json() == []
    assert c.get("/api/scan/runs").json() == []
    assert c.get("/api/jobs").json() == []  # manual jobs too
    assert c.get("/api/sources").json()  # sources and profile stay
    assert c.get("/api/profile").status_code == 200

    # a fresh scan works, brings the jobs back, and never applies twice to a job that was already sent
    assert c.post("/api/scan").status_code == 202
    assert c.get("/api/scan/runs").json()[0]["errors"] == []
    board = c.get("/api/board?status=all&show_hidden=true").json()
    assert board
    again = [j for j in board if j["url"] in sent_urls]
    assert again and all(j["application_status"] == "sent_before" for j in again)
    queued_urls = {j["url"] for j in board if j["application_status"] not in ("", "sent_before")}
    assert not (queued_urls & sent_urls)
    assert not (set(calls[n_calls:]) & sent_urls)  # no second submission


@needs_browser
def test_thank_you_text_already_on_page_is_not_a_confirmation(form_server, tmp_path):
    clicks = []
    r = browser.run_form(f"{form_server}/thanks_text.html", "greenhouse", ctx(tmp_path), tmp_path / "shots", "t",
                         live=True, executable_path=EXE, timeout_s=20, before_submit=lambda: clicks.append(1))
    assert clicks == [1]
    assert r.status == "unconfirmed", r.error


def test_confirmed_counts_only_new_phrases():
    assert not browser.confirmed("Thank you for your interest", "Thank you for your interest. Errors below", "u", "u")
    assert browser.confirmed("Apply now", "Thank you for applying!", "u", "u")
    assert browser.confirmed("", "", "https://x/apply", "https://x/thanks")
    assert not browser.confirmed("", "", "https://x/thanks", "https://x/thanks")


def test_friendly_errors():
    assert "חיבור" in browser.friendly("Page.goto: net::ERR_TUNNEL_CONNECTION_FAILED at https://x")
    assert "playwright install" in browser.friendly("BrowserType.launch: Executable doesn't exist at /x")
    assert "ERR_" not in browser.friendly("something odd")


def test_unconfirmed_is_never_resent_without_explicit_ok(profile_client, monkeypatch, tmp_path):
    client = profile_client
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "submit_mode", "live")
    monkeypatch.setattr(get_settings(), "data_dir", str(tmp_path))
    calls = []

    def fake_run(url, source, c, shots_dir, prefix, live, before_submit=None, **kw):
        calls.append(url)
        before_submit()
        return browser.FillResult(status="unconfirmed", error="no confirmation")
    monkeypatch.setattr(browser, "run_form", fake_run)

    job_id = _scanned_job(client, monkeypatch)
    app = client.post("/api/applications", json={"job_id": job_id}).json()
    client.post(f"/api/applications/{app['id']}/approve", json={})
    a = client.get(f"/api/applications/{app['id']}").json()
    assert a["status"] == "unconfirmed" and a["submitted_at"] and len(calls) == 1
    assert client.get("/api/applications/summary").json()["sent_today"] == 1  # counts toward the daily limit
    assert a["id"] in [x["id"] for x in client.get("/api/applications?view=queue").json()]

    r = client.post(f"/api/applications/{app['id']}/approve", json={})
    assert r.status_code == 409 and len(calls) == 1
    client.post("/api/applications/process")
    assert len(calls) == 1  # no automatic retry either

    client.post(f"/api/applications/{app['id']}/approve", json={"confirm_resend": True})
    assert len(calls) == 2


def test_failed_after_click_becomes_unconfirmed(profile_client, monkeypatch, tmp_path):
    client = profile_client
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "submit_mode", "live")
    monkeypatch.setattr(get_settings(), "data_dir", str(tmp_path))

    def fake_run(url, source, c, shots_dir, prefix, live, before_submit=None, **kw):
        before_submit()
        raise RuntimeError("browser died")
    monkeypatch.setattr(browser, "run_form", fake_run)
    job_id = _scanned_job(client, monkeypatch)
    app = client.post("/api/applications", json={"job_id": job_id}).json()
    client.post(f"/api/applications/{app['id']}/approve", json={})
    assert client.get(f"/api/applications/{app['id']}").json()["status"] == "unconfirmed"


def test_restart_after_click_does_not_resend(profile_client, monkeypatch):
    client = profile_client
    from datetime import datetime, timezone

    from app import db as db_module
    from app.background import recover_interrupted
    from app.models import Application
    monkeypatch.setattr(browser, "run_form", lambda *a, **k: browser.FillResult(status="dry_run_ok"))
    job_id = _scanned_job(client, monkeypatch)
    ids = [client.post("/api/applications", json={"job_id": job_id}).json()["id"]]
    with db_module.SessionLocal() as db:
        a = db.get(Application, ids[0])
        a.status, a.submit_clicked_at = "submitting", datetime.now(timezone.utc)
        db.commit()
    recover_interrupted()
    assert client.get(f"/api/applications/{ids[0]}").json()["status"] == "unconfirmed"


def test_auto_apply_same_role_in_two_cities_applies_once(profile_client, monkeypatch, tmp_path):
    import copy

    from app.services import connectors
    from tests import fixtures_sources as fx
    calls = []
    _auto_setup(profile_client, monkeypatch, tmp_path, calls, auto_apply=True, daily_application_limit=10)
    gh = copy.deepcopy(fx.GREENHOUSE)
    twin = copy.deepcopy(gh["jobs"][0])
    twin.update(id=103, location={"name": "Haifa, Israel"}, absolute_url="https://boards.greenhouse.io/acme/jobs/103")
    gh["jobs"].append(twin)

    def get(url, params):
        return gh if "greenhouse" in url else fx.fake_get(url, params)
    monkeypatch.setattr(connectors, "http_get_json", get)
    profile_client.post("/api/scan")
    apps = profile_client.get("/api/applications?view=all").json()
    acme_backend = [a for a in apps if a["company"] == "Acme" and a["job_title"] == "Backend Developer"]
    assert len(acme_backend) == 1, [(a["job_title"], a["status"]) for a in apps]


def test_reset_refuses_while_auto_apply_runs(profile_client):
    from app.services.applications import _auto_lock
    with _auto_lock:
        r = profile_client.post("/api/board/reset")
        assert r.status_code == 409 and "אוטומטית" in r.json()["detail"]
    assert profile_client.post("/api/board/reset").status_code == 200
    assert not _auto_lock.locked()


def test_daily_limit_ignores_manual_sends_also_after_reset(profile_client, monkeypatch):
    from datetime import datetime, timezone

    from app.db import SessionLocal
    from app.models import SentHistory
    from app.services import applications as svc
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        db.add_all([SentHistory(dedupe_key="a", mode="manual", submitted_at=now),
                    SentHistory(dedupe_key="b", mode="live", submitted_at=now),
                    SentHistory(dedupe_key="c", mode="", submitted_at=now)])
        db.commit()
        assert svc.sent_today(db) == 2
