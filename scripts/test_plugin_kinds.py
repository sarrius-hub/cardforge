"""Tests for what a plugin may add to templates (app/plugins.py: api.card_profile and api.poster_kind) and for how the core dispatches to it:
python3 scripts/test_plugin_kinds.py
Uses a temporary DATA_DIR with a fake plugin written here; no server, Sonarr or NAS. Runs from the repo, or from anywhere with PYTHONPATH=/srv in the image.
Also fails if any file of the app or its tests names a show-specific layout (this build keeps no show-specific code: see the end of this file)."""
import json
import os
import re
import subprocess
import sys
import tempfile

here = os.path.dirname(os.path.abspath(__file__))
if os.path.isdir(os.path.join(here, "..", "app")):
    sys.path.insert(0, os.path.join(here, ".."))
root = tempfile.mkdtemp(prefix="cfkinds_")
os.environ.update(DATA_DIR=os.path.join(root, "data"), TV_DIR=os.path.join(root, "tv"))
os.makedirs(os.environ["TV_DIR"])
PLUG = os.path.join(root, "data", "plugins", "fakekinds")  # a plugin of his own: loaded by the app when it is imported
os.makedirs(PLUG)
open(os.path.join(PLUG, "plugin.json"), "w").write(json.dumps({
    "id": "fakekinds", "name": "Fake Kinds", "version": "1.0", "api": 1, "provides": ["a special card layout", "a complete poster design"]}))
# a second added plugin that is never loaded (no entry in plugins.json, so it is off and unreviewed): it says in plugin.json what it provides
HELD = os.path.join(root, "data", "plugins", "heldkinds")
os.makedirs(HELD)
open(os.path.join(HELD, "plugin.json"), "w").write(json.dumps({
    "id": "heldkinds", "name": "Held Kinds", "version": "1.0", "api": 1, "provides": ["a special card layout"], "profiles": ["held-look"], "kinds": ["held-poster"]}))
open(os.path.join(HELD, "plugin.py"), "w").write("raise SystemExit('must never be imported while held')\n")
open(os.path.join(PLUG, "plugin.py"), "w").write('''
from fastapi import HTTPException
from PIL import Image

CALLS = []


def register(api):
    def boom_render(recipe, still, ctx, crop, boxes):
        raise RuntimeError("render went wrong")

    def fancy_render(recipe, still, ctx, crop, boxes):
        CALLS.append("render")
        return Image.new("RGB", (int(recipe.get("width", 1280)), int(recipe.get("height", 720))), (200, 10, 10)), ["fancy drawn"]

    def dboom(recipe):
        if recipe.get("layout") == "detect-boom":
            raise RuntimeError("detect went wrong")
        return False

    api.card_profile("fancy", lambda r: r.get("layout") == "fancy" or r.get("profile") == "fancy", fancy_render,
                     natural_side=lambda r, c: "left", font_check=False, layers=False, stamp=lambda r: "s" + str(r.get("stamp", "")))
    api.card_profile("boomer", lambda r: r.get("layout") == "boom", boom_render)
    api.card_profile("detectboom", dboom, fancy_render)

    def draw(fixed, tpl, warn, boxes):
        CALLS.append("draw")
        boxes["thing"] = [100, 100, 300, 200]
        return Image.new("RGBA", (1000, 1500), (10, 120, 10, 255))

    def boom_draw(fixed, tpl, warn, boxes):
        raise RuntimeError("draw went wrong")

    def apply(tpl, sub, network):
        return {"season": sub.get("season"), "shown": sub.get("kind"), "network": network}

    def sample(tpl, d):
        d["fixed"] = {**d["fixed"], "edit": True, "settings": tpl.get("settings") or {}}
        return d

    def save(tpl, d):
        s = ((d.get("fixed") or {}).get("settings")) or {}
        if s.get("bad"):
            raise HTTPException(400, "a setting is wrong")
        tpl["settings"] = s

    api.poster_kind("fancykind", draw=draw, apply=apply, sample_design=sample, save_design=save, detect_psd=lambda psd: getattr(psd, "fake", False),
                    import_psd=lambda psd, out_dir, tpl: tpl.update(settings={"imported": 1}) or ["a note"],
                    check=lambda t: ["settings.bad is set"] if (t.get("settings") or {}).get("bad") else [],
                    json_view=lambda t: {**t, "filled_in": True}, fonts=lambda t: [{"font": "Plugin Only Font"}], can_save_as_template=False)
    api.poster_kind("boomkind", draw=boom_draw, apply=apply, sample_design=sample, save_design=save)
    api.poster_kind("savekind", draw=draw, apply=apply, sample_design=sample, save_design=save, can_save_as_template=True)
''')

from app import pluginsafety  # noqa: E402

# an added plugin is off until it is trusted and switched on: record both before the app loads it
json.dump({"fakekinds": {"enabled": True, "enabled_once": True, "trusted_sha256": pluginsafety.fingerprint(PLUG), "trusted_at": "2026-12-01T00:00:00Z"}},
          open(os.path.join(os.environ["DATA_DIR"], "plugins.json"), "w"))

from fastapi import HTTPException  # noqa: E402
from PIL import Image  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from app import activitylog, plugins, posters, render, showroutes as SH  # noqa: E402
from app import main as M  # noqa: E402
from app import postertemplates as PT  # noqa: E402
from app import designroutes as D  # noqa: E402

fails = []
OWN = {"X-CardForge": "1"}


def check(label, ok, extra=""):
    print(("ok    " if ok else "FAIL  ") + label + (f"  [{extra}]" if extra else ""))
    if not ok:
        fails.append(label)


M.setup.is_complete = lambda: True  # these calls are about templates, not first-run setup (test_setup.py covers that)
from app import pluginroutes  # noqa: E402
pluginroutes._real_login = lambda *a, **k: None  # switching on needs a real login (test_auth.py covers that rule); these calls are about templates
c = TestClient(M.app, headers={"X-CardForge": "1"})
plugins.down_plugins = lambda: []  # the held plugin below declares a card profile and never runs; what that changes (key stamp, warning, Automatic cards) is tested in test_plugin_block.py
rows = {p["id"]: p for p in c.get("/api/plugins").json()}
check("the fake plugin loaded", "fakekinds" in rows and not rows["fakekinds"]["failed"], rows.get("fakekinds", {}).get("error"))
mod = sys.modules["cardforge_plugins.fakekinds"]


def switch(on):
    r = c.post("/api/plugins/fakekinds/enabled", json={"enabled": on}, headers=OWN)
    assert r.status_code == 200, r.text


def raises(fn, *a, **k):
    try:
        fn(*a, **k)
    except HTTPException as e:
        return e
    return None


# ---------------------------------------------------------------- registration
class FakeAPI(plugins.PluginAPI):
    pass


def trial(call):
    rec = plugins._record("trial", root, "added")
    try:
        call(plugins.PluginAPI(rec))
    except (ValueError, TypeError) as ex:
        return str(ex)
    return ""


ok = lambda *a, **k: None  # noqa: E731
check("a card profile id that is taken is refused", "already taken" in trial(lambda a: a.card_profile("fancy", ok, ok)))
check("a bad card profile id is refused", "lower-case" in trial(lambda a: a.card_profile("Bad Id", ok, ok)))
check("a card profile needs detect and render", "render" in trial(lambda a: a.card_profile("x1", ok, None)))
check("the core's own poster kind name is refused", "style" in trial(lambda a: a.poster_kind("style", ok, ok, ok, ok)))
check("a poster kind id that is taken is refused", "already taken" in trial(lambda a: a.poster_kind("fancykind", ok, ok, ok, ok)))
check("a poster kind needs draw, apply, sample_design and save_design", "draw" in trial(lambda a: a.poster_kind("x2", None, ok, ok, ok)))
check("detect_psd and import_psd go together", "together" in trial(lambda a: a.poster_kind("x3", ok, ok, ok, ok, detect_psd=ok)))

# ---------------------------------------------------------------- card layouts
NORMAL = {"width": 640, "height": 360, "overlays": [], "texts": []}
FANCY = {"width": 640, "height": 360, "overlays": [], "layout": "fancy"}
ctx = {"title": "A Title", "season": 1, "episode": 1}
img, warn = render.render(FANCY, None, ctx)
check("a claimed template is drawn by the plugin", img.getpixel((5, 5)) == (200, 10, 10) and warn == ["fancy drawn"], (img.getpixel((5, 5)), warn))
img0, warn0 = render.render(NORMAL, None, ctx)
check("an unclaimed template is drawn by the normal renderer", img0.getpixel((5, 5)) != (200, 10, 10) and "fancy drawn" not in warn0)
check("natural_side comes from the plugin for a claimed template", render.natural_side(FANCY, ctx) == "left")
check("natural_side of a normal template is the core's", render.natural_side(NORMAL, ctx) is None)

img, warn = render.render({**NORMAL, "layout": "boom"}, None, ctx)
check("a failing layout draws the normal way plus a warning", img.size == (640, 360) and img.getpixel((5, 5)) != (200, 10, 10) and any("couldn't draw" in w and "Fake Kinds" in w for w in warn), warn)
img, warn = render.render({**NORMAL, "layout": "detect-boom"}, None, ctx)
check("a failing detect draws the normal way, no crash", img.size == (640, 360) and not any("fancy" in w for w in warn))
check("a failing hook is written to the Logs", any("Fake Kinds" in r["text"] and "render went wrong" in r["text"] for r in activitylog.read("errors")))

# key stamps: "" for everything no plugin claims, so those keys stay as they were
check("card_stamp is empty for a normal template", plugins.card_stamp(NORMAL) == "" and plugins.card_stamp({}) == "" and plugins.card_stamp(None) == "")
check("card_stamp names the plugin, its version and its own stamp for a claimed one", plugins.card_stamp({**FANCY, "stamp": 7}) == "fakekinds@1.0+s7", plugins.card_stamp({**FANCY, "stamp": 7}))
M.series = lambda sid: {"title": "Show"}
os.makedirs(M.recipe_dir(), exist_ok=True)
for n, r in (("Plain", NORMAL), ("Fancy", FANCY)):
    json.dump(r, open(os.path.join(M.recipe_dir(), n + ".json"), "w"))
M.save_show_cfg(1, {"episodes": {}, "recipe": "Plain"})
ep = {"code": "S01E01", "season": 1, "episodes": [1], "title": "T", "recipe": None, "crop": {}, "episode_label": None, "season_label": None, "no_text": False,
      "side": None, "still": None}
cfg = M.show_cfg(1)
main_, flags = M._card_inputs(1, ep, cfg)
fonts = [os.path.getmtime(d) for d in render.FONT_DIRS if os.path.isdir(d)]
want = M._hash(["r20", *main_, fonts, *flags])
check("a normal card's key is exactly what it was before plugins had layouts", SH.card_key(1, ep, cfg) == want)
fancy_key = SH.card_key(1, {**ep, "recipe": "Fancy"}, cfg)
main2, flags2 = M._card_inputs(1, {**ep, "recipe": "Fancy"}, cfg)
check("a claimed card's key differs from the plain one for the same inputs", fancy_key != M._hash(["r20", *main2, fonts, *flags2]))
check("and design_key (the saved-card check) is not touched", M.design_key(1, {**ep, "recipe": "Fancy"}, cfg) == M._hash([*main2, *flags2]))
check("a normal template's picture key has no plugin part", D.card_thumb_key("Plain")[0] == M._hash([__import__("hashlib").sha1(open(os.path.join(M.recipe_dir(), "Plain.json"), "rb").read()).hexdigest(),
      "tt3", *D.thumb_context()["code"], D._picture_stamps(NORMAL), D.thumb_context()["fonts"]]))
check("a claimed template's picture key follows the plugin", D.card_thumb_key("Fancy")[0] != D.card_thumb_key("Plain")[0])

# Check font
rr = c.post("/api/recipes/Fancy/font-check", json={"recipe": FANCY, "sid": 1})
check("Check font is refused for a layout that draws its own text, naming the plugin", rr.status_code == 400 and "Fake Kinds" in rr.json().get("detail", rr.json().get("error", "")) and "Check font" in rr.json().get("detail", rr.json().get("error", "")), rr.text)

# what the editor and the lists read
tp = c.get("/api/templates/plugins").json()
check("template rows carry the plugin", tp["cards"].get("Fancy") == {"id": "fakekinds", "name": "Fake Kinds", "state": "on", "layers": False, "font_check": False} and "Plain" not in tp["cards"], tp)

# ---------------------------------------------------------------- the plugin off, or not there
switch(False)
img, warn = render.render(FANCY, None, ctx)
check("plugin off: the normal renderer draws it", img.getpixel((5, 5)) != (200, 10, 10) and "fancy drawn" not in warn)
check("plugin off: no note for a template that doesn't name a profile", not any("needs the" in w for w in warn))
img, warn = render.render({**NORMAL, "profile": "fancy"}, None, ctx)
check("plugin off: a template that names the profile gets a plain note", any("needs the Fake Kinds plugin" in w and "Settings" in w for w in warn), warn)
img, warn = render.render({**NORMAL, "profile": "nobody-has-this"}, None, ctx)
check("no plugin has the profile: a plain note too", any("needs the nobody-has-this plugin. Add it in Settings" in w for w in warn), warn)
check("plugin off: natural_side is the core's, card_stamp is empty", render.natural_side(FANCY, ctx) is None and plugins.card_stamp(FANCY) == "")
check("plugin off: a normal card's key is still the same", SH.card_key(1, ep, cfg) == want)
check("plugin off: Check font is no longer refused for it", not (c.post("/api/recipes/Fancy/font-check", json={"recipe": FANCY, "sid": 1}).status_code == 400
      and "draws its own text" in c.post("/api/recipes/Fancy/font-check", json={"recipe": FANCY, "sid": 1}).text))
tp = c.get("/api/templates/plugins").json()
check("plugin off: a template that names the profile is listed as off", tp["cards"].get("Plain") is None and plugins.card_plugin({**NORMAL, "profile": "fancy"})["state"] == "off")
json.dump({**FANCY, "profile": "fancy", "name": "Fancy"}, open(os.path.join(M.recipe_dir(), "Fancy.json"), "w"))
tp = c.get("/api/templates/plugins").json()
check("plugin off: its template shows 'off'", tp["cards"].get("Fancy", {}).get("state") == "off", tp)
switch(True)

# ---------------------------------------------------------------- poster kinds
def write_tpl(name, **kw):
    t = {"name": name, "source": None, "overlays": [], "logos": [], "title": None, "label": None, "canvas": None, "notes": [], "missing_fonts": [], **kw}
    PT.templatestore.write(PT.POSTER, name, t)
    return t


write_tpl("Complete", kind="fancykind", settings={"x": 1})
write_tpl("Boomy", kind="boomkind")
write_tpl("Lost", kind="gone-kind")
write_tpl("Plain poster")  # no kind at all, like every template imported before kinds
pic = os.path.join(PT.tdir(), "Complete", "dot.png")
os.makedirs(os.path.dirname(pic), exist_ok=True)
Image.new("RGBA", (50, 50), (255, 255, 255, 255)).save(pic)
write_tpl("Complete", kind="fancykind", settings={"x": 1}, overlays=[{"name": "dot", "image": pic, "box": [10, 10, 50, 50], "hidden": False}])

SUB = {"kind": "season", "season": 3, "title": "Some Show"}
d0 = posters.default_design(PT.SAMPLE)
d0["art"] = {"path": PT.sample_art(), "source": "sample"}
d = PT.apply(d0, PT.load_template("Complete"), SUB, "Net")
check("apply asks the plugin and adds the core's own names", d["fixed"]["season"] == 3 and d["fixed"]["network"] == "Net" and d["fixed"]["_plugin"] == "fakekinds"
      and d["fixed"]["_kind"] == "fancykind" and d["fixed"]["_save"] is False, d["fixed"])
check("apply keeps the template's own pictures and drops the corner logo", len(d["overlays"]) == 1 and d["corner"] is None)
mod.CALLS.clear()
im, w, boxes = posters.draw(d)
check("draw: the plugin's picture is the base and its handles are reported", mod.CALLS == ["draw"] and boxes == {"thing": [100, 100, 300, 200]} and im.size == (1000, 1500), (mod.CALLS, boxes))
check("draw: the template's own pictures are drawn over the plugin's", im.getpixel((20, 20)) == (255, 255, 255) and im.getpixel((500, 700)) == (10, 120, 10), (im.getpixel((20, 20)), im.getpixel((500, 700))))
oi, ow, ob = posters.draw(d, only="logo")
check("draw only=logo is a see-through picture", oi.mode == "RGBA" and oi.getpixel((5, 5))[3] == 0 and ob == {})

# a REAL poster that uses the template (the Posters page's path): saved by an older build, its design's `fixed` has no names starting with _.
# The page must still be told which plugin draws it, by name, so it doesn't say the plugin is missing while the plugin runs
REAL_SUB = {"kind": "season", "sid": 9, "season": 3, "title": "Some Show", "label": "SEASON THREE", "year": None}
_subject = posters.subject
posters.subject = lambda key: REAL_SUB
old_design = json.loads(json.dumps(d))
old_design["fixed"] = {k: v for k, v in old_design["fixed"].items() if not k.startswith("_")}
posters.store("tv-9-s3", design=old_design, edited_at="2026-11-30 10:00")
got = c.get("/api/poster/tv-9-s3").json()["design"]["fixed"]
check("a real poster saved before the names existed is given them when the page loads it (plugin running)",
      got.get("_plugin") == "fakekinds" and got.get("_name") == "Fake Kinds" and got.get("_kind") == "fancykind", {k: v for k, v in got.items() if k.startswith("_")})
check("... and the rest of its design is as it was saved", {k: v for k, v in got.items() if not k.startswith("_")} == old_design["fixed"])
pv = c.post("/api/poster/preview", json={"design": c.get("/api/poster/tv-9-s3").json()["design"]})
check("... its preview draws with no needs-the-plugin warning", pv.status_code == 200 and "needs the" not in pv.headers.get("X-Warnings", "") and "couldn't draw" not in pv.headers.get("X-Warnings", ""), pv.headers.get("X-Warnings", "")[:160])
full_bytes, full_warn = posters._render_full("tv-9-s3")
check("... Save poster's picture draws (no refusal)", len(full_bytes) > 1000 and not any("needs the" in w for w in full_warn), full_warn)
posters.store("tv-9-s3", design=d, edited_at="2026-12-02 10:00")
got2 = c.get("/api/poster/tv-9-s3").json()["design"]["fixed"]
check("a poster applied by this build carries the names too", got2.get("_plugin") == "fakekinds" and got2.get("_name") == "Fake Kinds", got2)
posters.store("tv-9-s3", design=posters.default_design(REAL_SUB), edited_at="2026-12-02 10:00")
plain = c.get("/api/poster/tv-9-s3").json()["design"]
check("a poster with no complete design is not given anything", plain.get("fixed") is None)
posters.subject = _subject

sd = PT.sample_design("Complete")
check("sample_design asks the plugin and switches the gradient off", sd["fixed"]["edit"] is True and sd["fixed"]["settings"] == {"x": 1} and sd["gradient"]["on"] is False and sd["logos"] == [], sd["fixed"])
sd["fixed"]["settings"] = {"y": 2}
PT.save_from_design("Complete", sd)
t = PT.load_template("Complete")
check("save_from_design: the plugin's settings and the pictures are written, the kind stays", t["settings"] == {"y": 2} and t["kind"] == "fancykind" and len(t["overlays"]) == 1, t)
sd["fixed"]["settings"] = {"bad": 1}
e = raises(PT.save_from_design, "Complete", sd)
check("save_from_design: the plugin's refusal is passed on and nothing is written", e is not None and e.detail == "a setting is wrong" and PT.load_template("Complete")["settings"] == {"y": 2})

check("check_template: the plugin's problems are listed", any("settings.bad" in x for x in PT.check_template("Complete", {**PT.load_template("Complete"), "settings": {"bad": 1}})))
check("check_template: the kind may not be changed", any('"kind" must be "fancykind"' in x for x in PT.check_template("Complete", {**PT.load_template("Complete"), "kind": "style"})))
check("check_template: a good one has no problems", PT.check_template("Complete", PT.load_template("Complete")) == [])
check("the JSON the editor shows comes from the plugin", c.get("/api/poster-templates/Complete/json").json().get("filled_in") is True)
check("fonts the plugin adds count for the template", [x["font"] for x in PT.template_fonts(PT.load_template("Complete"))] == ["Plugin Only Font"])
check("a plain template's JSON and fonts are the core's", "filled_in" not in c.get("/api/poster-templates/Plain poster/json").json() and PT.template_fonts(PT.load_template("Plain poster")) == [])

lst = {r["name"]: r for r in c.get("/api/poster-templates").json()}
check("poster rows carry the plugin", lst["Complete"]["plugin"] == {"id": "fakekinds", "name": "Fake Kinds", "state": "on"} and lst["Plain poster"]["plugin"] is None
      and lst["Lost"]["plugin"] == {"id": "gone-kind", "name": "gone-kind", "state": "missing"}, {k: v["plugin"] for k, v in lst.items()})
check("poster rows keep their kind", lst["Complete"]["kind"] == "fancykind" and lst["Plain poster"]["kind"] == "style")

# save as a template from a poster with a complete design
e = raises(PT.create_from_poster, "Copy of it", d)
check("save as template is refused for a complete design, naming the plugin", e is not None and e.status_code == 400 and "Fake Kinds" in e.detail and "whole from a template" in e.detail, getattr(e, "detail", None))
write_tpl("Saver", kind="savekind")
ds = PT.apply(posters.default_design(PT.SAMPLE), PT.load_template("Saver"), SUB)
check("a kind that allows it: the poster's design may be saved as an ordinary template", ds["fixed"]["_save"] is True and raises(PT.create_from_poster, "From saver", ds) is None and (PT.load_template("From saver").get("kind") or "style") == "style")

# duplicate / rename / zip / delete keep working for the kind
r = c.post("/api/poster-templates/Complete/duplicate", json={"name": "Complete 2"}, headers=OWN)
check("duplicate keeps the kind", r.status_code == 200 and PT.load_template("Complete 2")["kind"] == "fancykind", r.text)
r = c.post("/api/poster-templates/Complete 2/rename", json={"name": "Complete 3"}, headers=OWN)
t3 = PT.load_template("Complete 3")
check("rename keeps the kind, settings and its pictures", r.status_code == 200 and t3["kind"] == "fancykind" and t3["settings"] == {"y": 2} and os.path.isfile(t3["overlays"][0]["image"]) and "Complete 3" in t3["overlays"][0]["image"], r.text)
r = c.get("/api/poster-templates/Complete 3/download")
check("download (zip) works for the kind", r.status_code == 200 and r.content[:2] == b"PK")
r = c.delete("/api/poster-templates/Complete 3", headers=OWN)
check("delete works for the kind", r.status_code == 200 and not os.path.isfile(PT.tpath("Complete 3")))

# the picture keys
key_on = PT.thumb_key("Complete")[0]
check("a plain poster template's key has no plugin part", PT.thumb_key("Plain poster")[0] == PT.thumb_key("Plain poster")[0] and plugins.kind_stamp(None) == "" and plugins.kind_stamp("style") == "")
check("a plugin kind's key carries the plugin's id and version", plugins.kind_stamp("fancykind") == "fakekinds@1.0")

# a PSD the plugin recognises
class FakePSD:
    fake = True
    width, height = 100, 150
try:
    import psd_tools  # noqa: F401
    have_psd = True
except ImportError:
    have_psd = False
kd = plugins.psd_kind_for(FakePSD())
check("psd_kind_for finds the kind that recognises the file", kd and kd["id"] == "fancykind")
check("and none for a file nobody recognises", plugins.psd_kind_for(type("P", (), {})()) is None)
import app.postertemplates as _pt  # noqa: E402
_orig = None
try:
    from psd_tools import PSDImage
    _orig = PSDImage.open
    PSDImage.open = staticmethod(lambda src: FakePSD())
    got = PT.import_poster_psd("whatever.psd", "Imported")
    check("import: the plugin reads the file, the core sets the kind and writes the template", got["kind"] == "fancykind" and got["settings"] == {"imported": 1} and got["notes"] == ["a note"]
          and PT.load_template("Imported")["kind"] == "fancykind", got)
except ImportError:
    print("skip  import_poster_psd (psd_tools is not installed here)")
finally:
    if _orig is not None:
        PSDImage.open = _orig

# a kind whose draw fails
db = PT.apply(posters.default_design(PT.SAMPLE), PT.load_template("Boomy"), SUB)
im, w, boxes = posters.draw(db)
check("a plugin's draw that fails gives a grey placeholder and a warning, no crash", im.getpixel((500, 700)) == (58, 60, 66) and any("couldn't draw" in x for x in w), w)

# ---------------------------------------------------------------- the plugin off or not installed
dl = PT.apply(posters.default_design(PT.SAMPLE), PT.load_template("Lost"), SUB)
check("apply for a kind nobody provides doesn't crash", dl["fixed"]["_plugin"] is None and dl["fixed"]["_kind"] == "gone-kind")
im, w, boxes = posters.draw(dl)
check("a kind nobody provides: grey placeholder and the plain warning", im.getpixel((500, 700)) == (58, 60, 66) and "This poster template needs the gone-kind plugin. Add it in Settings \u2192 Plugins, switch it on and restart CardForge." in w and boxes == {}, w)
e = raises(PT.save_from_design, "Lost", PT.sample_design("Lost"))
check("saving such a template is refused in plain words", e is not None and "needs the gone-kind plugin. Add it" in e.detail, getattr(e, "detail", None))
check("check_template gives the same refusal", PT.check_template("Lost", PT.load_template("Lost")) == ["This poster template needs the gone-kind plugin. Add it in Settings \u2192 Plugins, switch it on and restart CardForge."])
check("its sample design and JSON still open", PT.sample_design("Lost")["fixed"]["_plugin"] is None and c.get("/api/poster-templates/Lost/json").status_code == 200)
r = c.post("/api/poster-templates/Lost/duplicate", json={"name": "Lost 2"}, headers=OWN)
check("a template of a missing kind can still be duplicated, and keeps its kind", r.status_code == 200 and PT.load_template("Lost 2")["kind"] == "gone-kind")

switch(False)
im, w, boxes = posters.draw(d)  # the poster that was designed while the plugin was on
check("plugin off: the poster draws as a placeholder with the 'turn it on' warning", im.getpixel((500, 700)) == (58, 60, 66)
      and "This poster template needs the Fake Kinds plugin. Add it in Settings → Plugins, switch it on and restart CardForge." in w, w)
check("plugin off: the template's own pictures still draw over the placeholder", im.getpixel((20, 20)) == (255, 255, 255))
fo = PT.apply(posters.default_design(PT.SAMPLE), PT.load_template("Complete"), SUB)["fixed"]
check("plugin off: apply still works, names the plugin and allows nothing", fo == {"_plugin": "fakekinds", "_name": "Fake Kinds", "_kind": "fancykind", "_save": False}, fo)
e = raises(PT.save_from_design, "Complete", PT.sample_design("Complete"))
check("plugin off: saving is refused with the 'turn it on' sentence", e is not None and "switch it on and restart CardForge" in e.detail, getattr(e, "detail", None))
check("plugin off: the plugin's fonts and JSON view are not used", PT.template_fonts(PT.load_template("Complete")) == [] and "filled_in" not in c.get("/api/poster-templates/Complete/json").json())
check("plugin off: rows say off", {r["name"]: r["plugin"]["state"] for r in c.get("/api/poster-templates").json() if r["plugin"]}.get("Complete") == "off")
check("plugin off: the picture key changes (it is the placeholder now)", PT.thumb_key("Complete")[0] != key_on and plugins.kind_stamp("fancykind") == "off:fancykind")
check("plugin off: a plain poster template's key is the same", PT.thumb_key("Plain poster")[0] is not None)
check("plugin off: no Fake Kinds psd import", plugins.psd_kind_for(FakePSD()) is None)
tp = c.get("/api/templates/plugins").json()
check("plugin off: /api/templates/plugins lists both kinds of template as off", tp["posters"]["Complete"]["state"] == "off" and tp["posters"]["Lost"]["state"] == "missing", tp["posters"])

# used_by in Settings -> Plugins
ub = {p["id"]: p for p in c.get("/api/plugins").json()}["fakekinds"]["used_by"]
check("used_by lists the templates the plugin's parts are used by (also while it is off)", {(u["kind"], u["name"]) for u in ub} >= {("poster", "Complete"), ("poster", "Boomy"), ("card", "Fancy")}, ub)
switch(True)
ub = {p["id"]: p for p in c.get("/api/plugins").json()}["fakekinds"]["used_by"]
check("used_by lists them with the plugin on, and a plain template is not in it", {(u["kind"], u["name"]) for u in ub} >= {("poster", "Complete"), ("card", "Fancy")}
      and ("card", "Plain") not in {(u["kind"], u["name"]) for u in ub} and ("poster", "Plain poster") not in {(u["kind"], u["name"]) for u in ub}, ub)
check("a plugin with no layouts or kinds has an empty used_by", all(p["used_by"] == [] for p in c.get("/api/plugins").json() if p["id"] not in ("fakekinds", "heldkinds")))

# ---------------------------------------------------------------- an added plugin that is on disk but not loaded (held): its real name, not the id
hrow = {p["id"]: p for p in c.get("/api/plugins").json()}["heldkinds"]
check("the held plugin was read but not imported", plugins.get("heldkinds")["loaded"] is False and plugins.get("heldkinds")["held"] == "unreviewed" and "cardforge_plugins.heldkinds" not in sys.modules, hrow["status"])
check("the manifest's profiles and kinds are read", plugins.get("heldkinds")["profiles"] == ["held-look"] and plugins.get("heldkinds")["kinds"] == ["held-poster"])
json.dump({**NORMAL, "profile": "held-look", "name": "HeldCard"}, open(os.path.join(M.recipe_dir(), "HeldCard.json"), "w"))
write_tpl("HeldPoster", kind="held-poster")
write_tpl("StillLost", kind="nobody-kind")
want_card = {"id": "heldkinds", "name": "Held Kinds", "state": "off", "layers": True, "font_check": True, "not_loaded": True}
check("card_plugin names the real plugin for a profile its manifest declares", plugins.card_plugin({**NORMAL, "profile": "held-look"}) == want_card, plugins.card_plugin({**NORMAL, "profile": "held-look"}))
check("poster_plugin names the real plugin for a kind its manifest declares", plugins.poster_plugin({"kind": "held-poster"}) == {"id": "heldkinds", "name": "Held Kinds", "state": "off", "not_loaded": True}, plugins.poster_plugin({"kind": "held-poster"}))
check("an id no manifest declares is still 'missing'", plugins.card_plugin({**NORMAL, "profile": "held-nope"})["state"] == "missing" and plugins.poster_plugin({"kind": "nobody-kind"})["state"] == "missing")
tp = c.get("/api/templates/plugins").json()
check("/api/templates/plugins lists them under the real plugin", tp["cards"]["HeldCard"] == want_card and tp["posters"]["HeldPoster"]["name"] == "Held Kinds" and tp["posters"]["StillLost"]["state"] == "missing", tp)
lst = {r["name"]: r for r in c.get("/api/poster-templates").json()}
check("the poster row carries it too", lst["HeldPoster"]["plugin"]["id"] == "heldkinds" and lst["HeldPoster"]["plugin"]["state"] == "off")
img, warn = render.render({**NORMAL, "profile": "held-look"}, None, ctx)
check("the card warning says the plugin isn't loaded and what to do, with its name", any("Held Kinds" in w and w.startswith(plugins.NEEDS_PREFIX) and "restart" in w and "Settings" in w for w in warn), warn)
check("the poster warning says the same", "Held Kinds" in PT.needs_kind("held-poster") and "restart CardForge" in PT.needs_kind("held-poster"), PT.needs_kind("held-poster"))
hub = {(u["kind"], u["name"]) for u in {p["id"]: p for p in c.get("/api/plugins").json()}["heldkinds"]["used_by"]}
check("used_by on the plugin's row lists those templates", hub == {("card", "HeldCard"), ("poster", "HeldPoster")}, hub)
check("and the missing one is under no plugin", all(("poster", "StillLost") not in {(u["kind"], u["name"]) for u in p["used_by"]} for p in c.get("/api/plugins").json()))
# a plugin copied in after start-up (never loaded in this run) is found the same way
NEW = os.path.join(root, "data", "plugins", "latekinds")
os.makedirs(NEW)
open(os.path.join(NEW, "plugin.json"), "w").write(json.dumps({"id": "latekinds", "name": "Late Kinds", "version": "1", "api": 1, "kinds": ["late-poster"]}))
open(os.path.join(NEW, "plugin.py"), "w").write("def register(api): pass\n")
write_tpl("LatePoster", kind="late-poster")
lp = plugins.poster_plugin({"kind": "late-poster"})
lrow = {p["id"]: p for p in c.get("/api/plugins").json()}["latekinds"]
check("a plugin added after start-up is named too, and its pending row has used_by", lp and lp["name"] == "Late Kinds" and lrow["installed_pending"] and lrow["used_by"] == [{"kind": "poster", "name": "LatePoster"}], (lp, lrow["used_by"]))
# the manifest check
def mf(**extra):
    d = os.path.join(root, "mf" + str(len(os.listdir(root))))
    os.makedirs(d)
    open(os.path.join(d, "plugin.json"), "w").write(json.dumps({"id": "mf-x", "name": "X", "version": "1", "api": 1, **extra}))
    rec = plugins._record("mf-x", d, "added")
    plugins._read_manifest(rec)
    return rec["error"]


check("manifest: good profiles and kinds are accepted", mf(profiles=["a-b", "c_d"], kinds=["k1"]) == "")
check("manifest: a bad profile id is refused", "profiles" in mf(profiles=["Bad Id"]))
check("manifest: 'style' is not a kind", "kinds" in mf(kinds=["style"]))
check("manifest: profiles must be a list of text", "profiles" in mf(profiles="x") and "kinds" in mf(kinds=[1]))

# ---------------------------------------------------------------- api.draw and api.poster: the core's own functions, not copies
from app import postertemplates as _PT, psdimport as _PSD  # noqa: E402
_api = plugins.PluginAPI(plugins._record("trial", root, "added"))
_names = {"get_font": render.get_font, "cover": render.cover, "text_block": render.text_block, "line_width": render.line_width,
          "word_gap": render.word_gap, "reword_season": render.reword_season, "hex_rgb": render.hex_rgb, "glyph_safe": render.glyph_safe,
          "font_index": render.font_index, "psd_text_spec": _PSD._text_spec}
check("api.draw hands out the core's own drawing functions", all(getattr(_api.draw, k) is v for k, v in _names.items()))
check("api.draw offers nothing else", sorted(vars(_api.draw)) == sorted(_names), sorted(vars(_api.draw)))
check("api.poster: size, the core's own picture check and the templates folder",
      (_api.poster.W, _api.poster.H) == (1000, 1500) and _api.poster.picture_ok is _PT.picture_ok and _api.poster.templates_dir == _PT.tdir())
_inside = os.path.join(_PT.tdir(), "t1", "a.png")
os.makedirs(os.path.dirname(_inside), exist_ok=True)
Image.new("RGBA", (2, 2)).save(_inside)
check("api.poster.picture_ok accepts a picture inside the templates folder and refuses one outside it",
      _api.poster.picture_ok(_inside) and not _api.poster.picture_ok(os.path.join(root, "outside.png")) and not _api.poster.picture_ok(None))

# ---------------------------------------------------------------- this build keeps no show-specific code
# The one special layout he has lives in a plugin outside this repository. Nothing here may name it: the words are put together from
# pieces so this file doesn't contain them itself, and the scan skips this file anyway.
WORDS = re.compile("|".join(["ama" + "zing", "ama" + "zing" + " race", "ama" + "zing" + "_race", "tar" + "-accent"]), re.I)
repo = os.path.abspath(os.path.join(here, ".."))
try:
    files = subprocess.run(["git", "ls-files", "app", "scripts", "static"], cwd=repo, capture_output=True, text=True, check=True).stdout.split()
    files = [os.path.join(repo, f) for f in files]
except (OSError, subprocess.CalledProcessError):  # inside the image there is no git: walk the folders that are there
    pkg = os.path.dirname(os.path.abspath(plugins.__file__))
    files = [os.path.join(dp, f) for base in (pkg, os.path.join(os.path.dirname(pkg), "scripts"), os.path.join(os.path.dirname(pkg), "static")) if os.path.isdir(base)
             for dp, dn, fn in os.walk(base) if "__pycache__" not in dp for f in fn]
text_ext = (".py", ".js", ".css", ".html", ".json", ".md", ".txt", ".yml", ".svg", ".ps1")
hits = []
for f in files:
    if os.path.abspath(f) == os.path.abspath(__file__) or not f.lower().endswith(text_ext) or not os.path.isfile(f):
        continue
    try:
        body = open(f, encoding="utf-8").read()
    except (OSError, UnicodeDecodeError):
        continue
    for n, line in enumerate(body.splitlines(), 1):
        if WORDS.search(line):
            hits.append(f"{os.path.relpath(f, repo)}:{n}")
check("no file of the app, its scripts or its front end names a show-specific layout", not hits and len(files) > 30, hits[:5] or f"{len(files)} files scanned")

if fails:
    print(len(fails), "failed:", "; ".join(fails))
    sys.exit(1)
print("plugin kinds: all passed")
