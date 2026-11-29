"""Shared helpers for scripts that edit a canvas.json by key.

The editor and earlier scripts may have written canvas.json with a different indent. `load` finds the
json.dumps style that reproduces the file exactly, and `save` writes with that style, so a diff shows only
the keys a script changed. Key order is kept because Python dicts keep insertion order.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

PREVIEW = re.compile(r"\"\$preview\"\s*:\s*\{\s*\"width\"\s*:\s*(\d+)\s*,\s*\"height\"\s*:\s*(\d+)")
STYLES: List[Dict[str, Any]] = [
    {"indent": 1}, {"indent": 2}, {"indent": 4}, {"indent": "\t"},
    {"indent": None, "separators": (",", ":")}, {"indent": None},
]


def load(path: Path) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Return the parsed file and the dump style that reproduces it (style["matched"] is False if none did)."""
    text = path.read_text(encoding="utf-8")
    data = json.loads(text)
    body = text.rstrip("\n")
    newline = text[len(body):]
    for style in STYLES:
        for ensure_ascii in (False, True):
            if json.dumps(data, ensure_ascii=ensure_ascii, **style) == body:
                return data, {**style, "ensure_ascii": ensure_ascii, "newline": newline, "matched": True}
    return data, {"indent": 1, "ensure_ascii": False, "newline": "\n", "matched": False}


def save(path: Path, data: Dict[str, Any], style: Dict[str, Any]) -> None:
    options = {key: value for key, value in style.items() if key in ("indent", "separators", "ensure_ascii")}
    path.write_text(json.dumps(data, **options) + style.get("newline", "\n"), encoding="utf-8")


def preview_size(path: Path) -> Tuple[int, int]:
    match = PREVIEW.search(path.read_text(encoding="utf-8"))
    if not match:
        raise ValueError(f"{path.name}: no $preview size (run lint_artboards.py)")
    return int(match.group(1)), int(match.group(2))


def publish_args(root: Path, changed: Iterable[str], removed: Iterable[str] = (), url: str | None = None) -> Dict[str, Any]:
    """Artifact publish arguments: canvas.json as file_path, the other files keyed project/<File>, removals as null."""
    files: Dict[str, Any] = {f"project/{name}": f"project/{name}" for name in changed if name != "canvas.json"}
    files.update({f"project/{name}": None for name in removed})
    return {
        "url": url or "<canvas url>",
        "root": str(root.resolve()),
        "file_path": str((root / "project" / "canvas.json").resolve()),
        "files": files,
    }


def print_publish(args: Dict[str, Any]) -> None:
    print("Publish with the Artifact tool, after one read with only `url` in the publishing session:")
    print(json.dumps(args, ensure_ascii=False, indent=2))
