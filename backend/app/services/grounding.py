"""Guardrails that keep generated text inside the facts of the profile.

A generated sentence is rejected if it introduces
  * a number that does not appear in the source facts (years, %, team sizes, ...), or
  * a job keyword (skill/tool) that does not appear anywhere in the profile.
"""

import re

from app.schemas import Keyword
from app.services.matching import keyword_in_profile
from app.services.textutil import normalize, numbers_in

SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def violations(text: str, source_text: str, job_keywords: list[Keyword], profile_text_norm: str,
               allowed_extra: str = "") -> list[str]:
    """Return human-readable reasons why `text` is not grounded in the profile."""
    problems: list[str] = []
    allowed_numbers = numbers_in(source_text) | numbers_in(allowed_extra)
    new_numbers = sorted(numbers_in(text) - allowed_numbers)
    if new_numbers:
        problems.append("מספרים שלא מופיעים בפרופיל: " + ", ".join(new_numbers))
    text_norm = normalize(text)
    allowed_norm = normalize(allowed_extra)
    invented = [k.term for k in job_keywords
                if keyword_in_profile(k.term, text_norm)
                and not keyword_in_profile(k.term, profile_text_norm)
                and not (allowed_norm and keyword_in_profile(k.term, allowed_norm))]
    if invented:
        problems.append("כישורים שלא מופיעים בפרופיל: " + ", ".join(invented))
    return problems


def strip_ungrounded_sentences(text: str, source_text: str, job_keywords: list[Keyword], profile_text_norm: str,
                               allowed_extra: str = "") -> tuple[str, list[str]]:
    kept, removed = [], []
    for sent in SENTENCE_SPLIT.split(text):
        if violations(sent, source_text, job_keywords, profile_text_norm, allowed_extra):
            removed.append(sent)
        else:
            kept.append(sent)
    return " ".join(kept).strip(), removed
