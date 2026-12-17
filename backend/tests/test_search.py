from app.models import Job
from app.schemas import SearchPreferences
from app.services import connectors
from app.services.connectors import ComeetConnector, GreenhouseConnector, LeverConnector
from app.services.search import hard_filter
from tests import fixtures_sources as fx

PREFS = {"roles": ["Backend", "מפתח Backend"], "locations": ["Tel Aviv", "ירושלים"],
         "work_modes": ["remote", "hybrid", "onsite"], "exclude_companies": ["Delta"], "min_score": 0}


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
