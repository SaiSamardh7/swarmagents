#!/usr/bin/env python3
"""Check cookies, login, logout and session handling, plus dates, time zones and language.

Opens the page in Chromium and reports two groups of problems.

Cookies and sessions (backlog idea 17)
  Always, with no login needed:
    cookie-not-httponly   a session-looking cookie (name has session, sess, sid, auth,
                          token or jwt) that page scripts can read
    cookie-not-secure     that cookie lacks Secure (warn on http://localhost, where it cannot apply)
    cookie-no-samesite    that cookie has no SameSite, or SameSite=None
    token-in-web-storage  a JWT-shaped or long token value in localStorage/sessionStorage
  With --login steps.json --protected URL [--logout-selector CSS]:
    protected-open, session-not-persisted, logout-keeps-session, back-button-shows-private
    If a login step fails, login-failed is reported as skip and so are the rules that need a login.

Dates, time zones and language (backlog idea 18)
  The page is loaded under several time zones and locales (Playwright timezone_id and locale):
    invalid-date, raw-timestamp, time-ignores-timezone, ambiguous-date, locale-ignored

Cookie values, tokens and passwords are never printed or written to the report: only names and flags.

Login steps file: a JSON list of steps, run in order:
    {"goto": "/login"}  {"fill": "#email", "value": "me@test.dev"}
    {"fill": "#password", "value_env": "APP_PASSWORD"}  {"click": "button[type=submit]"}
    {"expect_text": "Welcome"}  {"expect_url": "/account"}
The password is read from the named environment variable and never echoed.

Usage:
    python3 scripts/session_audit.py http://localhost:3000
    python3 scripts/session_audit.py http://localhost:3000 --login steps.json \\
        --protected /account --logout-selector "#logout" --strict
    python3 scripts/session_audit.py dist/ --timezones UTC,Pacific/Auckland --locales en-US,fr-FR

Anti-forgery cookies (names containing csrf or xsrf) are not session cookies for any rule: frameworks
leave them readable and keep them after logout. logout-keeps-session judges only the cookies the login
steps set or changed, plus whether the protected URL is still open.

Not covered: missing-lang (owned by another check), server-side session fixation or expiry,
CSRF, and real translation quality. Point it at a local or staging build: it logs in and out for real.
"""
import argparse
import difflib
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urljoin, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _report  # noqa: E402

SESSION_NAME = re.compile(r"session|sess|sid|auth|token|jwt", re.I)
ANTI_FORGERY = re.compile(r"csrf|xsrf", re.I)  # meant to be script-readable and kept after logout
JWT_VALUE = re.compile(r"^eyJ[\w-]+\.[\w-]+\.[\w-]*$")
LONG_TOKEN = re.compile(r"^[A-Za-z0-9_\-.=+/]{40,}$")
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
STEP_KEYS = ("goto", "fill", "click", "expect_text", "expect_url")
SAME_PAGE = 0.9  # text similarity above which two views count as the same content
STEP_TIMEOUT_MS = 5000

INVALID_DATE = re.compile(r"Invalid Date|\bNaN\s*[:/.\-]\s*(?:NaN|\d)|(?:\d|NaN)\s*[:/.\-]\s*NaN\b"
                          r"|\bNaN\s*(?:AM|PM|am|pm|(?:seconds?|minutes?|hours?|days?|weeks?|months?|years?) ago)")
RAW_ISO = re.compile(r"\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?")
RAW_EPOCH = re.compile(r"\b(?:date|time|timestamp|created|updated|posted|published|modified|at|on|ts)\b"
                       r"\W{0,3}(1\d{9}(?:\d{3})?)\b", re.I)
NUMERIC_DATE = re.compile(r"(?<![\d/.\-])(\d{1,2})([/.\-])(\d{1,2})\2(\d{4})(?![\d/.\-])")
TIME_OF_DAY = re.compile(r"[T ]\d{2}:\d{2}")
ZONE_LABEL = re.compile(r"\b(?:UTC|GMT|IST|CET|CEST|BST|MSK|JST|KST|HKT|[A-Z]{2,4}T)\b|[+-]\d{2}:?\d{2}\b|\bZ\b")
LOCALE_TOKEN = re.compile(
    r"(?<![\d.,])(?:\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?|\d+[.,]\d+)(?![\d.,])"
    r"|\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? \d{1,2}, \d{4}\b"
    r"|(?<![\d/])\d{1,2}/\d{1,2}/\d{2,4}(?![\d/])")

JS_PAGE = r"""() => {
  const skip = 'script,style,noscript,template,pre,code,kbd,samp,textarea';
  const hidden = el => el.checkVisibility && !el.checkVisibility({visibilityProperty: true});
  const parts = [], walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = walker.nextNode());) {
    const el = n.parentElement, t = n.nodeValue.replace(/\s+/g, ' ').trim();
    if (t && el && !el.closest(skip) && !hidden(el)) parts.push(t);
  }
  const times = [...document.querySelectorAll('time[datetime]')].filter(e => !e.closest(skip))
    .map(e => ({datetime: e.getAttribute('datetime'), text: e.textContent.replace(/\s+/g, ' ').trim()}));
  const langs = [...document.querySelectorAll('link[rel~=alternate][hreflang],a[hreflang]')]
    .map(e => e.getAttribute('hreflang').toLowerCase()).filter(l => l !== 'x-default');
  const switcher = !!document.querySelector('[class*="lang-switch" i],[class*="language-switch" i],'
    + '[id*="lang-switch" i],select[name*="lang" i],select[id*="lang" i],[aria-label*="language" i]');
  const store = [];
  for (const s of [localStorage, sessionStorage])
    for (let i = 0; i < s.length; i++) store.push([s.key(i), s.getItem(s.key(i)) || '']);
  return {text: parts.join('\n'), times, langs, switcher, store};
}"""


class StepFailed(Exception):
    """A login step did not do what it said."""


def parse_args():
    p = argparse.ArgumentParser(description="Audit cookies, login/logout, sessions, dates and time zones.",
                                formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    p.add_argument("url", help="page to audit: a URL, a directory, or an html file")
    p.add_argument("--login", metavar="STEPS.json", help="JSON list of login steps (see above)")
    p.add_argument("--protected", metavar="URL", help="a page only a signed-in user may see")
    p.add_argument("--logout-selector", metavar="CSS", help="the control that signs the user out")
    p.add_argument("--timezones", default="UTC,America/Los_Angeles,Asia/Kolkata",
                   help="comma list of time zones (default: %(default)s)")
    p.add_argument("--locales", default="en-US,de-DE,ja-JP", help="comma list of locales (default: %(default)s)")
    _report.base_args(p, "session-audit-report")
    return p.parse_args()


# ---------- helpers ----------

def csv(text):
    return [item.strip() for item in text.split(",") if item.strip()]


def is_local(url):
    return (urlparse(url).hostname or "") in LOCAL_HOSTS


def flags(cookie, declared=None):
    """Name and flags only; never the value."""
    return (f"{cookie['name']}: HttpOnly={'yes' if cookie.get('httpOnly') else 'no'} "
            f"Secure={'yes' if cookie.get('secure') else 'no'} SameSite={samesite(cookie, declared or {})}")


def track_samesite(page, declared):
    """Record the SameSite attribute each Set-Cookie header declares (the browser hides an absent one as Lax)."""
    def on_response(resp):
        try:
            lines = resp.all_headers().get("set-cookie", "")
        except Exception:  # a response that is gone cannot be inspected
            return
        for line in filter(None, lines.split("\n")):
            name, _, rest = line.partition("=")
            if not rest.split(";")[0].strip():  # a header that clears the cookie says nothing about its flags
                continue
            name = name.strip()
            m = re.search(r";\s*samesite=(\w+)", line, re.I)
            declared[name] = m.group(1).lower() if m else "none"
    page.on("response", on_response)


def session_cookies(cookies):
    return [c for c in cookies if SESSION_NAME.search(c["name"]) and not ANTI_FORGERY.search(c["name"])]


def load_steps(path):
    try:
        steps = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        _report.cannot_run(f"cannot read the login steps {path}: {err}")
    if not isinstance(steps, list) or not steps:
        _report.cannot_run("the login steps file must be a non-empty JSON list")
    for i, step in enumerate(steps, 1):
        if not isinstance(step, dict) or sum(k in step for k in STEP_KEYS) != 1:
            _report.cannot_run(f"login step {i} must have exactly one of: {', '.join(STEP_KEYS)}")
        if "fill" in step and ("value" in step) == ("value_env" in step):
            _report.cannot_run(f"login step {i}: a fill needs exactly one of value or value_env")
    return steps


def describe(i, step):
    key = next(k for k in STEP_KEYS if k in step)
    detail = step[key] if key in ("goto", "click", "fill", "expect_text", "expect_url") else ""
    return f"step {i} ({key} {detail})"


def run_steps(page, steps, base, pw_error):
    for i, step in enumerate(steps, 1):
        where = describe(i, step)
        try:
            if "goto" in step:
                page.goto(urljoin(base, step["goto"]), wait_until="load")
            elif "fill" in step:
                value = step.get("value")
                if "value_env" in step:
                    value = os.environ.get(step["value_env"])
                    if value is None:
                        raise StepFailed(f"{where}: environment variable {step['value_env']} is not set")
                page.fill(step["fill"], value, timeout=STEP_TIMEOUT_MS)
            elif "click" in step:
                page.click(step["click"], timeout=STEP_TIMEOUT_MS)
                settle(page)
            elif "expect_text" in step:
                page.wait_for_function("t => document.body && document.body.innerText.includes(t)",
                                       arg=step["expect_text"], timeout=STEP_TIMEOUT_MS)
            else:
                page.wait_for_url(lambda u, s=step["expect_url"]: s in u, timeout=STEP_TIMEOUT_MS)
        except pw_error as err:
            raise StepFailed(f"{where} failed: {str(err).splitlines()[0][:120]}") from None


def settle(page):
    try:
        page.wait_for_load_state("networkidle", timeout=3000)
    except Exception:  # a page that never goes idle is still readable
        pass
    page.wait_for_timeout(250)


def view(page, response):
    """What a page showed: status, path and normalised text."""
    settle(page)
    text = " ".join(page.inner_text("body").split()) if page.query_selector("body") else ""
    return {"status": response.status if response else 0, "path": urlparse(page.url).path, "text": text}


def same_content(a, b):
    if a["status"] in (401, 403) or a["path"] != b["path"]:
        return False
    return a["text"] == b["text"] or difflib.SequenceMatcher(None, a["text"], b["text"]).ratio() >= SAME_PAGE


# ---------- idea 17: cookies, storage, login ----------

def samesite(cookie, declared):
    return declared.get(cookie["name"], str(cookie.get("sameSite") or "none").lower())


def check_cookies(rep, url, cookies, store, declared):
    seen = session_cookies(cookies)
    for c in seen:
        if not c.get("httpOnly"):
            rep.add("cookie-not-httponly", "fail", f"The cookie '{c['name']}' can be read by page scripts, so a script "
                    "injected into the page could steal the session. Set HttpOnly on it.", url, flags(c, declared), idea=17)
        if not c.get("secure"):
            local = url.startswith("http://") and is_local(url)
            rep.add("cookie-not-secure", "warn" if local else "fail",
                    f"The cookie '{c['name']}' is not marked Secure"
                    + (" (expected on http://localhost; fix it before you go live)." if local else
                       ", so it can be sent over an unencrypted connection. Set Secure."), url, flags(c, declared), idea=17)
        if samesite(c, declared) == "none":
            rep.add("cookie-no-samesite", "warn", f"The cookie '{c['name']}' has no SameSite setting, which leaves it "
                    "open to cross-site request forgery. Use SameSite=Lax or Strict.", url, flags(c, declared), idea=17)
    for rule, ok in (("cookie-not-httponly", all(c.get("httpOnly") for c in seen)),
                     ("cookie-not-secure", all(c.get("secure") for c in seen)),
                     ("cookie-no-samesite", all(samesite(c, declared) != "none" for c in seen))):
        if ok:
            rep.add(rule, "pass", "Every session cookie passes." if seen else "No session cookies were set.", url, idea=17)
    keys = sorted({k for k, v in store if JWT_VALUE.match(v) or LONG_TOKEN.match(v)})
    for key in keys:
        rep.add("token-in-web-storage", "warn", f"Web storage key '{key}' holds what looks like a token. Any script on "
                "the page can read it; prefer an HttpOnly cookie.", url, f"key: {key}", idea=17)
    if not keys:
        rep.add("token-in-web-storage", "pass", "No token-like values in web storage.", url, idea=17)


LOGIN_RULES = ("protected-open", "session-not-persisted", "logout-keeps-session", "back-button-shows-private")


def skip_rules(rep, rules, reason, location):
    for rule in rules:
        rep.add(rule, "skip", reason, location, idea=17)


def check_login(browser, rep, target, args, steps, pw_error):
    protected = urljoin(target, args.protected)
    ctx = browser.new_context()
    page = ctx.new_page()
    declared = {}
    track_samesite(page, declared)
    try:
        page.goto(target, wait_until="load")  # the cookie jar as it is before logging in
    except pw_error:
        pass
    before = {c["name"]: c["value"] for c in session_cookies(ctx.cookies())}
    try:
        run_steps(page, steps, target, pw_error)
        signed = view(page, page.goto(protected, wait_until="load"))
    except StepFailed as err:
        rep.add("login-failed", "skip", f"Could not sign in, so the login rules were not run: {err}", target, idea=17)
        skip_rules(rep, LOGIN_RULES, "needs a successful login", target)
        ctx.close()
        return []
    if signed["status"] >= 400 or signed["path"] != urlparse(protected).path:
        rep.add("login-failed", "skip", "Signed in, but the protected URL did not show a page for the signed-in user "
                f"(status {signed['status']}, ended at {signed['path']}), so the login rules were not run.",
                protected, idea=17)
        skip_rules(rep, LOGIN_RULES, "needs a protected page that loads after login", protected)
        ctx.close()
        return []
    cookies = ctx.cookies()
    logged_in = {c["name"]: c["value"] for c in session_cookies(cookies) if before.get(c["name"]) != c["value"]}
    store = page.evaluate(JS_PAGE)["store"]

    anon_ctx = browser.new_context()
    anon_page = anon_ctx.new_page()
    anon = view(anon_page, anon_page.goto(protected, wait_until="load"))
    anon_ctx.close()
    if same_content(anon, signed):
        rep.add("protected-open", "fail", "Someone who is not signed in sees the same content at the protected URL as a "
                "signed-in user. Redirect to login or answer 401/403.", protected, f"status {anon['status']}", idea=17)
    else:
        rep.add("protected-open", "pass", "The protected URL is closed to visitors who are not signed in.", protected, idea=17)

    again = view(page, page.reload())
    if same_content(again, signed):
        rep.add("session-not-persisted", "pass", "The session survives a reload.", protected, idea=17)
    else:
        rep.add("session-not-persisted", "fail", "After signing in, reloading the protected URL shows the signed-out "
                "state. The session is not kept.", protected, f"status {again['status']}, path {again['path']}", idea=17)

    if not args.logout_selector:
        skip_rules(rep, LOGIN_RULES[2:], "no --logout-selector was given", protected)
        ctx.close()
        return [(cookies, store, declared)]
    try:
        page.click(args.logout_selector, timeout=STEP_TIMEOUT_MS)
        settle(page)
    except pw_error as err:
        skip_rules(rep, LOGIN_RULES[2:], f"could not click the logout control {args.logout_selector}: "
                   f"{str(err).splitlines()[0][:100]}", protected)
        ctx.close()
        return [(cookies, store, declared)]
    left = [c for c in session_cookies(ctx.cookies()) if c.get("value") and logged_in.get(c["name"]) == c["value"]]
    back = page.go_back()
    back_view = view(page, back) if back else None
    after = view(page, page.goto(protected, wait_until="load"))
    if left or same_content(after, signed):
        why = ("the session cookie " + ", ".join(f"'{c['name']}'" for c in left) + " is still set") if left else \
              "the protected URL is still open"
        rep.add("logout-keeps-session", "fail", f"After logging out, {why}. Clear the cookie and end the session on "
                "the server.", protected, "; ".join(flags(c) for c in left), idea=17)
    else:
        rep.add("logout-keeps-session", "pass", "Logging out ends the session.", protected, idea=17)
    if back_view is None:
        rep.add("back-button-shows-private", "skip", "There was no earlier page to go Back to.", protected, idea=17)
    elif same_content(back_view, signed):
        rep.add("back-button-shows-private", "warn", "After logging out, the Back button shows the protected page from "
                "cache. Send Cache-Control: no-store on private pages.", protected, idea=17)
    else:
        rep.add("back-button-shows-private", "pass", "Back after logout does not show private content.", protected, idea=17)
    ctx.close()
    return [(cookies, store, declared)]


# ---------- idea 18: dates, time zones, language ----------

def load_page(browser, url, tz, locale):
    ctx = browser.new_context(timezone_id=tz, locale=locale)
    page = ctx.new_page()
    declared = {}
    track_samesite(page, declared)
    resp = page.goto(url, wait_until="load")
    settle(page)
    data = page.evaluate(JS_PAGE)
    data["raw"] = resp.text() if resp else ""
    data["cookies"], data["declared"] = ctx.cookies(), declared
    ctx.close()
    return data


def first_hit(loads, pattern):
    """First regex match across the loads: (match text, context label) or None."""
    for (tz, loc), data in loads.items():
        m = pattern.search(data["text"])
        if m:
            return m.group(0), f"{tz}, {loc}"
    return None


def ambiguous(loads):
    for (tz, loc), data in loads.items():
        for m in NUMERIC_DATE.finditer(data["text"]):
            if int(m.group(1)) <= 12 and int(m.group(3)) <= 12 and m.group(1) != m.group(3):
                return m.group(0), f"{tz}, {loc}"
    return None


def js_tokens(data):
    """Number and date strings on screen that the page's scripts made, not ones typed into the HTML."""
    static = re.sub(r"<script\b.*?</script>", "", data["raw"], flags=re.S | re.I)
    return {t for t in LOCALE_TOKEN.findall(data["text"]) if t not in static}


def check_dates(rep, url, loads, tzs, locales):
    def report(rule, status, hit, message):
        if hit:
            rep.add(rule, status, f"{message} Seen as '{hit[0]}' with {hit[1]}.", url, hit[0], idea=18)
        else:
            rep.add(rule, "pass", "No problem found.", url, idea=18)

    report("invalid-date", "fail", first_hit(loads, INVALID_DATE), "A date or time shows as invalid.")
    iso = first_hit(loads, RAW_ISO)
    epoch = None if iso else first_hit(loads, RAW_EPOCH)
    report("raw-timestamp", "warn", iso or epoch,
           "A raw machine timestamp is shown where a readable date belongs. Format it for the reader.")
    report("ambiguous-date", "warn", ambiguous(loads),
           "An all-numeric date reads differently in different countries (day/month or month/day). Spell out the month.")

    base = {tz: loads[(tz, locales[0])] for tz in tzs}
    count = len(base[tzs[0]]["times"])
    flagged = []
    if len(tzs) > 1 and all(len(d["times"]) == count for d in base.values()):
        for i in range(count):
            texts = {d["times"][i]["text"] for d in base.values()}
            stamp = base[tzs[0]]["times"][i]["datetime"]
            if TIME_OF_DAY.search(stamp) and len(texts) == 1 and not ZONE_LABEL.search(next(iter(texts))):
                flagged.append((next(iter(texts)), stamp))
    for text, stamp in flagged:
        rep.add("time-ignores-timezone", "warn", f"A time ('{text}') reads the same in every time zone and names no zone. "
                "Show it in the visitor's local time, or label the zone.", url, f'<time datetime="{stamp}">', idea=18)
    if not flagged:
        rep.add("time-ignores-timezone", "pass", "Times follow the viewer's zone or name their own.", url, idea=18)

    first = loads[(tzs[0], locales[0])]
    multi = len(set(first["langs"])) > 1 or first["switcher"]
    if len(locales) < 2:
        rep.add("locale-ignored", "skip", "Needs at least two locales to compare.", url, idea=18)
    elif not multi:
        rep.add("locale-ignored", "pass", "The page is single-language, so one number format is fine.", url, idea=18)
    else:
        same = sorted(js_tokens(loads[(tzs[0], locales[0])]) & js_tokens(loads[(tzs[0], locales[1])]))
        if same:
            rep.add("locale-ignored", "warn", f"The page offers several languages, but '{same[0]}' is formatted the same "
                    f"in {locales[0]} and {locales[1]}. Format numbers and dates with the visitor's locale.",
                    url, same[0], idea=18)
        else:
            rep.add("locale-ignored", "pass", "Numbers and dates change with the locale.", url, idea=18)


def main():
    args = parse_args()
    if bool(args.login) != bool(args.protected):
        _report.cannot_run("--login and --protected go together")
    steps = load_steps(args.login) if args.login else None
    tzs, locales = csv(args.timezones), csv(args.locales)
    if not tzs or not locales:
        _report.cannot_run("--timezones and --locales need at least one value each")
    sync_api = _report.require_playwright()
    server, url = _report.serve_path(args.url)
    rep = _report.Report("session_audit", url, quiet=args.quiet)
    try:
        with sync_api.sync_playwright() as pw:
            browser = _report.launch(pw)
            combos = [(tz, locales[0]) for tz in tzs] + [(tzs[0], loc) for loc in locales[1:]]
            try:
                loads = {c: load_page(browser, url, *c) for c in combos}
            except sync_api.Error as err:
                _report.cannot_run(f"could not load {url}: {str(err).splitlines()[0]}")
            first = loads[combos[0]]
            snapshots = [(first["cookies"], first["store"], first["declared"])]
            if steps:
                snapshots += check_login(browser, rep, url, args, steps, sync_api.Error)
            merged = {c["name"]: c for snap in snapshots for c in snap[0]}
            check_cookies(rep, url, list(merged.values()), sorted({tuple(kv) for snap in snapshots for kv in snap[1]}),
                          {n: v for snap in snapshots for n, v in snap[2].items()})
            check_dates(rep, url, loads, tzs, locales)
            browser.close()
    finally:
        if server:
            server.shutdown()
    sys.exit(rep.finish(args.out, args.strict))


if __name__ == "__main__":
    main()
