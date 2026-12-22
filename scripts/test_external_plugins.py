"""Test: the ten site and video-frame plugins are kept outside the image (external-plugins/), and CardForge works without them:
python3 scripts/test_external_plugins.py   (from the repo, or from /tmp with PYTHONPATH=/srv inside the image, with the repo's
external-plugins/ folder copied to /tmp/external-plugins)
- no folder of those ten ids is in app/plugins/ (what the Dockerfile copies into the image)
- each external-plugins/<id>/plugin.json has id == folder name and a version of 1.0 or more, and is the zip scripts/build_external_plugins.py makes
- a fresh start with none of them gives no plugin errors, a Plugins list with none, and a show page whose sources are Stills, TMDB and TVmaze
- a show that kept a saved link (apple_url, hbo_url ...), or whose saved network table still lists a source whose plugin is not installed, loads
  and downloads without an error, and its saved link stays in its file."""
import io
import json
import os
import sys
import tempfile
import zipfile

here = os.path.dirname(os.path.abspath(__file__))
if os.path.isdir(os.path.join(here, "..", "app")):
    sys.path.insert(0, os.path.join(here, ".."))
sys.path.insert(0, here)
tmp = tempfile.mkdtemp(prefix="cfextplug_")
os.environ.update(DATA_DIR=os.path.join(tmp, "data"), TV_DIR=os.path.join(tmp, "tv"), SETUP_CODE="ABC123")
os.makedirs(os.environ["TV_DIR"])

import extplugins  # noqa: E402

fails = []


def check(label, ok, extra=""):
    print(("ok    " if ok else "FAIL  ") + label + (f"  [{extra}]" if extra else ""))
    if not ok:
        fails.append(label)


def ver(v):
    return tuple(int(x) for x in str(v).split("."))


IDS = list(extplugins.ALL)  # the ten and the ones added since (extplugins.NEW)
EXT = extplugins.folder()

# ---- the files
from app import plugins  # noqa: E402

shipped = plugins.builtin_dir()
check("none of the ids has a folder in app/plugins/ (so none is in the image)", not [i for i in IDS if os.path.exists(os.path.join(shipped, i))],
      str([i for i in IDS if os.path.exists(os.path.join(shipped, i))]))
check("app/plugins/ holds no plugin at all", not [n for n in (os.listdir(shipped) if os.path.isdir(shipped) else []) if os.path.isfile(os.path.join(shipped, n, "plugin.json"))])
found = sorted(n for n in os.listdir(EXT) if os.path.isfile(os.path.join(EXT, n, "plugin.json")))
check("external-plugins/ holds exactly the ten and the new ones", found == sorted(IDS), str(found))
for pid in found:
    with open(os.path.join(EXT, pid, "plugin.json"), encoding="utf-8") as f:
        m = json.load(f)
    check(f"{pid}: id is the folder name and the version is 1.0 or more", m.get("id") == pid and ver(m.get("version", "0")) >= (1, 0), f"{m.get('id')} {m.get('version')}")
    check(f"{pid}: has its python file", os.path.isfile(os.path.join(EXT, pid, m.get("python", "plugin.py"))))

# ---- each folder builds into a zip that Add plugin's own check takes
import importlib.util  # noqa: E402

spec = importlib.util.spec_from_file_location("build_external_plugins", os.path.join(here, "build_external_plugins.py"))
bld = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bld)
bld.SRC = EXT
out = os.path.join(tmp, "zips")
os.makedirs(out)
from app import plugindev, plugininstall  # noqa: E402

for pid in IDS:
    path = bld.build_one(pid, out)
    with zipfile.ZipFile(path) as zf:
        tops = {n.split("/")[0] for n in zf.namelist()}
    check(f"{pid}: the zip has no compiled files", not [n for n in zipfile.ZipFile(path).namelist() if "__pycache__" in n or n.endswith(".pyc")])
    check(f"{pid}: the zip has one top folder named {pid}/, named {pid}-<version>.zip", tops == {pid} and os.path.basename(path).startswith(pid + "-"), str(tops))
    stage = plugininstall.new_stage()
    try:
        res = plugindev.check(path, stage)
    finally:
        plugininstall.drop(stage)
    check(f"{pid}: the dev-kit validator (plugininstall.check_zip) accepts it, no errors", res["ok"] is True and not res["errors"], str(res["errors"])[:200])

# ---- a fresh start with none of them
import contextlib  # noqa: E402

with contextlib.redirect_stdout(io.StringIO()):
    from fastapi import FastAPI  # noqa: E402
    from starlette.testclient import TestClient  # noqa: E402

    from app import activitylog  # noqa: E402
    from app import main as M  # noqa: E402
    from app import showroutes as SH  # noqa: E402
    c = TestClient(M.app, headers={"X-CardForge": "1"})
    c.__enter__()
M.setup.is_complete = lambda: True
check("no plugin is known at all", plugins.panel() == [] and not [r for r in c.get("/api/plugins").json()], str(c.get("/api/plugins").json())[:200])
check("no plugin error and no plugin warning in the logs", not [e for e in activitylog.read("errors", "", 500) if "lugin" in e.get("text", "")], str(activitylog.read("errors", "", 20))[:300])
check("/api/plugins/sources is empty", c.get("/api/plugins/sources").json() in ([], {"sources": []}), str(c.get("/api/plugins/sources").json())[:100])
check("the source names are the core's only", sorted(M.source_names()) == ["frame", "tmdb", "tvmaze", "upload", "url", "z"], str(sorted(M.source_names())))
check("the network table is the core's one row", [r["match"] for r in M.default_networks()] == ["*"] and M.default_networks()[0]["sources"] == ["z", "tmdb", "tvmaze", "frame"])

SERIES = {1: {"id": 1, "title": "Apple Show", "network": "Apple TV+", "tvMazeId": 5, "path": "/tv/A", "seasons": [], "season_total": {}},
          2: {"id": 2, "title": "The Simpsons", "network": "FOX", "tvMazeId": 6, "path": "/tv/S", "seasons": [], "season_total": {}},
          3: {"id": 3, "title": "Taskmaster", "network": "CBS", "tvMazeId": 7, "path": "/tv/T", "seasons": [], "season_total": {}}}
from app import posters, sources  # noqa: E402

M.series = lambda sid: SERIES[sid]
M.tmdb_info = lambda sid, cfg: {"homepage": "https://www.cbs.com/shows/x/", "networks": []}
M.tmdb_id = lambda sid, cfg=None: 100 + sid
M.z_folder = lambda sid, cfg=None: "Z" + str(sid)
M.guess_z = lambda title: None
M.sonarr_dir = lambda sid: "Dir"
M.tv_folder = lambda sid, cfg=None: ""
M.season_folders = lambda sid, season: [f"Season {season:02d}"]
M.progress_one = lambda *a, **k: None
posters.tv_thumb_url = lambda sid, remote=None: ""
sources.tmdb_stills = lambda tid, season, ep, title="": [sources.cand("tmdb", f"http://tmdb/{tid}/{season}/{ep}", "TMDB " + title)]
sources.tvmaze_show_id = lambda *a: 7
sources.tvmaze_stills = lambda sid, season, ep, title="": [sources.cand("tvmaze", f"http://tvmaze/{sid}/{ep}", "TVmaze")]
sources.z_still = lambda *a, **k: []
SH.measure_candidates = lambda c, total=5.0: None
SH.ep_for_render = lambda sid, season, code: {"code": code, "episodes": [int(code[-2:])], "sonarr_title": "Pilot"}
M.season_episodes = lambda sid, season, *a: [{"code": "S01E02", "season": 1, "episodes": [2], "sonarr_title": "Pilot", "still": None, "skip": False, "z_card": False, "video": None}]

APPLE = "https://tv.apple.com/au/show/x/umc.cmc.zzz111"
M.save_show_cfg(1, {"apple_url": APPLE, "hbo_url": "https://www.hbomax.com/shows/x/0a1b2c3d-1111-2222-3333-444455556666"})
for sid in (1, 2, 3):
    r = SH.api_candidates(sid, 1, "S01E02")
    check(f"show {sid}: the picture list is TMDB and TVmaze only, with no error", [c_["source"] for c_ in r["candidates"]] == ["tmdb", "tvmaze"] and r["errors"] == [], str(r)[:200])
    check(f"show {sid}: no note about a plugin (nothing is known of the missing one)", r["notes"] == [], str(r["notes"]))

# ---- a saved link and a saved network table that names a plugin that is not installed
info = SH.api_show(1)
check("the show page loads; its saved link is not offered (the plugin owns that setting)", "apple_url" not in info and "hbo_url" not in info)
check("the saved link is still in the show's own file", M.show_cfg(1).get("apple_url") == APPLE and "hbo_url" in M.show_cfg(1))
r = c.put("/api/show/1", json={"three_lines": True})
check("saving other show settings keeps the saved link", r.status_code == 200 and M.show_cfg(1).get("apple_url") == APPLE and M.show_cfg(1).get("three_lines") is True)
with open(os.path.join(os.environ["DATA_DIR"], "networks.json"), "w") as f:
    json.dump([{"match": "Apple", "sources": ["z", "appletv", "tmdb", "tvmaze", "frame"], "tip": "", "links": []},
               {"match": "*", "sources": ["z", "tmdb", "tvmaze", "frame"], "tip": "", "links": []}], f)
info = SH.api_show(1)
check("a saved network table naming a missing source: the show loads and its rule keeps the saved list", info["sources"] == ["z", "appletv", "tmdb", "tvmaze", "frame"], str(info["sources"]))
r = SH.api_candidates(1, 1, "S01E02")
check("... and the picture list is still TMDB and TVmaze with no error", [c_["source"] for c_ in r["candidates"]] == ["tmdb", "tvmaze"] and r["errors"] == [], str(r)[:200])
try:
    rep = SH.api_autofill(1, 1, {"local_first": False})
    ok = True
except Exception as ex:  # noqa: BLE001
    rep, ok = repr(ex), False
check("... and Download images skips the missing source without an error", ok, str(rep)[:200])
check("the names of the missing source are not invented: the table has no name for it", "appletv" not in M.source_names())

print("\n%d failed" % len(fails) if fails else "\nexternal plugins: all passed")
sys.exit(1 if fails else 0)
