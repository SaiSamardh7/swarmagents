#!/usr/bin/env python3
"""Submit every form on a built website with awkward input and report what breaks.

Finds each form on each page (a <form>, or a group of inputs with a nearby
button when there is no form element). For each one it loads a fresh page per
attempt, fills the fields, submits, and watches what the page does. Attempts:
everything empty; each required field left empty in turn; an invalid email;
5,000 characters of text; emoji and non-Latin text; spaces only; an HTML
payload (`<img src=x onerror=...>` and `"><b>bold</b>`); out-of-range and
non-numeric numbers; and one fully valid submission as the baseline.

Rules (idea 6; location is the form's CSS selector plus the attempt name):
    form-crash                a submission throws an uncaught JavaScript error or gets an HTTP 5xx (fail)
    html-injection            the HTML payload becomes live markup, runs script, or opens a dialog (fail)
    valid-submission-fails    the fully valid submission shows an error or visibly does nothing (fail)
    no-validation-feedback    an invalid submission is not blocked and shows no message at all (warn)
    invalid-email-accepted    an obviously invalid email gets the same success result as a valid one (warn)
    long-input-breaks-layout  after 5,000 characters the page scrolls sideways when it did not before (warn)
    whitespace-accepted       a required text field accepts only spaces (warn)
    error-not-associated      a validation message is not tied to its field (aria-describedby,
                              aria-invalid, or a label) (warn)
A form whose valid submission cannot be built (custom widgets, a required file, a rule the audit
cannot satisfy) is skipped with the reason.

Not covered: multi-step wizards, file uploads, CAPTCHAs, custom widgets, server-side checks the page
never shows, or whether a submission was really stored. Success is judged from what is visible.

Requires Playwright (python3 -m playwright install chromium).

Usage:
    python3 scripts/form_audit.py <url | dir | file.html> [--max-pages N] [-o DIR] [--strict]
    python3 scripts/form_audit.py http://localhost:8000 --max-pages 5
    python3 scripts/form_audit.py dist/ --strict

What is blocked. Every browser context this check opens (so every page, popup and new tab, in every
engine and network mode) refuses, and records by host only:
  - a request to another origin that is not GET or HEAD;
  - a request to another origin whose URL or body contains a value the check typed (values of 6
    or more characters, matched raw, percent-decoded and with + for a space);
  - a document load in the main frame of another origin after the context's first load;
  - a WebSocket to another origin (refused before the handshake);
  - a request to this origin that carries a body (or a typed value) when any answer in its redirect chain
    points to another origin. The check makes such requests itself and follows redirects that would
    re-send the body, so the browser never re-sends it elsewhere; the page may then keep the address it
    submitted to (always in WebKit, which stalls on redirects answered from a route).
Ordinary cross-origin GETs that carry none of the typed values (images, fonts, scripts, styles) still load.
A form whose `action` (or its submit button's `formaction`) is another origin is not submitted at all: it
is reported once as `form-skipped`, naming only that site's host. A form that tripped the guard gets a
`cross-origin-blocked` skip and is not judged, since the blocked request would only look like a crash.
What is not guaranteed. This is a browser-side guard. Data sent to the audited site's own server and
forwarded by that server cannot be seen from here. A service worker's own requests, requests made after
the check has closed a page, and an engine's own traffic (updates, safe-browsing) are not routed. A
redirect that turns into a GET without a body, or a GET redirect on a request carrying no typed value,
is left to the browser, and so is a typed value that the page encodes or hashes before putting it in a
GET to another origin. Typed values shorter than 6 characters are not matched. So the guarantee is
"the audit does not itself send what it typed to another origin by the routes above", not "nothing can
reach another origin".

Point it at a local or staging build, never production: it really submits forms (sign-ups,
comments, orders) with junk data, many times each.
"""
import argparse
import re
import sys
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _report  # noqa: E402

IDEA = 6
EMPTY = None  # plan value meaning "leave this field empty / unchecked"
PAYLOADS = {"payload-img": "<img src=x onerror=window.__formAuditXss=1>", "payload-b": '"><b>bold</b>'}
BAD_EMAIL, GOOD_EMAIL = "not-an-email", "user@example.com"
ERR_RE = re.compile(r"\b(error|invalid|not valid|failed|failure|required|must|cannot|can't|couldn't|wrong|"
                    r"try again|missing|please (enter|provide|fill|select|check|correct))\b", re.I)
DATE_VALUES = {"date": "2024-01-15", "time": "10:30", "datetime-local": "2024-01-15T10:30",
               "month": "2024-01", "week": "2024-W03"}
TEXT_TYPES = ("text", "search", "tel", "url", "password", "textarea")

JS_DISCOVER = r"""() => {
  const vis = el => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length) &&
                    getComputedStyle(el).visibility !== 'hidden';
  const SKIP = ['hidden', 'submit', 'button', 'reset', 'image'];
  const isField = el => el.matches('input,select,textarea') && !SKIP.includes(el.type) &&
                        !el.disabled && !el.readOnly && vis(el);
  const path = el => {
    if (el.id) return '#' + CSS.escape(el.id);
    if (el.tagName === 'FORM' && el.getAttribute('name')) return 'form[name="' + el.getAttribute('name') + '"]';
    const parts = [];
    for (let n = el; n && n.nodeType === 1 && n !== document.body; n = n.parentElement) {
      if (n.id) { parts.unshift('#' + CSS.escape(n.id)); break; }
      let i = 1;
      for (let s = n.previousElementSibling; s; s = s.previousElementSibling) if (s.tagName === n.tagName) i++;
      parts.unshift(n.tagName.toLowerCase() + ':nth-of-type(' + i + ')');
    }
    return parts.join(' > ');
  };
  const roots = [...document.querySelectorAll('form')];
  const loose = [...document.querySelectorAll('input,select,textarea')].filter(e => !e.form && isField(e));
  const groups = new Set();
  document.querySelectorAll('button,input[type=submit],input[type=button]').forEach(b => {
    if (b.form || !vis(b)) return;
    for (let a = b.parentElement; a; a = a.parentElement)
      if (loose.some(l => a.contains(l))) { groups.add(a); break; }
  });
  const g = [...groups];
  g.filter(a => !g.some(o => o !== a && a.contains(o))).forEach(a => roots.push(a));
  return roots.map((root, n) => {
    root.setAttribute('data-fa-root', n);
    const isForm = root.tagName === 'FORM';
    const els = isForm ? [...root.elements] : [...root.querySelectorAll('input,select,textarea')].filter(e => !e.form);
    const fields = [];
    let unsupported = '';
    els.filter(isField).forEach((el, i) => {
      el.setAttribute('data-fa-f', n + '-' + i);
      const tag = el.tagName.toLowerCase();
      const type = tag === 'input' ? (el.getAttribute('type') || 'text').toLowerCase() : tag;
      const label = ((el.labels && el.labels[0] && el.labels[0].textContent) || '') + ' ' +
                    (el.getAttribute('aria-label') || '') + ' ' + (el.placeholder || '');
      const hint = (type + ' ' + el.name + ' ' + el.id + ' ' + label).toLowerCase();
      const mode = (el.getAttribute('inputmode') || '').toLowerCase();
      let kind = 'other';
      if (type === 'email' || (TEXT_OK(type) && /e-?mail/.test(hint))) kind = 'email';
      else if (type === 'number' || (TEXT_OK(type) && (mode === 'numeric' || mode === 'decimal'))) kind = 'number';
      else if (TEXT_OK(type)) kind = 'text';
      else if (['checkbox', 'radio', 'select', 'file'].includes(type)) kind = type;
      else if (['date', 'time', 'datetime-local', 'month', 'week'].includes(type)) kind = 'date';
      const required = el.required || el.getAttribute('aria-required') === 'true';
      if (type === 'file' && required) unsupported = 'it requires a file upload';
      fields.push({
        id: n + '-' + i, type, kind, required, name: el.name || el.id || type, hint,
        min: el.getAttribute('min') || '', max: el.getAttribute('max') || '',
        minlength: el.minLength > 0 ? el.minLength : 0, maxlength: el.maxLength > 0 ? el.maxLength : 0,
        options: tag === 'select' ? [...el.options].filter(o => !o.disabled && o.value !== '').map(o => o.value) : [],
        hasEmpty: tag === 'select' && [...el.options].some(o => o.value === ''),
      });
    });
    const widget = root.querySelector('[role=combobox],[role=listbox],[role=slider],[contenteditable=""],[contenteditable=true]');
    if (widget && !unsupported) unsupported = 'it uses a custom widget (' + (widget.getAttribute('role') || 'contenteditable') + ')';
    if (!fields.length && !unsupported) unsupported = 'it has no fields to fill';
    const sel = isForm ? 'button:not([type=button]):not([type=reset]),input[type=submit],input[type=image]'
                       : 'button:not([type=reset]),input[type=submit],input[type=button]';
    const btn = [...root.querySelectorAll(sel)].find(b => !b.disabled && vis(b));
    if (btn) btn.setAttribute('data-fa-submit', n);
    if (!btn && !fields.some(f => f.kind === 'text' || f.kind === 'email') && !unsupported) unsupported = 'it has no submit button';
    const fa = (btn && btn.getAttribute('formaction')) || (isForm ? root.getAttribute('action') : null);
    let action = '';
    try { action = new URL(fa || '', document.baseURI).href; } catch (e) {}
    return {n, selector: path(root), fields, hasButton: !!btn, unsupported, action};
  });
  function TEXT_OK(t) { return ['text', 'search', 'tel', 'url', 'password', 'textarea', 'email'].includes(t); }
}"""

JS_SNAPSHOT = r"""() => {
  const r = document.documentElement;
  return {
    text: document.body ? document.body.innerText : '',
    hscroll: r.scrollWidth > r.clientWidth + 1,
    imgs: document.querySelectorAll('img[src="x"]').length,
    bolds: [...document.querySelectorAll('b')].filter(b => b.textContent === 'bold').length,
    invalid: document.querySelectorAll('[aria-invalid="true"]').length,
    marker: window.__faMark === 1,
    xss: window.__formAuditXss === 1,
  };
}"""

JS_BLOCKED = """n => { const f = document.querySelector('[data-fa-root="' + n + '"]');
  return f.tagName === 'FORM' && !f.noValidate && !f.checkValidity(); }"""

# Is a validation message tied to the field: aria-invalid, aria-describedby/errormessage, or its label?
JS_ASSOCIATED = r"""([fid, lines]) => {
  const f = document.querySelector('[data-fa-f="' + fid + '"]');
  if (!f) return null;
  if (f.getAttribute('aria-invalid') === 'true') return true;
  const ids = ((f.getAttribute('aria-describedby') || '') + ' ' + (f.getAttribute('aria-errormessage') || '')).split(/\s+/);
  if (ids.some(id => { const e = id && document.getElementById(id); return e && e.innerText.trim(); })) return true;
  const set = new Set(lines);
  const msgs = [...document.body.querySelectorAll('*')].filter(e => set.has((e.innerText || '').trim()));
  return msgs.some(m => { const l = m.closest('label'); return l && l.control === f; });
}"""


def lines_of(text):
    return {ln.strip() for ln in text.splitlines() if ln.strip()}


def num(s):
    try:
        return float(s)
    except ValueError:
        return None


def valid_value(f):
    """A plausible valid value for a field, or None to leave it alone."""
    t, kind, hint = f["type"], f["kind"], f["hint"]
    if kind == "email":
        return GOOD_EMAIL
    if kind == "number":
        lo, hi = num(f["min"]), num(f["max"])
        v = lo if lo is not None else (min(1.0, hi) if hi is not None else 1.0)
        return str(int(v)) if v == int(v) else str(v)
    if kind == "select":
        return f["options"][0] if f["options"] else None
    if kind == "date":
        return DATE_VALUES[t]
    if kind != "text":
        return None
    if t == "url":
        v = "https://example.com"
    elif t == "password":
        v = "Passw0rd!xyz"
    elif t == "tel" or re.search(r"phone|mobile", hint):
        v = "5551234567"
    elif re.search(r"zip|postal", hint):
        v = "12345"
    else:
        v = "Hello, this is a test message." if t == "textarea" else ("test" if t == "search" else "Test User")
    if f["minlength"]:
        v = v.ljust(f["minlength"], "x")
    return v[:f["maxlength"]] if f["maxlength"] else v


def build_plans(fields):
    """{attempt name: ({field id: value}, id of the field to inspect for messages or None)}."""
    valid, radios = {}, set()
    for f in fields:
        if f["kind"] == "radio":
            if f["name"] not in radios:
                radios.add(f["name"])
                valid[f["id"]] = "on"
        elif f["kind"] == "checkbox":
            valid[f["id"]] = "on"
        else:
            v = valid_value(f)
            if v is not None:
                valid[f["id"]] = v

    def variant(over):
        return {**valid, **over}

    def of(kind):
        return [f for f in fields if f["kind"] == kind]

    plans = {"valid": (valid, None)}
    clearable = [f for f in fields if f["kind"] != "radio" and f["kind"] != "file"]
    required = [f for f in clearable if f["required"] and not (f["kind"] == "select" and not f["hasEmpty"])]
    if clearable:
        plans["empty-all"] = ({f["id"]: EMPTY for f in clearable}, None)
    for f in required:
        plans[f"empty-{f['name']}"] = (variant({f["id"]: EMPTY}), f["id"])
    if of("email"):
        plans["bad-email"] = (variant({f["id"]: BAD_EMAIL for f in of("email")}), of("email")[0]["id"])
    text = of("text")
    if text:
        for name, value in (("long-text", "A" * 5000), ("unicode", "Zoë 😀 日本語 مرحبا"), ("whitespace", "   "),
                            *PAYLOADS.items()):
            plans[name] = (variant({f["id"]: value for f in text}), None)
    for name, value in (("number-negative", "-99999999"), ("number-huge", "9" * 25)):
        nums = [f for f in of("number") if f["type"] == "number"]
        if nums:
            plans[name] = (variant({f["id"]: value for f in nums}), None)
    loose = [f for f in of("number") if f["type"] != "number"]
    if loose:
        plans["number-text"] = (variant({f["id"]: "abc" for f in loose}), None)
    return plans


def fill(page, fields, plan):
    by_id = {f["id"]: f for f in fields}
    for fid, value in plan.items():
        f, loc = by_id[fid], page.locator(f'[data-fa-f="{fid}"]')
        if f["kind"] == "checkbox":
            loc.set_checked(value is not EMPTY)
        elif f["kind"] == "radio":
            loc.check()
        elif f["kind"] == "select":
            if value is not EMPTY:
                loc.select_option(value=value)
            elif f["hasEmpty"]:
                loc.select_option(value="")
        else:
            loc.fill("" if value is EMPTY else value)


def run_attempt(browser, url, n, plan, observe, blocked):
    """Load the page fresh, fill form n with `plan`, submit, and return what happened."""
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    _report.guard(ctx, url, blocked, typed=[v for v in plan.values() if v is not EMPTY])
    try:
        page = ctx.new_page()
        errors, bad, dialogs = [], [], []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("response", lambda r: bad.append(f"HTTP {r.status} {r.request.method} {r.url}") if r.status >= 500 else None)
        page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
        page.goto(url, wait_until="load", timeout=20000)
        forms = page.evaluate(JS_DISCOVER)
        if n >= len(forms):
            raise RuntimeError("the form was not there on reload")
        form = forms[n]
        fill(page, form["fields"], plan)
        before = page.evaluate(JS_SNAPSHOT)
        blocked = page.evaluate(JS_BLOCKED, n)
        page.evaluate("window.__faMark = 1")
        button = page.locator(f'[data-fa-submit="{n}"]')
        if button.count():
            button.first.click(timeout=4000)
        else:
            page.locator('[data-fa-f^="%d-"]' % n).first.press("Enter")
        page.wait_for_timeout(350)
        page.wait_for_load_state("load")
        after = page.evaluate(JS_SNAPSHOT)
        new = sorted(lines_of(after["text"]) - lines_of(before["text"]))
        associated = None
        if observe and new and not blocked and after["marker"]:
            associated = page.evaluate(JS_ASSOCIATED, [observe, new])
        return {"blocked": blocked, "new": new, "dialogs": dialogs, "errors": errors + bad,
                "navigated": not after["marker"], "hscroll_before": before["hscroll"],
                "hscroll_after": after["hscroll"], "more_invalid": after["invalid"] > before["invalid"],
                "injected": after["imgs"] > before["imgs"] or after["bolds"] > before["bolds"],
                "xss": after["xss"], "associated": associated}
    finally:
        ctx.close()


def changed(a):
    return bool(a["new"] or a["dialogs"] or a["navigated"])


def succeeded(a):
    """The page accepted the submission and said so (visibly), without errors."""
    return (not a["blocked"] and not a["errors"] and changed(a) and not a["more_invalid"]
            and not ERR_RE.search(" ".join(a["new"])))


def silent(a):
    return not (a["blocked"] or changed(a) or a["more_invalid"] or a["errors"])


def judge(rep, page_path, form, res):
    """Turn one form's attempts into findings. Returns how many warn/fail findings it added."""
    sel, found = form["selector"], []

    def add(check, status, message, attempt, evidence=""):
        found.append(check)
        rep.add(check, status, f"{message} (page {page_path})", f"{sel} [{attempt}]", evidence, idea=IDEA)

    valid = res["valid"]
    for name, a in res.items():
        if a["errors"]:
            add("form-crash", "fail", f"Submitting with '{name}' input crashes the form (JavaScript error or server 5xx).",
                name, a["errors"][0])
    for name in PAYLOADS:
        a = res.get(name)
        if a and (a["xss"] or a["dialogs"] or a["injected"]):
            add("html-injection", "fail", "Text typed into the form is rendered as live HTML, so script injection is possible.",
                name, PAYLOADS[name])
    if not valid["errors"] and (not changed(valid) or ERR_RE.search(" ".join(valid["new"]))):
        add("valid-submission-fails", "fail", "A fully valid submission shows an error or visibly does nothing.",
            "valid", " | ".join(valid["new"]))
    if changed(valid):
        for name, a in res.items():
            if (name.startswith("empty-") or name == "bad-email") and silent(a) and (
                    name != "empty-all" or any(f["required"] for f in form["fields"])):
                add("no-validation-feedback", "warn",
                    "An invalid submission is accepted or ignored without any message telling the user what is wrong.", name)
        bad = res.get("bad-email")
        mask = lambda ls: {x.replace(GOOD_EMAIL, "").replace(BAD_EMAIL, "") for x in ls}  # noqa: E731
        if bad and succeeded(bad) and succeeded(valid) and mask(bad["new"]) == mask(valid["new"]):
            add("invalid-email-accepted", "warn", "An obviously invalid email address gets the same success result as a valid one.",
                "bad-email", BAD_EMAIL)
    long = res.get("long-text")
    if long and long["hscroll_after"] and not long["hscroll_before"]:
        add("long-input-breaks-layout", "warn", "After submitting 5,000 characters the page scrolls sideways.", "long-text")
    ws = res.get("whitespace")
    if ws and any(f["required"] and f["kind"] == "text" for f in form["fields"]) and succeeded(ws):
        add("whitespace-accepted", "warn", "A required text field accepts a value made only of spaces.", "whitespace")
    for name, a in res.items():
        if a["associated"] is False and not succeeded(a):
            add("error-not-associated", "warn",
                "A validation message is not tied to its field (no aria-describedby, aria-invalid, or label).", name,
                " | ".join(a["new"]))
    return len(found)


def audit_form(browser, rep, url, page_path, form):
    sel = form["selector"]
    if form["unsupported"]:
        rep.add("form-skipped", "skip", f"Not tested: {form['unsupported']} (page {page_path}).", sel, idea=IDEA)
        return
    if form["action"] and _report.origin_of(form["action"]) != _report.origin_of(url):
        rep.add("form-skipped", "skip", f"Not tested: it posts to another site ({urlparse(form['action']).netloc}); "
                "nothing is sent there (page %s)." % page_path, sel, idea=IDEA)
        return
    res, blocked = {}, []
    for name, (plan, observe) in build_plans(form["fields"]).items():
        try:
            res[name] = run_attempt(browser, url, form["n"], plan, observe, blocked)
        except Exception as err:  # a timeout or navigation race must not hide a form
            if name == "valid":
                rep.add("form-skipped", "skip", f"Not tested: the valid submission could not be run ({str(err)[:100]}).",
                        sel, idea=IDEA)
                return
            rep.add("attempt-not-run", "skip", f"The '{name}' attempt could not run: {str(err)[:100]}.",
                    f"{sel} [{name}]", idea=IDEA)
    if blocked:
        rep.add("cross-origin-blocked", "skip", f"A submission to another site ({blocked[0]}) was blocked, "
                f"so this form's behaviour could not be judged (page {page_path}).", sel, idea=IDEA)
        return
    if res["valid"]["blocked"]:
        rep.add("form-skipped", "skip", "Not tested: the browser's own validation rejected the generated valid values "
                "(a pattern or rule the audit cannot satisfy).", sel, idea=IDEA)
        return
    if not judge(rep, page_path, form, res):
        rep.add("form-ok", "pass", f"All {len(res)} attempts were handled sensibly (page {page_path}).", sel, idea=IDEA)


def same_site_links(page, base):
    hrefs = page.evaluate("[...document.querySelectorAll('a[href]')].map(a => a.href)")
    out = []
    for h in hrefs:
        u = urldefrag(urljoin(base, h))[0]
        p = urlparse(u)
        if p.netloc == urlparse(base).netloc and (not Path(p.path).suffix or p.path.endswith((".html", ".htm"))):
            out.append(u)
    return out


def audit(browser, start, max_pages, rep):
    seen, queue, forms_seen = set(), [start], 0
    while queue and len(seen) < max_pages:
        url = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        ctx = browser.new_context()
        _report.guard(ctx, start, [])
        page = ctx.new_page()
        try:
            page.goto(url, wait_until="load", timeout=20000)
            forms = page.evaluate(JS_DISCOVER)
            queue += same_site_links(page, url)
        except Exception as err:
            if url == start:
                _report.cannot_run(f"could not open {url}: {str(err).splitlines()[0]}")
            rep.add("page-not-loaded", "skip", f"Could not load the page: {str(err)[:100]}.", url, idea=IDEA)
            continue
        finally:
            ctx.close()
        path = urlparse(url).path or "/"
        for form in forms:
            forms_seen += 1
            audit_form(browser, rep, url, path, form)
    if not forms_seen:
        rep.add("no-forms", "skip", f"No forms found on {len(seen)} page(s).", start, idea=IDEA)


def main():
    ap = argparse.ArgumentParser(description="Submit every form with awkward input and report what breaks.")
    ap.add_argument("target", help="URL, directory, or .html file")
    ap.add_argument("--max-pages", type=int, default=10, help="same-site pages to crawl (default 10)")
    _report.base_args(ap, "form-audit-report")
    args = ap.parse_args()
    sync_api = _report.require_playwright()
    rep = _report.Report("form_audit", args.target, quiet=args.quiet)
    server, url = _report.serve_path(args.target)
    try:
        with sync_api.sync_playwright() as pw:
            try:
                browser = _report.launch(pw)
            except sync_api.Error as err:
                _report.cannot_run(f"could not launch Chromium: {err}")
            audit(browser, url, args.max_pages, rep)
            browser.close()
    finally:
        if server:
            server.shutdown()
    sys.exit(rep.finish(args.out, args.strict))


if __name__ == "__main__":
    main()
