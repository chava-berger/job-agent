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
from datetime import datetime, UTC
from typing import Any, Protocol
from collections.abc import Callable
from urllib.parse import parse_qs, urlparse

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


class BoardNotFound(ConnectorError):
    """The board id does not exist (HTTP 404), as opposed to a network or server failure."""


Fetch = Callable[[str, dict], Any]  # (url, params) -> parsed JSON


def http_get_json(url: str, params: dict) -> Any:
    try:
        r = httpx.get(url, params=params, timeout=TIMEOUT, headers={"User-Agent": USER_AGENT},
                      follow_redirects=True)
    except httpx.HTTPError as e:
        raise ConnectorError(f"שגיאת רשת: {e.__class__.__name__}") from e
    if r.status_code == 404:
        raise BoardNotFound("לוח המשרות לא נמצא (404). בדקו את המזהה.")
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
            return datetime.fromtimestamp(value / 1000, tz=UTC)
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    except (ValueError, OSError):
        return None


def normalize_identifier(kind: str, value: str, token: str = "") -> tuple[str, str]:
    """Accept either a bare board id or any careers-page/API URL and return (identifier, token).

    Users tend to paste the URL of the careers page; a URL as identifier gives a 404 from the API.
    """
    v = (value or "").strip().strip("/")
    if "://" not in v and not re.match(r"^[\w.-]+\.(io|co|com)/", v):
        return v, token
    u = urlparse(v if "://" in v else f"https://{v}")
    host = (u.hostname or "").lower()
    parts = [p for p in u.path.split("/") if p]
    qs = parse_qs(u.query)
    if kind == "greenhouse":
        if "for" in qs:  # boards.greenhouse.io/embed/job_board?for=acme
            return qs["for"][0], token
        if "boards" in parts and parts.index("boards") + 1 < len(parts):  # boards-api .../v1/boards/acme/jobs
            return parts[parts.index("boards") + 1], token
        if "greenhouse.io" in host and parts:
            return parts[0], token
    elif kind == "lever":
        if "lever.co" in host:
            if "postings" in parts and parts.index("postings") + 1 < len(parts):
                ident = parts[parts.index("postings") + 1]
            elif parts:
                ident = parts[0]
            else:
                return v, token
            return (f"eu:{ident}" if ".eu." in f".{host}" else ident), token
    elif kind == "comeet":
        tok = token or (qs.get("token") or [""])[0]
        if "company" in parts and parts.index("company") + 1 < len(parts):  # careers-api/2.0/company/UID/...
            return parts[parts.index("company") + 1], tok
        uid = next((p for p in reversed(parts) if re.fullmatch(r"[0-9A-F]{2}\.[0-9A-F]{3,}", p, re.I)), "")
        if uid:  # comeet.com/jobs/acme/12.ABC
            return uid, tok
    return v, token


IDENT_RX = re.compile(r"^(eu:)?[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
TOKEN_RX = re.compile(r"^[A-Za-z0-9._-]{0,256}$")


def check_identifier(identifier: str, token: str = "") -> None:
    """Board ids go into the API URL path: allow only plain id characters (no "/", "..", "?" or spaces)."""
    if not IDENT_RX.fullmatch(identifier or "") or ".." in identifier:
        raise ConnectorError("מזהה לא תקין. מזהה מכיל רק אותיות באנגלית, ספרות, נקודה, מקף וקו תחתון, "
                             "או הדביקו את כתובת עמוד המשרות.")
    if not TOKEN_RX.fullmatch(token or ""):
        raise ConnectorError("טוקן לא תקין. טוקן מכיל רק אותיות באנגלית, ספרות, נקודה, מקף וקו תחתון.")


def _parse_all(items: list, parse: Callable[[dict, str], RawJob], company: str) -> list[RawJob]:
    """Parse each posting on its own so one odd posting does not fail the whole source."""
    out, bad = [], 0
    for j in items:
        try:
            if isinstance(j, dict):
                out.append(parse(j, company))
            else:
                bad += 1
        except Exception:  # noqa: BLE001 - malformed posting from a third-party API
            bad += 1
    if items and not out:
        raise ConnectorError(f"לא הצלחתי לקרוא אף אחת מ-{len(items)} המשרות שהמקור החזיר")
    return out


# ------------------------------------------------------------------ connectors

class GreenhouseConnector:
    kind = "greenhouse"

    def fetch(self, identifier, token, company, get=http_get_json):
        identifier, _ = normalize_identifier(self.kind, identifier)
        check_identifier(identifier, "")
        data = get(f"https://boards-api.greenhouse.io/v1/boards/{identifier}/jobs", {"content": "true"})
        if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
            raise ConnectorError("תשובה לא צפויה מ-Greenhouse")
        return _parse_all(data["jobs"], self.parse, company)

    @staticmethod
    def parse(j: dict, company: str) -> RawJob:
        loc = j.get("location") or {}
        location = (loc.get("name", "") if isinstance(loc, dict) else str(loc)) or ""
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
        identifier, _ = normalize_identifier(self.kind, identifier)
        check_identifier(identifier, "")
        host = "api.lever.co"
        if identifier.startswith("eu:"):  # EU-hosted accounts (jobs.eu.lever.co) live on a separate API host
            host, identifier = "api.eu.lever.co", identifier[3:]
        data = get(f"https://{host}/v0/postings/{identifier}", {"mode": "json"})
        if not isinstance(data, list):
            raise ConnectorError("תשובה לא צפויה מ-Lever")
        return _parse_all(data, self.parse, company)

    @staticmethod
    def parse(j: dict, company: str) -> RawJob:
        cats = j.get("categories") or {}
        if not isinstance(cats, dict):
            cats = {}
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
        identifier, token = normalize_identifier(self.kind, identifier, token)
        check_identifier(identifier, token)
        if not token:
            raise ConnectorError("ל-Comeet צריך גם טוקן (מופיע בקוד של עמוד המשרות של החברה).")
        data = get(f"https://www.comeet.co/careers-api/2.0/company/{identifier}/positions",
                   {"token": token, "details": "true"})
        if not isinstance(data, list):
            raise ConnectorError("תשובה לא צפויה מ-Comeet")
        return _parse_all(data, self.parse, company)

    @staticmethod
    def parse(j: dict, company: str) -> RawJob:
        loc = j.get("location") or {}
        if isinstance(loc, str):
            loc = {"name": loc}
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
