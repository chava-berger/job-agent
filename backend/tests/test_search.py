from app.models import Job
from app.schemas import SearchPreferences
from app.services import connectors
from app.services.connectors import ComeetConnector, GreenhouseConnector, LeverConnector
from app.services.search import hard_filter
from tests import fixtures_sources as fx

PREFS = {"roles": ["Backend", "מפתח Backend"], "locations": ["Tel Aviv", "ירושלים"],
         "work_modes": ["remote", "hybrid", "onsite"], "exclude_companies": ["Delta"], "min_score": 0,
         "israel_only": False}  # the fixtures include a "Remote" job; the Israel rule has its own tests


def test_connectors_parse():
    gh = GreenhouseConnector().fetch("acme", "", "Acme", fx.fake_get)
    assert gh[0].title == "Backend Developer" and "PostgreSQL" in gh[0].description and "<" not in gh[0].description
    lv = LeverConnector().fetch("beta", "", "Beta", fx.fake_get)
    assert lv[0].work_mode == "remote" and lv[0].employment_type == "full_time" and lv[0].salary_max == 28000
    assert "Docker" in lv[0].description and lv[0].posted_at is not None
    cm = ComeetConnector().fetch("C1", "tok", "Gamma", fx.fake_get)
    assert cm[0].work_mode == "hybrid" and cm[0].location == "ירושלים" and "PostgreSQL" in cm[0].description


def _job(**kw):
    base = dict(title="Backend Developer", company="Acme", location="Tel Aviv, Israel", work_mode="",
                employment_type="", seniority="", salary_min=None, salary_max=None)
    return Job(**{**base, **kw})


def test_hard_filter():
    p = SearchPreferences(**PREFS, min_salary=25000, employment_types=["full_time"])
    assert hard_filter(_job(), p) == ""
    assert "חסימה" in hard_filter(_job(company="Delta Ltd"), p)
    assert "התפקיד" in hard_filter(_job(title="Sales Manager"), p)
    assert "מיקום" in hard_filter(_job(location="Haifa"), p)
    assert hard_filter(_job(location="Remote, US", work_mode="remote"), p) == ""  # remote ignores location
    assert hard_filter(_job(location="תל אביב"), p) == ""  # hebrew/english city aliases
    assert "שכר" in hard_filter(_job(salary_max=18000), p)
    assert hard_filter(_job(salary_max=18000), p, salary_currency="USD") == ""  # can't compare currencies
    assert "סוג משרה" in hard_filter(_job(employment_type="part_time"), p)
    strict = SearchPreferences(**{**PREFS, "israel_only": True})
    assert "ישראל" in hard_filter(_job(location="Remote, US", work_mode="remote"), strict)
    assert "ישראל" in hard_filter(_job(location="London, UK"), strict)
    assert hard_filter(_job(location="Remote - Israel", work_mode="remote"), strict) == ""


def _setup(client, monkeypatch):
    monkeypatch.setattr(connectors, "http_get_json", fx.fake_get)
    assert client.put("/api/preferences", json=PREFS).status_code == 200
    for kind, ident, name, tok in [("greenhouse", "acme", "Acme", ""), ("lever", "beta", "Beta", ""),
                                   ("comeet", "C1", "Gamma", "tok")]:
        r = client.post("/api/sources", json={"kind": kind, "identifier": ident, "name": name, "token": tok})
        assert r.status_code == 201


def test_scan_board_and_digest(profile_client, monkeypatch):
    client = profile_client
    _setup(client, monkeypatch)
    assert client.post("/api/sources/3/test").json()["count"] == 2

    assert client.post("/api/scan").status_code == 202  # runs as a background task in the test client
    run = client.get("/api/scan/runs").json()[0]
    assert run["finished_at"] and run["errors"] == []
    s = run["stats"]
    assert s["fetched"] == 6 and s["new"] == 5 and s["duplicates"] == 1
    assert s["filtered"] == 2  # sales manager (role) + Haifa (location)

    board = client.get("/api/board").json()
    assert [j["company"] for j in board].count("Gamma") == 1
    assert all(j["score"] is not None for j in board)
    assert board == sorted(board, key=lambda j: -j["score"])
    assert board[0]["pros"]
    hidden = client.get("/api/board?show_hidden=true").json()
    assert {j["filtered_out"] != "" for j in hidden} == {True, False}

    # a second scan finds only duplicates
    client.post("/api/scan")
    s2 = client.get("/api/scan/runs").json()[0]["stats"]
    assert s2["new"] == 0 and s2["duplicates"] == 6

    # interested / not relevant
    jid = board[0]["id"]
    assert client.patch(f"/api/jobs/{jid}/status", json={"status": "not_relevant"}).status_code == 200
    assert jid not in [j["id"] for j in client.get("/api/board").json()]
    assert jid in [j["id"] for j in client.get("/api/board?status=not_relevant").json()]

    d = client.post("/api/digest").json()
    assert d["channels"] == ["app"] and "משרות" in d["title"] and "/board" in d["body"]


def test_auto_documents(profile_client, monkeypatch):
    client = profile_client
    _setup(client, monkeypatch)
    client.put("/api/preferences", json={**PREFS, "auto_documents_min_score": 0})
    client.post("/api/scan")
    run = client.get("/api/scan/runs").json()[0]
    assert run["stats"]["documents"] == 6  # 3 jobs x (resume + letter)
    assert all(len(j["document_ids"]) == 2 for j in client.get("/api/board").json())


def test_source_error_is_reported(profile_client, monkeypatch):
    def broken(url, params):
        raise connectors.ConnectorError("לוח המשרות לא נמצא (404). בדקו את המזהה.")
    monkeypatch.setattr(connectors, "http_get_json", broken)
    profile_client.post("/api/sources", json={"kind": "lever", "identifier": "nope", "name": "Nope"})
    profile_client.post("/api/scan")
    run = profile_client.get("/api/scan/runs").json()[0]
    assert run["errors"] and "Nope" in run["errors"][0]
    assert "404" in profile_client.get("/api/sources").json()[0]["last_error"]


def test_identifier_from_url():
    n = connectors.normalize_identifier
    assert n("greenhouse", "https://boards.greenhouse.io/acme") == ("acme", "")
    assert n("greenhouse", "https://job-boards.greenhouse.io/acme/jobs/123") == ("acme", "")
    assert n("greenhouse", "https://boards.greenhouse.io/embed/job_board?for=acme") == ("acme", "")
    assert n("greenhouse", "acme") == ("acme", "")
    assert n("lever", "https://jobs.lever.co/beta/abc-123") == ("beta", "")
    assert n("lever", "jobs.eu.lever.co/beta") == ("eu:beta", "")
    assert n("comeet", "https://www.comeet.com/jobs/gamma/A1.B23", "tok") == ("A1.B23", "tok")
    assert n("comeet", "https://www.comeet.co/careers-api/2.0/company/A1.B23/positions?token=XYZ") == ("A1.B23", "XYZ")
    urls = []
    LeverConnector().fetch("eu:beta", "", "Beta", lambda u, p: urls.append(u) or fx.LEVER)
    assert urls == ["https://api.eu.lever.co/v0/postings/beta"]


def test_source_url_saved_as_identifier(profile_client, monkeypatch):
    monkeypatch.setattr(connectors, "http_get_json", fx.fake_get)
    r = profile_client.post("/api/sources", json={"kind": "greenhouse", "name": "Acme",
                                                  "identifier": "https://boards.greenhouse.io/acme"})
    assert r.json()["identifier"] == "acme"


def test_scan_without_sources_says_so(profile_client):
    profile_client.post("/api/scan")
    run = profile_client.get("/api/scan/runs").json()[0]
    assert run["finished_at"] and "אין מקורות" in run["errors"][0]


def test_unexpected_error_does_not_stop_scan(profile_client, monkeypatch):
    def get(url, params):
        if "lever" in url:
            raise KeyError("boom")
        return fx.fake_get(url, params)
    monkeypatch.setattr(connectors, "http_get_json", get)
    for kind, ident, name in [("lever", "beta", "Beta"), ("greenhouse", "acme", "Acme")]:
        profile_client.post("/api/sources", json={"kind": kind, "identifier": ident, "name": name})
    profile_client.post("/api/scan")
    run = profile_client.get("/api/scan/runs").json()[0]
    assert run["finished_at"] and any("Beta" in e and "KeyError" in e for e in run["errors"])
    per = {d["name"]: d for d in run["stats"]["per_source"]}
    assert per["Acme"]["fetched"] > 0 and per["Acme"]["error"] == "" and per["Beta"]["error"]
    assert run["stats"]["visible"] + run["stats"]["low_score"] + run["stats"]["filtered"] == run["stats"]["new"]


def test_in_israel():
    from app.services.search import in_israel
    for loc in ["Tel Aviv, Israel", "תל אביב", "Herzliya", "Remote - Israel", "בני ברק", "Petah Tikva, IL"]:
        assert in_israel(loc), loc
    for loc in ["Chicago, IL", "London", "Remote", "", "Lodz, Poland", "New York"]:
        assert not in_israel(loc), loc


def test_israel_only_filter(profile_client, monkeypatch):
    abroad = {"jobs": [
        {"id": 1, "title": "Backend Developer", "location": {"name": "Berlin, Germany"}, "content": "Python",
         "absolute_url": "https://x/1"},
        {"id": 2, "title": "Backend Engineer", "location": {"name": "Remote"}, "content": "Python",
         "absolute_url": "https://x/2"}]}
    israeli_with_remote = {"jobs": [
        {"id": 3, "title": "Backend Developer", "location": {"name": "Tel Aviv"}, "content": "Python",
         "absolute_url": "https://y/3"},
        {"id": 4, "title": "Backend Engineer", "location": {"name": "Remote, Europe"}, "content": "Python",
         "absolute_url": "https://y/4"}]}

    def get(url, params):
        return abroad if "/foreignco/" in url else israeli_with_remote
    monkeypatch.setattr(connectors, "http_get_json", get)
    c = profile_client
    prefs = {"roles": ["Backend"], "min_score": 0, "work_modes": [], "locations": []}
    c.put("/api/preferences", json=prefs)
    c.post("/api/sources", json={"kind": "greenhouse", "identifier": "foreignco", "name": "ForeignCo"})
    c.post("/api/sources", json={"kind": "greenhouse", "identifier": "ilco", "name": "ILCo"})
    c.post("/api/scan")
    board = c.get("/api/board").json()
    assert [(j["company"], j["location"]) for j in board] == [("ILCo", "Tel Aviv")]
    hidden = [j for j in c.get("/api/board?show_hidden=true").json() if j["filtered_out"]]
    # jobs abroad are hidden even at a company that also hires in Israel
    assert len(hidden) == 3 and all("ישראל" in j["filtered_out"] for j in hidden)

    # turning the rule off brings existing jobs back on the next scan, and on again hides them
    c.put("/api/preferences", json={**prefs, "israel_only": False})
    c.post("/api/scan")
    assert len(c.get("/api/board").json()) == 4
    c.put("/api/preferences", json=prefs)
    c.post("/api/scan")
    assert len(c.get("/api/board").json()) == 1


def test_source_identifier_is_validated(client):
    for bad in ("../../v1/boards/foo", "acme?x=1", "a b", "acme/jobs"):
        r = client.post("/api/sources", json={"kind": "greenhouse", "identifier": bad, "name": "x"})
        assert r.status_code == 422, bad
    ok = client.post("/api/sources", json={"kind": "greenhouse", "identifier": "https://boards.greenhouse.io/acme", "name": "x"})
    assert ok.status_code == 201 and ok.json()["identifier"] == "acme"
    eu = client.post("/api/sources", json={"kind": "lever", "identifier": "https://jobs.eu.lever.co/beta", "name": "b"})
    assert eu.status_code == 201 and eu.json()["identifier"] == "eu:beta"
    cm = client.post("/api/sources", json={"kind": "comeet", "identifier": "12.ABC", "token": "T0K-en", "name": "c"})
    assert cm.status_code == 201


def test_query_params_are_validated(client):
    assert client.get("/api/applications?view=bogus").status_code == 422
    assert client.get("/api/scan/runs?limit=-5").status_code == 422
    assert client.get("/api/scan/runs?limit=500").status_code == 422
    assert client.get("/api/board?status=weird").status_code == 422
    for ok in ("/api/applications?view=queue", "/api/scan/runs?limit=50", "/api/board?status=all"):
        assert client.get(ok).status_code == 200
