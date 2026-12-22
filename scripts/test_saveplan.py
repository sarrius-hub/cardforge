"""The save preview (POST /api/show/{id}/save-plan, save_plan in main.py) against what saving really does.
1. The whole matrix of scripts/test_saveone_baseline.py is run with --plan: before each save the preview is asked, it must change
   nothing (files, show settings) and ask TMDB nothing, and its places, new/replace, Backup folder to be made, and Backup Stills
   kept / replaced / removed must equal what save_one then did.
2. Rows of that matrix that the preview must word in a particular way (ticks, states, reasons).
3. The endpoint: Server-Timing, no caching, one season per call, a place list that is empty is refused."""
import json
import os
import re
import subprocess
import sys
import tempfile

here = os.path.dirname(os.path.abspath(__file__))
REPO = next((x for x in os.environ.get("PYTHONPATH", "").split(os.pathsep) + [os.path.join(here, "..")] if x and os.path.isdir(os.path.join(x, "app"))), os.path.join(here, ".."))  # where app/ is (in the image: /srv, from PYTHONPATH)
ok = True


def check(name, cond, extra=""):
    global ok
    print(("ok    " if cond else "FAIL  ") + name + (f" ({extra})" if extra and not cond else ""))
    ok = ok and bool(cond)


p = subprocess.run([sys.executable, os.path.join(here, "test_saveone_baseline.py"), "--plan"], capture_output=True, text=True,
                   env={**os.environ, "PYTHONPATH": os.pathsep.join(x for x in [REPO, os.environ.get("PYTHONPATH", "")] if x)})
lines = p.stdout.splitlines()
summary = next((x for x in lines if x.startswith("save plan matrix")), p.stderr[-800:])
check("the preview matches what saving did, for every case", p.returncode == 0 and re.fullmatch(r"save plan matrix: (\d+) of \1 cases as the save did", summary) is not None and int(summary.split(": ")[1].split(" ")[0]) >= 42, summary + " " + "\n".join(x for x in lines if x.startswith("PLAN DIFFERS")))
late = [x for x in lines if "late change:" in x]
check("a card file changed after the preview is never replaced (10 checks)", len(late) == 10 and all(x.startswith("ok") for x in late), "\n".join(late))
res = json.loads(next(x for x in lines if x.startswith("PLAN RESULTS")).split(" ", 2)[2])
row = lambda start: next(v[0] for k, v in res.items() if k.startswith(start))  # (code, state, ticked, reason, places, still, expect)

r = row("file changed outside CardForge")
check("a card file changed outside CardForge is a Replace that starts unticked", r[1] == "replace" and r[2] is False and r[3] == "The saved file was changed outside CardForge. Tick to replace it.", r)
r = row("changed design")
check("a changed design is a Replace, ticked", r[1] == "replace" and r[2] is True, r)
r = row("picked and already saved")
check("saved and up to date is Skip, unticked", r[1] == "skip" and r[2] is False, r)
r = row("show was reset after")
check("reset_at newer than the card: classed by the file being there (Replace)", r[1] == "replace" and r[4]["backup"]["action"] == "replace", r)
r = row("an older <video>-thumb.jpg")
check("an old -thumb.jpg beside the video: the new file is New (the old one is left)", r[4]["tv"]["action"] == "new", r)
r = row("two season folders: the card in the older one")
check("two season folders: the card in the older folder is the one replaced", r[4]["backup"]["action"] == "replace", r)
r = row("no video yet (placeholder), the show has no folder")
check("placeholder without a show folder: TV is off with a reason", r[4]["tv"]["action"] == "off" and r[4]["tv"]["note"], r)
r = row("no still")
check("no image yet is its own state, not a failure", r[1] == "noimage" and not r[4], r)
r = row("still file missing")
check("a missing image file can't be saved", r[1] == "bad" and "missing" in r[3], r)
r = row("no TV Shows folder set")
check("no TV Shows folder: can't be saved, whatever the places", r[1] == "bad" and "TV Shows folder" in r[3], r)
r = row("Backup folder doesn't exist yet")
check("a Backup folder to be made is said before it is made", "will be created" in r[4]["backup"]["note"], r)
r = row("Backup Stills: another picture")
check("a replaced still names the older file it removes", r[5]["action"] == "replace" and r[5]["remove"] == ["S01E01.png"], r)
r = row("Backup Stills: the same picture")
check("the same picture already in Stills stays", r[5]["action"] == "same", r)

r = row("Backup folder exists but the show doesn't remember it")
check("a Backup folder the show doesn't remember yet: its older Stills are listed for removal", r[5]["action"] == "replace" and r[5]["remove"] == ["S01E01.png"], r)
r = row("marked Complete")
check("a card marked Complete is classed like any other (new, ticked)", r[1] == "new" and r[2] is True and r[3] == "Not saved yet" and r[4]["tv"]["action"] == "new", r)
r = row("saved, but its card file is gone")
check("a saved card whose file is gone is offered again, unticked, never 'up to date'", r[1] == "replace" and r[2] is False and r[3] == "Card file not found. Tick to save it again.", r)

# the endpoint
tmp = tempfile.mkdtemp()
os.environ.update(DATA_DIR=os.path.join(tmp, "data"), TV_DIR=os.path.join(tmp, "tv"))
os.makedirs(os.environ["DATA_DIR"])
os.makedirs(os.environ["TV_DIR"])
sys.path.insert(0, os.path.join(here, ".."))
from fastapi.testclient import TestClient  # noqa: E402

from app import main as M  # noqa: E402
from app import settings, setup  # noqa: E402

SHOW = {"id": 1, "title": "T", "year": 2020, "tmdbId": 1, "tvdbId": 2, "path": "/tv/T", "network": "", "status": "continuing", "seasons": [{"seasonNumber": 1}], "images": []}
M.sonarr = lambda path, **q: {"/series": [SHOW], "/episode": [{"id": 1, "seasonNumber": 1, "episodeNumber": 1, "title": "A", "airDate": "2020-01-01", "seriesId": 1}], "/episodefile": []}[path]
setup.blocked = lambda *a, **k: False
c = TestClient(M.app, headers={"X-CardForge": "1"})
r = c.post("/api/show/1/save-plan", json={"season": 1, "places": ["tv"]})
check("the endpoint answers with Server-Timing and no caching", r.status_code == 200 and "total;dur=" in r.headers.get("server-timing", "") and r.headers.get("cache-control") == "no-store", r.status_code)
check("it lists the season's episodes", r.json()["season"] == 1 and [e["code"] for e in r.json()["episodes"]] == ["S01E01"] and r.json()["episodes"][0]["state"] == "noimage", r.text[:200])
check("no season is refused", c.post("/api/show/1/save-plan", json={"places": ["tv"]}).status_code == 400)
check("an empty list of places is refused", c.post("/api/show/1/save-plan", json={"season": 1, "places": []}).status_code == 400)
print("save plan: all passed" if ok else "save plan: FAILED")
sys.exit(0 if ok else 1)
