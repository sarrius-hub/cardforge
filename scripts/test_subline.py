"""Sub-line (a template's optional text under the Season / Episode row; an episode's own text replaces it): PYTHONPATH=. python3 scripts/test_subline.py
Temporary DATA_DIR, no Sonarr, no server. Checks: the template's layer draws, empty text draws nothing (the card is the one without the layer),
an episode's text replaces the template's, the loaded template is never changed, card_key / design_key stay as they were unless a sub-line applies,
small previews keep the layer, Specials keep it, and the API (episode PUT, bulk set and clear, the editor preview) takes and refuses values."""
import contextlib
import copy
import io
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
os.environ["SETUP_CODE"] = "ABC123"
for k in ("SONARR_URL", "SONARR_API_KEY", "RESET_PASSWORD", "CARDFORGE_IN_DOCKER"):
    os.environ.pop(k, None)
root = tempfile.mkdtemp(prefix="cfsub_")
os.environ.update(DATA_DIR=os.path.join(root, "data"), TV_DIR=os.path.join(root, "tv"), FONTS_DIR=os.path.join(root, "fonts"))
os.makedirs(os.environ["TV_DIR"])
from PIL import Image, ImageChops  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

fails = []


def check(label, ok, extra=""):
    print(("ok    " if ok else "FAIL  ") + label + (f"  [{extra}]" if extra else ""))
    if not ok:
        fails.append(label)


with contextlib.redirect_stdout(io.StringIO()):
    from app import main as M, showroutes as SH, render  # noqa: E402
    c = TestClient(M.app, headers={"X-CardForge": "1"})
    c.__enter__()
M.settings.save({"SETUP_DONE": "1"})
M.series = lambda sid: {"title": "Show"}
M.progress_one = lambda *a, **k: None
M.season_mode = lambda *a, **k: False

SID = 7
still = os.path.join(root, "still.jpg")
Image.new("RGB", (1920, 1080), (90, 120, 150)).save(still)


def ep(season=1, **more):
    return {"code": f"S{season:02d}E01", "season": season, "episodes": [1], "title": "A Long Enough Title", "recipe": None, "crop": {}, "episode_label": None,
            "season_label": None, "no_text": False, "side": None, "still": {"path": still}, **more}


def differs(a, b):
    return ImageChops.difference(a.convert("RGB"), b.convert("RGB")).getbbox()


def draw(e, recipe=None, **k):
    return M.render_ep(SID, e, recipe, **k)[0]


def with_layer(text):
    r = copy.deepcopy(M.load_recipe("Default"))
    sea = next(t for t in r["texts"] if "{season}" in t["text"])
    r["texts"].append({**copy.deepcopy(sea), "text": text, "label": "Sub-line", "subline": True, "align": "center", "x": r["title"]["x"],
                       "size": 17, "baseline": 676})
    return r


M.save_show_cfg(SID, {"episodes": {}})
default = M.load_recipe("Default")
check("Default has no sub-line layer", not any(t.get("subline") for t in default["texts"]))
plain = draw(ep())
tpl = with_layer("“LEVIATHAN WAKES”")
orig = copy.deepcopy(tpl)
a = draw(ep(), tpl)
check("a template's sub-line draws", differs(plain, a) is not None)
check("with_subline didn't change the template given", tpl == orig)
check("the loaded Default is never changed", M.load_recipe("Default") == default)
check("empty text draws nothing: same card as without the layer", differs(plain, draw(ep(), with_layer(""))) is None)
b = draw(ep(subline="Another"), tpl)
check("an episode's text replaces the template's", differs(a, b) is not None and differs(b, draw(ep(), with_layer("Another"))) is None)
check("empty / blank episode text uses the template's", differs(a, draw(ep(subline=""), tpl)) is None and differs(a, draw(ep(subline="   "), tpl)) is None
      and differs(a, draw(ep(subline=None), tpl)) is None)
check("a template with no layer ignores an episode's text", differs(plain, draw(ep(subline="Ignored"))) is None)
check("with_subline returns the same template when nothing applies", M.with_subline(default, "x") is default and M.with_subline(tpl, "") is tpl and M.with_subline(tpl, None) is tpl)
check("with_subline changes only the sub-line layer", [t for t in M.with_subline(tpl, "Z")["texts"] if not t.get("subline")] == [t for t in tpl["texts"] if not t.get("subline")])
prof = {**tpl, "profile": "nobody"}
check("a plugin layout is left alone", M.with_subline(prof, "Z") is prof)
sp = draw(ep(season=0), tpl)
check("a Special keeps the sub-line", differs(sp, draw(ep(season=0))) is not None)
skip, centre, hide = render._specials_row(tpl, 1280)
check("the Specials row never skips or moves the sub-line", len(tpl["texts"]) - 1 not in skip and len(tpl["texts"]) - 1 not in centre)
check("a typed '.' sub-line isn't taken for the row's dot", len(render._specials_row(with_layer("."), 1280)[0]) == len(skip))

# ---- small previews / scaled_recipe
sc = render.scaled_recipe(tpl, 0.5)
check("scaled_recipe keeps the sub-line", sc is not None and any(t.get("subline") for t in sc["texts"]) and render.SCALED_UNKNOWN[0] is None, str(render.SCALED_UNKNOWN[0]))
small_a = M.render_ep(SID, ep(), tpl, preview=True, fit=640)[0]
small_0 = M.render_ep(SID, ep(), with_layer(""), preview=True, fit=640)[0]
check("a small preview draws the sub-line", differs(small_a, small_0) is not None)

# ---- keys: a template on disk with the layer
with open(os.path.join(M.recipe_dir(), "Sub.json"), "w") as f:
    json.dump({**tpl, "name": "Sub"}, f)
M.save_show_cfg(SID, {"episodes": {}})
cfg = M.show_cfg(SID)
k0, d0 = SH.card_key(SID, ep(), cfg), M.design_key(SID, ep(), cfg)
check("no sub-line: the keys equal those of an episode without the field", SH.card_key(SID, ep(subline=None), cfg) == k0 and SH.card_key(SID, ep(subline=""), cfg) == k0
      and SH.card_key(SID, ep(subline="  "), cfg) == k0 and M.design_key(SID, ep(subline=""), cfg) == d0)
check("an episode's text on a template with no layer leaves the keys", SH.card_key(SID, ep(subline="X"), cfg) == k0 and M.design_key(SID, ep(subline="X"), cfg) == d0)
sub_ep = lambda **k: ep(recipe="Sub", **k)
ks0 = SH.card_key(SID, sub_ep(), cfg)
ks1, ks2 = SH.card_key(SID, sub_ep(subline="X"), cfg), SH.card_key(SID, sub_ep(subline="Y"), cfg)
check("on a template with the layer an episode's text changes the keys, per text", ks1 != ks0 and ks2 != ks1 and M.design_key(SID, sub_ep(subline="X"), cfg) != M.design_key(SID, sub_ep(), cfg))
check("blank text on that template leaves the key", SH.card_key(SID, sub_ep(subline=""), cfg) == ks0)

# ---- API
M.save_show_cfg(SID, {"episodes": {}})
put = lambda v, code="S01E01": c.put(f"/api/show/{SID}/ep/1/{code}", json={"subline": v})
r = put("  “LEVIATHAN WAKES”  ")
check("PUT episode sets subline (trimmed)", r.status_code == 200 and M.show_cfg(SID)["episodes"]["S01E01"]["subline"] == "“LEVIATHAN WAKES”", r.text[:100])
check("the light episode carries subline", M._light_ep(1, [], [1], "S01E01", {"subline": "Q"}, "T")["subline"] == "Q")
check("PUT with empty text clears it", put("").status_code == 200 and M.show_cfg(SID)["episodes"]["S01E01"]["subline"] is None)
put("Keep")
check("PUT with null clears it", put(None).status_code == 200 and M.show_cfg(SID)["episodes"]["S01E01"]["subline"] is None)
put("Keep")
for label, bad in (("a number", 5), ("a list", ["a"]), ("200+ characters", "x" * 201), ("a newline", "a\nb"), ("a NUL", "a\x00b"), ("a tab", "a\tb"), ("a C1 control", "a\x85b")):
    check(f"refused with 400: {label}", put(bad).status_code == 400)
check("a refused PUT changed nothing", M.show_cfg(SID)["episodes"]["S01E01"]["subline"] == "Keep")
check("200 characters are fine", put("x" * 200).status_code == 200)
r = c.post(f"/api/show/{SID}/season/1/bulk", json={"codes": ["S01E02", "S01E03"], "set": {"subline": "Both"}})
e = M.show_cfg(SID)["episodes"]
check("bulk sets subline on every code", r.status_code == 200 and e["S01E02"]["subline"] == "Both" and e["S01E03"]["subline"] == "Both", r.text[:100])
r = c.post(f"/api/show/{SID}/season/1/bulk", json={"codes": ["S01E02"], "set": {"subline": None}})
e = M.show_cfg(SID)["episodes"]
check("bulk with null clears it for those cards only", r.status_code == 200 and e["S01E02"]["subline"] is None and e["S01E03"]["subline"] == "Both")
check("bulk with blank text clears it", c.post(f"/api/show/{SID}/season/1/bulk", json={"codes": ["S01E03"], "set": {"subline": "  "}}).status_code == 200 and M.show_cfg(SID)["episodes"]["S01E03"]["subline"] is None)
check("bulk with a bad value is refused and writes nothing", c.post(f"/api/show/{SID}/season/1/bulk", json={"codes": ["S01E04"], "set": {"subline": 5}}).status_code == 400 and "S01E04" not in M.show_cfg(SID)["episodes"])
check("a bulk skip leaves subline alone", c.post(f"/api/show/{SID}/season/1/bulk", json={"codes": ["S01E01"], "set": {"skip": True}}).status_code == 200 and M.show_cfg(SID)["episodes"]["S01E01"]["subline"] == "x" * 200)

# ---- the editor preview takes the episode's text from the page
seen = []
_orig = SH.ep_for_render
SH.ep_for_render = lambda sid, season, code: ep(recipe="Sub")
_r = M.render_ep
M.render_ep = lambda sid, e, *a, **k: (seen.append(e.get("subline")), _r(sid, e, *a, **k))[1]
r = c.post("/api/preview", json={"sid": SID, "season": 1, "code": "S01E01", "subline": "From the page"})
r2 = c.post("/api/preview", json={"sid": SID, "season": 1, "code": "S01E01", "subline": ""})
r3 = c.post("/api/preview", json={"sid": SID, "season": 1, "code": "S01E01", "subline": 5})
check("the editor preview uses the page's text (blank = none, a bad one refused)", r.status_code == 200 and r2.status_code == 200 and seen == ["From the page", None] and r3.status_code == 400, str(seen))
M.render_ep = _r
SH.ep_for_render = _orig

print("\n" + ("ALL PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
