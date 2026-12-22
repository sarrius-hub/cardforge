"""Tests for the block on templates that need a plugin which is off, not loaded or missing, and for Settings -> Plugins -> "Mark templates this plugin
draws": python3 scripts/test_plugin_block.py
A temporary DATA_DIR with a stand-in plugin written here; no server, Sonarr or NAS. Runs from the repo, or from anywhere with PYTHONPATH=/srv in the image."""
import json
import os
import sys
import tempfile

here = os.path.dirname(os.path.abspath(__file__))
if os.path.isdir(os.path.join(here, "..", "app")):
    sys.path.insert(0, os.path.join(here, ".."))
root = tempfile.mkdtemp(prefix="cfblock_")
DATA = os.path.join(root, "data")
os.environ.update(DATA_DIR=DATA, TV_DIR=os.path.join(root, "tv"))
os.makedirs(os.environ["TV_DIR"])
PLUG = os.path.join(DATA, "plugins", "blockfake")
os.makedirs(PLUG)
open(os.path.join(PLUG, "plugin.json"), "w").write(json.dumps({
    "id": "blockfake", "name": "Block Fake", "version": "1.0", "api": 1, "provides": ["a special card layout"], "profiles": ["blocklook"]}))
open(os.path.join(PLUG, "plugin.py"), "w").write('''
from PIL import Image


def register(api):
    def draw(recipe, still, ctx, crop, boxes):
        return Image.new("RGB", (int(recipe.get("width", 1280)), int(recipe.get("height", 720))), (9, 99, 199)), []
    api.card_profile("blocklook", lambda r: r.get("layout") == "blk" or r.get("profile") == "blocklook", draw)

    def pdraw(fixed, tpl, warn, boxes):
        return Image.new("RGBA", (1000, 1500), (10, 120, 10, 255))

    def pfail(fixed, tpl, warn, boxes):
        raise RuntimeError("draw went wrong")

    def psize(fixed, tpl, warn, boxes):
        return Image.new("RGBA", (10, 10), (1, 2, 3, 255))
    for kid, fn in (("goodposter", pdraw), ("failposter", pfail), ("sizeposter", psize)):
        api.poster_kind(kid, draw=fn, apply=lambda t, s, n: {}, sample_design=lambda t, d: d, save_design=lambda t, d: None)
''')
# an added plugin that says nothing about card layouts, never loaded: must never count as "down"
PLAIN = os.path.join(DATA, "plugins", "plainhold")
os.makedirs(PLAIN)
open(os.path.join(PLAIN, "plugin.json"), "w").write(json.dumps({"id": "plainhold", "name": "Plain Hold", "version": "1.0", "api": 1, "provides": ["something"]}))
open(os.path.join(PLAIN, "plugin.py"), "w").write("raise SystemExit('never imported')\n")
from app import pluginsafety  # noqa: E402

json.dump({"blockfake": {"enabled": True, "enabled_once": True, "trusted_sha256": pluginsafety.fingerprint(PLUG), "trusted_at": "2026-12-01T00:00:00Z"}},
          open(os.path.join(DATA, "plugins.json"), "w"))

from fastapi import HTTPException  # noqa: E402
from PIL import Image  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from app import autocards as AC, plugins, render  # noqa: E402
from app import main as M  # noqa: E402

fails = []


def check(label, ok, extra=""):
    print(("ok    " if ok else "FAIL  ") + label + (f"  [{extra}]" if extra else ""))
    if not ok:
        fails.append(label)


M.setup.is_complete = lambda: True
c = TestClient(M.app, headers={"X-CardForge": "1"})
check("the stand-in plugin loaded", not plugins.get("blockfake")["error"] and plugins.is_enabled("blockfake"), plugins.get("blockfake")["error"])

NORMAL = {"width": 640, "height": 360, "overlays": [], "texts": []}
CLAIMED = {**NORMAL, "layout": "blk"}
STAMPED = {**NORMAL, "profile": "blocklook"}
UNKNOWN = {**NORMAL, "profile": "no-such-look"}
SENTENCE = "This template needs the {} plugin. Add it in Settings → Plugins, switch it on and restart CardForge."
ctx = {"title": "A Title", "season": 1, "episode": 1}

# ---------------------------------------------------------------- plugin on: nothing is blocked
check("on: a claimed template is not blocked", plugins.card_block(CLAIMED) == "" and plugins.card_block(STAMPED) == "")
check("on: a plain template is not blocked", plugins.card_block(NORMAL) == "")
check("on: the plugin's own drawing is used", render.render(STAMPED, None, ctx)[0].getpixel((3, 3)) == (9, 99, 199))
# a template that names a profile nobody declares needs a plugin that isn't there at all
check("missing: the id stands in for the name", plugins.card_block(UNKNOWN) == SENTENCE.format("no-such-look"), plugins.card_block(UNKNOWN))

# ---------------------------------------------------------------- plugin off
plugins.set_enabled("blockfake", False)
check("off: a template that says it needs the plugin is blocked, with the plugin's name", plugins.card_block(STAMPED) == SENTENCE.format("Block Fake"), plugins.card_block(STAMPED))
check("off: a plain template and an unmarked one are not blocked", plugins.card_block(NORMAL) == "" and plugins.card_block(CLAIMED) == "")
img, warn = render.render(STAMPED, None, ctx)
check("off: the preview draws the normal layout with the warning", img.getpixel((3, 3)) != (9, 99, 199) and SENTENCE.format("Block Fake") in warn, warn)

# the card editor's Save of the template
r = c.put("/api/recipes/Stamped", json={**STAMPED, "name": "Stamped"})
check("off: the card editor's save is refused (409, plain words)", r.status_code == 409 and r.json()["error"] == SENTENCE.format("Block Fake"), r.text)
check("off: nothing was written", not os.path.exists(os.path.join(M.recipe_dir(), "Stamped.json")))
r = c.put("/api/recipes/Plain", json={**NORMAL, "name": "Plain"})
check("off: a plain template still saves", r.status_code == 200, r.text)

# Save cards (save_one): the card is drawn through render_ep, which draws the template's layout
ep = {"code": "S01E01", "season": 1, "episodes": [1], "title": "T", "still": None}
M.save_info = lambda sid: {}
M._still_blocker = lambda e: None
M.render_ep = lambda sid, e, recipe=None, boxes=None, preview=False: render.render(STAMPED, None, ctx)
try:
    M.save_one(1, ep)
    check("off: Save cards is refused", False)
except HTTPException as ex:
    check("off: Save cards is refused (409) with the same words", ex.status_code == 409 and SENTENCE.format("Block Fake") in ex.detail, ex.detail)

# Automatic cards: the episode stops with `needs`, nothing is saved
still = os.path.join(root, "still.jpg")
open(still, "wb").write(b"x")
aep = {**ep, "still": {"path": still, "source": "z"}}
M.season_episodes = lambda sid, season: [aep]
saved = []
M.save_one = lambda *a, **k: saved.append(1)
settings_load = AC.settings.load
AC.settings.load = lambda: {"AUTO_MODE": "ask"}
jobs: dict = {}
try:
    AC._auto_episode(1, {"code": "S01E01", "season": 1, "title": "T", "tba": False}, jobs, "Some Show")
finally:
    AC.settings.load = settings_load
job = jobs.get("1:S01E01") or {}
check("off: Automatic cards stop with `needs` and the same words", job.get("step") == "needs" and job.get("note") == SENTENCE.format("Block Fake"), job)
check("off: Automatic cards saved nothing", saved == [])

# ---------------------------------------------------------------- a plugin that declares card layouts is installed but not running
DOWN_CARDS, DOWN_AUTO = plugins.DOWN_CARDS, plugins.DOWN_AUTO
check("down: the stand-in (off) is listed, the plugin with no card layouts and the shipped ones are not", [d["id"] for d in plugins.down_plugins()] == ["blockfake"], plugins.down_plugins())
check("down: the key stamp names it", plugins.down_stamp() == "down:blockfake")
check("down: a plain card's preview carries the one plain warning", DOWN_CARDS in render.render(NORMAL, None, ctx)[1] and render.render(NORMAL, None, ctx)[1].count(DOWN_CARDS) == 1)
from app import designroutes as D, showroutes as SH  # noqa: E402
M.series = lambda sid: {"title": "Show"}
json.dump({**NORMAL, "name": "Plain"}, open(os.path.join(M.recipe_dir(), "Plain.json"), "w"))
M.save_show_cfg(1, {"episodes": {}, "recipe": "Plain"})
ep = {"code": "S01E01", "season": 1, "episodes": [1], "title": "T", "recipe": None, "crop": {}, "episode_label": None, "season_label": None, "no_text": False,
      "side": None, "still": None}
cfg = M.show_cfg(1)
key_down = SH.card_key(1, {**ep, "recipe": None}, cfg)
plugins.set_enabled("blockfake", True)
key_up = SH.card_key(1, {**ep, "recipe": None}, cfg)
check("running: no stamp, no warning, and the key differs from the one made while it was down", plugins.down_stamp() == "" and plugins.down_plugins() == []
      and DOWN_CARDS not in render.render(NORMAL, None, ctx)[1] and key_up != key_down)
main_, flags_ = M._card_inputs(1, {**ep, "recipe": None}, cfg)
fonts_ = [os.path.getmtime(d) for d in render.FONT_DIRS if os.path.isdir(d)]
check("running: a plain card's key is exactly the one without plugins (byte for byte)", key_up == M._hash(["r20", *main_, fonts_, *flags_]))
plugins.set_enabled("blockfake", False)
check("down again: the key is the down one again", SH.card_key(1, {**ep, "recipe": None}, cfg) == key_down)
os.makedirs(os.path.join(DATA, "recipes"), exist_ok=True)
json.dump({**NORMAL, "name": "KeyT"}, open(os.path.join(M.recipe_dir(), "KeyT.json"), "w"))
kd = D.card_thumb_key("KeyT")[0]
plugins.set_enabled("blockfake", True)
check("template pictures follow the same stamp", D.card_thumb_key("KeyT")[0] != kd)
plugins.set_enabled("blockfake", False)

# Automatic cards in "save" mode: paused for every episode, nothing made or saved, and picked up again once the plugin runs
M.render_ep = lambda sid, e, recipe=None, boxes=None, preview=False: (render.render(NORMAL, None, ctx)[0], [])
saved.clear()
AC.settings.load = lambda: {"AUTO_MODE": "save"}
jobs = {}
try:
    AC._auto_episode(1, {"code": "S01E01", "season": 1, "title": "T", "tba": False}, jobs, "Some Show")
    job = jobs.get("1:S01E01") or {}
    check("down, save mode: Automatic cards stop with `needs` and the one sentence, saving nothing", job.get("step") == "needs" and job.get("note") == DOWN_AUTO and saved == [], job)
    AC._auto_episode(1, {"code": "S01E01", "season": 1, "title": "T", "tba": False}, jobs, "Some Show")
    check("down, still: it stays paused", jobs["1:S01E01"]["step"] == "needs" and saved == [])
    plugins.set_enabled("blockfake", True)
    M.plex_refresh = lambda *a, **k: "ok"
    AC._auto_episode(1, {"code": "S01E01", "season": 1, "title": "T", "tba": False}, jobs, "Some Show")
    check("the plugin runs again: the paused episode goes on and is saved", jobs["1:S01E01"]["step"] == "saved" and saved == [1], jobs["1:S01E01"])
    plugins.set_enabled("blockfake", False)
    # ask mode: built as before, the sentence is in the notification
    AC.settings.load = lambda: {"AUTO_MODE": "ask"}
    sent = []
    AC._auto_notify = lambda j, text: sent.append(text)
    jobs = {}
    saved.clear()
    AC._auto_episode(1, {"code": "S01E01", "season": 1, "title": "T", "tba": False}, jobs, "Some Show")
    check("down, ask mode: the card is built as before and the notification carries the sentence", jobs["1:S01E01"]["step"] == "review" and sent and DOWN_AUTO in sent[0] and saved == [], (jobs, sent))
    plugins.set_enabled("blockfake", True)
    sent.clear()
    jobs = {}
    AC._auto_episode(1, {"code": "S01E01", "season": 1, "title": "T", "tba": False}, jobs, "Some Show")
    check("running, ask mode: the notification is the usual one", jobs["1:S01E01"]["step"] == "review" and sent == ["card built; tap to review and save"], sent)
finally:
    AC.settings.load = settings_load

# ---------------------------------------------------------------- a poster whose design can't be drawn is never saved, uploaded or downloaded
from app import posters as P, postertemplates as PT  # noqa: E402
art = os.path.join(root, "art.png")
Image.new("RGB", (800, 1200), (200, 50, 50)).save(art)
plugins.set_enabled("blockfake", True)


def poster_design(kind):
    if kind is None:
        d = P.default_design(PT.SAMPLE)
        d["art"] = {"path": art, "source": "upload"}
        return d
    os.makedirs(os.path.join(PT.tdir(), "T-" + kind), exist_ok=True)
    json.dump({"name": "T-" + kind, "kind": kind, "overlays": [], "logos": [], "title": None, "label": None, "canvas": None}, open(PT.tpath("T-" + kind), "w"))
    d = P.default_design(PT.SAMPLE)
    d["art"] = {"path": art, "source": "upload"}
    return PT.apply(d, PT.load_template("T-" + kind), PT.SAMPLE)


DESIGN = {}
P.load = lambda key: {"design": DESIGN["d"]}
P.subject = lambda key: {"kind": "movie", "title": "A Movie", "year": 2020, "label": ""}
out_file = os.path.join(root, "out", "poster.jpg")
os.makedirs(os.path.dirname(out_file))
P.target = lambda key, folder=None, create=False: {"reachable": True, "off": False, "exists": False, "path": out_file, "shown": "Out\\poster.jpg", "beside": None, "editable": False}
P.M.mediux_folder_ok = lambda: False
P.settings.mediux_on = lambda: False
uploaded = []


class FakeSrv:
    kind = "plex"

    def upload_poster(self, item, data):
        uploaded.append(1)


P.mediaserver.active = lambda: FakeSrv()
P.mediaserver.server_name = lambda: "Plex"
P._media_item = lambda srv, sub: object()


def poster_try(kind):
    DESIGN["d"] = poster_design(kind)
    if os.path.exists(out_file):
        os.remove(out_file)
    uploaded.clear()
    res = {}
    for what, fn in (("save", lambda: P.api_poster_save("movie-1", {"replace": True})), ("plex", lambda: P.api_poster_plex("movie-1")), ("download", lambda: P.api_poster_download("movie-1"))):
        try:
            fn()
            res[what] = 200
        except HTTPException as ex:
            res[what] = (ex.status_code, ex.detail)
    return res, os.path.exists(out_file), len(uploaded)


r_, wrote, up = poster_try(None)
check("a normal poster saves, uploads and downloads", r_["save"] == 200 and r_["plex"] == 200 and r_["download"] == 200 and wrote and up == 1, r_)
r_, wrote, up = poster_try("goodposter")
check("a plugin's poster that draws saves, uploads and downloads", r_["save"] == 200 and r_["plex"] == 200 and r_["download"] == 200 and wrote and up == 1, r_)
PS = "This poster template needs the {} plugin. Add it in Settings \u2192 Plugins, switch it on and restart CardForge."
plugins.set_enabled("blockfake", False)
r_, wrote, up = poster_try("goodposter")
check("plugin off: save, upload and download are all refused (409, the same sentence); nothing written or uploaded",
      all(r_[k] == (409, PS.format("Block Fake")) for k in ("save", "plex", "download")) and not wrote and up == 0, r_)
plugins.set_enabled("blockfake", True)
r_, wrote, up = poster_try("gonekind")
check("no plugin has the kind: refused the same way, naming the kind", all(r_[k] == (409, PS.format("gonekind")) for k in ("save", "plex", "download")) and not wrote and up == 0, r_)
r_, wrote, up = poster_try("failposter")
check("a plugin whose draw raises: refused (409); nothing written or uploaded", all(isinstance(r_[k], tuple) and r_[k][0] == 409 and "couldn't draw" in r_[k][1] for k in ("save", "plex", "download")) and not wrote and up == 0, r_)
r_, wrote, up = poster_try("sizeposter")
check("a plugin that draws the wrong size: refused (409); nothing written or uploaded", all(isinstance(r_[k], tuple) and r_[k][0] == 409 and "wrong size" in r_[k][1] for k in ("save", "plex", "download")) and not wrote and up == 0, r_)
DESIGN["d"] = poster_design("failposter")
img_, warn_, _ = P.draw(DESIGN["d"])
check("previews still draw (the grey stand-in with its warning)", img_.size == (1000, 1500) and warn_, warn_)

# ---------------------------------------------------------------- Mark templates this plugin draws
from app import pluginroutes  # noqa: E402
plugins.set_enabled("blockfake", True)
folder = M.recipe_dir()


def put(name, t):
    json.dump(t, open(os.path.join(folder, name + ".json"), "w"))


for f in os.listdir(folder):
    os.remove(os.path.join(folder, f))
put("Claimed", {**CLAIMED, "name": "Claimed"})
put("Claimed Two", {**CLAIMED, "name": "Claimed Two"})
put("Other Mark", {**CLAIMED, "name": "Other Mark", "profile": "something-else"})
put("Already", {**STAMPED, "name": "Already"})
put("Plain", {**NORMAL, "name": "Plain"})
M.recipe_dir()  # puts the built-in Default back
before = {f: open(os.path.join(folder, f), "rb").read() for f in os.listdir(folder)}
check("nothing marks by itself: the files are as written", all(json.loads(v).get("profile") is None for f, v in before.items() if f.startswith("Claimed")))
rows = {p["id"]: p for p in c.get("/api/plugins").json()}
check("the plugin's row says it has a card layout", rows["blockfake"]["has_card_layout"] is True)
check("a plugin with no card layout has none", all(not p["has_card_layout"] for p in rows.values() if p["id"] != "blockfake"))
g = c.get("/api/plugins/blockfake/mark-templates")
check("the list names only the unmarked templates the plugin draws", g.status_code == 200 and sorted(g.json()["names"]) == ["Claimed", "Claimed Two"], g.text)
check("listing changed nothing", {f: open(os.path.join(folder, f), "rb").read() for f in os.listdir(folder)} == before)
# the real-login rule (no password is set in this test, so it is 403 with the plain sentence)
r0 = c.post("/api/plugins/blockfake/mark-templates", json={"names": ["Claimed"]})
check("marking needs a real login (403) and changes nothing", r0.status_code == 403 and "needs a password" in r0.json()["error"]
      and {f: open(os.path.join(folder, f), "rb").read() for f in os.listdir(folder)} == before, r0.text)
pluginroutes._real_login = lambda *a, **k: None  # the rule itself is checked just above and in test_auth.py
r = c.post("/api/plugins/blockfake/mark-templates")
check("a POST with no names is refused", r.status_code == 422 or r.status_code == 409 or r.status_code == 400, r.text[:100])
r = c.post("/api/plugins/blockfake/mark-templates", json={"names": ["Claimed", "Other Mark", "Plain", "No Such"]})
j = r.json()
check("only the names sent are marked, and only if still claimed and unmarked", r.status_code == 200 and j["marked"] == 1 and j["names"] == ["Claimed"], r.text)
bdir = os.path.join(DATA, j["backup"])
check("the backup holds the file as it was", os.listdir(os.path.join(bdir, "recipes")) == ["Claimed.json"] and open(os.path.join(bdir, "recipes", "Claimed.json"), "rb").read() == before["Claimed.json"])
now = {f: json.load(open(os.path.join(folder, f))) for f in os.listdir(folder)}
check("Claimed says which profile it needs; Claimed Two (not sent) is untouched", now["Claimed.json"]["profile"] == "blocklook" and open(os.path.join(folder, "Claimed Two.json"), "rb").read() == before["Claimed Two.json"])
check("the others are byte for byte as they were", all(open(os.path.join(folder, f), "rb").read() == before[f] for f in ("Other Mark.json", "Already.json", "Plain.json", "Claimed Two.json")))
check("the rest of a marked template is unchanged", {k: v for k, v in now["Claimed.json"].items() if k != "profile"} == {**CLAIMED, "name": "Claimed"})
# the same second, again: a new backup folder, the first one is never reused or overwritten
plugins.time.strftime = lambda fmt, t=None: "20261202-000000"
os.makedirs(os.path.join(DATA, "backups", "marked-blockfake-20261202-000000", "recipes"), exist_ok=True)
open(os.path.join(DATA, "backups", "marked-blockfake-20261202-000000", "recipes", "keep.json"), "w").write("keep")
r2 = c.post("/api/plugins/blockfake/mark-templates", json={"names": ["Claimed Two"]})
j2 = r2.json()
check("a backup folder that already exists is never reused (next free suffix); what is in it is kept", r2.status_code == 200 and j2["backup"] == "backups/marked-blockfake-20261202-000000-1"
      and open(os.path.join(DATA, "backups", "marked-blockfake-20261202-000000", "recipes", "keep.json")).read() == "keep", r2.text)
r2b = c.post("/api/plugins/blockfake/mark-templates", json={"names": ["Claimed", "Claimed Two"]})
check("marking again marks nothing and makes no backup", r2b.json() == {"marked": 0, "names": [], "backup": None}, r2b.text)
calls = []
orig_bs = M.templatestore.backup_soon
M.templatestore.backup_soon = lambda k, n: calls.append((k is M.CARDS, n))
put("Third", {**CLAIMED, "name": "Third"})
c.post("/api/plugins/blockfake/mark-templates", json={"names": ["Third"]})
M.templatestore.backup_soon = orig_bs
check("each changed template asks for its Backup copy to be refreshed, like a save in the card editor", calls == [(True, "Third")], calls)
plugins.set_enabled("blockfake", False)
put("Late", {**CLAIMED, "name": "Late"})
r3 = c.post("/api/plugins/blockfake/mark-templates", json={"names": ["Late"]})
check("a plugin that is off is refused (409) and nothing is changed", r3.status_code == 409 and "profile" not in json.load(open(os.path.join(folder, "Late.json"))), r3.text)
r4 = c.post("/api/plugins/nope/mark-templates", json={"names": []})
check("an unknown plugin is 404", r4.status_code == 404)
r5 = TestClient(M.app).post("/api/plugins/blockfake/mark-templates", json={"names": []})
check("without the X-CardForge mark it is refused", r5.status_code == 403, r5.text)

if fails:
    print(len(fails), "failed:", "; ".join(fails))
    sys.exit(1)
print("plugin block: all passed")
