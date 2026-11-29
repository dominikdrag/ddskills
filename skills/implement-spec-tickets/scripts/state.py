#!/usr/bin/env python3
"""Read and change RUN/state.json with keys checked against references/run-files.md, written atomically.

Usage:
  state.py [--state FILE] show
  state.py [--state FILE] get <ticket|run> [key]
  state.py [--state FILE] set <ticket|run> key=value [key=value ...] [--add]

<ticket> is a ticket id under "tickets"; "run" means the top-level keys. Nested keys use dots
(baseline.tests=1875, human_only.ABC-20=done). Values are typed by key: numbers, true/false, null,
and JSON for lists and objects; strings stay strings (a sha is never read as a number).
--add creates a ticket entry that does not exist yet (and appends it to "order").
The state file defaults to state.json next to this script's folder (RUN/bin/state.py -> RUN/state.json).
Exit codes: 0 ok, 1 unknown ticket or key, 2 usage or bad value.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile

# Keep in step with the state.json example in references/run-files.md (self_test.sh checks it).
TICKET_KEYS = {
    "effort": ("enum", ["medium", "high"]),
    "ui": ("bool", None),
    "copyCheck": ("bool", None),
    "fullSnapshots": ("bool", None),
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
    "udid": ("str", None),
    "baseline": ("json", (dict,)),
    "baseline.tests": ("int", None),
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
    print(__doc__.strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
