"""PUT /api/preferences must accept what the form sends (empty numbers, decimals) and explain real errors."""

BASE = {"roles": ["Backend"], "locations": [], "work_modes": [], "employment_types": [], "seniority": [],
        "include_companies": [], "exclude_companies": [], "exclude_keywords": [], "auto_documents_tone": "professional",
        "digest_enabled": True, "applications_paused": False}


def test_form_values_are_normalized(client):
    r = client.put("/api/preferences", json={**BASE, "min_salary": "", "min_score": "", "daily_application_limit": None,
                                             "auto_documents_min_score": ""})
    assert r.status_code == 200, r.text
    assert r.json()["min_salary"] is None and r.json()["min_score"] == 50 and r.json()["daily_application_limit"] == 10
    r = client.put("/api/preferences", json={**BASE, "min_salary": 18000.5, "min_score": "60",
                                             "daily_application_limit": 5, "auto_documents_min_score": 80.0})
    assert r.status_code == 200, r.text
    assert r.json()["min_salary"] == 18000 and r.json()["min_score"] == 60
    # old clients that don't send the phase 3 fields still work
    assert client.put("/api/preferences", json={"roles": ["x"]}).status_code == 200


def test_invalid_values_get_a_readable_error(client):
    r = client.put("/api/preferences", json={**BASE, "daily_application_limit": 500, "work_modes": ["moon"]})
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert isinstance(detail, str)
    assert "מגבלת הגשות ליום" in detail and "אופן עבודה" in detail
    assert r.json()["errors"]  # raw pydantic errors stay available


def test_api_token_required_when_configured(client, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "api_token", "s3cret")
    assert client.get("/api/preferences").status_code == 401
    assert client.get("/api/preferences", headers={"X-API-Token": "wrong"}).status_code == 401
    assert client.get("/api/preferences", headers={"X-API-Token": "s3cret"}).status_code == 200
    assert client.get("/api/preferences", headers={"Authorization": "Bearer s3cret"}).status_code == 200
    assert client.get("/api/health").status_code == 200
    monkeypatch.setattr(get_settings(), "api_token", "")
    assert client.get("/api/preferences").status_code == 200
