#!/usr/bin/env python3
"""Check contract artifacts against the schemas in contracts.md (check-results v1).

contracts.md stays the single source of truth: this tool reads the fenced yaml
block under each `## ...` heading, learns every contract's fields and `a|b|c`
enumerations from it, and validates artifact files against what it learned.
A contract is detected from an explicit `contract:` key, otherwise from the
fields an artifact carries.

  Per artifact (idea 25)
    missing-field         fail  a required field is absent (optional or nullable fields are exempt)
    unknown-field         warn  a field the contract does not define
    bad-enum              fail  a value outside the listed options
    wrong-shape           fail  a list where a map is expected, or the reverse
    unrecognised-artifact skip  fields match no contract (or the file is not readable YAML)
  Across the artifacts given (idea 25)
    contract-version-drift fail items or manifests name the same shared contract at different versions
    unknown-dependency    fail  a work item's depends_on names a task that was not given
    orphan-result         warn  a Worker Result whose task id matches no work item given
  Rationale (idea 32)
    missing-rationale     warn  a work item has no `rationale`

Does NOT cover: whether a value is true (a path exists, a task id is well
formed), free-text quality, or YAML beyond the subset below (maps, lists,
inline [..] and {..}, quoted strings, `|` blocks, `---` separated documents; no
anchors or tags). A file whose root is a list is read as several artifacts.
Detection is by field overlap, so an artifact with almost no known fields is
reported as unrecognised, not guessed at.

Usage:
  python3 tools/contract_check.py .swarmagents/runs/run-01/artifacts
  python3 tools/contract_check.py item1.yml item2.yml wave.yml --strict
  Flags: --contracts PATH (default: the repo's contracts.md), -o/--out DIR
  (default contract-check-report), --strict, --quiet.
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "swarmagents" / "scripts"))
import _report  # noqa: E402

DEFAULT_CONTRACTS = (Path(__file__).resolve().parent.parent
                     / "skills" / "swarmagents" / "references" / "contracts.md")
TYPE_WORDS = {"string", "integer", "number", "boolean", "task_id", "path", "glob", "n"}
ARTIFACT_SUFFIXES = (".yml", ".yaml")


# ---------- schema: learned from contracts.md ----------

def _split_comment(text):
    m = re.search(r"\s+#\s?", text)
    return (text[:m.start()].rstrip(), text[m.end():]) if m else (text.strip(), "")


def _type_node(text):
    """Turn a type string such as `a|b|c`, `[string]`, `string|null` into a schema node."""
    text = text.strip()
    nullable = False
    if text.endswith("|null"):
        text, nullable = text[:-5].strip(), True
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].split(",")[0].strip()
        return {"kind": "list", "elem": _type_node(inner), "nullable": nullable}
    if text.startswith("{") and text.endswith("}"):
        keys = [p.split(":")[0].strip() for p in text[1:-1].split(",")]
        fields = {k: {"node": {"kind": "scalar"}, "optional": True} for k in keys if k}
        return {"kind": "map", "fields": fields, "wild": None, "nullable": nullable}
    parts = [p.strip() for p in text.split("|")]
    if "null" in parts:
        nullable = True
    options = [p for p in parts if p != "null"]
    if len(options) >= 2 and all(p and " " not in p and p not in TYPE_WORDS for p in options):
        return {"kind": "enum", "options": options, "nullable": nullable}
    return {"kind": "scalar", "nullable": nullable}


def _schema_map(lines, i, indent):
    fields, wild = {}, None
    while i < len(lines) and lines[i][0] >= indent:
        ind, text, comment = lines[i]
        if ind > indent or text.startswith("- "):
            i += 1
            continue
        key, _, rest = text.partition(":")
        key, rest = key.strip(), rest.strip()
        if rest:
            node, i = _type_node(rest), i + 1
        else:
            i += 1
            node = {"kind": "scalar", "nullable": False}
            if i < len(lines) and lines[i][0] > indent:
                node, i = _schema_block(lines, i, lines[i][0])
        optional = bool(re.search(r"\b(optional|when)\b", comment)) or node.get("nullable", False)
        if node["kind"] == "map" and node["fields"] and all(f["optional"] for f in node["fields"].values()):
            optional = True  # a map with nothing required in it may be left out whole
        if re.fullmatch(r"[A-Z]+-\d+", key):  # an example key: any key of this shape is allowed
            wild = node
        else:
            fields[key] = {"node": node, "optional": optional}
    return {"kind": "map", "fields": fields, "wild": wild, "nullable": False}, i


def _schema_block(lines, i, indent):
    """A nested block: a list (`- ...` lines) or a map."""
    if not lines[i][1].startswith("- "):
        return _schema_map(lines, i, indent)
    first = lines[i][1][2:]
    if re.match(r"^[\w-]+:", first):  # a list of maps: describe the first item only
        lines[i] = (indent + 2, first, lines[i][2])
        elem, i = _schema_map(lines, i, indent + 2)
    else:
        elem, i = {"kind": "scalar", "nullable": False}, i + 1
    while i < len(lines) and lines[i][0] == indent and lines[i][1].startswith("- "):
        i += 1  # further items only repeat the example
    return {"kind": "list", "elem": elem, "nullable": False}, i


def load_contracts(path):
    """{normalised name: {"name": heading, "schema": map node}} from contracts.md."""
    contracts = {}
    for section in re.split(r"(?m)^## ", Path(path).read_text(encoding="utf-8"))[1:]:
        heading, _, body = section.partition("\n")
        block = re.search(r"```yaml\n(.*?)```", body, re.S)
        if not block:
            continue
        lines = []
        for raw in block.group(1).splitlines():
            if raw.strip() and not raw.lstrip().startswith("#"):
                text, comment = _split_comment(raw.strip())
                lines.append((len(raw) - len(raw.lstrip()), text, comment))
        schema, _ = _schema_map(lines, 0, lines[0][0])
        contracts[normalise(heading)] = {"name": heading.strip(), "schema": schema}
    return contracts


def normalise(name):
    name = re.sub(r"[-_\s]+", " ", str(name).strip().lower())
    return name[:-len(" contract")] if name.endswith(" contract") else name


# ---------- artifacts: a small YAML-subset reader ----------

def _strip_comment(text):
    quote = None
    for i, ch in enumerate(text):
        if quote:
            quote = None if ch == quote else quote
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or text[i - 1].isspace()):
            return text[:i].rstrip()
    return text.rstrip()


def _split_top(text):
    parts, depth, quote, cur = [], 0, None, ""
    for ch in text:
        if quote:
            quote = None if ch == quote else quote
        elif ch in "\"'":
            quote = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
            continue
        cur += ch
    if cur.strip():
        parts.append(cur)
    return parts


def _scalar(text):
    text = text.strip()
    if text.startswith("[") and text.endswith("]"):
        return [_scalar(p) for p in _split_top(text[1:-1])]
    if text.startswith("{") and text.endswith("}"):
        out = {}
        for part in _split_top(text[1:-1]):
            key, sep, value = part.partition(":")
            if not sep:
                raise ValueError(f"cannot read inline map entry {part.strip()!r}")
            out[key.strip().strip("\"'")] = _scalar(value)
        return out
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    if text in ("", "~", "null", "Null", "NULL"):
        return None
    if text in ("true", "false"):
        return text == "true"
    return int(text) if re.fullmatch(r"-?\d+", text) else text


def _is_item(line):
    return line[1] == "-" or line[1].startswith("- ")


def _read_block(lines, i, indent):
    """Read the list or map starting at lines[i]; return (value, next index)."""
    if not _is_item(lines[i]):
        return _read_map(lines, i, indent)
    out = []
    while i < len(lines) and lines[i][0] == indent and _is_item(lines[i]):
        rest = lines[i][1][1:].strip()
        if not rest:
            i += 1
            if i < len(lines) and lines[i][0] > indent:
                value, i = _read_block(lines, i, lines[i][0])
            else:
                value = None
            out.append(value)
        elif re.match(r"^[^\s\[{\"'][^:]*:(\s|$)", rest):  # `- key: value` opens a map item
            lines[i] = (indent + 2, rest)
            value, i = _read_map(lines, i, indent + 2)
            out.append(value)
        else:
            out.append(_scalar(rest))
            i += 1
    return out, i


def _read_map(lines, i, indent):
    out = {}
    while i < len(lines) and lines[i][0] >= indent:
        ind, text = lines[i]
        key, sep, rest = text.partition(":")
        if ind > indent or not sep or _is_item(lines[i]):
            raise ValueError(f"cannot read line: {text!r}")
        key, rest = key.strip().strip("\"'"), rest.strip()
        i += 1
        if rest in ("|", ">", "|-", ">-"):
            body = []
            while i < len(lines) and lines[i][0] > indent:
                body.append(lines[i][1])
                i += 1
            out[key] = ("\n" if rest[0] == "|" else " ").join(body)
        elif rest:
            out[key] = _scalar(rest)
        elif i < len(lines) and (lines[i][0] > indent or (lines[i][0] == indent and _is_item(lines[i]))):
            out[key], i = _read_block(lines, i, lines[i][0])
        else:
            out[key] = None
    return out, i


def parse_documents(text):
    """Return a list of parsed top-level values, one per `---` separated document."""
    docs, current = [], []
    for raw in text.splitlines() + ["---"]:
        if raw.strip() == "---":
            if current:
                docs.append(_read_block(current, 0, current[0][0])[0])
            current = []
            continue
        stripped = _strip_comment(raw)
        if stripped.strip():
            current.append((len(raw) - len(raw.lstrip()), stripped.strip()))
    return docs


# ---------- validation ----------

def _as_text(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def validate_node(value, node, path, emit):
    kind = node["kind"]
    if value is None and node.get("nullable"):
        return
    if kind == "map":
        if not isinstance(value, dict):
            emit("wrong-shape", f"{path} should be a map of fields, not {_shape(value)}")
            return
        for key, field in node["fields"].items():
            if key not in value and not field["optional"]:
                emit("missing-field", f"{path + '.' if path else ''}{key} is required but absent")
        for key, sub in value.items():
            if key in node["fields"]:
                validate_node(sub, node["fields"][key]["node"], f"{path + '.' if path else ''}{key}", emit)
            elif node["wild"]:
                validate_node(sub, node["wild"], f"{path}.{key}", emit)
            elif not (path == "" and key == "contract"):
                emit("unknown-field", f"{path + '.' if path else ''}{key} is not a field of this contract")
    elif kind == "list":
        if not isinstance(value, list):
            emit("wrong-shape", f"{path} should be a list, not {_shape(value)}")
            return
        for n, item in enumerate(value):
            validate_node(item, node["elem"], f"{path}[{n}]", emit)
    elif kind == "enum":
        if isinstance(value, (list, dict)):
            emit("wrong-shape", f"{path} should be one of {'|'.join(node['options'])}, not {_shape(value)}")
        elif _as_text(value) not in node["options"]:
            emit("bad-enum", f"{path} is {_as_text(value)!r}; allowed: {'|'.join(node['options'])}")
    elif isinstance(value, (list, dict)):
        emit("wrong-shape", f"{path} should be a single value, not {_shape(value)}")


def _shape(value):
    return "a list" if isinstance(value, list) else "a map" if isinstance(value, dict) else "a single value"


def detect(artifact, contracts):
    if not isinstance(artifact, dict):
        return None
    explicit = artifact.get("contract")
    if explicit is not None:
        return contracts.get(normalise(explicit))
    keys = set(artifact)
    best, best_hits = None, 0
    for entry in contracts.values():
        hits = len(keys & set(entry["schema"]["fields"]))
        if hits > best_hits:
            best, best_hits = entry, hits
    return best if best_hits >= 2 and best_hits * 2 >= len(keys) else None


# ---------- run ----------

def collect_files(targets):
    files = []
    for target in targets:
        p = Path(target)
        if p.is_dir():
            files += sorted(f for f in p.rglob("*") if f.suffix in ARTIFACT_SUFFIXES and f.is_file())
        elif p.is_file():
            files.append(p)
        else:
            _report.cannot_run(f"not a file or directory: {target}")
    return files


def main():
    ap = argparse.ArgumentParser(description="Validate contract artifacts against contracts.md.")
    ap.add_argument("artifacts", nargs="+", help="artifact .yml files or directories of them")
    ap.add_argument("--contracts", default=str(DEFAULT_CONTRACTS), help="path to contracts.md")
    _report.base_args(ap, "contract-check-report")
    args = ap.parse_args()
    if not Path(args.contracts).is_file():
        _report.cannot_run(f"contracts file not found: {args.contracts}")
    contracts = load_contracts(args.contracts)
    if not contracts:
        _report.cannot_run(f"no contracts found in {args.contracts}")
    files = collect_files(args.artifacts)
    if not files:
        _report.cannot_run("no .yml or .yaml artifacts found in the given paths")

    rep = _report.Report("contract_check", ", ".join(args.artifacts), quiet=args.quiet)
    found = []  # (contract name, artifact dict, location)
    for file in files:
        try:
            docs = parse_documents(file.read_text(encoding="utf-8"))
        except (ValueError, IndexError, OSError) as err:
            rep.add("unrecognised-artifact", "skip", f"could not read this file as YAML: {err}",
                    file, idea=25)
            continue
        artifacts = [a for d in docs for a in (d if isinstance(d, list) else [d])]
        for n, artifact in enumerate(artifacts, 1):
            where = f"{file}" if len(artifacts) == 1 else f"{file} (artifact {n})"
            entry = detect(artifact, contracts)
            if entry is None:
                rep.add("unrecognised-artifact", "skip",
                        "fields match no contract in contracts.md; not checked", where, idea=25)
                continue
            problems = []
            validate_node(artifact, entry["schema"], "",
                          lambda check, msg: problems.append((check, msg)))
            for check, msg in problems:
                rep.add(check, "warn" if check == "unknown-field" else "fail",
                        f"{entry['name']}: {msg}", where, idea=25)
            if not problems:
                rep.add("artifact-valid", "pass", f"matches the {entry['name']}", where, idea=25)
            found.append((entry["name"], artifact, where))
    cross_checks(rep, found)
    sys.exit(rep.finish(args.out, args.strict))


def label(artifact, id_key, where):
    """The artifact's id, or its file name when it has none."""
    if artifact.get(id_key) is not None:
        return str(artifact[id_key])
    return f"the artifact in {Path(str(where).split(' (artifact')[0]).name}"


def cross_checks(rep, found):
    items = [(a, w) for name, a, w in found if name == "Work Item Contract" and isinstance(a, dict)]
    waves = [(a, w) for name, a, w in found if name == "Parallel Wave Manifest" and isinstance(a, dict)]
    results = [(a, w) for name, a, w in found if name == "Worker Result Contract" and isinstance(a, dict)]
    ids = {str(a["task_id"]) for a, _ in items if a.get("task_id") is not None}

    versions = {}  # contract name -> {version: [owners]}
    for artifacts, id_key in ((items, "task_id"), (waves, "wave_id")):
        for artifact, where in artifacts:
            shared = artifact.get("shared_contracts")
            for ref in shared if isinstance(shared, list) else []:
                if isinstance(ref, dict) and ref.get("name") is not None:
                    owners = versions.setdefault(str(ref["name"]), {}).setdefault(_as_text(ref.get("version")), [])
                    owners.append(label(artifact, id_key, where))
    for name, by_version in sorted(versions.items()):
        if len(by_version) > 1:
            detail = "; ".join(f"{v}: {', '.join(o)}" for v, o in sorted(by_version.items()))
            rep.add("contract-version-drift", "fail",
                    f"shared contract '{name}' is referenced at different versions ({detail}). "
                    "Reissue the older items at the current version before dispatch.",
                    name, detail, idea=25)

    for artifact, where in items:
        deps = artifact.get("depends_on")
        for dep in deps if isinstance(deps, list) else []:
            if str(dep) not in ids:
                rep.add("unknown-dependency", "fail",
                        f"{label(artifact, 'task_id', where)} depends on {dep}, which is not among the work items given",
                        where, idea=25)
        if not str(artifact.get("rationale") or "").strip():
            rep.add("missing-rationale", "warn",
                    f"{label(artifact, 'task_id', where)} has no rationale: say why it is its own item "
                    "and why this role and model tier", where, idea=32)

    if results and not items:
        rep.add("orphan-result", "skip",
                "worker results were given without any work items, so none can be matched", idea=25)
    else:
        for artifact, where in results:
            if artifact.get("task_id") is None or str(artifact["task_id"]) not in ids:
                rep.add("orphan-result", "warn",
                        f"result for {label(artifact, 'task_id', where)} matches no work item given", where, idea=25)


if __name__ == "__main__":
    main()
