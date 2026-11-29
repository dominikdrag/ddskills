#!/usr/bin/env python3
"""Report content that overflows or is clipped in .dc.html artboards, using headless Google Chrome.

Usage: check_overflow.py FILE [FILE ...]

Loads each artboard at its $preview size and reports: content taller or wider than the board root;
elements drawn outside the board; and elements that clip their own content (overflow hidden, text cut
with an ellipsis). An element marked data-scroll is meant to scroll and is not reported. Exits 1 when
any file has a finding, 2 when Chrome is missing. The canvas runtime (support.js) is not loaded, so
this checks the static markup; web fonts load only with network access, so check again after a font
change. Set CHROME to override the Chrome binary.
"""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import List, Optional

from canvas_file import preview_size

CHROME = os.environ.get("CHROME") or next(
    (p for p in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", shutil.which("google-chrome"),
                 shutil.which("chromium"), shutil.which("chrome")) if p and os.path.exists(p)), None)
MEASURE = """<script>addEventListener('load',()=>{document.fonts.ready.then(()=>{
const root=document.querySelector('x-dc > div')||document.body.firstElementChild;const out=[];
const name=e=>{const t=(e.getAttribute('aria-label')||e.textContent||'').trim().replace(/\\s+/g,' ').slice(0,40);return '<'+e.tagName.toLowerCase()+'>'+(t?' "'+t+'"':'')};
if(root){const r=root.getBoundingClientRect();
if(root.scrollHeight>root.clientHeight+1)out.push('content is '+(root.scrollHeight-root.clientHeight)+' px taller than the board');
if(root.scrollWidth>root.clientWidth+1)out.push('content is '+(root.scrollWidth-root.clientWidth)+' px wider than the board');
const outside=new Set();
for(const e of root.querySelectorAll('*')){if(e.ownerSVGElement||e.closest('[data-scroll]'))continue;
const b=e.getBoundingClientRect();if(!b.width||!b.height)continue;
const s=getComputedStyle(e);const clips=s.overflowX!=='visible'||s.overflowY!=='visible';
if(clips){const dy=e.scrollHeight-e.clientHeight,dx=e.scrollWidth-e.clientWidth;
if(dy>1||dx>1)out.push(name(e)+' clips '+Math.max(dx,dy)+' px of its content');}
else if(s.textOverflow==='ellipsis'&&e.scrollWidth>e.clientWidth+1)out.push(name(e)+' text is cut');
const over=Math.max(r.left-b.left,b.right-r.right,r.top-b.top,b.bottom-r.bottom);
if(over>1&&!outside.has(e.parentElement)){outside.add(e);out.push(name(e)+' reaches '+Math.ceil(over)+' px outside the board');}
else if(over>1)outside.add(e);}}
document.body.setAttribute('data-overflow',JSON.stringify(out.slice(0,12)))})})</script>"""


def measure(path: Path) -> Optional[List[str]]:
    width, height = preview_size(path)
    tmp = tempfile.mkdtemp()
    try:
        page = Path(tmp) / "page.html"
        page.write_text(path.read_text(encoding="utf-8").replace("</body>", MEASURE + "</body>"), encoding="utf-8")
        dump = Path(tmp) / "dom.html"
        with dump.open("w") as sink:
            proc = subprocess.Popen([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={tmp}/profile",
                                     f"--window-size={width},{height}", "--virtual-time-budget=3000", "--dump-dom", page.as_uri()],
                                    stdout=sink, stderr=subprocess.DEVNULL)
            deadline = time.time() + 30
            text = ""
            while time.time() < deadline:
                time.sleep(0.25)
                text = dump.read_text(encoding="utf-8", errors="replace")
                if "</html>" in text:
                    break
            proc.kill()
            proc.wait()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    match = re.search(r'data-overflow="([^"]*)"', text)
    return json.loads(html.unescape(match.group(1))) if match else None


def main(argv: List[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0 if argv else 2
    if not CHROME:
        print("Google Chrome not found; set CHROME to its binary")
        return 2
    failed = 0
    for name in argv:
        try:
            findings = measure(Path(name))
        except (OSError, ValueError) as error:
            findings = [f"could not check: {error}"]
        if findings is None:
            findings = ["could not check: Chrome returned no result"]
        print(f"{'FAIL' if findings else 'ok  '} {name}")
        for finding in findings:
            print(f"   {finding}")
        failed += bool(findings)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
