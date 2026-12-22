"""Test: a few routes that had no test, called through the real app: /api/version, /api/networks (save and read back),
/api/names (read, save, a template with a problem is refused, the preview without a show).
Temporary data folder; no Sonarr, no NAS. Run: python3 scripts/test_routes_basic.py  (from the repo root, or from anywhere with PYTHONPATH=/srv inside the image)"""
import os
import sys
import tempfile

root = tempfile.mkdtemp()
os.environ.update(DATA_DIR=os.path.join(root, "data"), TV_DIR=os.path.join(root, "tv"))
os.environ["APP_VERSION"] = "test-123"
os.makedirs(os.environ["TV_DIR"])
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from fastapi.testclient import TestClient  # noqa: E402
from app import main as M  # noqa: E402

M.setup.is_complete = lambda: True  # about these routes, not first-run setup (test_setup.py covers that)
c = TestClient(M.app, headers={"X-CardForge": "1"})
fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


r = c.get("/api/version")
check("version: the build running", (r.status_code, r.json()), (200, {"version": "test-123"}))
check("version: never cached (the page compares it with its own stamp)", r.headers.get("cache-control"), "no-store")

# DEFAULT_NETWORKS as it was in origin/beta-public's main.py, written out here (git show origin/beta-public:app/main.py) before the rows
# moved into plugins. The route builds its answer from the core's one row plus what the plugins add, so this must not be computed from it.
OLD_NETWORKS = [
    {"match": "CBS", "sources": ["z", "cbs", "tmdb", "tvmaze", "frame"], "tip": "CBS stills: set the show's CBS slug (the part after cbs.com/shows/).",
     "links": [{"label": "CBS", "url": "https://www.cbs.com/shows/{cbs}/"}]},
    {"match": "Paramount", "sources": ["z", "paramount", "cbs", "tmdb", "tvmaze", "frame"], "tip": "", "links": []},
    {"match": "Comedy Central", "sources": ["z", "paramount", "tmdb", "tvmaze", "frame"], "tip": "Comedy Central shows are looked up on Paramount+ by title; paste the show's Paramount+ page in the show settings if that fails.", "links": []},
    {"match": "HBO", "sources": ["z", "hbomax", "tmdb", "tvmaze", "frame"], "tip": "", "links": []},
    {"match": "Apple TV", "sources": ["z", "appletv", "tmdb", "tvmaze", "frame"], "tip": "", "links": []},
    {"match": "Channel 4", "sources": ["z", "channel4", "tmdb", "tvmaze", "frame"], "tip": "Channel 4 images: paste the show's channel4.com/programmes page in the show settings if its title differs.", "links": []},
    {"match": "BBC", "sources": ["z", "bbc", "tmdb", "tvmaze", "frame"], "tip": "BBC images: found by the show's exact title on the BBC A to Z; paste its bbc.co.uk/programmes page in the show settings if that fails.", "links": []},
    {"match": "Disney", "sources": ["z", "tmdb", "tvmaze", "frame"], "tip": "Disney+: paste the show's Disney+ page in the show settings (only that page is read).", "links": []},
    {"match": "*", "sources": ["z", "tmdb", "tvmaze", "frame"], "tip": "", "links": []},
]

default = c.get("/api/networks").json()
check("networks: with no plugin at all, only the core's one row", default, [OLD_NETWORKS[-1]])
import extplugins  # noqa: E402  (the ten plugins live in external-plugins/; loaded as built in they bring back the old rows)
from app import plugins as _plugins  # noqa: E402
_plugins.load_all(M.app, [(extplugins.baseline(), "built in")])
default = c.get("/api/networks").json()
check("networks: the built-in list when nothing is saved is the same list, in the same order, as before the plugins (ten plugins loaded)", default, OLD_NETWORKS)
mine = [{"match": "ABC", "sources": ["tmdb"], "tip": "", "links": []}]
check("networks: save", c.put("/api/networks", json=mine).json(), {"ok": True})
check("networks: read back what was saved", c.get("/api/networks").json(), mine)

n = c.get("/api/names").json()
check("names: reads the standard names and the allowed parts", sorted(n), ["allowed", "labels", "problems", "standard", "tokens", "values"])
check("names: nothing saved means every template is empty (the standard name)", set(n["values"].values()), {""})
check("names: nothing wrong to start with", set(n["problems"].values()), {""})
kind = "titlecard"
bad = c.put("/api/names", json={kind: "{{Nonsense}}"})
check("names: an unknown part is refused", bad.status_code, 400)
check("names: the refusal (as {error: ...}) says which kind and why", "isn't a name part CardForge knows" in bad.json()["error"] and n["labels"][kind] in bad.json()["error"], True)
check("names: a refused save changes nothing", c.get("/api/names").json()["values"][kind], "")
no_ep = c.put("/api/names", json={kind: "{{SeriesTitle}}"})
check("names: a card name that can't be found again is refused", no_ep.status_code, 400)
ok = c.put("/api/names", json={kind: "{{EpisodeFileName}}"})
check("names: a good template is saved and returned", (ok.status_code, ok.json()["values"][kind]), (200, "{{EpisodeFileName}}"))
check("names: and kept", c.get("/api/names").json()["values"][kind], "{{EpisodeFileName}}")
back = c.put("/api/names", json={kind: ""}).json()
check("names: empty goes back to the standard name", back["values"][kind], "")
pv = c.post("/api/names/preview", json={"templates": {kind: "{{Nonsense}}", "not a kind": "x"}}).json()
check("names preview without a show: only the problem, unknown kinds left out", list(pv["names"]), [kind])
check("names preview without a show: says what is wrong", "isn't a name part" in pv["names"][kind]["problem"], True)
check("names preview without a show: nothing else", (pv["places"], pv["folders"]), ({}, {}))

print("basic routes:", "all passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
