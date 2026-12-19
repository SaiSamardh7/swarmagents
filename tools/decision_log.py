#!/usr/bin/env python3
"""An append-only, hash-chained record of a run's decisions, with a verifier and an approval audit.

The log is <run-dir>/decisions.jsonl, one JSON object per line:
  seq (from 1), ts (UTC ISO), kind, actor, action, target, verdict, note, prev_hash, hash
`hash` is the SHA-256 of the canonical JSON (sorted keys, no spaces) of every other field,
and `prev_hash` is the previous entry's hash (64 zeros for the first). Kinds: mode, dispatch,
gate, recovery, approval-request, approval, external-action.

Commands:
  append  add one entry; refuses to append to a chain that does not verify
  verify  (idea 70) chain-broken (fail) names the first sequence number that does not verify:
          an edited entry, a deleted entry, reordered entries, or a wrong prev_hash.
          chain-ok (pass) reports the entry count and the head hash.
  audit   (idea 69) checks every external-action entry (push, pull-request, merge, deploy):
            unapproved-action          no earlier, unused approval entry names the same action; or
                                       the user's LATEST decision for that action and target before
                                       the action is not an approving verdict (approved, approve,
                                       yes, granted; a missing, empty, denied, rejected or unknown
                                       verdict is not an approval), which includes an approval the
                                       user later withdrew; or the matching approval-request came
                                       before both gates last passed
            approval-target-mismatch   it was approved for a different branch or remote
            approval-not-from-user     the approval's actor is not `user`
            gate-failed-before-action  a testing or review gate failed before the approval or
                                       between the approval and the action
            approval-before-gates      the approval came before both the testing and the review
                                       gate passed
            approval-without-request   no approval-request entry for the same action and target
                                       came before the approval
          Each approval authorises exactly one external action; a second push needs a second
          approval. A run with no external actions passes with no-external-actions.
          A pass requires all of: an unused approval entry for the same action and target; the
          user's latest decision for that action and target (before the action) is approving and
          its actor is `user`; both gates passing when it was given and none failing between it and
          the action; an approval-request for the same action and target that came after both gates
          last passed (the last time they went from not both passing to both passing) and before
          the approval.
          A gate entry that names neither gate counts for nothing when it passes, and when it fails
          it clears both gates: each must pass again after it.
          Gate entries name the gate in `target`, or in `action` when the target does not (a work
          item id, say): a name with "test" or "qa" is the
          testing gate, one with "review" is the review gate; verdict `pass` (or approved/ok) is a pass.
          So a pass proves only that the log records, in order, matching requests, one explicit user
          approval per action and passing gates; it does not prove the entries are true or that nothing
          unlogged happened. `append` requires --verdict for kinds approval and gate.

What verify gives, and what it does not: it detects any edit, deletion or reordering of entries in
a log whose head hash (printed by append and verify) was recorded somewhere else; pass that value as
--expect-head to also catch entries cut off the end. Without a recorded head it only proves the file
is internally consistent. It cannot stop someone who rewrites the whole file and the recorded head
too, and it does not prove an entry is true, only that it has not changed since it was written.
Appends are not locked: run one writer per run directory.

Usage:
    python3 tools/decision_log.py append .swarmagents/runs/run-01 --kind gate --actor tester --action gate --target testing --verdict pass
    python3 tools/decision_log.py verify .swarmagents/runs/run-01 [--expect-head HASH]
    python3 tools/decision_log.py audit .swarmagents/runs/run-01
"""
import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "swarmagents" / "scripts"))
import _report  # noqa: E402

KINDS = ("mode", "dispatch", "gate", "recovery", "approval-request", "approval", "external-action")
GENESIS = "0" * 64
FIELDS = ("seq", "ts", "kind", "actor", "action", "target", "verdict", "note", "prev_hash")
PASS_VERDICTS = {"pass", "passed", "approve", "approved", "ok"}
APPROVE_VERDICTS = {"approved", "approve", "yes", "granted"}
REFUSE_VERDICTS = {"denied", "deny", "rejected", "reject", "no", "refused", "declined"}


def entry_hash(entry):
    body = {k: v for k, v in entry.items() if k != "hash"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def make_entry(seq, prev_hash, kind, actor, action, target="", verdict="", note="", ts=None):
    entry = {"seq": seq, "ts": ts or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "kind": kind,
             "actor": actor, "action": action, "target": target, "verdict": verdict, "note": note, "prev_hash": prev_hash}
    entry["hash"] = entry_hash(entry)
    return entry


def read_entries(path):
    """Return (entries, error). `error` is (seq, message) for a line that is not a JSON object."""
    entries = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            return entries, (len(entries) + 1, f"line {n} is not valid JSON")
        if not isinstance(obj, dict):
            return entries, (len(entries) + 1, f"line {n} is not a JSON object")
        entries.append(obj)
    return entries, None


def verify_chain(entries, expect_head=None):
    """Return None when the chain verifies, else (seq, message) for the first bad entry."""
    prev = GENESIS
    for pos, e in enumerate(entries, 1):
        if not all(k in e for k in FIELDS + ("hash",)):
            return pos, f"entry {pos} is missing required fields"
        if e["hash"] != entry_hash(e):
            return pos, f"entry {pos} was edited: its hash does not match its content"
        if e["prev_hash"] != prev:
            return pos, f"entry {pos} does not follow entry {pos - 1}: an entry was deleted, reordered or replaced"
        if e["seq"] != pos:
            return pos, f"entry {pos} is numbered {e['seq']}: the sequence is out of order"
        prev = e["hash"]
    if expect_head and prev != expect_head:
        return len(entries) + 1, ("the head hash differs from the recorded one: entries were removed from the end, "
                                  "added, or the log was rewritten")
    return None


def head_of(entries):
    return entries[-1]["hash"] if entries else GENESIS


def load(run_dir):
    path = Path(run_dir) / "decisions.jsonl"
    if not path.is_file():
        _report.cannot_run(f"no decision log at {path}")
    entries, err = read_entries(path)
    return path, entries, err


def cmd_append(args):
    if args.kind in ("approval", "gate") and not (args.verdict or "").strip():
        _report.cannot_run(f"--verdict is required for kind {args.kind}")
    run_dir = Path(args.run_dir)
    path = run_dir / "decisions.jsonl"
    entries, err = (read_entries(path) if path.is_file() else ([], None))
    err = err or verify_chain(entries)
    if err:
        _report.cannot_run(f"refusing to append: the chain is broken at seq {err[0]} ({err[1]})")
    run_dir.mkdir(parents=True, exist_ok=True)
    entry = make_entry(len(entries) + 1, head_of(entries), args.kind, args.actor, args.action,
                       args.target or "", args.verdict or "", args.note or "")
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, sort_keys=True) + "\n")
    print(f"appended seq {entry['seq']} ({entry['kind']}); head {entry['hash']}")


def _chain_findings(rep, path, entries, err, expect_head):
    err = err or verify_chain(entries, expect_head)
    if err:
        rep.add("chain-broken", "fail", f"The decision log fails verification at seq {err[0]}: {err[1]}.",
                f"{path}:{err[0]}", "", idea=70)
        return False
    return True


def cmd_verify(args):
    path, entries, err = load(args.run_dir)
    rep = _report.Report("decision_log", str(path), quiet=args.quiet)
    if _chain_findings(rep, path, entries, err, args.expect_head):
        rep.add("chain-ok", "pass", f"{len(entries)} entries verify; head hash {head_of(entries)}.", str(path),
                head_of(entries), idea=70)
    sys.exit(rep.finish(args.out, args.strict))


def _norm(s):
    return re.sub(r"\s+", " ", str(s or "")).strip().lower()


def _gate_kind(e):
    # The target names the gate when it can; otherwise the action does (a gate logged against a
    # work item id such as "RV-01" is named by its action, "code review gate").
    for name in (_norm(e["target"]), _norm(e["action"])):
        kind = "testing" if re.search(r"test|qa", name) else "review" if "review" in name else None
        if kind:
            return kind
    return None


def audit_actions(rep, path, entries):
    actions = [(i, e) for i, e in enumerate(entries) if e["kind"] == "external-action"]
    if not actions:
        rep.add("no-external-actions", "pass", "The run recorded no push, pull request, merge or deploy.", str(path), idea=69)
        return
    used = set()
    for i, act in actions:
        where, label = f"{path}:{act['seq']}", f"{act['action']} {act['target']}".strip()
        same = [(j, e) for j, e in enumerate(entries[:i]) if e["kind"] == "approval" and j not in used
                and _norm(e["action"]) == _norm(act["action"])]

        def fail(check, message):
            rep.add(check, "fail", message, where, f"seq {act['seq']}: {label}", idea=69)

        if not same:
            fail("unapproved-action", f"{label} happened without an unused approval entry naming that action.")
            continue
        on_target = [(j, e) for j, e in same if _norm(e["target"]) == _norm(act["target"])]
        if not on_target:
            fail("approval-target-mismatch", f"{act['action']} was approved for {', '.join(sorted({e['target'] for _, e in same}))} "
                 f"but acted on {act['target']}.")
            continue
        by_user = [(j, e) for j, e in on_target if _norm(e["actor"]) == "user"]
        if not by_user:
            fail("approval-not-from-user", f"The approval for {label} came from {on_target[-1][1]['actor']}, not the user.")
            continue
        a, latest = by_user[-1]  # only the user's latest decision for this action and target counts
        if _norm(latest["verdict"]) not in APPROVE_VERDICTS:
            if any(_norm(e["verdict"]) in APPROVE_VERDICTS for _, e in by_user):
                fail("unapproved-action", f"{label} happened after the user's approval was withdrawn: the latest decision "
                     f"was {_norm(latest['verdict']) or 'empty'}.")
            else:
                refused = any(_norm(e["verdict"]) in REFUSE_VERDICTS for _, e in by_user)
                fail("unapproved-action", f"{label} happened without an approving verdict from the user"
                     + ("; a refusal was found in the log." if refused else "."))
            continue
        used.add(a)
        state, both_at, unnamed = {}, None, None
        for k, e in enumerate(entries[:a]):
            if e["kind"] != "gate":
                continue
            was = set(state) == {"testing", "review"} and all(state.values())
            if _gate_kind(e):
                state[_gate_kind(e)] = _norm(e["verdict"]) in PASS_VERDICTS
            elif _norm(e["verdict"]) not in PASS_VERDICTS:
                # A failing gate that names neither gate cannot be matched to a later pass, so it
                # clears both: the testing and the review gate must each pass again after it.
                state, unnamed = {}, e
            if set(state) == {"testing", "review"} and all(state.values()) and not was:
                both_at, unnamed = k, None
        failed = [g for g, ok in state.items() if not ok]
        late = [e for e in entries[a + 1:i] if e["kind"] == "gate" and _norm(e["verdict"]) not in PASS_VERDICTS]
        if unnamed is not None:
            fail("gate-failed-before-action", f"A gate entry that names neither the testing nor the review gate failed "
                 f"(seq {unnamed['seq']}) and both gates have not passed again since, so {label} was not cleared.")
        elif failed or late:
            fail("gate-failed-before-action", f"The {', '.join(failed or [_gate_kind(late[0]) or 'unnamed'])} gate was failing when {label} was approved or run.")
        elif set(state) != {"testing", "review"}:
            missing = sorted({"testing", "review"} - set(state))
            fail("approval-before-gates", f"{label} was approved before the {' and '.join(missing)} gate passed.")
        elif not (requests := [k for k, e in enumerate(entries[:a]) if e["kind"] == "approval-request"
                  and _norm(e["action"]) == _norm(act["action"]) and _norm(e["target"]) == _norm(act["target"])]):
            fail("approval-without-request", f"{label} was approved with no approval-request entry for that action and target before it.")
        elif max(requests) < both_at:
            fail("unapproved-action", f"The approval request for {label} predates the gates: it was made before both gates last passed.")
        else:
            rep.add("external-action-approved", "pass", f"{label} was approved by the user after both gates passed.", where, idea=69)


def cmd_audit(args):
    path, entries, err = load(args.run_dir)
    rep = _report.Report("decision_log", str(path), quiet=args.quiet)
    if _chain_findings(rep, path, entries, err, None):
        audit_actions(rep, path, entries)
    else:
        rep.add("audit-skipped", "skip", "The approval audit was not run because the log does not verify.", str(path), idea=69)
    sys.exit(rep.finish(args.out, args.strict))


def main():
    ap = argparse.ArgumentParser(description="Hash-chained decision log: append, verify, audit.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("append", help="add an entry to <run-dir>/decisions.jsonl")
    p.add_argument("run_dir")
    p.add_argument("--kind", required=True, choices=KINDS)
    p.add_argument("--actor", required=True)
    p.add_argument("--action", required=True)
    p.add_argument("--target")
    p.add_argument("--verdict")
    p.add_argument("--note")
    p.set_defaults(fn=cmd_append)
    for name, fn, help_ in (("verify", cmd_verify, "check the hash chain"), ("audit", cmd_audit, "check external actions were approved")):
        p = sub.add_parser(name, help=help_)
        p.add_argument("run_dir")
        if name == "verify":
            p.add_argument("--expect-head", help="head hash recorded elsewhere; catches entries cut off the end")
        _report.base_args(p, "decision-log-report")
        p.set_defaults(fn=fn)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
