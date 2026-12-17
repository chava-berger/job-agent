"""Sample payloads in the shape of the public careers APIs (trimmed)."""

GREENHOUSE = {"jobs": [
    {"id": 101, "title": "Backend Developer", "updated_at": "2026-12-16T09:00:00-05:00",
     "location": {"name": "Tel Aviv, Israel"}, "absolute_url": "https://boards.greenhouse.io/acme/jobs/101",
     "content": "&lt;p&gt;We are looking for a Backend Developer.&lt;/p&gt;&lt;ul&gt;&lt;li&gt;3+ years of Python&lt;/li&gt;"
                "&lt;li&gt;PostgreSQL and Docker&lt;/li&gt;&lt;li&gt;Kubernetes - advantage&lt;/li&gt;&lt;/ul&gt;",
     "departments": [{"name": "R&D"}]},
    {"id": 102, "title": "Senior Sales Manager", "updated_at": "2026-12-16T09:00:00Z",
     "location": {"name": "Tel Aviv, Israel"}, "absolute_url": "https://boards.greenhouse.io/acme/jobs/102",
     "content": "&lt;p&gt;B2B sales&lt;/p&gt;", "departments": []},
]}

LEVER = [
    {"id": "lv-1", "text": "Python Backend Engineer", "hostedUrl": "https://jobs.lever.co/beta/lv-1",
     "categories": {"location": "Remote", "team": "Platform", "commitment": "Full-time"},
     "workplaceType": "remote", "createdAt": 1765900000000,
     "descriptionPlain": "Build APIs with Python and FastAPI.",
     "lists": [{"text": "Requirements", "content": "<li>Python</li><li>Docker</li><li>AWS</li>"}],
     "additionalPlain": "", "salaryRange": {"min": 20000, "max": 28000, "currency": "ILS", "interval": "per-month-salary"}},
    {"id": "lv-2", "text": "Backend Developer", "hostedUrl": "https://jobs.lever.co/beta/lv-2",
     "categories": {"location": "Haifa", "commitment": "Full-time"}, "workplaceType": "on-site",
     "descriptionPlain": "Java backend", "lists": [], "createdAt": 1765900000000},
]

COMEET = [
    {"uid": "C1.ABC", "name": "מפתח/ת Backend", "department": "פיתוח",
     "location": {"name": "ירושלים", "city": "Jerusalem", "country": "IL"}, "employment_type": "Full-time",
     "experience_level": "Mid-level", "workplace_type": "Hybrid",
     "url_active_page": "https://www.comeet.com/jobs/gamma/C1.ABC", "time_updated": "2026-12-15T10:00:00Z",
     "details": [{"name": "תיאור", "value": "<p>פיתוח שירותי Backend</p>", "order": 1},
                 {"name": "דרישות", "value": "<ul><li>Python</li><li>PostgreSQL</li></ul>", "order": 2}]},
    # same job posted twice by the company -> must be deduplicated
    {"uid": "C1.ABD", "name": "מפתח/ת Backend", "department": "פיתוח",
     "location": {"name": "ירושלים"}, "employment_type": "Full-time", "details": []},
]


def fake_get(url: str, params: dict):
    if "greenhouse" in url:
        return GREENHOUSE
    if "lever" in url:
        return LEVER
    if "comeet" in url:
        assert params.get("token") == "tok"
        return COMEET
    raise AssertionError(url)
