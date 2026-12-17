"""Language detection, tokenizing and fuzzy term matching for Hebrew and English."""

import re

from app.schemas import ProfileData

HEB_RE = re.compile(r"[\u0590-\u05FF]")
LAT_RE = re.compile(r"[A-Za-z]")
HEB_PREFIXES = "והבלמשכ"


def detect_language(text: str) -> str:
    heb = len(HEB_RE.findall(text))
    lat = len(LAT_RE.findall(text))
    return "he" if heb >= lat * 0.5 and heb > 0 else "en"


def normalize(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[\u0591-\u05C7]", "", text)  # niqqud
    text = text.replace("״", '"').replace("׳", "'")
    text = re.sub(r"[^\w+#./\"'\-\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _variants(term: str) -> set[str]:
    t = normalize(term)
    out = {t}
    # Hebrew attached prefixes: "בפייתון" should match "פייתון" and vice versa.
    if t and t[0] in HEB_PREFIXES and len(t) > 3 and HEB_RE.match(t[0]):
        out.add(t[1:])
    # simple English plural
    if re.fullmatch(r"[a-z][a-z\-]+s", t) and len(t) > 3:
        out.add(t[:-1])
    return out


def term_in_text(term: str, text_norm: str) -> bool:
    """Whole-word(ish) containment of `term` in already-normalized text."""
    for v in _variants(term):
        if not v:
            continue
        pattern = r"(?<![\w])[" + HEB_PREFIXES + r"]?" + re.escape(v) + r"(?:s|es)?(?![\w])"
        if re.search(pattern, text_norm):
            return True
    return False


def profile_text(profile: ProfileData) -> str:
    parts: list[str] = [profile.headline, profile.summary, " ".join(profile.skills)]
    for e in profile.experience:
        parts += [e.title, e.company, e.location, *e.bullets]
    for ed in profile.education:
        parts += [ed.degree, ed.institution, ed.details]
    parts += [f"{lang.name} {lang.level}" for lang in profile.languages]
    return "\n".join(p for p in parts if p)


NUM_RE = re.compile(r"\d+(?:[.,]\d+)?")


def numbers_in(text: str) -> set[str]:
    return {n.replace(",", "") for n in NUM_RE.findall(text)}
