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
from collections.abc import Callable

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


# Common browser/network failures, in words the user can act on. The technical text stays in the log.
_FRIENDLY = [
    (re.compile(r"ERR_NAME_NOT_RESOLVED|getaddrinfo|Name or service not known", re.I), "כתובת האתר לא נמצאה. ייתכן שהמשרה הוסרה או שהקישור שגוי."),
    (re.compile(r"ERR_INTERNET_DISCONNECTED|ERR_NETWORK_CHANGED|ERR_TUNNEL_CONNECTION_FAILED|ERR_PROXY|"
                r"ERR_CONNECTION_(REFUSED|RESET|CLOSED|FAILED)|ERR_ADDRESS_UNREACHABLE", re.I), "אין חיבור לאתר המשרה. בדקו את החיבור לאינטרנט ונסו שוב."),
    (re.compile(r"ERR_CERT|SSL", re.I), "בעיה באבטחת החיבור לאתר המשרה (תעודת SSL)."),
    (re.compile(r"Timeout|ERR_TIMED_OUT", re.I), "אתר המשרה לא הגיב בזמן. ננסה שוב מאוחר יותר."),
    (re.compile(r"Executable doesn't exist|playwright install|browserType\.launch", re.I),
     "הדפדפן להגשות לא מותקן. הריצו: playwright install chromium"),
    (re.compile(r"ERR_ABORTED|ERR_BLOCKED", re.I), "האתר חסם את הגישה לעמוד המשרה."),
]


def friendly(message: str) -> str:
    """Turn a raw Playwright/network error into a short Hebrew explanation (falls back to a generic line)."""
    for rx, text in _FRIENDLY:
        if rx.search(message or ""):
            return text
    return "שגיאה בדפדפן בזמן מילוי הטופס. הפרטים נשמרו ביומן השרת."


@dataclass
class FillResult:
    status: str  # sent | unconfirmed | dry_run_ok | needs_input | manual | failed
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
        except Exception as e:  # noqa: BLE001 - a detached or cross-origin frame: skip it
            log.debug("skipping frame %s: %s", getattr(fr, "url", ""), e)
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


def _page_text(page) -> str:
    return " ".join(fr.locator("body").inner_text() for fr in page.frames if fr.locator("body").count())


def confirmed(before_text: str, after_text: str, before_url: str, after_url: str) -> bool:
    """Did the click on "submit" lead to a confirmation?

    Only confirmation phrases that were NOT on the page before the click count: many careers pages say
    "Thank you for your interest" (or "תודה") next to the form itself, which used to look like a success.
    """
    before = len(CONFIRM_RX.findall(before_text or ""))
    after = len(CONFIRM_RX.findall(after_text or ""))
    if after > before:
        return True
    return after_url != before_url and bool(re.search(r"thank|confirm|success", after_url or "", re.I))


def run_form(url: str, source: str, ctx: FillContext, shots_dir: Path, shot_prefix: str, live: bool,
             headless: bool = True, executable_path: str = "", timeout_s: int = 60,
             before_submit: Callable[[], None] | None = None) -> FillResult:
    """before_submit is called right before the click on "submit" (live mode only), so the caller can record
    that the form may have been sent even if the process dies a moment later."""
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
            log.warning("opening %s failed: %s", url, e.message)
            res.error = f"לא הצלחתי לפתוח את עמוד המשרה. {friendly(e.message)}"
            browser.close()
            return res
        clicked = False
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
                        log.warning("filling %r failed: %s", d.field.label, e.message)
                        res.error = f"לא הצלחתי למלא את השדה \"{d.field.label}\". אפשר למלא אותו ידנית באתר."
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
            before_url, before_text = page.url, _page_text(page)
            if before_submit is not None:
                before_submit()
            clicked = True
            submit.first.click()
            try:
                page.wait_for_load_state("networkidle", timeout=20000)
            except PWTimeout:
                pass
            page.wait_for_timeout(1500)
            after_text = _page_text(page)
            shot(page, "submitted")
            if confirmed(before_text, after_text, before_url, page.url):
                res.status = "sent"
            else:
                # The click happened, so the form may well have gone out. Never treat this as a plain failure
                # that can be re-sent with one click.
                res.error = "לחצנו על שליחה אבל לא זוהה אישור הגשה. ייתכן שהטופס נשלח. בדקו את צילום המסך."
                res.status = "unconfirmed"
            return res
        except PWError as e:
            log.warning("browser error on %s: %s", url, e.message)
            res.error = friendly(e.message)
            if clicked:
                res.status = "unconfirmed"
                res.error = "לחצנו על שליחה ואז הייתה שגיאה בדפדפן. ייתכן שהטופס נשלח. " + res.error
            shot(page, "error")
            return res
        finally:
            browser.close()


def _display(d: Decision) -> str:
    if d.field.kind == "file":
        return Path(d.value).name
    v = d.value or ""
    return v if len(v) <= 80 else v[:77] + "..."
