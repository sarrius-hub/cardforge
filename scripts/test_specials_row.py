"""Test: a Special (season 0) card shows only its label, centred under the title: no episode number, no dot (text or picture). Regular seasons are unchanged.
python3 scripts/test_specials_row.py   (draws the Default template and made-up templates; temporary data folder)"""
import copy
import json
import os
import sys
import tempfile

os.environ.update(DATA_DIR=tempfile.mkdtemp())
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from app import render as R  # noqa: E402

fails = []


def check(label, ok):
    if not ok:
        fails.append(label)
    print("ok  " if ok else "FAIL", label)


base = json.load(open(os.path.join(os.path.dirname(R.__file__), "builtin", "recipes", "Default.json")))
yy, xx = np.mgrid[0:720, 0:1280]
still = Image.fromarray(np.stack([40 + xx * 0.1, 60 + yy * 0.15, 120 + xx * 0.05], -1).astype("uint8"))


def draw(recipe, special, **kw):
    ctx = R.context("Show", 0 if special else 3, 5, "A Title For The Card")
    if special:
        ctx["special"] = True
    ctx.update(kw)
    return R.render(recipe, still, ctx)[0]


def row_bbox(img, y0=626, y1=660, x0=0, x1=1280):
    """Where the row's letters are: pixels that are much brighter than the plain background (the label is light grey)."""
    a = np.asarray(img.convert("L"), float)[y0:y1, x0:x1]
    ref = np.asarray(still.convert("L"), float)[y0:y1, x0:x1]
    ys, xs = np.nonzero(a - ref > 40)
    return (xs.min() + x0, xs.max() + x0) if len(xs) else None


# the recipe must not be changed by drawing, and regular cards stay as they were
rec = copy.deepcopy(base)
reg = draw(rec, False)
spc = draw(rec, True)
check("recipe untouched by a Special", rec == base)
check("regular season still has the dot and episode (ink right of centre)", row_bbox(reg, x0=660) is not None)
check("Special card differs from regular", reg.tobytes() != spc.tobytes())
check("Special: nothing right of the label (no dot, no episode)", row_bbox(spc, x0=720) is None)
bb = row_bbox(spc)
check("Special label found", bb is not None)
if bb:
    c = (bb[0] + bb[1]) / 2
    print("     label centre", c)
    check("Special label centred on the title (640.25)", abs(c - 640.25) < 4)
check("a regular season drawn after a Special is still the same", draw(rec, False).tobytes() == reg.tobytes())

# a template with its dot elsewhere and a centred title: the label centres on the title, not the dot
t2 = copy.deepcopy(base)
for t in t2["texts"]:
    if t.get("label") == "season_episode_dot":
        t["x"] = 500.0
    elif t.get("label") == "episode":
        t["x"] = 520.0
    elif t.get("label") == "season":
        t["x"] = 480.0
s2 = draw(t2, True)
bb = row_bbox(s2)
check("custom dot x: label centred on the title (640.25), not the dot", bb is not None and abs((bb[0] + bb[1]) / 2 - 640.25) < 4)
check("custom dot x: nothing right of the label", bb is not None and row_bbox(s2, x0=bb[1] + 8) is None)

# a centred title at another x: the label follows the title
t2b = copy.deepcopy(base)
t2b["title"]["x"] = 400.0
bb = row_bbox(draw(t2b, True))
check("title centred at 400: label centred on 400", bb is not None and abs((bb[0] + bb[1]) / 2 - 400) < 4)

# a left-aligned title: the label keeps the season layer's own align and x (right edge at 620.03)
t2c = copy.deepcopy(base)
t2c["title"]["align"] = "left"
t2c["title"]["x"] = 100.0
bb = row_bbox(draw(t2c, True))
check("left-aligned title: label keeps its own right edge (620)", bb is not None and abs(bb[1] - 620.03) < 6)
check("left-aligned title: nothing right of the label", bb is not None and row_bbox(draw(t2c, True), x0=bb[1] + 8) is None)
t2d = copy.deepcopy(t2c)
for t in t2d["texts"]:
    if t.get("label") == "season":
        t["align"], t["x"] = "left", 90.0
bb = row_bbox(draw(t2d, True))
check("left-aligned title, left-aligned season at 90: label starts at 90", bb is not None and abs(bb[0] - 90) < 6)

# a picture standing in for the dot: left out on a Special, drawn on a regular season
from PIL import ImageDraw  # noqa: E402
adir = tempfile.mkdtemp()
dotpic = Image.new("RGBA", (20, 20), (0, 0, 0, 0))
ImageDraw.Draw(dotpic).ellipse((2, 2, 17, 17), fill=(255, 40, 40, 255))
dotpic.save(os.path.join(adir, "testdot.png"))
Image.new("RGBA", (20, 100), (255, 40, 40, 255)).save(os.path.join(adir, "talldot.png"))
R.ASSET_DIRS.insert(0, adir)
t7 = copy.deepcopy(base)
t7["texts"] = [t for t in t7["texts"] if t.get("label") != "season_episode_dot"]
t7["overlays"] = t7["overlays"] + [{"image": "testdot.png", "x": 630, "y": 622}]
t0 = copy.deepcopy(t7)
t0["overlays"] = t0["overlays"][:1]


def redpx(img, x0=620, y0=618, x1=660, y1=650):
    a = np.asarray(img.convert("RGB"), int)[y0:y1, x0:x1]
    return int(((a[..., 0] > 200) & (a[..., 1] < 90) & (a[..., 2] < 90)).sum())


reg7 = draw(t7, False)
spc7 = draw(t7, True)
check("picture dot: drawn on a regular season", redpx(reg7) > 100)
check("picture dot: left out on a Special", redpx(spc7) == 0)
check("picture dot: Special is the same as with no picture there", spc7.tobytes() == draw(t0, True).tobytes())
check("picture dot: regular card is the same as before the change (picture drawn after a Special)", draw(t7, False).tobytes() == reg7.tobytes())
check("picture dot: the recipe is untouched", t7["overlays"][-1] == {"image": "testdot.png", "x": 630, "y": 622})
# the kept background is not shared between a Special and a regular card
def draw_k(recipe, special):
    ctx = R.context("Show", 0 if special else 3, 5, "A Title For The Card")
    if special:
        ctx["special"] = True
    return R.render(recipe, still, ctx, None, None, base_key="k1")[0]


k_spc, k_reg = draw_k(t7, True), draw_k(t7, False)
check("base cache: Special then regular with one base_key keep their own pictures", redpx(k_spc) == 0 and redpx(k_reg) > 100 and k_reg.tobytes() == reg7.tobytes())
check("base cache: regular then Special too", draw_k(t7, True).tobytes() == spc7.tobytes())
# the same picture away from the row, or large, stays on a Special
for lab, ov in (("far above the row", {"image": "testdot.png", "x": 630, "y": 300}),
                ("outside the season/episode gap", {"image": "testdot.png", "x": 900, "y": 622}),
                ("scaled so wide it passes the gap", {"image": "testdot.png", "x": 630, "y": 622, "scale": 8}),
                ("tall one reaching above the row's band", {"image": "talldot.png", "x": 630, "y": 560})):
    t8 = copy.deepcopy(t7)
    t8["overlays"][-1] = ov
    check("picture " + lab + ": kept on a Special", R._specials_row(t8, 1280, 720)[2] == set())
# a wide gap, so only the height / band rule can keep a tall picture
t9 = copy.deepcopy(t7)
for t in t9["texts"]:
    if t.get("label") == "season":
        t["x"] = 300.0
    elif t.get("label") == "episode":
        t["x"] = 900.0
t9["overlays"][-1] = {"image": "talldot.png", "x": 600, "y": 560}
check("tall picture in a wide gap: kept on a Special (height / band rule)", R._specials_row(t9, 1280, 720)[2] == set())
t9["overlays"][-1] = {"image": "testdot.png", "x": 600, "y": 622}
check("small picture in a wide gap: hidden on a Special", R._specials_row(t9, 1280, 720)[2] == {len(t9["overlays"]) - 1})
gp = R._placed_size(base["overlays"][0])
check("the Default gradient is found, and is too big to be a dot (never hidden)", gp is not None and gp[0] > 600 and R._specials_row(base, 1280, 720)[2] == set())

# a Special with its text on the other side: the dot is still left out; the regular card with a side is unchanged
t10 = copy.deepcopy(t7)
t10["title"]["align"], t10["title"]["x"] = "left", 100.0
t10["title"]["max_width"] = 600
for t in t10["texts"]:
    t["align"] = "left"
    t["x"] = 700.0 if t.get("label") == "episode" else 100.0
t10["overlays"][-1] = {"image": "testdot.png", "x": 600, "y": 622}  # in the gap, beyond the text block: to_side would mirror it off the row
for side in ("left", "right"):
    sp_img = draw(t10, True, side=side)
    check(f"side {side}: picture dot hidden on a Special", redpx(sp_img, 0, 600, 1280, 660) == 0)
    reg_img = draw(t10, False, side=side)
    check(f"side {side}: regular card still draws the picture", redpx(reg_img, 0, 600, 1280, 660) > 100)
t10b = copy.deepcopy(t10)
check("side: recipe untouched", t10 == t10b)

# no dot layer: centre between the season and the episode layers
t3 = copy.deepcopy(base)
t3["texts"] = [t for t in t3["texts"] if t.get("label") != "season_episode_dot"]
bb = row_bbox(draw(t3, True))
check("no dot: label centred on the title (640.25)", bb is not None and abs((bb[0] + bb[1]) / 2 - 640.25) < 4)

# one layer holding both: the label replaces the whole line
t4 = copy.deepcopy(base)
t4["texts"] = [dict(t4["texts"][2], text="S{season2}E{episode2}", align="center", x=640.0)]
img4 = draw(t4, True)
bb = row_bbox(img4)
check("S{season2}E{episode2}: only the label, centred", bb is not None and abs((bb[0] + bb[1]) / 2 - 640) < 4)
check("S{season2}E{episode2}: a regular season still shows both", draw(t4, False).tobytes() != img4.tobytes())
l4 = row_bbox(draw(t4, False))
print("     widths", bb[1]-bb[0], l4[1]-l4[0])
check("S{season2}E{episode2}: Special line is wider than S03E05 (\"Special\" 114 px, S03E05 102 px)", l4 is not None and (bb[1] - bb[0]) > (l4[1] - l4[0]))

# a custom label
bb = row_bbox(draw(base, True, season_label="Extras"))
check("a custom label is centred too", bb is not None and abs((bb[0] + bb[1]) / 2 - 640.25) < 4)

# a layer with no x: defaults to the card's middle, like text_block
t5 = copy.deepcopy(base)
for t in t5["texts"]:
    if t.get("label") == "season_episode_dot":
        t.pop("x", None)
bb = row_bbox(draw(t5, True))
check("dot layer with no x: label centred on the title (640.25)", bb is not None and abs((bb[0] + bb[1]) / 2 - 640.25) < 4)

# plural on: a label that says "Episode" stays as it is
t6 = copy.deepcopy(base)
t6["texts"] = [dict(t6["texts"][2], text="S{season2}E{episode2}", align="center", x=640.0)]
a = draw(t6, True, season_label="Bonus Episode", plural=True)
b = draw(t6, True, season_label="Bonus Episode")
check("Bonus Episode with plural on is not changed to Episodes", a.tobytes() == b.tobytes())

print("FAILED: " + ", ".join(fails) if fails else "all ok")
sys.exit(1 if fails else 0)
