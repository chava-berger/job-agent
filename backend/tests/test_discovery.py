import pytest

from app.config import get_settings
from app.services import connectors, discovery
from app.services.connectors import BoardNotFound, ConnectorError
from tests import fixtures_sources as fx

PREFS = {"roles": ["Backend"], "locations": ["Tel Aviv"], "min_score": 0}


@pytest.fixture
def enabled(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "discovery_enabled", True)
    monkeypatch.setattr(s, "discovery_catalog_probes_per_scan", 3)
    monkeypatch.setattr(s, "gemini_api_key", "")
    monkeypatch.setattr(discovery, "CATALOG", [{"name": "Acme"}, {"name": "Beta Labs", "slugs": ["beta"]},
                                              {"name": "Nowhere"}])
    calls = []

    def get(url, params):
        calls.append(url)
        if "boards/acme/" in url:
            return fx.GREENHOUSE
        if url.endswith("/postings/beta"):
            return fx.LEVER
        raise BoardNotFound("404")
    monkeypatch.setattr(connectors, "http_get_json", get)
    return calls


def test_slug_candidates():
    assert discovery.slug_candidates({"name": "Papaya Global"}) == ["papayaglobal", "papaya-global"]
    assert discovery.slug_candidates({"name": "monday.com", "slugs": ["mondaycom"]})[0] == "mondaycom"


def test_catalog_discovery_in_scan(profile_client, enabled):
    c = profile_client
    c.put("/api/preferences", json={**PREFS, "discover_web": False})
    c.post("/api/scan")
    run = c.get("/api/scan/runs").json()[0]
    assert run["stats"]["discovery"]["catalog"] == {"probed": 3, "found": 2, "errors": 0}
    srcs = {s["name"]: s for s in c.get("/api/sources").json()}
    assert srcs["Acme"]["kind"] == "greenhouse" and srcs["Acme"]["origin"] == "catalog"
    assert srcs["Beta Labs"]["kind"] == "lever" and srcs["Beta Labs"]["identifier"] == "beta"
    assert run["stats"]["fetched"] == 4 and run["stats"]["new"] > 0

    # cached: a second scan does not probe again, and a deleted source is not re-added
    n = len(enabled)
    c.delete(f"/api/sources/{srcs['Acme']['id']}")
    c.post("/api/scan")
    run2 = c.get("/api/scan/runs").json()[0]
    assert run2["stats"]["discovery"]["catalog"] == {"probed": 0, "found": 0, "errors": 0}
    assert "Acme" not in {s["name"] for s in c.get("/api/sources").json()}
    assert not any("boards/acme/jobs" in u and "content" not in u for u in enabled[n:])  # no re-probe


def test_catalog_disabled_in_preferences(profile_client, enabled):
    profile_client.put("/api/preferences", json={**PREFS, "discover_catalog": False, "discover_web": False})
    profile_client.post("/api/scan")
    run = profile_client.get("/api/scan/runs").json()[0]
    assert run["stats"]["discovery"] == {} and "אין מקורות" in run["errors"][0]


def test_web_discovery(profile_client, enabled, monkeypatch):
    monkeypatch.setattr(discovery, "CATALOG", [])
    profile_client.put("/api/preferences", json=PREFS)
    prompts = []

    def search(prompt):
        prompts.append(prompt)
        text = ("1. Acme Corp - https://boards.greenhouse.io/acme/jobs/123\n"
                "2. Gamma - https://www.comeet.com/jobs/gamma/C1.AB1/backend-dev/X1.Y2\n"
                "3. Fake - https://jobs.lever.co/doesnotexist/abc\n")
        return text, ["https://vertexaisearch.cloud.google.com/grounding-api-redirect/xyz"]

    pages = {"https://www.comeet.com/jobs/gamma/C1.AB1/backend-dev/X1.Y2": 'var x = {"token":"ABCDEF0123456789ABCD"}'}
    resolved = {"https://vertexaisearch.cloud.google.com/grounding-api-redirect/xyz": "https://jobs.lever.co/beta/999"}

    inner = connectors.http_get_json  # the fixture's fake: acme on greenhouse, beta on lever
    def get(url, params):
        if "comeet" in url:
            assert params["token"] == "ABCDEF0123456789ABCD"
            return fx.COMEET
        return inner(url, params)
    monkeypatch.setattr(connectors, "http_get_json", get)

    kw = {"search": search, "get_page": lambda u: pages.get(u, ""), "resolve": lambda u: resolved.get(u, "")}
    from app.db import SessionLocal
    from app.services.scan import run_scan
    with SessionLocal() as db:
        run = run_scan(db, None, discovery_kw=kw)
        web = run.stats["discovery"]["web"]
        assert web["ran"] and web["found"] == 3, web  # acme (greenhouse), gamma (comeet), beta (lever via redirect)
        assert "Backend" in prompts[0] and "Tel Aviv" in prompts[0]
        run2 = run_scan(db, None, discovery_kw=kw)
        assert run2.stats["discovery"]["web"].get("skipped")  # rate-limited to once per DISCOVERY_WEB_MIN_HOURS
    srcs = {s["identifier"]: s for s in profile_client.get("/api/sources").json()}
    assert srcs["acme"]["name"] == "Acme Corp" and srcs["acme"]["origin"] == "web"
    assert srcs["C1.AB1"]["token"] == "ABCDEF0123456789ABCD" and "doesnotexist" not in srcs


def test_comeet_token_from_page():
    assert discovery.comeet_token_from_page('{"token": "0123456789ABCDEF01"}') == "0123456789ABCDEF01"
    assert discovery.comeet_token_from_page("nothing here") == ""


def test_network_errors_are_not_cached(profile_client, enabled, monkeypatch):
    def offline(url, params):
        raise ConnectorError("שגיאת רשת: ConnectError")
    monkeypatch.setattr(connectors, "http_get_json", offline)
    profile_client.put("/api/preferences", json={**PREFS, "discover_web": False})
    profile_client.post("/api/scan")
    cat = profile_client.get("/api/scan/runs").json()[0]["stats"]["discovery"]["catalog"]
    assert cat == {"probed": 3, "found": 0, "errors": 3}
    assert any("שגיאת רשת" in e for e in profile_client.get("/api/scan/runs").json()[0]["errors"])
    profile_client.post("/api/scan")  # probed again, not cached as "not found"
    assert profile_client.get("/api/scan/runs").json()[0]["stats"]["discovery"]["catalog"]["probed"] == 3


def test_catalog_skips_boards_without_israel_jobs(profile_client, enabled, monkeypatch):
    foreign = {"jobs": [{"id": 1, "title": "Engineer", "location": {"name": "Austin, TX"}}]}

    def get(url, params):
        if "boards/acme/" in url:
            return foreign  # same slug, unrelated company abroad
        if url.endswith("/postings/beta"):
            return fx.LEVER  # Haifa / Remote
        raise BoardNotFound("404")
    monkeypatch.setattr(connectors, "http_get_json", get)
    profile_client.put("/api/preferences", json={**PREFS, "discover_web": False})
    profile_client.post("/api/scan")
    assert {s["name"] for s in profile_client.get("/api/sources").json()} == {"Beta Labs"}


def test_legacy_url_identifier_is_not_duplicated(profile_client, enabled):
    profile_client.post("/api/sources", json={"kind": "greenhouse", "name": "Acme", "identifier": "acme"})
    from app.db import SessionLocal
    from app.models import JobSource
    with SessionLocal() as db:  # simulate a source saved before identifiers were normalized
        db.query(JobSource).update({"identifier": "https://boards.greenhouse.io/acme"})
        db.commit()
    profile_client.put("/api/preferences", json={**PREFS, "discover_web": False})
    profile_client.post("/api/scan")
    assert [s["name"] for s in profile_client.get("/api/sources").json()].count("Acme") == 1
