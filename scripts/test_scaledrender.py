"""Tests for drawing a small preview directly at its own size (render.scaled_recipe, main.render_ep(fit=)): python3 scripts/test_scaledrender.py
The thumbnails on the show page are drawn at the size they are shown. The result must look like the full-size card shrunk, and a template
with a setting that can't be scaled safely must be drawn at full size instead (never wrongly)."""
import copy
import json
import os
import sys
import tempfile

root = tempfile.mkdtemp(prefix="cfscaled_")
os.environ.update(DATA_DIR=os.path.join(root, "data"), TV_DIR=os.path.join(root, "tv"), BACKUP_DIR=os.path.join(root, "bk"))
for d in ("data", "tv", "bk"):
    os.makedirs(os.path.join(root, d))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import numpy as np  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from app import main as M  # noqa: E402
from app import render  # noqa: E402

fails = []


def check(label, ok, extra=""):
    print(("ok    " if ok else "FAIL  ") + label + (f"  [{extra}]" if extra else ""))
    if not ok:
        fails.append(label)


pic = os.path.join(root, "pic.jpg")
rng = np.random.default_rng(3)
yy, xx = np.mgrid[0:1080, 0:1920]
base = np.zeros((1080, 1920, 3), "uint8")
base[..., 0], base[..., 1], base[..., 2] = xx / 1920 * 255, yy / 1080 * 200 + 30, 120
img = Image.fromarray(base)
dr = ImageDraw.Draw(img)
for _ in range(25):
    x0, y0 = int(rng.integers(0, 1800)), int(rng.integers(0, 980))
    dr.ellipse([x0, y0, x0 + int(rng.integers(40, 300)), y0 + int(rng.integers(40, 300))], fill=tuple(int(c) for c in rng.integers(0, 255, 3)))
img.save(pic, quality=92)

DEFAULT = os.path.join(os.path.dirname(os.path.abspath(render.__file__)), "builtin", "recipes", "Default.json")  # the app's own copy, wherever it is
rec = json.load(open(DEFAULT))
heavy = copy.deepcopy(rec)
heavy["title"]["stroke"] = {"width": 4, "color": "#000000", "position": "outside", "opacity": 1}
heavy["title"]["shadows"] += [{"dx": 0, "dy": 0, "blur": 20, "color": "#ffcc00", "opacity": 0.8, "blend": "screen", "spread": 0.2}]
heavy["image"] = {"blur": 2, "brightness": 0.95}
heavy["overlays"] = heavy["overlays"] + [{"x": 0, "y": 500, "height": 220, "alpha_top": 0, "alpha_bottom": 0.8, "color": "#000000"}]

for name, r in (("Default", rec), ("heavy template", heavy)):
    for title in ("Pilot", "The Problem Solvers And Their Very Long Title That Wraps"):
        ctx = render.context("Show", 1, 5, title)
        full, _ = render.render(r, Image.open(pic), ctx, None, None)
        sr = render.scaled_recipe(r, 0.5)
        check(f"{name}: can be scaled", sr is not None, str(render.SCALED_UNKNOWN[0]))
        st = Image.open(pic)
        st.draft("RGB", (sr["width"], sr["height"]))
        small, _ = render.render(sr, st, ctx, None, None)
        ref = full.resize(small.size, Image.LANCZOS)
        diff = float(np.abs(np.asarray(ref, float) - np.asarray(small, float)).mean())
        check(f"{name} / {title[:10]}: 640 x 360", small.size == (640, 360), str(small.size))
        check(f"{name} / {title[:10]}: looks like the shrunk full card", diff < 4, f"mean difference {diff:.2f} of 255")

# the original template is left as it was
check("the template itself is not changed", rec == json.load(open(DEFAULT)))

# anything it doesn't know is drawn at full size, and it says which
odd = copy.deepcopy(rec)
odd["mystery"] = 1
check("an unknown template key: not scaled", render.scaled_recipe(odd, 0.5) is None and render.SCALED_UNKNOWN[0] == "mystery", str(render.SCALED_UNKNOWN[0]))
odd = copy.deepcopy(rec)
odd["title"]["glitter"] = {"size": 3}
check("an unknown text setting: not scaled", render.scaled_recipe(odd, 0.5) is None and render.SCALED_UNKNOWN[0] == "title.glitter", str(render.SCALED_UNKNOWN[0]))
odd = copy.deepcopy(rec)
odd["overlays"][0]["sparkle"] = 1
check("an unknown overlay setting: not scaled", render.scaled_recipe(odd, 0.5) is None, str(render.SCALED_UNKNOWN[0]))
check("not smaller than the card: not scaled", render.scaled_recipe(rec, 1.0) is None and render.scaled_recipe(rec, 2) is None)

# the choice in main: a plugin's layout, a template already that small, and an unknown key all draw at full size
check("small draw offered for a normal template", M._small_draw(rec, 640) is not None)
check("not for a card already that size", M._small_draw(rec, 1280) is None)
check("not for a template that names a plugin layout", M._small_draw(dict(rec, profile="some-plugin"), 640) is None)
check("not for a template with an unknown key", M._small_draw(dict(rec, mystery=1), 640) is None)

# render_ep(fit=) gives a picture of the asked size, and without fit the full card as before
EPS = [{"seasonNumber": 1, "episodeNumber": 1, "title": "Pilot", "airDate": "2020-01-01", "episodeFileId": 11}]
SERIES = [{"id": 1, "title": "Show", "tmdbId": 5, "network": "Other", "path": "/tv/Show", "seasons": [{"seasonNumber": 1, "statistics": {"episodeFileCount": 1, "totalEpisodeCount": 1}}]}]
M.sonarr = lambda path, **p: {"/episode": EPS, "/episodefile": [], "/series": SERIES}[path]
cfg = M.show_cfg(1)
cfg["episodes"] = {"S01E01": {"still": {"path": pic, "ref": pic, "src": "tmdb"}}}
M.save_show_cfg(1, cfg)
from app import showroutes as SH  # noqa: E402
ep = SH.ep_for_render(1, 1, "S01E01")
a, _ = M.render_ep(1, ep, preview=True, fit=640)
b, _ = M.render_ep(1, ep, preview=True)
check("render_ep(fit=640) is 640 wide", a.size == (640, 360), str(a.size))
check("render_ep without fit is the full card", b.size == (1280, 720), str(b.size))
c, _ = M.render_ep(1, ep, None, [], True, 640)
check("a card the editor wants boxes for is never drawn smaller", c.size == (1280, 720), str(c.size))
ep2 = dict(ep, crop={"zoom": 1.2, "x": 0.2, "y": 0, "shift": 60})
d, _ = M.render_ep(1, ep2, preview=True, fit=640)
e, _ = M.render_ep(1, ep2, preview=True)
diff = float(np.abs(np.asarray(e.resize(d.size, Image.LANCZOS), float) - np.asarray(d, float)).mean())
check("a framed card (zoom, shift) matches too", d.size == (640, 360) and diff < 4, f"mean difference {diff:.2f}")

# the reviewer's points: thin outlines survive, missing pixel defaults are scaled, textures and picture overlays scale, the smaller decode happens
thin = copy.deepcopy(rec)
thin["title"]["stroke"] = {"width": 1, "color": "#ff0000", "position": "outside", "opacity": 1}
ts = render.scaled_recipe(thin, 0.5)
check("a 1 px outline stays at least 1 px", ts["title"]["stroke"]["width"] >= 1, str(ts["title"]["stroke"]))
thin["title"]["stroke"] = {"width": 2, "position": "center"}
check("a centred outline stays at least 2 px", render.scaled_recipe(thin, 0.5)["title"]["stroke"]["width"] >= 2)
thin["title"]["stroke"] = {"width": 0, "position": "outside"}
check("no outline stays no outline", render.scaled_recipe(thin, 0.5)["title"]["stroke"]["width"] == 0)
thin["title"]["stroke"] = {"color": "#000000"}
check("an outline with no width (2 px) is scaled", abs(render.scaled_recipe(thin, 0.5)["title"]["stroke"]["width"] - 1.0) < 1e-9)
thin = copy.deepcopy(rec)
thin["title"]["texture"] = {"image": "x.png", "x": 10, "y": 20}
tx = render.scaled_recipe(thin, 0.5)["title"]["texture"]
check("a texture with no scale is scaled, its place too", tx["scale"] == 0.5 and tx["x"] == 5 and tx["y"] == 10, str(tx))
thin = copy.deepcopy(rec)
thin["overlays"][0]["scale"] = 2
check("a picture overlay's own scale is multiplied", render.scaled_recipe(thin, 0.5)["overlays"][0]["scale"] == 1.0)
check("a picture overlay with no scale gets the factor", render.scaled_recipe(rec, 0.5)["overlays"][0]["scale"] == 0.5)
seen = []
real_render = render.render
render.render = lambda r, still, *a, **k: (seen.append((r["width"], still.size)), real_render(r, still, *a, **k))[1]
M.render_ep(1, ep, preview=True, fit=640)
M.render_ep(1, ep, preview=True)
render.render = real_render
check("the picture is read at the smaller size too (960 wide, not 1920)", seen[0] == (640, (960, 540)), str(seen))
check("without fit it is read as before (1920 wide for a 1280 card)", seen[1] == (1280, (1920, 1080)), str(seen))
ep3 = dict(ep, side="left")
seen2 = []
render.render = lambda r, still, *a, **k: (seen2.append(r["width"]), real_render(r, still, *a, **k))[1]
M.render_ep(1, ep3, preview=True, fit=640)
render.render = real_render
check("a card with its text moved to a side is drawn full size", set(seen2) == {1280}, str(seen2))

print("\n" + (f"{len(fails)} FAILED: {fails}" if fails else "scaled render: all passed"))
sys.exit(1 if fails else 0)
