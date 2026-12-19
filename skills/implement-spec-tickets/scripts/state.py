#!/usr/bin/env python3
"""Read and change RUN/state.json with keys checked against references/run-files.md, written atomically.

Usage:
  state.py [--state FILE] show
  state.py [--state FILE] get <ticket|run> [key]
  state.py [--state FILE] set <ticket|run> key=value [key=value ...] [--add]
  state.py [--state FILE] check-worktree <path>
  state.py [--state FILE] launch <ticket> [--resume '<json>' | --resume stored] [--dry-run]

<ticket> is a ticket id under "tickets"; "run" means the top-level keys. Nested keys use dots
(baseline.tests=1875, human_only.ABC-20=done). Values are typed by key: numbers, true/false, null,
and JSON for lists and objects; strings stay strings (a sha is never read as a number).
--add creates a ticket entry that does not exist yet (and appends it to "order").
check-worktree validates the run's checkout and prints its branch (HEAD for a detached checkout).
launch prints the ticket-workflow.js args as JSON: base is the full commit id of HEAD in run.worktree, the
ticket's effort and flags, run.pause and run.claim.label as simLabel. It records base, status=running and
resume in state.json and clears the previous launch's run_id unless --dry-run (record the new one with set). --resume stored passes the ticket's recorded resume. With a resume,
HEAD must still be the ticket's recorded base (the workflow checks the same).
The state file defaults to state.json next to this script's folder (RUN/bin/state.py -> RUN/state.json).
Exit codes: 0 ok, 1 unknown ticket or key, 2 usage or bad value.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile

# Keep in step with the state.json example in references/run-files.md (self_test.sh checks it).
TICKET_KEYS = {
    "effort": ("enum", ["medium", "high"]),
    "ui": ("bool", None),
    "copyCheck": ("bool", None),
    "fullSnapshots": ("bool", None),
    "maxRounds": ("int", None),
    "reviewEffort": ("enum", ["medium", "high"]),
    "status": ("enum", ["pending", "running", "blocked", "needs-user", "failed", "committed", "skipped"]),
    "base": ("str", None),
    "sha": ("str", None),
    "run_id": ("str", None),
    "resume": ("json", (dict, type(None))),
    "roundsDone": ("int", None),
    "accepted": ("int", None),
    "rejected": ("int", None),
    "open": ("json", (list,)),
    "questions": ("json", (list,)),
}
RUN_KEYS = {
    "spec": ("str", None),
    "branch": ("str", None),
    "target": ("str", None),
    "worktree": ("str", None),
    "pause": ("enum", ["ask", "never"]),
    "claim": ("json", (dict,)),
    "claim.label": ("str", None),
    "claim.model": ("str", None),
    "claim.os": ("str", None),
    "claim.services": ("str", None),
    "udid": ("str", None),
    "baseline": ("json", (dict,)),
    "baseline.tests": ("int", None),
    "baseline.sha": ("str", None),
    "baseline.suite_minutes": ("num", None),
    "baseline.snapshots": ("int", None),
    "baseline.compare_minutes": ("num", None),
    "order": ("json", (list,)),
    "human_only": ("json", (dict,)),
    "human_only.*": ("str", None),
}


def die(code: int, message: str) -> None:
    print(message, file=sys.stderr)
    sys.exit(code)


def spec_for(keys: dict, key: str):
    if key in keys:
        return keys[key]
    head = key.split(".", 1)[0]
    return keys.get(head + ".*") if "." in key else None


def parse(key: str, raw: str, spec) -> object:
    kind, extra = spec
    try:
        if kind == "str":
            return raw
        if kind == "enum":
            if raw not in extra:
                raise ValueError(f"one of {', '.join(extra)}")
            return raw
        if kind == "bool":
            if raw not in ("true", "false"):
                raise ValueError("true or false")
            return raw == "true"
        if kind == "int":
            return int(raw)
        if kind == "num":
            value = float(raw)
            return int(value) if value.is_integer() else value
        value = json.loads(raw)
        if not isinstance(value, extra):
            raise ValueError("JSON " + " or ".join("null" if t is type(None) else t.__name__ for t in extra))
        return value
    except ValueError as error:
        die(2, f"bad value for {key}: {raw!r} (expected {kind if kind in ('int', 'num') else error})")
    return None


def load(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        die(1, f"no state file at {path}")
    except json.JSONDecodeError as error:
        die(1, f"{path} is not valid JSON: {error}")
    if not isinstance(data.get("tickets", {}), dict):
        die(1, f"{path}: tickets must be an object keyed by ticket id (see references/run-files.md)")
    return data


def save(path: str, data: dict) -> None:
    folder = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".state.", suffix=".json", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def target(data: dict, name: str, add: bool):
    if name == "run":
        return data, RUN_KEYS
    tickets = data.setdefault("tickets", {})
    if name not in tickets:
        if not add:
            known = ", ".join(tickets) or "none"
            die(1, f"unknown ticket {name} (known: {known}); pass --add to create it")
        tickets[name] = {}
        order = data.setdefault("order", [])
        if name not in order:
            order.append(name)
    return tickets[name], TICKET_KEYS


FULL_SHA = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")


def git_commit(worktree: str, rev: str) -> str:
    """The full commit id of rev in worktree; never a short or padded one."""
    result = subprocess.run(["git", "-C", worktree, "rev-parse", "--verify", "--quiet", rev + "^{commit}"],
                            capture_output=True, text=True)
    sha = result.stdout.strip()
    if result.returncode or not FULL_SHA.match(sha):
        die(1, f"cannot resolve {rev} to a commit in {worktree}")
    return sha


def check_worktree(data: dict, worktree: str) -> str:
    """Verify the checkout before launching agents, reclaiming resources or touching the index."""
    recorded = data.get("worktree")
    root = os.path.realpath(worktree)
    if recorded and root != os.path.realpath(recorded):
        die(2, f"run.worktree is {recorded}, got {worktree}; check the run before rebinding it")
    git = ["git", "-C", root]
    top = subprocess.run(git + ["rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if top.returncode or os.path.realpath(top.stdout.rstrip("\n")) != root:
        die(2, f"{worktree} must be the root of a Git checkout")
    current = subprocess.run(git + ["branch", "--show-current"], capture_output=True, text=True)
    if current.returncode:
        die(2, f"cannot read the branch in {worktree}")
    branch = current.stdout.strip() or "HEAD"
    expected = data.get("branch")
    if expected and expected not in (branch, "refs/heads/" + branch):
        die(2, f"run.branch is {expected}, found {branch} in {worktree}; check the run before rebinding it")
    git_dir = subprocess.run(git + ["rev-parse", "--absolute-git-dir"], capture_output=True, text=True)
    if git_dir.returncode:
        die(2, f"cannot read Git state in {worktree}")
    for marker in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply", "sequencer"):
        if os.path.exists(os.path.join(git_dir.stdout.strip(), marker)):
            die(2, f"unfinished Git operation in {worktree} ({marker})")
    baseline = (data.get("baseline") or {}).get("sha")
    if baseline:
        anchor = git_commit(root, baseline)
        # A named branch may have been rebased. A detached checkout has no branch name to corroborate it.
        options = ["--is-ancestor"] if branch == "HEAD" else []
        if subprocess.run(git + ["merge-base", *options, anchor, "HEAD"], stdout=subprocess.DEVNULL).returncode:
            die(2, f"unexpected history in {worktree} for the run baseline {anchor}")
    return branch


def launch(data: dict, path: str, name: str, rest: list) -> int:
    dry = "--dry-run" in rest
    rest = [a for a in rest if a != "--dry-run"]
    resume = None
    if rest[:1] == ["--resume"] and len(rest) == 2:
        raw = rest[1]
        if raw == "stored":
            resume = (data.get("tickets", {}).get(name) or {}).get("resume")
        else:
            try:
                resume = json.loads(raw)
            except ValueError:
                die(2, f"--resume is not JSON: {raw!r}")
        if resume is not None and not (isinstance(resume, dict) and isinstance(resume.get("stage"), str)):
            die(2, "--resume must be the object a launch returned, with a stage")
    elif rest:
        die(2, "usage: launch <ticket> [--resume '<json>' | --resume stored] [--dry-run]")
    ticket, _ = target(data, name, False)
    if ticket.get("status") == "committed":
        die(1, f"{name} is already committed ({ticket.get('sha', 'no sha')})")
    worktree = data.get("worktree")
    if not worktree:
        die(1, "run.worktree is not set; state.py set run worktree=<absolute worktree path>")
    if not ticket.get("effort"):
        die(1, f"{name} has no effort; state.py set {name} effort=medium|high")
    branch = check_worktree(data, worktree)
    if ticket.get("status", "pending") == "pending":
        status = subprocess.run(["git", "--no-optional-locks", "-C", worktree, "status", "--porcelain",
                                 "--untracked-files=normal", "--ignore-submodules=none"], capture_output=True)
        if status.returncode or status.stdout:
            die(2, f"{name}: a new ticket needs a clean worktree; check {worktree} before launching")
    head = git_commit(worktree, "HEAD")
    if (rest or ticket.get("status") == "running") and ticket.get("base"):
        recorded = git_commit(worktree, ticket["base"])
        if recorded != head:
            die(1, f"HEAD {head} is not {name}'s base {recorded}: a resumed ticket continues on its own base; "
                   "find out what moved HEAD first")
    claim = data.get("claim") or {}
    args = {
        "ticket": name,
        "run": os.path.dirname(os.path.abspath(path)),
        "worktree": worktree,
        "base": head,
        "effort": ticket["effort"],
        "ui": bool(ticket.get("ui")),
        "copyCheck": bool(ticket.get("copyCheck")),
        "fullSnapshots": bool(ticket.get("fullSnapshots")),
        "pause": data.get("pause") or "ask",
    }
    for key in ("maxRounds", "reviewEffort"):
        if ticket.get(key) is not None:
            args[key] = ticket[key]
    if claim.get("label"):
        args["simLabel"] = claim["label"]
    args["resume"] = resume
    if not dry:
        if not data.get("branch"):
            data["branch"] = branch
        ticket.update(base=head, status="running", resume=resume)
        ticket.pop("run_id", None)  # belongs to the previous launch; set the new one once the Workflow starts
        save(path, data)
    print(json.dumps(args, indent=2, ensure_ascii=False))
    print(f"launch: Workflow({{scriptPath: '{args['run']}/bin/ticket-workflow.js', args}})"
          + (" (dry run: state.json unchanged)" if dry else f"; recorded {name} base and status=running"), file=sys.stderr)
    return 0


def main(argv: list) -> int:
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "state.json")
    if len(argv) >= 2 and argv[0] == "--state":
        path, argv = argv[1], argv[2:]
    add = "--add" in argv
    argv = [a for a in argv if a != "--add"]
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0 if argv else 2
    command, rest = argv[0], argv[1:]
    data = load(path)
    if command == "check-worktree" and len(rest) == 1:
        print(check_worktree(data, rest[0]))
        return 0
    if command == "show" and not rest:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return 0
    if command == "get" and len(rest) in (1, 2):
        node, keys = target(data, rest[0], False)
        if len(rest) == 2:
            key = rest[1]
            if not spec_for(keys, key):
                die(1, f"unknown key {key}; allowed: {', '.join(keys)}")
            for part in key.split("."):
                if not isinstance(node, dict) or part not in node:
                    die(1, f"{rest[0]} has no {key}")
                node = node[part]
        print(node if isinstance(node, str) else json.dumps(node, indent=2, ensure_ascii=False))
        return 0
    if command == "set" and len(rest) >= 2:
        node, keys = target(data, rest[0], add)
        for pair in rest[1:]:
            key, sep, raw = pair.partition("=")
            spec = spec_for(keys, key)
            if not sep or not spec:
                die(1 if sep else 2, f"unknown key {key}; allowed: {', '.join(keys)}" if sep else f"expected key=value, got {pair!r}")
            value = parse(key, raw, spec)
            parts = key.split(".")
            here = node
            for part in parts[:-1]:
                here = here.setdefault(part, {})
            here[parts[-1]] = value
        save(path, data)
        return 0
    if command == "launch" and rest:
        return launch(data, path, rest[0], rest[1:])
    print(__doc__.strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
