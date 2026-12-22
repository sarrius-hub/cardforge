"""Quick check that a running CardForge starts, serves its pages and can draw a card.

Needs no Sonarr, Plex or NAS folders. Used by GitHub Actions on the freshly built image
before it's published; also works against a local run:

    SETUP_CODE=smoketest DATA_DIR=/tmp/cfdata python3 -m uvicorn app.main:app --port 8799
    SETUP_CODE=smoketest python3 scripts/smoke_test.py http://localhost:8799

A fresh install is in first-run setup, where every /api call needs the setup code: SETUP_CODE is that code (also used to
check that the guard refuses calls without it). Without SETUP_CODE the checks that need it are skipped.
"""
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8765").rstrip("/")
CODE = os.environ.get("SETUP_CODE", "")


def get(path, data=None, code=True):
    headers = {"Content-Type": "application/json", "X-CardForge": "1"} if data else {}  # a POST must carry X-CardForge (csrf.py)
    if code and CODE:
        headers["X-Setup-Code"] = CODE
    req = urllib.request.Request(BASE + path, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.status, r.headers, r.read()


def wait_until_up(seconds=60):
    end = time.time() + seconds
    while True:
        try:
            get("/api/health", code=False)
            return
        except (urllib.error.URLError, ConnectionError, OSError):
            if time.time() > end:
                sys.exit(f"FAIL: CardForge didn't answer at {BASE} within {seconds}s")
            time.sleep(2)


def check(name, ok, detail=""):
    print(("ok    " if ok else "FAIL  ") + name + (f" ({detail})" if detail else ""))
    return ok


def main():
    wait_until_up()
    results = []

    _, _, page = get("/")
    results.append(check("home page loads", b"app.js" in page and b"style.css" in page))
    # every script the page names must be served (the front end is several plain script files, loaded in the order index.html lists)
    scripts = re.findall(rb'<script src="([^"?]+\.js)', page)
    results.append(check("the page names its scripts, app.js first and boot.js last", bool(scripts) and scripts[0] == b"tooltips.js" and scripts[1] == b"app.js" and scripts[-1] == b"boot.js", b" ".join(scripts).decode()))
    for f in [s.decode() for s in scripts] + ["style.css", "logo.svg", "manifest.json"]:
        status, _, body = get("/" + f)
        results.append(check(f"{f} is served", status == 200 and len(body) > 0))

    _, _, body = get("/api/setup/status", code=False)
    status = json.loads(body)
    results.append(check("setup status answers", "complete" in status, f"complete={status.get('complete')}"))
    if CODE and not status.get("complete"):  # a fresh install: the guard must refuse calls without the code and accept the right one
        try:
            get("/api/settings", code=False)
            results.append(check("setup guard refuses calls without the code", False))
        except urllib.error.HTTPError as e:
            results.append(check("setup guard refuses calls without the code", e.code == 403, str(e.code)))

    _, _, body = get("/api/settings")
    results.append(check("settings answer", "values" in json.loads(body)))

    _, _, body = get("/api/recipes")
    names = json.loads(body)
    results.append(check("Default template is listed", "Default" in names, ", ".join(names)))

    # Draw the Default template on the sample image: exercises the renderer and the built-in fonts.
    _, _, body = get("/api/recipes/Default")
    recipe = json.loads(body)
    status, headers, img = get("/api/template-preview",
                               json.dumps({"recipe": recipe, "title": "Smoke Test|Second Line"}).encode())
    from PIL import Image  # imported late so the page checks still run if Pillow is missing
    size = Image.open(io.BytesIO(img)).size
    results.append(check("Default template draws a 1280x720 card", size == (1280, 720), f"{size[0]}x{size[1]}"))
    warnings = json.loads(headers.get("X-Warnings") or "[]")
    results.append(check("drawing reports no warnings", not warnings, "; ".join(map(str, warnings))))

    if not all(results):
        sys.exit("Smoke test FAILED")
    print("Smoke test passed")


if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as e:
        sys.exit(f"FAIL  {e.url} answered {e.code} {e.reason}\nSmoke test FAILED")
