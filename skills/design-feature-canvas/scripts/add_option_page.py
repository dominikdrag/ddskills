#!/usr/bin/env python3
"""Add an options round for one existing screen to a canvas: a Now row and one row per option.

Usage: add_option_page.py ROOT --page ID --now FILE[,FILE…] --options A,B[,C…]
                          [--name "Page name"] [--prefix NAME] [--fill blue] [--url CANVAS_URL]

ROOT holds project/canvas.json and the artboards in project/. The --now files are the screen as shipped
(copied into project/ beforehand, for example from the App Map mirror); they must exist and not be on the
canvas yet. Each option gets <prefix>-Option<X>.dc.html, a copy of the first Now board to draw over
(an existing file is kept). Agents may add more boards per option named <prefix>-Option<X>-<Screen>.dc.html;
list them on the canvas the same way.

canvas.json is edited by key and written in its own formatting: the page is added when missing, the rows go
below everything already on that page, each row gets a title note (t_<page>_now, t_<page>_opt_<x>) and each
option a verdict sticky (s_<page>_opt_<x>). ROOT/options.json records the round for pick_option.py.
Prints the Artifact publish arguments.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

from build_canvas import FILLS, ROW_GAP, STICKY_MAX_HEIGHT, STICKY_WIDTH, TITLE_OFFSET
from canvas_file import load, preview_size, print_publish, publish_args, save

GAP = 80
TITLE = re.compile(r"<title>[^<]*</title>")


def option_name(prefix: str, option: str) -> str:
    return f"{prefix}-Option{option}.dc.html"


def add_row(canvas: Dict[str, Any], page: str, key: str, title: str, files: List[str], y: int, project: Path,
            sticky: str | None, fill: str) -> int:
    """Place files in one row at y; return the y where the next row starts."""
    x = 0
    tallest = 0
    for name in files:
        width, height = preview_size(project / name)
        canvas["boards"][name] = {"x": x, "y": y, "w": width, "h": height, "title": Path(name).name[:-len(".dc.html")], "page": page}
        canvas.setdefault("order", []).append(name)
        x += width + GAP
        tallest = max(tallest, height)
    notes = canvas.setdefault("notes", {})
    notes[f"t_{page}_{key}"] = {"x": 0, "y": y - TITLE_OFFSET, "text": title, "kind": "title1", "maxW": x + STICKY_WIDTH, "page": page}
    if sticky:
        notes[f"s_{page}_{key}"] = {"x": x, "y": y, "w": STICKY_WIDTH, "maxH": STICKY_MAX_HEIGHT, "text": sticky, "fill": fill, "size": "s", "page": page}
    return y + tallest + ROW_GAP


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("root")
    parser.add_argument("--page", required=True, help="page id, for example today-options")
    parser.add_argument("--name", help="page name shown on the canvas (default: '<prefix> options')")
    parser.add_argument("--now", required=True, help="comma-separated artboards of the screen as shipped")
    parser.add_argument("--options", required=True, help="comma-separated option letters, for example A,B,C")
    parser.add_argument("--prefix", help="file prefix for the option boards (default: the first Now file's name)")
    parser.add_argument("--fill", default="blue", choices=sorted(FILLS))
    parser.add_argument("--url", help="the canvas url, for the printed publish arguments")
    args = parser.parse_args(argv)

    root = Path(args.root)
    project = root / "project"
    canvas_path = project / "canvas.json"
    if not canvas_path.exists():
        print(f"error: {canvas_path} not found; build or read the canvas first")
        return 1
    canvas, style = load(canvas_path)
    boards = canvas.setdefault("boards", {})
    now = [name.strip() for name in args.now.split(",") if name.strip()]
    options = [name.strip().upper() for name in args.options.split(",") if name.strip()]
    if len(options) < 2 or len(set(options)) != len(options):
        print("error: give at least two different options")
        return 1
    if not now:
        print("error: give at least one --now file")
        return 1
    prefix = args.prefix or now[0].removesuffix(".dc.html")
    problems = [f"--now file missing in project/: {name}" for name in now if not (project / name).exists()]
    problems += [f"already on the canvas: {name}" for name in now if name in boards]
    problems += [f"already on the canvas: {option_name(prefix, option)}" for option in options if option_name(prefix, option) in boards]
    if problems:
        for problem in problems:
            print(f"error: {problem}")
        return 1

    created = []
    for option in options:
        target = project / option_name(prefix, option)
        if not target.exists():
            source = (project / now[0]).read_text(encoding="utf-8")
            target.write_text(TITLE.sub(f"<title>{prefix} · option {option}</title>", source, count=1), encoding="utf-8")
            created.append(target.name)

    pages = canvas.setdefault("pages", [])
    if args.page not in {page["id"] for page in pages}:
        pages.append({"id": args.page, "name": args.name or f"{prefix} options"})
    on_page = [entry for entry in boards.values() if entry.get("page") == args.page]
    y = max((entry["y"] + entry["h"] + ROW_GAP for entry in on_page), default=0)
    y = add_row(canvas, args.page, "now", f"Now · {prefix} as shipped", now, y, project, None, args.fill)
    for option in options:
        y = add_row(canvas, args.page, f"opt_{option.lower()}", f"Option {option} · {prefix}", [option_name(prefix, option)], y,
                    project, f"Option {option} · verdict pending", args.fill)
    save(canvas_path, canvas, style)

    record_path = root / "options.json"
    record = json.loads(record_path.read_text(encoding="utf-8")) if record_path.exists() else {"pages": {}}
    record["pages"][args.page] = {"prefix": prefix, "now": now, "options": options, "picked": None, "unpicked": []}
    record_path.write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    if not style["matched"]:
        print("warning: canvas.json formatting was not recognised; it was rewritten with indent 1")
    print(f"page {args.page}: Now row with {len(now)} board(s), options {', '.join(options)}; created {', '.join(created) or 'no new files'}")
    print_publish(publish_args(root, ["canvas.json", *now, *[option_name(prefix, option) for option in options]], url=args.url))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
