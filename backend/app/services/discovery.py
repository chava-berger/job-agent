"""Automatic source discovery: find careers boards without the user adding them by hand.

Two complementary ways, both feeding regular `JobSource` rows (origin "catalog" / "web") that the normal scan
then fetches, filters and scores:

* Catalog (free): for each company in `company_catalog.CATALOG`, guess board ids from its name and probe the
  public Greenhouse and Lever APIs. Results are cached in `DiscoveryProbe` for 30 days.
* Web (Gemini + Google Search): ask Gemini, grounded in Google Search, for current postings matching the
  user's roles and locations on Greenhouse / Lever / Comeet, then turn the posting URLs into boards. Runs at
  most once per DISCOVERY_WEB_MIN_HOURS because grounded requests are billed beyond a daily free quota.

A source the user deletes is remembered as "removed" and never re-added.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import DiscoveryProbe, JobSource
from app.schemas import SearchPreferences
from app.services.company_catalog import CATALOG
from app.services.connectors import CONNECTORS, BoardNotFound, Fetch, normalize_identifier
from app.services.search import CITY_ALIASES
from app.services.textutil import normalize

log = logging.getLogger(__name__)

CATALOG_TTL = timedelta(days=30)
WEB_PROBE_KEY = "web:last_run"
URL_RE = re.compile(r"https?://[^\s<>\"')\]]+")
BOARD_HOST_RE = re.compile(r"(greenhouse\.io|lever\.co|comeet\.(com|co))", re.I)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def slug_candidates(entry: dict) -> list[str]:
    name = entry["name"].lower()
    out = list(entry.get("slugs") or [])
    out += [re.sub(r"[^a-z0-9]", "", name), re.sub(r"[^a-z0-9]+", "-", name).strip("-")]
    return list(dict.fromkeys(s for s in out if s))


def _probe(db: Session, key: str) -> DiscoveryProbe | None:
    return db.scalars(select(DiscoveryProbe).where(DiscoveryProbe.key == key)).first()


def _set_probe(db: Session, key: str, status: str, kind: str = "", identifier: str = "") -> None:
    p = _probe(db, key) or DiscoveryProbe(key=key)
    p.status, p.kind, p.identifier, p.checked_at = status, kind, identifier, _now()
    db.add(p)


def mark_removed(db: Session, src: JobSource) -> None:
    """Called when the user deletes a source, so discovery does not bring it back."""
    _set_probe(db, f"{src.kind}:{src.identifier.lower()}", "removed", src.kind, src.identifier)


def _source_exists(db: Session, kind: str, identifier: str) -> bool:
    if (p := _probe(db, f"{kind}:{identifier.lower()}")) is not None and p.status == "removed":
        return True
    rows = db.scalars(select(JobSource).where(JobSource.kind == kind)).all()
    # sources saved before URL normalization may hold a full careers-page URL
    return any(normalize_identifier(kind, r.identifier)[0].lower() == identifier.lower() for r in rows)


def _add_source(db: Session, kind: str, identifier: str, name: str, origin: str, token: str = "") -> JobSource:
    src = JobSource(kind=kind, identifier=identifier, name=name, token=token, origin=origin, enabled=True)
    db.add(src)
    _set_probe(db, f"{kind}:{identifier.lower()}", "found", kind, identifier)
    return src


# ------------------------------------------------------------------ catalog

ISRAEL_TERMS = [a for group in CITY_ALIASES for a in group if len(a) > 2] + ["remote - israel"]


def _in_israel(location: str) -> bool:
    loc = normalize(location or "")
    return any(normalize(t) in loc for t in ISRAEL_TERMS)


def has_open_jobs(kind: str, slug: str, get: Fetch) -> bool:
    """Does this board exist and have open jobs in Israel? List endpoints, no job bodies.

    The location check keeps a slug that happens to belong to an unrelated company abroad (short names like
    "via" or "port") from being added. Network/server errors propagate so they are not cached.
    """
    try:
        if kind == "greenhouse":
            data = get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", {})
            jobs = data.get("jobs") if isinstance(data, dict) else None
            locs = [((j.get("location") or {}).get("name", "") if isinstance(j.get("location"), dict) else "")
                    for j in jobs or [] if isinstance(j, dict)]
        else:
            data = get(f"https://api.lever.co/v0/postings/{slug}", {"mode": "json"})
            locs = [((j.get("categories") or {}).get("location", "") or "")
                    for j in data if isinstance(j, dict)] if isinstance(data, list) else []
        return any(_in_israel(x) for x in locs)
    except BoardNotFound:
        return False


def discover_catalog(db: Session, get: Fetch, limit: int) -> dict:
    """Probe up to `limit` catalog companies that were not checked in the last 30 days."""
    stats = {"probed": 0, "found": 0, "errors": 0}
    for entry in CATALOG:
        if stats["probed"] >= limit:
            break
        key = f"catalog:{entry['name'].lower()}"
        p = _probe(db, key)
        if p is not None and p.status != "error" and _aware(p.checked_at) > _now() - CATALOG_TTL:
            continue
        stats["probed"] += 1
        found = None
        try:
            for slug in slug_candidates(entry):
                for kind in ("greenhouse", "lever"):
                    if has_open_jobs(kind, slug, get):
                        found = (kind, slug)
                        break
                if found:
                    break
        except Exception as e:  # noqa: BLE001 - network/server failure: retry on the next scan, don't cache
            log.warning("catalog probe for %s failed: %s", entry["name"], e)
            _set_probe(db, key, "error")
            db.commit()
            stats["errors"] += 1
            if stats["errors"] >= 3 and not stats["found"]:
                break  # looks like no network to the careers APIs; stop instead of waiting on every company
            continue
        if found:
            _set_probe(db, key, "found", *found)
            if not _source_exists(db, *found):
                _add_source(db, found[0], found[1], entry["name"], "catalog")
                stats["found"] += 1
        else:
            _set_probe(db, key, "not_found")
        db.commit()
    log.info("catalog discovery: %s", stats)
    return stats


# ------------------------------------------------------------------ web (Gemini + Google Search)

def board_from_url(url: str, get_page=None) -> tuple[str, str, str] | None:
    """Map a posting or board URL to (kind, identifier, token). Comeet needs a token from the page itself."""
    u = url.lower()
    if "greenhouse.io" in u:
        ident, _ = normalize_identifier("greenhouse", url)
        return ("greenhouse", ident, "") if ident and "://" not in ident else None
    if "lever.co" in u:
        ident, _ = normalize_identifier("lever", url)
        return ("lever", ident, "") if ident and "://" not in ident else None
    if "comeet.co" in u:
        ident, token = normalize_identifier("comeet", url)
        if "://" in ident:
            return None
        if not token and get_page is not None:
            token = comeet_token_from_page(get_page(url))
        return ("comeet", ident, token) if token else None
    return None


def comeet_token_from_page(html: str) -> str:
    """Comeet careers pages embed the public careers-api token in their page data."""
    m = re.search(r'"token"\s*:\s*"([0-9A-Fa-f]{16,})"', html or "") or \
        re.search(r"token=([0-9A-Fa-f]{16,})", html or "")
    return m.group(1) if m else ""


def http_get_text(url: str) -> str:
    try:
        r = httpx.get(url, timeout=20, follow_redirects=True, headers={"User-Agent": "job-agent/0.3 (personal job search)"})
        return r.text if r.status_code < 400 else ""
    except httpx.HTTPError:
        return ""


def resolve_redirect(url: str) -> str:
    """Grounding chunks point at a Google redirect; follow it to the real page URL."""
    try:
        r = httpx.head(url, timeout=10, follow_redirects=True)
        return str(r.url)
    except httpx.HTTPError:
        return ""


def web_prompt(prefs: SearchPreferences, profile_title: str) -> str:
    roles = ", ".join(prefs.roles) or profile_title or "software developer"
    places = ", ".join(prefs.locations) or "Israel"
    modes = ", ".join(prefs.work_modes)
    return (
        f"Find currently open job postings for these roles: {roles}. Location: {places}"
        + (f" (work mode: {modes})" if modes else "")
        + ". Only postings hosted on boards.greenhouse.io, job-boards.greenhouse.io, jobs.lever.co or "
          "comeet.com/jobs. Search with queries like site:jobs.lever.co, site:boards.greenhouse.io and "
          "site:comeet.com/jobs combined with the role and location. "
          "Answer with a plain list: one line per posting, company name then the full posting URL. "
          "Include as many distinct companies as you can find (up to 30). Do not invent URLs."
    )


def discover_web(db: Session, prefs: SearchPreferences, profile_title: str, get: Fetch, search=None,
                 get_page=None, resolve=None, force: bool = False) -> dict:
    """`search(prompt) -> (text, urls)`; defaults to Gemini with Google Search grounding."""
    settings = get_settings()
    stats: dict = {"ran": False, "urls": 0, "found": 0, "error": ""}
    last = _probe(db, WEB_PROBE_KEY)
    if not force and last is not None and _aware(last.checked_at) > _now() - timedelta(hours=settings.discovery_web_min_hours):
        stats["skipped"] = "רץ לאחרונה"
        return stats
    if search is None:
        if not settings.gemini_api_key:
            stats["skipped"] = "אין GEMINI_API_KEY"
            return stats
        from app.llm import GeminiLLM

        search = GeminiLLM(settings.gemini_api_key, settings.gemini_writing_model, settings.gemini_scoring_model,
                           db).web_search
    stats["ran"] = True
    _set_probe(db, WEB_PROBE_KEY, "found")  # count the attempt even if it fails, so a bad key isn't retried every scan
    db.commit()
    try:
        text, urls = search(web_prompt(prefs, profile_title))
    except Exception as e:  # noqa: BLE001
        log.warning("web discovery failed: %s", e)
        stats["error"] = str(e)
        return stats
    resolve = resolve or resolve_redirect
    candidates = list(URL_RE.findall(text or ""))
    for u in urls:
        candidates.append(u if BOARD_HOST_RE.search(u) else resolve(u))
    names = _names_from_text(text or "")
    seen: set[tuple[str, str]] = set()
    for url in candidates:
        if not url or not BOARD_HOST_RE.search(url):
            continue
        stats["urls"] += 1
        board = board_from_url(url.rstrip(".,;"), get_page or http_get_text)
        if board is None or (board[0], board[1].lower()) in seen:
            continue
        seen.add((board[0], board[1].lower()))
        kind, ident, token = board
        if _source_exists(db, kind, ident):
            continue
        try:
            jobs = CONNECTORS[kind].fetch(ident, token, ident, get)
        except Exception:  # noqa: BLE001 - only keep boards that actually answer
            continue
        if not jobs:
            continue
        name = names.get(url.rstrip(".,;")) or _pretty(ident)
        _add_source(db, kind, ident, name, "web", token)
        stats["found"] += 1
        if stats["found"] >= settings.discovery_web_max_sources:
            break
    db.commit()
    log.info("web discovery: %s", stats)
    return stats


def _names_from_text(text: str) -> dict[str, str]:
    """'Acme - https://...' lines -> {url: 'Acme'}."""
    out = {}
    for line in text.splitlines():
        m = URL_RE.search(line)
        if m:
            name = re.sub(r"^[\s*\-\d.)]+", "", line[: m.start()]).strip(" :-–|*")
            if 0 < len(name) <= 60:
                out[m.group(0).rstrip(".,;")] = name
    return out


def _pretty(ident: str) -> str:
    ident = ident.removeprefix("eu:")
    return ident.replace("-", " ").title() if not re.fullmatch(r"[0-9A-F]{2}\.[0-9A-F]+", ident, re.I) else ident


def run_discovery(db: Session, prefs: SearchPreferences, profile_title: str, get: Fetch, **web_kw) -> dict:
    settings = get_settings()
    out: dict = {}
    if not settings.discovery_enabled:
        return out
    if prefs.discover_catalog:
        out["catalog"] = discover_catalog(db, get, settings.discovery_catalog_probes_per_scan)
    if prefs.discover_web:
        out["web"] = discover_web(db, prefs, profile_title, get, **web_kw)
    return out
