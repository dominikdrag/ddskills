#!/usr/bin/env python3
"""Print the stage results of a Workflow run, compactly, from its journal.

Usage:
  wf_results.py <workflow-run-id | journal.jsonl | workflow folder | output file> [--phase P] [--key K] [--json]

A run id (wf_…) is looked up as ~/.claude/projects/*/*/subagents/workflows/<id>/journal.jsonl (newest first).
The journal has one JSON event per line: "started" (key, agentId, label, phase), then "result" (key, agentId,
result) or "failed" (key, agentId). A Workflow output file is {summary, agentCount, logs, result}; given one,
its compact result is printed.

  --phase P   only stages in phase P (case-insensitive)
  --key K     print only the result's field K (dots for nested fields, e.g. gate.executed_tests)
  --json      print a JSON list of {label, phase, state, result} instead of one line per stage

Exit codes: 0 ok, 1 no journal found or unreadable, 2 usage.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys
from typing import Any, Dict, List, Optional


def find_journal(target: str) -> Optional[str]:
    if os.path.isdir(target):
        path = os.path.join(target, "journal.jsonl")
        return path if os.path.isfile(path) else None
    if os.path.isfile(target):
        return target
    pattern = os.path.join(os.path.expanduser("~/.claude/projects"), "*", "*", "subagents", "workflows",
                           glob.escape(target), "journal.jsonl")
    found = sorted(glob.glob(pattern), key=os.path.getmtime, reverse=True)
    return found[0] if found else None


def dig(value: Any, key: Optional[str]) -> Any:
    if not key:
        return value
    for part in key.split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def compact(result: Any, width: int = 160) -> str:
    if isinstance(result, dict):
        bits = []
        if "status" in result:
            bits.append(f"status={result['status']}")
        for key, value in result.items():
            if key == "status":
                continue
            if isinstance(value, list):
                bits.append(f"{key}[{len(value)}]")
            elif isinstance(value, dict):
                bits.append(f"{key}{{…}}")
            elif isinstance(value, (int, float, bool)) or value is None:
                bits.append(f"{key}={json.dumps(value)}")
            else:
                text = str(value).replace("\n", " ")
                bits.append(f"{key}={text[:40] + '…' if len(text) > 40 else text}")
        text = " ".join(bits)
    else:
        text = str(result).replace("\n", " ")
    return text if len(text) <= width else text[: width - 1] + "…"


def read_stages(path: str) -> List[Dict[str, Any]]:
    starts: Dict[str, Dict[str, Any]] = {}
    stages: List[Dict[str, Any]] = []
    with open(path, encoding="utf-8", errors="replace") as handle:
        for number, line in enumerate(handle, 1):
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except ValueError:
                print(f"skipped line {number}: not JSON", file=sys.stderr)
                continue
            kind = event.get("type")
            ident = event.get("agentId") or event.get("key")
            if kind == "started":
                row = {"label": event.get("label", ""), "phase": event.get("phase", ""), "state": "running", "result": None}
                starts[ident] = row
                stages.append(row)
            elif kind in ("result", "failed"):
                row = starts.get(ident)
                if row is None:  # a cached result with no start line in this journal
                    row = {"label": event.get("key", "")[:16], "phase": "", "state": "", "result": None}
                    stages.append(row)
                row["state"] = "done" if kind == "result" else "failed"
                row["result"] = event.get("result")
    return stages


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("target")
    parser.add_argument("--phase")
    parser.add_argument("--key")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    path = find_journal(args.target)
    if not path:
        print(f"no journal for {args.target} under ~/.claude/projects/*/*/subagents/workflows/", file=sys.stderr)
        return 1
    if not path.endswith(".jsonl"):
        try:
            with open(path, encoding="utf-8") as handle:
                output = json.load(handle)
        except (OSError, ValueError) as error:
            print(f"{path}: not a journal or a Workflow output file ({error})", file=sys.stderr)
            return 1
        if not isinstance(output, dict) or "result" not in output:
            print(f"{path}: no result field; a Workflow output file is {{summary, agentCount, logs, result}}", file=sys.stderr)
            return 1
        value = dig(output["result"], args.key)
        print(json.dumps(value, indent=2, ensure_ascii=False) if args.json or args.key else compact(value, 400))
        return 0

    stages = read_stages(path)
    if args.phase:
        stages = [row for row in stages if str(row["phase"]).lower() == args.phase.lower()]
    if args.json:
        print(json.dumps([{**row, "result": dig(row["result"], args.key)} for row in stages], indent=2, ensure_ascii=False))
        return 0
    print(f"# {path}")
    for row in stages:
        head = f"{row['label']} [{row['phase']}] {row['state']}"
        if args.key:
            print(f"{head}: {json.dumps(dig(row['result'], args.key), ensure_ascii=False)}")
        else:
            print(f"{head}: {compact(row['result'])}" if row["result"] is not None else head)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
