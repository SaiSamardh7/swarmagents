#!/usr/bin/env python3
"""Call a running API and report where its behaviour and its OpenAPI contract disagree.

Reads an OpenAPI 3 document (JSON only), builds a valid request for every operation
from the spec's examples, defaults and schemas, sends it, then sends deliberately
broken variants, and compares every answer with what the spec promises.

Checks:
  input handling   valid-request-rejected, server-error, invalid-input-accepted,
                   error-leaks-internals                                    (idea 53)
  contract         undocumented-status, response-schema-mismatch,
                   wrong-content-type, client-calls-unknown-endpoint        (idea 54)
  authentication   auth-not-enforced, bad-token-accepted, auth-status-wrong (idea 55)
  webhooks         webhook-accepts-unsigned, webhook-accepts-bad-signature,
                   webhook-rejects-valid, webhook-replay-accepted           (idea 58)
  limits           rate-limit-missing, rate-limit-no-retry-after,
                   slow-response, no-response                               (idea 60)

Safety: only GET and HEAD operations are sent unless you pass --allow-writes. Even
then, point this at a LOCAL or STAGING API, never production: write operations are
really called, with test values. The credential is read from the environment variable
named by --auth-env and sent as the --auth-header header ("Authorization: Bearer" by
default, or e.g. "X-API-Key" to send the bare value). It never appears in any output.

Does NOT cover: YAML specs (the standard library cannot parse YAML: convert to JSON
first, and a non-JSON spec exits with code 2); Swagger 2; $refs to other files; API
keys sent in a query string or cookie; OAuth flows; the spec's own `webhooks` section.
Response bodies are checked for type, required, enum, items, nested objects and allOf
only. Skipped: oneOf/anyOf/not, additionalProperties, format, pattern, min/max and
length limits, readOnly/writeOnly. Rate limits are probed on every GET operation whose
spec documents a 429; --base-url must include any path prefix such as /v1.

Usage:
    python3 scripts/api_audit.py --spec openapi.json --base-url http://localhost:8000
    AUDIT_TOKEN=... python3 scripts/api_audit.py --spec openapi.json \\
        --base-url http://localhost:8000 --auth-env AUDIT_TOKEN --allow-writes --strict
    python3 scripts/api_audit.py --spec openapi.json --base-url http://localhost:8000 \\
        --client-dir web/src --rate-limit-probe 30 --slow-ms 1000
    WH_SECRET=... python3 scripts/api_audit.py --spec openapi.json --base-url http://localhost:8000 \\
        --webhook-path /hooks/payments --webhook-secret-env WH_SECRET --allow-writes

Webhook probes POST to --webhook-path; the correctly signed delivery is always sent
(you named the path), the replay probe only with --allow-writes.
"""
import argparse
import copy
import hashlib
import hmac
import http.client
import json
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _report  # noqa: E402

TOOL = "api_audit"
METHODS = ("get", "put", "post", "delete", "patch", "head", "options")
SAFE_METHODS = ("GET", "HEAD")
BAD_TOKEN = "invalid-token-for-audit"
MAX_BODY = 1_000_000  # at most 1 MB of any response body is read; a longer body is marked truncated
LEAK_SCAN = 8_192  # only this many leading characters of an error body are searched for leaks
MAX_VARIANTS = 14
CLIENT_SUFFIXES = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".vue", ".svelte", ".html"}
CLIENT_SKIP_DIRS = {"node_modules", "dist", "build", ".git"}
LEAK = re.compile(
    r"Traceback \(most recent call last\)"
    r"|File \"[^\"]{1,300}\", line \d+"
    r"|\bat [\w.$<>]{1,200} \((?:/|[A-Za-z]:\\)[^)]{0,300}:\d+(?::\d+)?\)"
    r"|(?:/[\w.@-]{1,100}){2,10}\.(?:py|js|ts|rb|java|go|php|cs):\d+"
    r"|\bSELECT\s+[\w*`\",. ]{1,200}\s+FROM\s+\w+|\bINSERT\s+INTO\s+\w+|\bUPDATE\s+\w+\s+SET\b|\bDELETE\s+FROM\s+\w+"
    r"|\bsyntax error at or near\b|\bsqlite3\.\w*Error\b", re.I)


def find_leak(text):
    """The first stack trace, file path or SQL fragment in the start of an error body, or None."""
    m = LEAK.search(text[:LEAK_SCAN])
    return m.group(0) if m else None


RATE_HEADER = re.compile(r"^(x-)?rate-?limit|^retry-after$", re.I)
DUPLICATE_HINT = re.compile(r"duplicate|already|idempot|replay|seen before", re.I)


# ---------- HTTP ----------

@dataclass
class Resp:
    status: int = 0
    headers: dict = field(default_factory=dict)
    body: bytes = b""
    seconds: float = 0.0
    error: str = ""
    truncated: bool = False

    @property
    def text(self):
        return self.body.decode("utf-8", "replace")

    @property
    def timed_out(self):
        return self.error == "timeout"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def send(method, url, headers=None, body=None, timeout=10.0):
    """One HTTP call; never raises. 3xx/4xx/5xx come back as normal responses."""
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    t0 = time.perf_counter()

    def done(f, status):
        body = f.read(MAX_BODY + 1)
        return Resp(status, {k.lower(): v for k, v in f.headers.items()}, body[:MAX_BODY],
                    time.perf_counter() - t0, truncated=len(body) > MAX_BODY)
    try:
        with _OPENER.open(req, timeout=timeout) as f:
            return done(f, f.status)
    except urllib.error.HTTPError as e:
        return done(e, e.code)
    except (socket.timeout, TimeoutError):
        return Resp(error="timeout", seconds=time.perf_counter() - t0)
    except urllib.error.URLError as e:
        timed = isinstance(e.reason, (socket.timeout, TimeoutError))
        return Resp(error="timeout" if timed else str(e.reason), seconds=time.perf_counter() - t0)
    except (OSError, http.client.HTTPException) as e:
        return Resp(error=str(e) or type(e).__name__, seconds=time.perf_counter() - t0)


# ---------- spec helpers ----------

def deref(spec, node):
    """Follow local $refs (#/...); anything else resolves to an empty schema."""
    for _ in range(20):
        if not (isinstance(node, dict) and "$ref" in node):
            return node
        ref = node["$ref"]
        if not ref.startswith("#/"):
            return {}
        node = spec
        for part in ref[2:].split("/"):
            try:
                node = node[part.replace("~1", "/").replace("~0", "~")]
            except (KeyError, TypeError, IndexError):
                return {}
    return {}


def is_json(media):
    return media == "application/json" or media.endswith("+json")


@dataclass
class Op:
    method: str
    path: str
    op: dict
    params: list
    secured: bool

    @property
    def loc(self):
        return f"{self.method} {self.path}"


def operations(spec):
    out = []
    for path, item in (spec.get("paths") or {}).items():
        item = deref(spec, item)
        if not isinstance(item, dict):
            continue
        for method in METHODS:
            op = item.get(method)
            if not isinstance(op, dict):
                continue
            merged = {}
            for p in (item.get("parameters") or []) + (op.get("parameters") or []):
                p = deref(spec, p)
                if isinstance(p, dict) and "name" in p:
                    merged[(p["name"], p.get("in"))] = p
            sec = op["security"] if "security" in op else spec.get("security") or []
            out.append(Op(method.upper(), path, op, list(merged.values()), bool(sec) and all(sec)))
    return out


def gen_value(spec, schema, depth=0):
    """A plausible valid value: example, default, first enum value, else by type."""
    s = deref(spec, schema)
    if not isinstance(s, dict) or depth > 6:
        return None
    for key in ("example", "default"):
        if key in s:
            return s[key]
    if s.get("enum"):
        return s["enum"][0]
    if s.get("allOf"):
        merged = {}
        for sub in s["allOf"]:
            v = gen_value(spec, sub, depth + 1)
            if isinstance(v, dict):
                merged.update(v)
        return merged
    for key in ("oneOf", "anyOf"):
        if s.get(key):
            return gen_value(spec, s[key][0], depth + 1)
    t = s.get("type")
    t = next((x for x in t if x != "null"), None) if isinstance(t, list) else t
    t = t or ("object" if "properties" in s else "string")
    if t == "object":
        return {k: gen_value(spec, v, depth + 1) for k, v in (s.get("properties") or {}).items()
                if not deref(spec, v).get("readOnly")}
    if t == "array":
        return [gen_value(spec, s.get("items", {}), depth + 1)]
    if t in ("integer", "number"):
        lo, hi = s.get("minimum"), s.get("maximum")
        return lo if lo is not None else (min(1, hi) if hi is not None else 1)
    if t == "boolean":
        return True
    fmt = {"date-time": "2020-01-01T00:00:00Z", "date": "2020-01-01", "email": "audit@example.com",
           "uuid": "123e4567-e89b-12d3-a456-426614174000", "uri": "https://example.com"}
    text = fmt.get(s.get("format"), "string")
    text = text.ljust(s.get("minLength", 0), "x")
    return text[:s["maxLength"]] if "maxLength" in s else text


def mutations(spec, schema, where):
    """Invalid values for one schema: [(what is wrong, value)]. where: 'json' or 'str' (query/path)."""
    s = deref(spec, schema)
    t, out = s.get("type"), []
    if t in ("integer", "number"):
        out.append(("text instead of a number", "not-a-number"))
        if "minimum" in s:
            out.append((f"below the minimum of {s['minimum']}", s["minimum"] - 1))
        if "maximum" in s:
            out.append((f"above the maximum of {s['maximum']}", s["maximum"] + 1))
    elif t == "boolean":
        out.append(("text instead of true/false", "maybe"))
    elif t == "string":
        if where == "json":
            out.append(("a number instead of text", 12345))
        if "maxLength" in s and s["maxLength"] < 20000:
            out.append((f"far over the maxLength of {s['maxLength']}", "x" * (s["maxLength"] * 10 + 1000)))
    elif t in ("array", "object") and where == "json":
        out.append((f"text instead of {'a list' if t == 'array' else 'an object'}", "not-valid"))
    if s.get("enum"):
        out.append(("a value outside the allowed list", "not-in-enum-zz"))
    return out


def validate(spec, value, schema, path="$", depth=0):
    """Problems where `value` breaks `schema` (type, required, enum, items, nested objects, allOf)."""
    s = deref(spec, schema)
    if not isinstance(s, dict) or depth > 12:
        return []
    problems = []
    for sub in s.get("allOf") or []:
        problems += validate(spec, value, sub, path, depth + 1)
    t = s.get("type")
    types = [x for x in (t if isinstance(t, list) else [t]) if x]
    if value is None and (s.get("nullable") or "null" in types):
        return problems
    types = [x for x in types if x != "null"]
    if types and not any(_type_ok(value, x) for x in types):
        return problems + [f"{path} should be {'/'.join(types)} but is {_json_type(value)}"]
    if "enum" in s and value not in s["enum"]:
        problems.append(f"{path} is {value!r}, which is not in the allowed values")
    if isinstance(value, dict):
        problems += [f"{path} is missing required property '{r}'" for r in s.get("required") or [] if r not in value]
        for key, sub in (s.get("properties") or {}).items():
            if key in value:
                problems += validate(spec, value[key], sub, f"{path}.{key}", depth + 1)
    elif isinstance(value, list) and "items" in s:
        for i, item in enumerate(value[:20]):
            problems += validate(spec, item, s["items"], f"{path}[{i}]", depth + 1)
    return problems


def _json_type(v):
    return ("null" if v is None else "boolean" if isinstance(v, bool) else "integer" if isinstance(v, int)
            else "number" if isinstance(v, float) else "string" if isinstance(v, str)
            else "array" if isinstance(v, list) else "object")


def _type_ok(v, t):
    actual = _json_type(v)
    return actual == t or (t == "number" and actual == "integer") or \
        (t == "integer" and isinstance(v, float) and v.is_integer())


# ---------- requests ----------

@dataclass
class Req:
    method: str
    path: str
    path_params: dict = field(default_factory=dict)
    query: dict = field(default_factory=dict)
    headers: dict = field(default_factory=dict)
    body: object = None
    raw_body: bytes = None

    def target(self):
        path = self.path
        for k, v in self.path_params.items():
            path = path.replace("{" + k + "}", urllib.parse.quote(str(v), safe=""))
        flat = {k: (str(v).lower() if isinstance(v, bool) else v) for k, v in self.query.items()}
        return path + ("?" + urllib.parse.urlencode(flat, doseq=True) if flat else "")


def json_body(spec, op):
    """('none'|'other'|'json', example value, schema) for an operation's request body."""
    content = deref(spec, op.get("requestBody") or {}).get("content") or {}
    for mt, media in content.items():
        if is_json(mt.lower()):
            media = deref(spec, media)
            ex = media.get("example")
            if ex is None and isinstance(media.get("examples"), dict) and media["examples"]:
                ex = deref(spec, next(iter(media["examples"].values()))).get("value")
            schema = media.get("schema", {})
            return "json", ex if ex is not None else gen_value(spec, schema), schema
    return ("other" if content else "none"), None, None


def build_valid(spec, info):
    kind, body, _ = json_body(spec, info.op)
    if kind == "other":
        return None
    req = Req(info.method, info.path, body=body if kind == "json" else None)
    for p in info.params:
        schema = p.get("schema", {})
        has_value = "example" in p or "examples" in p or "example" in deref(spec, schema) \
            or "default" in deref(spec, schema)
        if p.get("in") == "path" or (p.get("in") in ("query", "header") and (p.get("required") or has_value)):
            if "example" in p:
                value = p["example"]
            elif isinstance(p.get("examples"), dict) and p["examples"]:
                value = deref(spec, next(iter(p["examples"].values()))).get("value")
            else:
                value = gen_value(spec, schema)
            if p["in"] == "path":
                req.path_params[p["name"]] = value
            elif p["in"] == "query":
                req.query[p["name"]] = value
            elif p["name"].lower() not in ("authorization", "content-type", "accept"):
                req.headers[p["name"]] = str(value)
    return req


def invalid_variants(spec, info, base):
    """[(what is wrong, Req)]: input the spec says must be refused."""
    out = []
    for p in info.params:
        if p.get("in") not in ("path", "query"):
            continue
        name, store = p["name"], ("path_params" if p["in"] == "path" else "query")
        if p["in"] == "query" and p.get("required"):
            r = copy.deepcopy(base)
            r.query.pop(name, None)
            out.append((f"required query parameter '{name}' left out", r))
        for what, bad in mutations(spec, p.get("schema", {}), "str"):
            r = copy.deepcopy(base)
            getattr(r, store)[name] = bad
            out.append((f"{name}: {what}", r))
    kind, _, schema = json_body(spec, info.op)
    if kind == "json":
        schema = deref(spec, schema)
        props = schema.get("properties") or {}
        if isinstance(base.body, dict):
            for name in schema.get("required") or []:
                r = copy.deepcopy(base)
                r.body.pop(name, None)
                out.append((f"required field '{name}' left out", r))
            for name, sub in props.items():
                for what, bad in mutations(spec, sub, "json"):
                    r = copy.deepcopy(base)
                    r.body[name] = bad
                    out.append((f"{name}: {what}", r))
        r = copy.deepcopy(base)
        r.raw_body = b'{"broken": '
        out.append(("malformed JSON body", r))
    return out[:MAX_VARIANTS]


# ---------- the audit ----------

class Auditor:
    def __init__(self, args, spec, rep, token, secrets):
        self.args, self.spec, self.rep, self.token = args, spec, rep, token
        self.secrets = [s for s in secrets if s]
        self.base = args.base_url.rstrip("/")
        self.seen, self.flagged, self.skipped = set(), set(), set()

    def scrub(self, text):
        text = str(text)
        for secret in self.secrets:
            text = text.replace(secret, "[redacted]").replace(urllib.parse.quote(secret, safe=""), "[redacted]")
        return text

    def add(self, check, status, message, loc="", evidence="", idea=None):
        if status == "skip" and loc:
            self.skipped.add(loc)  # an operation that was not fully exercised is never reported as ok
        if status in ("warn", "fail"):
            if (check, loc) in self.seen:
                return
            self.seen.add((check, loc))
            self.flagged.add(loc)
        self.rep.add(check, status, self.scrub(message), self.scrub(loc), self.scrub(evidence), idea=idea)

    def auth_headers(self, token):
        name, _, scheme = self.args.auth_header.partition(":")
        name, scheme = name.strip(), scheme.strip()
        if not scheme and name.lower() == "authorization":
            scheme = "Bearer"
        return {name: f"{scheme} {token}" if scheme else token}

    def call(self, req, creds="none"):
        """creds: 'token' (the real credential), 'bad' (an invalid one) or 'none'."""
        headers = {"Accept": "application/json", "User-Agent": "swarmagents-api-audit", **req.headers}
        body = req.raw_body
        if body is None and req.body is not None:
            body = json.dumps(req.body).encode()
        if body is not None:
            headers["Content-Type"] = "application/json"
        if creds != "none":
            headers.update(self.auth_headers(self.token if creds == "token" else BAD_TOKEN))
        return send(req.method, self.base + req.target(), headers, body, self.args.timeout)

    def evidence(self, req, resp, label=""):
        what = f" [{label}]" if label else ""
        return f"{req.method} {req.target()}{what} -> {resp.status}: {' '.join(resp.text[:160].split())}"

    # -- judging one response --

    def judge(self, info, req, resp, kind, label=""):
        """Checks shared by every response. kind: valid | invalid | auth. False if unusable."""
        loc = info.loc
        if resp.error:
            if resp.timed_out:
                self.add("no-response", "fail", f"No answer within {self.args.timeout:g}s: the request hung or the "
                         "server is stuck.", loc, f"{req.method} {req.target()} timed out", 60)
            else:
                self.add("request-failed", "skip", f"Could not send the request: {resp.error}", loc, idea=53)
            return False
        s = resp.status
        if s >= 500:
            self.add("server-error", "fail", f"The API crashed with {s} on {'valid' if kind == 'valid' else 'this'} "
                     f"input{f' ({label})' if label else ''}. A client error should never be a 5xx.",
                     loc, self.evidence(req, resp, label), 53)
        if s >= 400 and (leak := find_leak(resp.text)):
            cut = f" Only the first {MAX_BODY:,} bytes of the body were read." if resp.truncated else ""
            self.add("error-leaks-internals", "fail", "An error response exposes internals (stack trace, file path "
                     "or SQL). Return a short generic message and log the detail server-side." + cut, loc,
                     f"{self.evidence(req, resp, label)}  | matched: {leak[:60]}", 53)
        if kind == "auth":
            return True
        if s < 500:
            self.conform(info, req, resp)
        if kind == "valid":
            if 400 <= s < 500:
                self.add("valid-request-rejected", "warn" if s in (404, 410) else "fail",
                         f"A request built from the spec's own examples was answered {s}."
                         + (" The example id may simply not exist in this database." if s in (404, 410) else
                            " Either the spec's examples are wrong or the API rejects what it documents."),
                         loc, self.evidence(req, resp), 53)
            elif resp.seconds * 1000 > self.args.slow_ms:
                self.add("slow-response", "warn", f"Answered in {resp.seconds * 1000:.0f} ms, over the "
                         f"{self.args.slow_ms:g} ms limit.", loc, self.evidence(req, resp), 60)
        return True

    def response_spec(self, info, status):
        responses = {str(k).upper(): v for k, v in (deref(self.spec, info.op.get("responses")) or {}).items()}
        for key in (str(status), f"{status // 100}XX", "DEFAULT"):
            if key in responses:
                return deref(self.spec, responses[key])
        return None

    def conform(self, info, req, resp):
        loc, s = info.loc, resp.status
        doc = self.response_spec(info, s)
        if doc is None:
            listed = ", ".join(sorted(str(k) for k in info.op.get("responses") or {})) or "none"
            self.add("undocumented-status", "warn", f"The API answered {s}, which the spec does not list for this "
                     f"operation (it lists: {listed}).", loc, self.evidence(req, resp), 54)
            return
        content = doc.get("content") or {}
        if not content or req.method == "HEAD" or s in (204, 304):
            return
        got = resp.headers.get("content-type", "").split(";")[0].strip().lower()
        wanted = [k.lower() for k in content]
        if not any(got == w or w in ("*/*", got.split("/")[0] + "/*") or (is_json(got) and is_json(w))
                   for w in wanted):
            self.add("wrong-content-type", "warn", f"Content-Type is '{got or 'missing'}' but the spec documents "
                     f"{', '.join(wanted)} for {s}.", loc, self.evidence(req, resp), 54)
            return
        media = next((deref(self.spec, v) for k, v in content.items() if is_json(k.lower())), None)
        if not is_json(got) or not media or not media.get("schema"):
            return
        try:
            data = json.loads(resp.text)
        except ValueError:
            self.add("response-schema-mismatch", "fail", f"The {s} body is not valid JSON although the "
                     "Content-Type says it is.", loc, self.evidence(req, resp), 54)
            return
        problems = validate(self.spec, data, media["schema"])
        if problems:
            self.add("response-schema-mismatch", "fail", "The response breaks the documented schema: "
                     + "; ".join(problems[:3]) + ".", loc, self.evidence(req, resp), 54)

    # -- per operation --

    def audit_operation(self, info):
        loc = info.loc
        req = build_valid(self.spec, info)
        if req is None:
            self.skipped.add(loc)
            self.add("request-not-built", "skip", "The request body is not JSON, so no request could be built.",
                     loc, idea=53)
            return
        have_token = bool(self.token)
        if info.secured and not have_token:
            self.add("auth-credentials-missing", "skip", "This operation is secured and no credential was given "
                     "(--auth-env): valid and invalid input were not tested, only the authentication.", loc, idea=55)
        else:
            creds = "token" if info.secured else "none"
            resp = self.call(req, creds)
            if self.judge(info, req, resp, "valid") and resp.status < 400:
                accepted = []
                for label, bad in invalid_variants(self.spec, info, req):
                    r = self.call(bad, creds)
                    if self.judge(info, bad, r, "invalid", label) and 200 <= r.status < 300:
                        accepted.append((label, bad, r))
                if accepted:
                    labels = "; ".join(a[0] for a in accepted[:3])
                    self.add("invalid-input-accepted", "warn", f"{len(accepted)} invalid request(s) were accepted "
                             f"with {accepted[0][2].status}: {labels}. Validate input and answer 400/422.",
                             loc, self.evidence(accepted[0][1], accepted[0][2], accepted[0][0]), 53)
        if info.secured:
            self.probe_auth(info, req)

    def probe_auth(self, info, req):
        for creds, what in (("none", "no credentials"), ("bad", "an invalid token")):
            resp = self.call(req, creds)
            if not self.judge(info, req, resp, "auth", what):
                continue
            ev, s, loc = self.evidence(req, resp, what), resp.status, info.loc
            if 200 <= s < 300:
                try:
                    data = json.loads(resp.text)
                except ValueError:
                    data = None
                if isinstance(data, dict) and ("error" in data or "errors" in data):
                    self.add("auth-status-wrong", "warn", f"With {what} the API answers {s} with an error message "
                             "in the body. Use status 401 or 403 so clients can tell it failed.", loc, ev, 55)
                elif creds == "none":
                    self.add("auth-not-enforced", "fail", f"The spec marks this operation as secured, but it "
                             f"answers {s} with no credentials.", loc, ev, 55)
                else:
                    self.add("bad-token-accepted", "fail", f"An obviously invalid token was accepted ({s}).",
                             loc, ev, 55)
            elif s not in (401, 403):
                self.add("auth-status-wrong", "warn", f"With {what} the API answers {s}; a rejected request "
                         "should be 401 (not authenticated) or 403 (not allowed).", loc, ev, 55)

    def probe_rate_limits(self, ops, n):
        for info in ops:
            if info.method != "GET" or "429" not in {str(k) for k in info.op.get("responses") or {}}:
                continue
            if info.secured and not self.token:
                continue
            req = build_valid(self.spec, info)
            seen, limited = [], None
            for _ in range(n):
                resp = self.call(req, "token" if info.secured else "none")
                if resp.error:
                    break
                seen.append(resp)
                if resp.status == 429:
                    limited = resp
                    break
            if not seen:
                continue
            if limited is not None:
                if "retry-after" not in limited.headers:
                    self.add("rate-limit-no-retry-after", "warn", "The 429 answer has no Retry-After header, so "
                             "clients do not know when to try again.", info.loc, self.evidence(req, limited), 60)
            elif not any(RATE_HEADER.search(h) for r in seen for h in r.headers):
                self.add("rate-limit-missing", "warn", f"{len(seen)} rapid requests never got a 429 and no "
                         "rate-limit headers appeared, although the spec documents 429. Is the limit enforced?",
                         info.loc, f"{len(seen)} x GET {req.target()} -> {seen[-1].status}", 60)

    # -- webhooks --

    def audit_webhook(self):
        path, hdr = self.args.webhook_path, self.args.webhook_signature_header
        loc, url = f"POST {path}", self.base + path
        secret = os.environ.get(self.args.webhook_secret_env or "", "")

        def deliver(body, sig):
            headers = {"Content-Type": "application/json", "User-Agent": "swarmagents-api-audit"}
            if sig is not None:
                headers[hdr] = sig
            return send("POST", url, headers, body, self.args.timeout)

        def fresh():
            return json.dumps({"id": "evt_" + uuid.uuid4().hex, "type": "audit.ping"}).encode()

        def sign(key, body):
            return hmac.new(key.encode(), body, hashlib.sha256).hexdigest()

        def usable(resp):
            if resp.error:
                self.add("webhook-no-answer", "skip", f"The webhook did not answer: {resp.error}.", loc, idea=58)
            return not resp.error

        body = fresh()
        resp = deliver(body, None)
        if usable(resp):
            ok = not 200 <= resp.status < 300
            self.add("webhook-accepts-unsigned", "pass" if ok else "fail", "A delivery with no signature was "
                     + (f"refused ({resp.status})." if ok else f"accepted ({resp.status}): anyone can forge events."),
                     loc, f"POST without {hdr} -> {resp.status}", 58)
        body = fresh()
        resp = deliver(body, sign("not-the-webhook-secret", body))
        if usable(resp):
            ok = not 200 <= resp.status < 300
            self.add("webhook-accepts-bad-signature", "pass" if ok else "fail", "A delivery signed with the wrong "
                     "key was " + (f"refused ({resp.status})." if ok else f"accepted ({resp.status}): the signature "
                     "is not really verified."), loc, f"POST with a wrong {hdr} -> {resp.status}", 58)
        if not secret:
            self.add("webhook-valid-delivery", "skip", "No webhook secret (--webhook-secret-env), so a correctly "
                     "signed delivery and a replay were not tested.", loc, idea=58)
            return
        body = fresh()
        resp = deliver(body, sign(secret, body))
        if usable(resp):
            ok = 200 <= resp.status < 300
            self.add("webhook-rejects-valid", "pass" if ok else "fail", "A correctly signed delivery was "
                     + (f"accepted ({resp.status})." if ok else f"refused ({resp.status}): the API computes the "
                     "signature differently from what the sender uses."), loc,
                     f"POST with a valid {hdr} -> {resp.status}: {' '.join(resp.text[:120].split())}", 58)
            if not ok:
                return
        if not self.args.allow_writes:
            self.add("webhook-replay-accepted", "skip", "The replay probe sends one delivery twice; it only runs "
                     "with --allow-writes.", loc, idea=58)
            return
        body = fresh()
        sig = sign(secret, body)
        first, second = deliver(body, sig), deliver(body, sig)
        if usable(first) and usable(second) and 200 <= first.status < 300:
            replayed = 200 <= second.status < 300 and not DUPLICATE_HINT.search(
                second.text + " ".join(second.headers.values()))
            self.add("webhook-replay-accepted", "warn" if replayed else "pass",
                     "The identical signed delivery was processed twice with no sign it was recognised as a "
                     "duplicate. Store event ids and ignore repeats." if replayed else
                     "A repeated delivery was refused or flagged as a duplicate.", loc,
                     f"same delivery twice -> {first.status}, {second.status}: {' '.join(second.text[:100].split())}",
                     58)

    # -- frontend --

    def audit_client(self, directory):
        known = {}
        prefixes = {urllib.parse.urlsplit(self.base).path.rstrip("/")}
        for s in self.spec.get("servers") or []:
            prefixes.add(urllib.parse.urlsplit(s.get("url", "")).path.rstrip("/"))
        for info in operations(self.spec):
            known.setdefault(info.path, set()).add(info.method)
        host = urllib.parse.urlsplit(self.base).netloc
        n_calls = 0
        for file in sorted(Path(directory).rglob("*")):
            if (file.suffix not in CLIENT_SUFFIXES or CLIENT_SKIP_DIRS & set(file.parts)
                    or not file.is_file() or file.stat().st_size > 1_500_000):
                continue
            text = file.read_text(encoding="utf-8", errors="replace")
            for method, url, line in client_calls(text):
                path = normalise_client_url(url, host)
                if path is None:
                    continue
                n_calls += 1
                paths = {path} | {path[len(p):] for p in prefixes if p and path.startswith(p + "/")}
                matches = [(tpl, m) for tpl, m in known.items() if any(path_matches(tpl, x) for x in paths)]
                where = f"{file}:{line}"
                if not matches:
                    self.add("client-calls-unknown-endpoint", "fail", f"The frontend calls {method} {url}, a path "
                             "the spec does not define.", where, f"{method} {url}", 54)
                elif not any(method in m for _, m in matches):
                    have = ", ".join(sorted(set().union(*(m for _, m in matches))))
                    self.add("client-calls-unknown-endpoint", "fail", f"The frontend calls {method} {url}, but the "
                             f"spec defines only {have} for that path.", where, f"{method} {url}", 54)
        return n_calls


def client_calls(text):
    """[(METHOD, url literal, line)] for fetch(), axios.<verb>() and XMLHttpRequest .open() calls."""
    quoted = r"""\s*(?P<q>["'`])(?P<url>[^"'`\n]*)(?P=q)"""
    found = []
    for m in re.finditer(r"\bfetch\(" + quoted, text):
        window = re.split(r"\bfetch\(", text[m.end():m.end() + 200])[0]
        verb = re.search(r"""method\s*:\s*["'](\w+)["']""", window)
        found.append((m, verb.group(1).upper() if verb else "GET", m.group("url")))
    for m in re.finditer(r"\baxios\.(get|post|put|patch|delete|head)\(" + quoted, text):
        found.append((m, m.group(1).upper(), m.group("url")))
    for m in re.finditer(r"""\.open\(\s*["'](\w+)["']\s*,""" + quoted, text):
        found.append((m, m.group(1).upper(), m.group("url")))
    out = []
    for m, method, url in found:
        tail = text[m.end():m.end() + 6].lstrip()
        if url.endswith("/") and tail.startswith("+"):
            url += "${}"  # "/tasks/" + id
        out.append((method, url, text.count("\n", 0, m.start()) + 1))
    return out


def normalise_client_url(url, host):
    """The spec-comparable path of a client URL literal, or None for URLs we cannot judge."""
    url = re.sub(r"\$\{[^}]*\}", "{}", url)
    if url.startswith("{}/"):
        url = url[2:]  # `${API}/tasks`: a base-url variable
    if url.startswith(("http://", "https://")):
        parts = urllib.parse.urlsplit(url)
        if parts.netloc != host:
            return None
        url = parts.path
    url = re.split(r"[?#]", url)[0]
    if not url.startswith("/"):
        return None
    return url.rstrip("/") or "/"


def path_matches(template, path):
    a, b = template.strip("/").split("/"), path.strip("/").split("/")
    return len(a) == len(b) and all(x == y or (x.startswith("{") and x.endswith("}")) or y == "{}"
                                    for x, y in zip(a, b))


# ---------- command line ----------

def parse_args():
    p = argparse.ArgumentParser(description="Compare a running API with its OpenAPI 3 (JSON) contract.")
    p.add_argument("--spec", required=True, help="OpenAPI 3 document in JSON")
    p.add_argument("--base-url", required=True, help="where the API runs, including any /v1 style prefix")
    p.add_argument("--allow-writes", action="store_true",
                   help="also exercise POST/PUT/PATCH/DELETE (local or staging API only)")
    p.add_argument("--auth-env", metavar="NAME", help="environment variable holding the API credential")
    p.add_argument("--auth-header", default="Authorization: Bearer",
                   help="header that carries it, as 'Name' or 'Name: scheme' (default: %(default)s)")
    p.add_argument("--timeout", type=float, default=10.0, help="seconds before a request counts as no-response")
    p.add_argument("--slow-ms", type=float, default=2000, help="slower than this many ms is slow-response")
    p.add_argument("--rate-limit-probe", type=int, default=0, metavar="N",
                   help="send N rapid requests to each GET operation whose spec documents 429")
    p.add_argument("--client-dir", help="frontend source directory to scan for calls the spec does not define")
    p.add_argument("--webhook-path", help="path of a webhook receiver to probe, e.g. /hooks/payments")
    p.add_argument("--webhook-secret-env", metavar="NAME", help="environment variable holding the webhook secret")
    p.add_argument("--webhook-signature-header", default="X-Signature",
                   help="header carrying the HMAC-SHA256 hex of the body (default: %(default)s)")
    return _report.base_args(p, "api-audit-report").parse_args()


def load_spec(path):
    file = Path(path)
    if not file.is_file():
        _report.cannot_run(f"spec not found: {path}")
    try:
        spec = json.loads(file.read_text(encoding="utf-8"))
    except ValueError:
        _report.cannot_run(f"{path} is not JSON. YAML specs are not supported (the Python standard library has "
                           "no YAML parser): convert it to JSON first, for example with `yq -o=json . openapi.yaml`.")
    if not isinstance(spec, dict) or not str(spec.get("openapi", "")).startswith("3"):
        _report.cannot_run(f"{path} is not an OpenAPI 3 document (no 'openapi: 3.x' key).")
    return spec


def main():
    args = parse_args()
    spec = load_spec(args.spec)
    token = os.environ.get(args.auth_env, "") if args.auth_env else ""
    if args.auth_env and not token:
        _report.cannot_run(f"--auth-env {args.auth_env} names an environment variable that is not set or empty.")
    secret = os.environ.get(args.webhook_secret_env or "", "")
    probe = send("GET", args.base_url.rstrip("/") + "/", {"User-Agent": "swarmagents-api-audit"}, None, args.timeout)
    if probe.error and not probe.timed_out:
        _report.cannot_run(f"cannot reach {args.base_url}: {probe.error}")

    rep = _report.Report(TOOL, args.base_url, quiet=args.quiet)
    audit = Auditor(args, spec, rep, token, [token, secret])
    ops = operations(spec)
    todo = [o for o in ops if o.method in SAFE_METHODS or args.allow_writes]
    held = [o for o in ops if o not in todo]
    if held:
        audit.add("writes-skipped", "skip", f"{len(held)} operation(s) that change data were not called "
                  "(pass --allow-writes against a local or staging API): "
                  + ", ".join(o.loc for o in held[:6]) + ("..." if len(held) > 6 else ""), idea=53)
    for info in todo:
        audit.audit_operation(info)
    if args.rate_limit_probe:
        audit.probe_rate_limits(todo, args.rate_limit_probe)
    if args.webhook_path:
        audit.audit_webhook()
    if args.client_dir:
        if not Path(args.client_dir).is_dir():
            _report.cannot_run(f"--client-dir is not a directory: {args.client_dir}")
        n = audit.audit_client(args.client_dir)
        audit.add("client-calls", "pass", f"Checked {n} frontend call(s) against the spec.", args.client_dir, idea=54)
    for info in todo:
        if info.loc not in audit.flagged and info.loc not in audit.skipped:
            audit.add("operation-ok", "pass", "Behaviour matches the contract.", info.loc, idea=53)
    sys.exit(rep.finish(args.out, args.strict))


if __name__ == "__main__":
    main()
