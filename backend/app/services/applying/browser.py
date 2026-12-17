"""Playwright driver: open the job's application form, fill it from a plan, screenshot, submit.

It works on any HTML form rather than hard-coding one ATS layout: fields are discovered from the DOM
with their labels, so Greenhouse, Lever and Comeet forms (and their custom questions) go through the
same path. Per-source differences live in `apply_url` and in the confirmation check.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from app.services.applying.fields import Decision, FillContext, FormField, plan

log = logging.getLogger(__name__)

COLLECT_JS = r"""
() => {
  const text = (n) => (n ? (n.innerText || n.textContent || '').replace(/\s+/g, ' ').trim() : '');
  const visible = (el) => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
  const labelOf = (el) => {
    if (el.labels && el.labels.length && el.type !== 'radio' && el.type !== 'checkbox') return text(el.labels[0]);
    const by = el.getAttribute('aria-labelledby');
    if (by) { const t = by.split(' ').map(id => text(document.getElementById(id))).join(' ').trim(); if (t) return t; }
    if (el.getAttribute('aria-label')) return el.getAttribute('aria-label');
    if (el.type === 'radio' || el.type === 'checkbox') {
      const fs = el.closest('fieldset');
      if (fs && fs.querySelector('legend')) return text(fs.querySelector('legend'));
      const group = el.closest('[role=radiogroup],[role=group],.field,.question,.application-question,li,.form-group,div');
      if (group) { const l = group.querySelector('label:not(:has(input)),legend,.application-label,.text'); if (l && text(l)) return text(l); }
      if (el.type === 'checkbox' && el.labels && el.labels.length) return text(el.labels[0]);
    }
    if (el.placeholder) return el.placeholder;
    const box = el.closest('.field,.question,.application-question,li,.form-group,div');
    if (box) { const l = box.querySelector('label,legend,.application-label'); if (l && text(l)) return text(l); }
    return '';
  };
  const out = []; const radios = {}; let i = 0;
  for (const el of document.querySelectorAll('input,textarea,select')) {
    const type = (el.getAttribute('type') || el.tagName).toLowerCase();
    if (['hidden','submit','button','image','reset','search'].includes(type)) continue;
    if (type !== 'file' && !visible(el)) continue;
    const required = el.required || el.getAttribute('aria-required') === 'true';
    if (type === 'radio') {
      const key = el.name || ('r' + i);
      if (!radios[key]) {
        radios[key] = { ref: `[name="${CSS.escape(key)}"]`, kind: 'radio', label: labelOf(el), name: key,
                        required, options: [], option_values: [], value: '' };
        out.push(radios[key]);
      }
      radios[key].options.push(el.labels && el.labels.length ? text(el.labels[0]) : el.value);
      radios[key].option_values.push(el.value);
      if (required) radios[key].required = true;
      if (el.checked) radios[key].value = el.value;
      continue;
    }
    el.setAttribute('data-ja', String(i));
    const f = { ref: `[data-ja="${i}"]`, kind: el.tagName === 'SELECT' ? 'select' : el.tagName === 'TEXTAREA' ? 'textarea' : type,
                label: labelOf(el), name: el.name || el.id || '', required, options: [], option_values: [], value: el.type === 'checkbox' ? (el.checked ? 'yes' : '') : (el.value || '') };
    if (el.tagName === 'SELECT') {
      f.options = [...el.options].filter(o => o.value !== '').map(o => text(o));
      if (el.selectedIndex <= 0 || !el.options[el.selectedIndex].value) f.value = '';
    }
    if (/[*✱]\s*$/.test(f.label)) f.required = true;
    out.push(f); i++;
  }
  return out;
}
"""

CAPTCHA_SEL = "iframe[src*='recaptcha'], iframe[src*='hcaptcha'], .g-recaptcha, .h-captcha, iframe[src*='turnstile']"
APPLY_LINK_RX = re.compile(r"^\s*(apply( for this job| now)?|submit application|הגש(ת)? מועמדות|להגשת מועמדות)\s*$", re.I)
SUBMIT_RX = re.compile(r"submit|send application|apply|שליחה|שלח|הגש", re.I)
CONFIRM_RX = re.compile(r"thank you|thanks for applying|application (was )?(received|submitted)|we('ve| have) received|"
                        r"successfully submitted|תודה|קיבלנו|המועמדות (נשלחה|התקבלה)", re.I)


@dataclass
class FillResult:
    status: str  # sent | dry_run_ok | needs_input | manual | failed
    missing: list[str] = field(default_factory=list)
    filled: list[dict] = field(default_factory=list)
    screenshots: list[str] = field(default_factory=list)
    error: str = ""


def apply_url(source: str, url: str) -> str:
    if source == "lever" and url and not url.rstrip("/").endswith("/apply"):
        return url.rstrip("/") + "/apply"
    return url


def _best_frame(page):
    """Comeet and some company pages embed the form in an iframe: pick the frame with the most inputs."""
    best, count = page.main_frame, -1
    for fr in page.frames:
        try:
            n = fr.locator("input:not([type=hidden]),textarea,select").count()
        except Exception:
            continue
        if n > count:
            best, count = fr, n
    return best, count


def _fill(frame, d: Decision) -> None:
    f = d.field
    loc = frame.locator(f.ref)
    if f.kind == "file":
        loc.first.set_input_files(d.value)
    elif f.kind == "select":
        loc.first.select_option(label=d.value)
    elif f.kind == "radio":
        value = f.option_values[f.options.index(d.value)]
        frame.locator(f'{f.ref}[value="{value}"]').first.check()
    elif f.kind == "checkbox":
        if d.value == "yes":
            loc.first.check()
    else:
        loc.first.fill(d.value)


def run_form(url: str, source: str, ctx: FillContext, shots_dir: Path, shot_prefix: str, live: bool,
             headless: bool = True, executable_path: str = "", timeout_s: int = 60) -> FillResult:
    from playwright.sync_api import Error as PWError
    from playwright.sync_api import TimeoutError as PWTimeout
    from playwright.sync_api import sync_playwright

    shots_dir.mkdir(parents=True, exist_ok=True)
    res = FillResult(status="failed")

    def shot(page, tag: str) -> None:
        name = f"{shot_prefix}-{tag}.png"
        try:
            page.screenshot(path=str(shots_dir / name), full_page=True)
            res.screenshots.append(name)
        except PWError:
            log.exception("screenshot failed")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=headless, executable_path=executable_path or None)
        page = browser.new_page(viewport={"width": 1280, "height": 1000}, locale="he-IL")
        page.set_default_timeout(timeout_s * 1000)
        try:
            page.goto(apply_url(source, url), wait_until="domcontentloaded")
            page.wait_for_load_state("networkidle", timeout=15000)
        except PWTimeout:
            pass
        except PWError as e:
            res.error = f"לא הצלחתי לפתוח את עמוד המשרה: {e.message.splitlines()[0]}"
            browser.close()
            return res
        try:
            frame, n = _best_frame(page)
            if n < 2:  # no form yet: try an "Apply" button
                btn = page.get_by_role("link", name=APPLY_LINK_RX).or_(page.get_by_role("button", name=APPLY_LINK_RX))
                if btn.count():
                    btn.first.click()
                    page.wait_for_load_state("networkidle", timeout=15000)
                    frame, n = _best_frame(page)
            if n < 2:
                res.status, res.error = "manual", "לא נמצא טופס הגשה בעמוד. צריך להגיש ידנית."
                shot(page, "no-form")
                return res

            fields = [FormField(**f) for f in frame.evaluate(COLLECT_JS)]
            decisions, missing = plan(fields, ctx)
            res.filled = [{"label": d.field.label or d.field.name, "value": _display(d), "source": d.source}
                          for d in decisions if d.value is not None]
            if missing:
                res.status, res.missing = "needs_input", missing
                shot(page, "missing")
                return res

            for d in decisions:
                if d.value is None:
                    continue
                try:
                    _fill(frame, d)
                except PWError as e:
                    if d.field.required:
                        res.status, res.missing = "needs_input", [d.field.label or d.field.name]
                        res.error = f"לא הצלחתי למלא את השדה \"{d.field.label}\": {e.message.splitlines()[0]}"
                        shot(page, "fill-error")
                        return res
            shot(page, "filled")

            if page.locator(CAPTCHA_SEL).count() or any("captcha" in (fr.url or "") for fr in page.frames):
                res.status = "manual"
                res.error = "בטופס יש CAPTCHA. הטופס מולא, צריך להשלים ולשלוח ידנית."
                return res
            if not live:
                res.status = "dry_run_ok"
                return res

            submit = frame.locator("button[type=submit], input[type=submit]")
            if not submit.count():
                submit = frame.get_by_role("button", name=SUBMIT_RX)
            if not submit.count():
                res.status, res.error = "manual", "לא נמצא כפתור שליחה. צריך לשלוח ידנית."
                return res
            before = page.url
            submit.first.click()
            try:
                page.wait_for_load_state("networkidle", timeout=20000)
            except PWTimeout:
                pass
            page.wait_for_timeout(1500)
            body = " ".join(fr.locator("body").inner_text() for fr in page.frames if fr.locator("body").count())
            shot(page, "submitted")
            if CONFIRM_RX.search(body) or re.search(r"thank|confirm|success", page.url, re.I) and page.url != before:
                res.status = "sent"
            else:
                res.error = "לא זוהה אישור הגשה בעמוד. כדאי לבדוק את צילום המסך."
                res.status = "failed"
            return res
        except PWError as e:
            res.error = f"שגיאת דפדפן: {e.message.splitlines()[0]}"
            shot(page, "error")
            return res
        finally:
            browser.close()


def _display(d: Decision) -> str:
    if d.field.kind == "file":
        return Path(d.value).name
    v = d.value or ""
    return v if len(v) <= 80 else v[:77] + "..."
