"""Job source connectors behind one interface.

Each connector turns a company careers board into a list of `RawJob`s. All three use public,
documented careers APIs that companies expose for their own job pages, not scraping:
  * Greenhouse Job Board API:  GET https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true
  * Lever Postings API:         GET https://api.lever.co/v0/postings/{company}?mode=json
  * Comeet Careers API:         GET https://www.comeet.co/careers-api/2.0/company/{uid}/positions?token=..&details=true
To add a source, implement `fetch_raw` + `parse` and register it in CONNECTORS.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Protocol

import httpx

USER_AGENT = "job-agent/0.2 (personal job search)"
TIMEOUT = 20.0


@dataclass
class RawJob:
    external_id: str
    title: str
    company: str
    url: str
    description: str
    location: str = ""
    work_mode: str = ""
    employment_type: str = ""
    seniority: str = ""
    department: str = ""
    salary_min: int | None = None
    salary_max: int | None = None
    posted_at: datetime | None = None
    extra: dict = field(default_factory=dict)


class ConnectorError(RuntimeError):
    pass


Fetch = Callable[[str, dict], Any]  # (url, params) -> parsed JSON


def http_get_json(url: str, params: dict) -> Any:
    try:
        r = httpx.get(url, params=params, timeout=TIMEOUT, headers={"User-Agent": USER_AGENT},
                      follow_redirects=True)
    except httpx.HTTPError as e:
        raise ConnectorError(f"שגיאת רשת: {e.__class__.__name__}") from e
    if r.status_code == 404:
        raise ConnectorError("לוח המשרות לא נמצא (404). בדקו את המזהה.")
    if r.status_code in (401, 403):
        raise ConnectorError(f"אין הרשאה ({r.status_code}). בדקו את הטוקן.")
    if r.status_code >= 400:
        raise ConnectorError(f"שגיאה {r.status_code} מהמקור")
    try:
        return r.json()
    except ValueError as e:
        raise ConnectorError("המקור לא החזיר JSON") from e


class Connector(Protocol):
    kind: str

    def fetch(self, identifier: str, token: str, company: str, get: Fetch = http_get_json) -> list[RawJob]: ...


# ------------------------------------------------------------------ helpers

TAG_RE = re.compile(r"<[^>]+>")


def html_to_text(s: str | None) -> str:
    if not s:
        return ""
    s = html.unescape(s)  # greenhouse double-escapes its HTML
    s = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</h\d>|</div>", "\n", s)
    s = re.sub(r"(?i)<li[^>]*>", "- ", s)
    s = TAG_RE.sub("", html.unescape(s))
    s = re.sub(r"[ \t\u00a0]+", " ", s)
    return re.sub(r"\n\s*\n+", "\n", s).strip()


def norm_work_mode(*values: str | None) -> str:
    text = " ".join(v for v in values if v).lower()
    if re.search(r"remote|מרחוק|from home", text):
        return "hybrid" if "hybrid" in text else "remote"
    if re.search(r"hybrid|היברידי", text):
        return "hybrid"
    if re.search(r"on.?site|in.?office|office|onsite|משרד", text):
        return "onsite"
    return ""


def norm_employment(value: str | None) -> str:
    v = (value or "").lower()
    for key, pats in {
        "full_time": ["full", "מלאה"], "part_time": ["part", "חלקית"], "contract": ["contract", "freelance"],
        "internship": ["intern", "student", "סטודנט"], "temporary": ["temp"],
    }.items():
        if any(p in v for p in pats):
            return key
    return ""


def norm_seniority(value: str | None, title: str = "") -> str:
    v = f"{value or ''} {title}".lower()
    for key, pats in [("manager", ["manager", "head of", "director", "מנהל"]), ("lead", ["lead", "principal", "staff", "ראש צוות"]),
                      ("senior", ["senior", "sr.", "בכיר"]), ("junior", ["junior", "jr.", "ג'וניור", "ג׳וניור"]),
                      ("entry", ["entry", "intern", "graduate", "student", "סטודנט", "ללא ניסיון"]), ("mid", ["mid"])]:
        if any(p in v for p in pats):
            return key
    return ""


def parse_dt(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)):  # lever: epoch milliseconds
            return datetime.fromtimestamp(value / 1000, tz=timezone.utc)
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (ValueError, OSError):
        return None


# ------------------------------------------------------------------ connectors

class GreenhouseConnector:
    kind = "greenhouse"

    def fetch(self, identifier, token, company, get=http_get_json):
        data = get(f"https://boards-api.greenhouse.io/v1/boards/{identifier}/jobs", {"content": "true"})
        return [self.parse(j, company) for j in data.get("jobs", [])]

    @staticmethod
    def parse(j: dict, company: str) -> RawJob:
        location = (j.get("location") or {}).get("name", "") or ""
        description = html_to_text(j.get("content"))
        depts = ", ".join(d.get("name", "") for d in j.get("departments") or [] if d.get("name"))
        return RawJob(
            external_id=str(j.get("id", "")), title=(j.get("title") or "").strip(), company=company,
            url=j.get("absolute_url", ""), description=description, location=location,
            work_mode=norm_work_mode(location, j.get("title")), department=depts,
            seniority=norm_seniority(None, j.get("title", "")), posted_at=parse_dt(j.get("updated_at")),
        )


class LeverConnector:
    kind = "lever"

    def fetch(self, identifier, token, company, get=http_get_json):
        data = get(f"https://api.lever.co/v0/postings/{identifier}", {"mode": "json"})
        if not isinstance(data, list):
            raise ConnectorError("תשובה לא צפויה מ-Lever")
        return [self.parse(j, company) for j in data]

    @staticmethod
    def parse(j: dict, company: str) -> RawJob:
        cats = j.get("categories") or {}
        parts = [j.get("descriptionPlain") or html_to_text(j.get("description"))]
        for lst in j.get("lists") or []:
            parts.append(lst.get("text", ""))
            parts.append(html_to_text(lst.get("content")))
        parts.append(j.get("additionalPlain") or "")
        salary = j.get("salaryRange") or {}
        return RawJob(
            external_id=str(j.get("id", "")), title=(j.get("text") or "").strip(), company=company,
            url=j.get("hostedUrl", ""), description="\n".join(p for p in parts if p).strip(),
            location=cats.get("location", "") or "",
            work_mode=norm_work_mode(j.get("workplaceType"), cats.get("location")),
            employment_type=norm_employment(cats.get("commitment")), department=cats.get("team", "") or "",
            seniority=norm_seniority(None, j.get("text", "")),
            salary_min=salary.get("min"), salary_max=salary.get("max"), posted_at=parse_dt(j.get("createdAt")),
            extra={"salary_currency": salary.get("currency"), "salary_interval": salary.get("interval")},
        )


class ComeetConnector:
    kind = "comeet"

    def fetch(self, identifier, token, company, get=http_get_json):
        if not token:
            raise ConnectorError("ל-Comeet צריך גם טוקן (מופיע בקוד של עמוד המשרות של החברה).")
        data = get(f"https://www.comeet.co/careers-api/2.0/company/{identifier}/positions",
                   {"token": token, "details": "true"})
        if not isinstance(data, list):
            raise ConnectorError("תשובה לא צפויה מ-Comeet")
        return [self.parse(j, company) for j in data]

    @staticmethod
    def parse(j: dict, company: str) -> RawJob:
        loc = j.get("location") or {}
        location = loc.get("name") or ", ".join(x for x in [loc.get("city"), loc.get("country")] if x)
        details = sorted(j.get("details") or [], key=lambda d: d.get("order", 0))
        description = "\n".join(f"{d.get('name', '')}\n{html_to_text(d.get('value'))}" for d in details).strip()
        return RawJob(
            external_id=str(j.get("uid", "")), title=(j.get("name") or "").strip(), company=company,
            url=j.get("url_active_page") or j.get("url_comeet_hosted_page") or "", description=description,
            location=location or "", work_mode=norm_work_mode(j.get("workplace_type"), location),
            employment_type=norm_employment(j.get("employment_type")),
            seniority=norm_seniority(j.get("experience_level"), j.get("name", "")),
            department=j.get("department") or "", posted_at=parse_dt(j.get("time_updated")),
        )


CONNECTORS: dict[str, Connector] = {c.kind: c for c in (GreenhouseConnector(), LeverConnector(), ComeetConnector())}
