"""Render documents to HTML, PDF (WeasyPrint) and DOCX (python-docx), RTL-aware."""

import io
from pathlib import Path

from docx import Document as DocxDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.schemas import ProfileData

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"
_env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["html"]))
_CSS = (TEMPLATES / "base.css").read_text(encoding="utf-8")

LABELS = {
    "he": {"summary": "תקציר", "experience": "ניסיון תעסוקתי", "education": "השכלה", "skills": "כישורים",
           "languages": "שפות", "cover_letter": "מכתב מקדים", "re": "הנדון"},
    "en": {"summary": "Summary", "experience": "Experience", "education": "Education", "skills": "Skills",
           "languages": "Languages", "cover_letter": "Cover Letter", "re": "Re"},
}
ACCENT = RGBColor(0x3C, 0x5A, 0x85)


# ------------------------------------------------------------------ HTML / PDF

def resume_html(content: dict, lang: str) -> str:
    r = ProfileData.model_validate(content)
    return _env.get_template("resume.html").render(r=r, L=LABELS[lang], lang=lang, css=_CSS)


def cover_letter_html(content: dict, lang: str) -> str:
    c = dict(content)
    c.setdefault("contact_line", [])
    return _env.get_template("cover_letter.html").render(c=_Obj(c), L=LABELS[lang], lang=lang, css=_CSS)


def html_to_pdf(html: str) -> bytes:
    from weasyprint import HTML  # imported lazily: needs system pango

    return HTML(string=html, base_url=str(TEMPLATES)).write_pdf()


class _Obj(dict):
    __getattr__ = dict.get


# ------------------------------------------------------------------ DOCX

def _rtl(paragraph, rtl: bool) -> None:
    if not rtl:
        return
    p_pr = paragraph._p.get_or_add_pPr()
    bidi = OxmlElement("w:bidi")
    bidi.set(qn("w:val"), "1")
    p_pr.append(bidi)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    for run in paragraph.runs:
        _run_rtl(run)


def _run_rtl(run) -> None:
    r_pr = run._r.get_or_add_rPr()
    rtl = OxmlElement("w:rtl")
    rtl.set(qn("w:val"), "1")
    r_pr.append(rtl)


def _new_doc(lang: str):
    doc = DocxDocument()
    style = doc.styles["Normal"]
    style.font.name = "Arial"
    style.font.size = Pt(10.5)
    r_pr = style.element.get_or_add_rPr()
    fonts = r_pr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        r_pr.append(fonts)
    fonts.set(qn("w:cs"), "Arial")
    if lang == "he":
        lang_el = OxmlElement("w:lang")
        lang_el.set(qn("w:bidi"), "he-IL")
        r_pr.append(lang_el)
        sz = OxmlElement("w:szCs")
        sz.set(qn("w:val"), "21")
        r_pr.append(sz)
    for section in doc.sections:
        section.left_margin = section.right_margin = Pt(46)
        section.top_margin = section.bottom_margin = Pt(46)
    return doc


def _para(doc, text: str, rtl: bool, *, bold=False, size=None, color=None, style=None, space_after=4):
    p = doc.add_paragraph(style=style)
    run = p.add_run(text)
    run.bold = bold
    if size:
        run.font.size = Pt(size)
    if color:
        run.font.color.rgb = color
    p.paragraph_format.space_after = Pt(space_after)
    _rtl(p, rtl)
    return p


def resume_docx(content: dict, lang: str) -> bytes:
    r = ProfileData.model_validate(content)
    L, rtl = LABELS[lang], lang == "he"
    doc = _new_doc(lang)
    _para(doc, r.contact.full_name, rtl, bold=True, size=20, space_after=0)
    if r.headline:
        _para(doc, r.headline, rtl, size=12, color=ACCENT, space_after=2)
    contact = " · ".join(x for x in [r.contact.email, r.contact.phone, r.contact.location, *r.contact.links] if x)
    if contact:
        _para(doc, contact, rtl, size=9.5, space_after=8)

    def heading(text):
        _para(doc, text, rtl, bold=True, size=11.5, color=ACCENT, space_after=3)

    if r.summary:
        heading(L["summary"])
        _para(doc, r.summary, rtl)
    if r.experience:
        heading(L["experience"])
        for e in r.experience:
            dates = f"{e.start} – {e.end}" if e.end else e.start
            _para(doc, f"{e.title}  |  {dates}" if dates else e.title, rtl, bold=True, space_after=0)
            sub = ", ".join(x for x in [e.company, e.location] if x)
            if sub:
                _para(doc, sub, rtl, size=9.5, space_after=1)
            for b in e.bullets:
                _para(doc, b, rtl, style="List Bullet", space_after=1)
    if r.education:
        heading(L["education"])
        for ed in r.education:
            dates = " – ".join(x for x in [ed.start, ed.end] if x)
            _para(doc, f"{ed.degree}  |  {dates}" if dates else ed.degree, rtl, bold=True, space_after=0)
            if ed.institution:
                _para(doc, ed.institution, rtl, size=9.5, space_after=1)
            if ed.details:
                _para(doc, ed.details, rtl, space_after=2)
    if r.skills:
        heading(L["skills"])
        _para(doc, " · ".join(r.skills), rtl)
    if r.languages:
        heading(L["languages"])
        _para(doc, " · ".join(f"{x.name} ({x.level})" if x.level else x.name for x in r.languages), rtl)
    return _save(doc)


def cover_letter_docx(content: dict, lang: str) -> bytes:
    rtl = lang == "he"
    L = LABELS[lang]
    doc = _new_doc(lang)
    _para(doc, content.get("signature", ""), rtl, bold=True, size=18, space_after=0)
    if content.get("contact_line"):
        _para(doc, " · ".join(content["contact_line"]), rtl, size=9.5, space_after=12)
    for line in [content.get("date"), content.get("company"),
                 f"{L['re']}: {content['job_title']}" if content.get("job_title") else None]:
        if line:
            _para(doc, line, rtl, space_after=0)
    _para(doc, "", rtl, space_after=6)
    _para(doc, content.get("greeting", ""), rtl, size=11, space_after=8)
    for p in content.get("paragraphs", []):
        _para(doc, p, rtl, size=11, space_after=8)
    _para(doc, content.get("closing", ""), rtl, size=11, space_after=0)
    _para(doc, content.get("signature", ""), rtl, size=11)
    return _save(doc)


def _save(doc) -> bytes:
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
