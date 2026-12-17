"""Keyword extraction from a job description."""

import re

from pydantic import BaseModel, Field

from app.llm import LLM
from app.schemas import Keyword
from app.services.textutil import normalize, term_in_text

# A compact vocabulary for the offline extractor. Profile skills are added at runtime.
VOCAB = [
    # engineering
    "python", "java", "javascript", "typescript", "c#", "c++", "go", "golang", "rust", "ruby", "php", "kotlin", "swift",
    "sql", "nosql", "postgresql", "mysql", "mongodb", "redis", "elasticsearch", "kafka", "rabbitmq", "graphql", "rest",
    "react", "angular", "vue", "next.js", "node.js", "django", "flask", "fastapi", "spring", ".net", "html", "css",
    "aws", "azure", "gcp", "docker", "kubernetes", "terraform", "linux", "git", "ci/cd", "jenkins", "microservices",
    "machine learning", "deep learning", "nlp", "llm", "data analysis", "pandas", "spark", "airflow", "tableau",
    "power bi", "excel", "etl", "bigquery", "snowflake", "qa", "automation", "selenium", "playwright", "cypress",
    "agile", "scrum", "jira", "devops", "security", "networking", "embedded", "unity", "figma", "ux", "ui",
    # business / general
    "project management", "product management", "marketing", "digital marketing", "seo", "sem", "ppc", "crm",
    "salesforce", "hubspot", "sales", "b2b", "b2c", "customer success", "customer service", "accounting",
    "bookkeeping", "payroll", "sap", "priority", "erp", "budgeting", "financial analysis", "procurement",
    "logistics", "operations", "recruiting", "hr", "content writing", "copywriting", "social media", "analytics",
    "google analytics", "presentation", "negotiation", "leadership", "team management", "english", "hebrew",
    # hebrew
    "ניהול פרויקטים", "ניהול צוות", "שיווק", "שיווק דיגיטלי", "מכירות", "שירות לקוחות", "הנהלת חשבונות",
    "הנהלת חשבונות סוג 3", "חשבונאות", "שכר", "תפעול", "לוגיסטיקה", "רכש", "גיוס", "משאבי אנוש", "כתיבת תוכן",
    "רשתות חברתיות", "אקסל", "פריוריטי", "תכנות", "פיתוח", "בדיקות תוכנה", "אוטומציה", "ניתוח נתונים",
    "אנגלית", "עברית", "עבודה בצוות", "יחסי אנוש", "תואר ראשון", "תואר שני", "הנדסאי", "אדמיניסטרציה",
    "ניהול משרד", "מזכירות", "גרפיקה", "עיצוב גרפי", "הוראה", "חינוך",
]

PREFERRED_MARKERS = re.compile(r"advantage|preferred|nice to have|a plus|bonus|יתרון|רצוי", re.I)
TECHY_TOKEN = re.compile(r"\b[A-Z][A-Za-z0-9+#.]{1,20}\b|\b[a-z]+[+#]{1,2}|\b[A-Za-z]+\.(?:js|net|io)\b")
STOP = {
    "the", "and", "we", "you", "our", "for", "with", "are", "will", "this", "that", "your", "who", "job", "role",
    "requirements", "responsibilities", "about", "company", "team", "experience", "years", "year", "strong",
    "ability", "knowledge", "must", "excellent", "skills", "work", "working", "looking", "join", "position", "new",
    "advantage", "preferred", "bonus", "plus", "degree", "familiarity", "proven", "good", "high", "level", "is",
    "in", "of", "to", "a", "an", "as", "at", "be", "or", "on", "by", "it", "if", "us", "full", "time", "part",
    "israel", "tel", "aviv", "jerusalem", "hybrid", "remote", "office", "qualifications", "description", "what",
    "do", "can", "have", "has", "all", "other", "senior", "junior", "lead", "manager", "engineer", "developer",
}


class JobKeywords(BaseModel):
    keywords: list[Keyword] = Field(default_factory=list)


SYSTEM = """Extract the skills, tools, qualifications and domain keywords that an applicant tracking system (ATS)
would look for in this job description. Use the exact wording from the description, in its language.
Mark each one "required" or "preferred" (preferred = described as an advantage / nice to have).
Return 8-25 short keywords (1-4 words each). Do not include generic words like "team player" unless explicitly required."""


def extract_keywords(description: str, extra_vocab: list[str], llm: LLM | None) -> tuple[list[Keyword], str]:
    if llm is not None:
        result = llm.structured(
            purpose="job_keywords",
            model=llm.scoring_model,
            system=SYSTEM,
            prompt=f"<job_description>\n{description}\n</job_description>",
            output=JobKeywords,
            max_tokens=4000,
        )
        kws = _dedupe(result.keywords)
        if kws:
            return kws, "ai"
    return extract_keywords_heuristic(description, extra_vocab), "heuristic"


def extract_keywords_heuristic(description: str, extra_vocab: list[str]) -> list[Keyword]:
    found: dict[str, Keyword] = {}
    vocab = list(dict.fromkeys([*extra_vocab, *VOCAB]))
    for line in description.split("\n"):
        line_norm = normalize(line)
        if not line_norm:
            continue
        importance = "preferred" if PREFERRED_MARKERS.search(line) else "required"
        candidates = [v for v in vocab if v and term_in_text(v, line_norm)]
        candidates += [m.group(0) for m in TECHY_TOKEN.finditer(line) if _is_term(m, line)]
        for term in candidates:
            term = _original_case(term, line)
            key = normalize(term)
            if key not in found:
                found[key] = Keyword(term=term, importance=importance)
            elif importance == "required":
                found[key].importance = "required"
    # drop single terms that are a sub-part of a longer found phrase, e.g. "management" vs "project management"
    keys = list(found)
    for k in keys:
        if any(k != other and f" {k} " in f" {other} " for other in keys):
            found.pop(k, None)
    return list(found.values())[:30]


SENTENCE_START = re.compile(r"(?:^|[.!?:;]\s+|^\s*[-•*]\s*)$")


def _is_term(m: re.Match, line: str) -> bool:
    """A capitalized word is a likely skill/tool, unless it is just the first word of a sentence."""
    t = m.group(0)
    if len(t) < 2 or t.lower() in STOP:
        return False
    plain_titlecase = re.fullmatch(r"[A-Z][a-z]+", t) is not None
    return not (plain_titlecase and SENTENCE_START.search(line[: m.start()]))


def _original_case(term: str, line: str) -> str:
    """Show the keyword as written in the job description ("Kubernetes", not "kubernetes")."""
    m = re.search(re.escape(term), line, re.I)
    return m.group(0) if m else term


def _dedupe(kws: list[Keyword]) -> list[Keyword]:
    seen: dict[str, Keyword] = {}
    for k in kws:
        key = normalize(k.term)
        if key and key not in seen:
            seen[key] = k
    return list(seen.values())
