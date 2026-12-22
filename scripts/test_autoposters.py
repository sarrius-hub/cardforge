"""Tests for automatic posters (app/autoposters.py): python3 scripts/test_autoposters.py
A complete poster design (a plugin's kind) makes the posters its shows are missing: a show's own poster and one per season Sonarr lists, as designs
only. Uses a temporary DATA_DIR with a fake plugin written here; Sonarr is replaced by a stand-in. No server, no network, no NAS."""
import json
import os
import sys
import tempfile

here = os.path.dirname(os.path.abspath(__file__))
if os.path.isdir(os.path.join(here, "..", "app")):
    sys.path.insert(0, os.path.join(here, ".."))
root = tempfile.mkdtemp(prefix="cfautop_")
os.environ.update(DATA_DIR=os.path.join(root, "data"), TV_DIR=os.path.join(root, "tv"))
os.makedirs(os.environ["TV_DIR"])
PLUG = os.path.join(root, "data", "plugins", "fakekinds")
os.makedirs(PLUG)
open(os.path.join(PLUG, "plugin.json"), "w").write(json.dumps({"id": "fakekinds", "name": "Fake Kinds", "version": "1.0", "api": 1, "provides": ["a complete poster design"], "kinds": ["fancykind"]}))
open(os.path.join(PLUG, "plugin.py"), "w").write('''
from PIL import Image


def register(api):
    api.poster_kind("fancykind", draw=lambda fixed, tpl, warn, boxes: Image.new("RGBA", (1000, 1500), (10, 120, 10, 255)),
                    apply=lambda tpl, sub, network: {"season": sub.get("season"), "shown": sub.get("kind")},
                    sample_design=lambda tpl, d: d, save_design=lambda tpl, d: None)
''')
from app import pluginsafety  # noqa: E402

json.dump({"fakekinds": {"enabled": True, "enabled_once": True, "trusted_sha256": pluginsafety.fingerprint(PLUG), "trusted_at": "2026-12-01T00:00:00Z"}},
          open(os.path.join(os.environ["DATA_DIR"], "plugins.json"), "w"))

from fastapi import HTTPException  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from app import autocards, autoposters, plugins, posters as P, pushroutes  # noqa: E402
from app import main as M  # noqa: E402
from app import postertemplates as PT  # noqa: E402

fails = []


def check(label, ok, extra=""):
    print(("ok    " if ok else "FAIL  ") + label + (f"  [{extra}]" if extra else ""))
    if not ok:
        fails.append(label)


M.setup.is_complete = lambda: True
from app import pluginroutes  # noqa: E402
pluginroutes._real_login = lambda *a, **k: None  # switching on needs a real login (test_auth.py covers that rule)
c = TestClient(M.app, headers={"X-CardForge": "1"})
check("the fake plugin loaded", not {p["id"]: p for p in c.get("/api/plugins").json()}["fakekinds"]["failed"])

SHOWS = {5: {"id": 5, "title": "Show Five", "year": 2020, "network": "Net", "seasons": [0, 1, 2, 3]},
         6: {"id": 6, "title": "Show Six", "year": 2021, "network": "Net", "seasons": [1, 2]},
         7: {"id": 7, "title": "Not Using It", "year": 2022, "network": "Net", "seasons": [1, 2]}}
BROKEN = set()


def fake_series(sid):
    if sid in BROKEN:
        raise HTTPException(502, "Sonarr is not answering")
    return SHOWS[sid]


M.series = fake_series
M.tmdb_id = lambda sid, cfg: None
M.season_mode = lambda sid, fetch=False: False
M.show_cfg = lambda sid: {}


def write_tpl(name, **kw):
    PT.templatestore.write(PT.POSTER, name, {"name": name, "source": None, "overlays": [], "logos": [], "title": None, "label": None, "canvas": None,
                                             "notes": [], "missing_fonts": [], **kw})


def apply_to(key, name):
    sub = P.subject(key)
    P.store(key, design=P._with_template(P.load(key, sub)["design"], name, sub), edited_at="2026-01-01 00:00")


write_tpl("Complete", kind="fancykind")
write_tpl("Plain poster")
apply_to("tv-5", "Complete")
apply_to("tv-5-s1", "Complete")
apply_to("tv-6", "Complete")
apply_to("tv-7", "Plain poster")
posters_dir = os.path.dirname(P.design_path("tv-5"))


def keys():
    return sorted(f[:-5] for f in os.listdir(posters_dir) if f.endswith(".json"))


check("start: the two shows' posters and the other show's", keys() == ["tv-5", "tv-5-s1", "tv-6", "tv-7"], keys())
check("shows_using names the shows that use the template", autoposters.shows_using("Complete") == [5, 6], autoposters.shows_using("Complete"))

# ---------------------------------------------------------------- create-missing
before = open(P.design_path("tv-5-s1")).read()
r = c.post("/api/poster-templates/Complete/create-missing")
j = r.json()
check("create-missing answers: 5 posters for the 2 shows that use the template", r.status_code == 200 and j["created"] == 5 and [(x["sid"], x["created"]) for x in j["shows"]] == [(5, 3), (6, 2)] and j["skipped"] == [], j)
check("Show Five got seasons 0, 2 and 3, Show Six seasons 1 and 2; nothing for the show that doesn't use it",
      keys() == ["tv-5", "tv-5-s0", "tv-5-s1", "tv-5-s2", "tv-5-s3", "tv-6", "tv-6-s1", "tv-6-s2", "tv-7"], keys())
check("a poster that already had a design is not touched", open(P.design_path("tv-5-s1")).read() == before)
made = json.load(open(P.design_path("tv-5-s3")))
check("a made poster is a design with the template, the plugin's fixed part and the season, and no saved file or upload recorded",
      made["design"]["template"] == "Complete" and made["design"]["fixed"]["season"] == 3 and made["design"]["fixed"]["_kind"] == "fancykind"
      and not made.get("saved_at") and not made.get("saved_to") and not made.get("plex_at"), {k: v for k, v in made.items() if k != "design"})
check("nothing was written but the poster designs (no poster pictures, no folders of his)", set(os.listdir(posters_dir)) == {k + ".json" for k in keys()} and not os.listdir(os.environ["TV_DIR"]))
j2 = c.post("/api/poster-templates/Complete/create-missing").json()
check("asking again makes nothing", j2["created"] == 0 and j2["shows"] == [], j2)

# ---------------------------------------------------------------- a template that needs a picture
r = c.post("/api/poster-templates/Plain poster/create-missing")
check("an ordinary template can't create posters (they would have no picture)", r.status_code == 400 and "needs a picture" in r.text, r.text[:120])
r = c.post("/api/poster-templates/Plain poster/auto-posters", json={"on": True})
check("... nor be switched to make them automatically", r.status_code == 400 and not PT.load_template("Plain poster").get("auto_posters"), r.text[:120])
rows = {t["name"]: t for t in c.get("/api/poster-templates").json()}
check("the list says which templates can create posters and which have it on", rows["Complete"]["can_create"] is True and rows["Complete"]["auto_posters"] is False and rows["Plain poster"]["can_create"] is False, rows["Complete"])

# ---------------------------------------------------------------- the switch and a new season
started = []
_run = autoposters.run
autoposters.run = lambda only=None: started.append(only)  # the switch starts a pass in a thread: here it is only counted
r = c.post("/api/poster-templates/Complete/auto-posters", json={"on": True})
import time  # noqa: E402
time.sleep(0.3)
check("switching on is saved in the template and starts a pass", r.json() == {"on": True} and PT.load_template("Complete")["auto_posters"] is True and started == [None], (r.text, started))
autoposters.run = _run
SHOWS[5] = {**SHOWS[5], "seasons": [0, 1, 2, 3, 4]}
autoposters.run(5)
check("a new season makes its poster when the pass runs for that show", "tv-5-s4" in keys() and "tv-6-s3" not in keys(), keys())
SHOWS[6] = {**SHOWS[6], "seasons": [1, 2, 3]}
autoposters.run(5)
check("a pass for one show leaves the others alone", "tv-6-s3" not in keys())
autoposters.run()
check("a full pass does every show", "tv-6-s3" in keys(), keys())
check("the show that does not use the template still has only its own poster", [k for k in keys() if k.startswith("tv-7")] == ["tv-7"])

# ---------------------------------------------------------------- switched off, plugin off, a show that fails
c.post("/api/poster-templates/Complete/auto-posters", json={"on": False})
SHOWS[5] = {**SHOWS[5], "seasons": [0, 1, 2, 3, 4, 5]}
autoposters.run()
check("switched off: a new season makes nothing", "tv-5-s5" not in keys())
PT.templatestore.write(PT.POSTER, "Complete", {**PT.load_template("Complete"), "auto_posters": True})
c.post("/api/plugins/fakekinds/enabled", json={"enabled": False}, headers={"X-CardForge": "1"})
autoposters.run()
check("plugin off: nothing is made (the template can't be applied without it)", "tv-5-s5" not in keys())
r = c.post("/api/poster-templates/Complete/create-missing")
check("plugin off: the button refuses and makes nothing", r.status_code == 409 and "tv-5-s5" not in keys(), (r.status_code, r.text[:200]))
c.post("/api/plugins/fakekinds/enabled", json={"enabled": True}, headers={"X-CardForge": "1"})
BROKEN.add(5)
SHOWS[6] = {**SHOWS[6], "seasons": [1, 2, 3, 4]}
autoposters.run()
check("a show Sonarr can't answer for is skipped and the next show is still done", "tv-6-s4" in keys() and "tv-5-s5" not in keys(), keys())
j = c.post("/api/poster-templates/Complete/create-missing").json()
check("create-missing names the show it skipped", any("Sonarr is not answering" in x for x in j["skipped"]), j)
BROKEN.clear()
autoposters.run()
check("once Sonarr answers again the missing poster is made", "tv-5-s5" in keys())

# ---------------------------------------------------------------- the places that start a pass
calls = []
autoposters.run = lambda only=None: calls.append(("run", only))
M.show_cfg = lambda sid: {}
M.progress_one = lambda sid, save=False: None
pushroutes._hook_recheck(9)
check("Sonarr's webhook starts a pass for the show", calls == [("run", 9)], calls)
src = open(autocards.__file__, encoding="utf-8").read()
check("the Automatic cards loop makes no timed pass", "autoposters" not in src)
autoposters.run = _run

if fails:
    print(len(fails), "failed:", "; ".join(fails))
    sys.exit(1)
print("automatic posters: all passed")
