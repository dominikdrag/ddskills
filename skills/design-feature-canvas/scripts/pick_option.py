#!/usr/bin/env python3
"""Record the picked option of an options round and take the other options off the canvas.

Usage: pick_option.py ROOT --page ID --keep B [--url CANVAS_URL]

Reads ROOT/options.json (written by add_option_page.py). For every option other than --keep, moves its boards
(<prefix>-Option<X>.dc.html and <prefix>-Option<X>-*.dc.html) from project/ to ROOT/unpicked/, and removes their
canvas.json boards, order entries, title notes and stickies. The kept option's sticky is marked picked. The Now
row and the kept rows stay where they are. canvas.json is edited by key in its own formatting. Prints the
Artifact publish arguments, with the removed boards as null, and warns about links that pointed at them.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path
from typing import List

from canvas_file import load, print_publish, publish_args, save

HREF = re.compile(r"href=\"([^\"#][^\"]*\.dc\.html)\"")


def option_files(names, prefix: str, option: str) -> List[str]:
    pattern = re.compile(rf"^{re.escape(prefix)}-Option{re.escape(option)}(-[^/]+)?\.dc\.html$")
    return sorted(name for name in names if pattern.match(name))


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("root")
    parser.add_argument("--page", required=True)
    parser.add_argument("--keep", required=True, help="the picked option letter")
    parser.add_argument("--url", help="the canvas url, for the printed publish arguments")
    args = parser.parse_args(argv)

    root = Path(args.root)
    project = root / "project"
    canvas_path = project / "canvas.json"
    record_path = root / "options.json"
    if not record_path.exists() or not canvas_path.exists():
        print(f"error: need {record_path} and {canvas_path}; run add_option_page.py first")
        return 1
    record = json.loads(record_path.read_text(encoding="utf-8"))
    round_ = record.get("pages", {}).get(args.page)
    if not round_:
        print(f"error: no options round for page {args.page} in options.json")
        return 1
    keep = args.keep.strip().upper()
    if keep not in round_["options"]:
        print(f"error: {keep} is not one of the options {round_['options']}")
        return 1

    canvas, style = load(canvas_path)
    boards = canvas.get("boards", {})
    notes = canvas.get("notes", {})
    on_disk = {path.name for path in project.glob("*.dc.html")}
    removed: List[str] = []
    for option in round_["options"]:
        if option == keep:
            continue
        for name in option_files(set(boards) | on_disk, round_["prefix"], option):
            boards.pop(name, None)
            if name in on_disk:
                (root / "unpicked").mkdir(exist_ok=True)
                shutil.move(str(project / name), str(root / "unpicked" / name))
            removed.append(name)
        for key in (f"t_{args.page}_opt_{option.lower()}", f"s_{args.page}_opt_{option.lower()}"):
            notes.pop(key, None)
    canvas["order"] = [name for name in canvas.get("order", []) if name not in removed]
    sticky = notes.get(f"s_{args.page}_opt_{keep.lower()}")
    if sticky:
        text = sticky.get("text", "")
        pending = f"Option {keep} · verdict pending"
        sticky["text"] = f"Option {keep} · picked" + text[len(pending):] if text.startswith(pending) else f"Picked · {text}"
    save(canvas_path, canvas, style)

    round_["picked"] = keep
    round_["unpicked"] = sorted(set(round_.get("unpicked", [])) | set(removed))
    record_path.write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    for path in sorted(project.glob("*.dc.html")):
        for target in HREF.findall(path.read_text(encoding="utf-8")):
            if target in removed:
                print(f"warning: {path.name} links to removed {target}")
    print(f"page {args.page}: kept option {keep}; moved {len(removed)} board(s) to {root / 'unpicked'}")
    kept = option_files(set(boards), round_["prefix"], keep)
    print_publish(publish_args(root, ["canvas.json", *kept], removed, url=args.url))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
