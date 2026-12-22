"""Tests that the faster previews give exactly the same pictures and answers as drawing everything fresh, and are never stale
(poster gradient and kept art, card background and overlay pictures, line_advances, /api/fonts): python3 scripts/test_speedups.py
Uses temporary DATA_DIR, ASSETS_DIR and FONTS_DIR folders; no server, Sonarr or NAS."""
import copy
import json
import math
import os
import shutil
import sys
import tempfile

root = tempfile.mkdtemp()
tv, bk, data, assets, fonts = (os.path.join(root, n) for n in ("tv", "backup", "data", "assets", "fonts"))
for d in (tv, bk, data, assets, fonts):
    os.makedirs(d)
os.environ.update(DATA_DIR=data, TV_DIR=tv, BACKUP_DIR=bk, ASSETS_DIR=assets, FONTS_DIR=fonts)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from app import main as M  # noqa: E402
from app import designroutes as D  # noqa: E402
from app import posters, render  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", str(got)[:300], "\n   want", str(want)[:300])


def put_image(path, seed, size=(600, 900), mode="RGB", fmt="PNG"):
    rng = np.random.default_rng(seed)
    small = rng.integers(0, 255, (size[1] // 30 or 1, size[0] // 30 or 1, 3 if mode == "RGB" else 4), dtype=np.uint8)
    Image.fromarray(small).resize(size, Image.BICUBIC).convert(mode).save(path, fmt)
    t = 1_700_000_000 + seed * 100  # a different modified time for each picture, however fast the test runs
    os.utime(path, (t, t))


# ---------------------------------------------------------------- the poster gradient (the old function, kept here)
def old_gradient(canvas, g):
    W, H = posters.W, posters.H
    if not g.get("on"):
        return
    try:
        ang = float(g["angle"]) if g.get("angle") is not None else posters.GRADIENT_FROM.get(g.get("from"), 0.0)
    except (TypeError, ValueError):
        ang = 0.0
    th = math.radians(ang)
    ux, uy = math.sin(th), -math.cos(th)
    corners = [x * ux + y * uy for x in (0, W) for y in (0, H)]
    lo, span = min(corners), max(corners) - min(corners)
    length = max(1.0, span * min(100, max(1, float(g.get("height", 50)))) / 100)
    op0 = min(100, max(0, float(g.get("opacity", 70)))) / 100
    op1 = min(100, max(0, float(g["opacity_end"]))) / 100 if g.get("opacity_end") is not None else 0.0
    c0 = np.array(render.hex_rgb(g.get("color", "#000000")), dtype=np.float32)
    c1 = np.array(render.hex_rgb(g["color_end"]), dtype=np.float32) if g.get("color_end") else c0
    ys, xs = np.mgrid[0:H, 0:W].astype(np.float32)
    t = np.clip(((xs + .5) * ux + (ys + .5) * uy - lo) / length, 0, 1)
    alpha = (op0 + (op1 - op0) * t) * 255
    rgb = (c0[None, None, :] + (c1 - c0)[None, None, :] * t[..., None]) * (alpha[..., None] / 255)
    layer = Image.fromarray(np.dstack([rgb, alpha]).round().astype(np.uint8), "RGBA")
    canvas.alpha_composite(layer)


def base_canvas():
    rng = np.random.default_rng(5)
    small = rng.integers(0, 255, (50, 33, 3), dtype=np.uint8)
    return Image.fromarray(small).resize((posters.W, posters.H), Image.BICUBIC).convert("RGBA")


settings_list = []
for ang in (0, 90, 180, 270, 45, 33, 135, -20, 359.5):
    for extra in ({}, {"color": "#336699", "opacity": 100, "height": 80}, {"color_end": "#ff8800", "opacity_end": 60},
                  {"color": "#ffffff", "color_end": "#000000", "opacity": 30, "opacity_end": 100, "height": 100},
                  {"opacity_end": 0, "height": 10}, {"opacity": 0, "opacity_end": 100, "height": 1}):
        settings_list.append({"on": True, "angle": ang, **extra})
for fr in ("bottom", "left", "top", "right"):
    settings_list += [{"on": True, "from": fr}, {"on": True, "from": fr, "color_end": "#aa0000", "opacity_end": 50}]
settings_list += [{"on": True, "angle": "bad"}, {"on": False}, {"on": True}]
same = 0
for g in settings_list:
    a, b = base_canvas(), base_canvas()
    old_gradient(a, g)
    posters.gradient(b, g)
    if a.tobytes() != b.tobytes():
        check(f"gradient {g}", "different", "identical")
    else:
        same += 1
check("gradient: every setting identical", same, len(settings_list))

# ---------------------------------------------------------------- poster drawing with the kept art
art = os.path.join(root, "art.png")
put_image(art, 1, (800, 1000))


def design(**kw):
    d = {"art": {"path": art}, "fit": {"mode": "fill", "zoom": 1.0, "x": 0.0, "y": 0.0}, "canvas": "#102030",
         "logo": {"style": "text", "text": "Sample Show", "font": "Montserrat ExtraBold", "size": 150, "line": 92, "spacing": 0,
                  "color": "#FFFFFF", "upper": True, "width": 90, "x": 50, "y": 76},
         "gradient": {"on": True, "from": "bottom", "color": "#000000", "opacity": 70, "height": 50},
         "label": {"on": True, "text": "SEASON ONE", "font": "Montserrat SemiBold", "size": 38, "spacing": 10, "color": "#FFFFFF", "y": 94}}
    d.update(kw)
    return d


def fresh(d):
    posters._ART_CACHE.clear()
    im, warn, boxes = posters.draw(copy.deepcopy(d))
    posters._ART_CACHE.clear()
    return im.tobytes(), warn, boxes


def cached(d):
    im, warn, boxes = posters.draw(copy.deepcopy(d))
    return im.tobytes(), warn, boxes


posters._ART_CACHE.clear()
d0 = design()
want = fresh(d0)
check("poster: first draw", cached(d0), want)
check("poster: second draw (art kept)", cached(d0), want)
check("poster: kept art was used", len(posters._ART_CACHE), 1)
d1 = design(logo={**d0["logo"], "text": "Another"}, gradient={"on": True, "angle": 33, "color": "#ff0000"})
check("poster: text and gradient change on kept art", cached(d1), fresh(d1))
for mode in ("fit", "stretch", "fill"):
    dm = design(fit={"mode": mode, "zoom": 1.2, "x": .1, "y": -.1})
    check(f"poster: fit {mode} not stale", cached(dm), fresh(dm))
    check(f"poster: fit {mode} again", cached(dm), fresh(dm))
dc = design(canvas="#aa5500", fit={"mode": "fit"})
check("poster: canvas colour not stale", cached(dc), fresh(dc))
before = cached(d0)
put_image(art, 2, (800, 1000))  # the picture file replaced
check("poster: replaced art file not stale", cached(d0), fresh(d0))
check("poster: replaced art really differs", cached(d0)[0] != before[0], True)
for i in range(6):  # the kept pictures stay few
    p = os.path.join(root, f"a{i}.png")
    put_image(p, 10 + i, (300, 400))
    cached(design(art={"path": p}))
check("poster: at most 3 kept", len(posters._ART_CACHE) <= 3, True)
missing = design(art={"path": os.path.join(root, "gone.png")})
w1, w2 = cached(missing)[1], cached(missing)[1]
check("poster: missing art warns every time", (w1, w2), (["The poster picture is missing: pick one again."],) * 2)
check("poster: missing art draws as before", cached(missing), fresh(missing))
check("poster: no art, no warning", cached(design(art=None))[1], [])
cm = design()
im, _, _ = posters.draw(cm)
im.putpixel((5, 5), (1, 2, 3))  # drawing on a result must not change what is kept
check("poster: kept art not changed by a draw", cached(d0), fresh(d0))

# ---------------------------------------------------------------- card backgrounds and overlay pictures
with open(os.path.join(os.path.dirname(render.__file__), "builtin", "recipes", "Default.json")) as f:
    DEF = json.load(f)
w, h = int(DEF.get("width", 1280)), int(DEF.get("height", 720))
yy, xx = np.mgrid[0:h, 0:w]
still = Image.fromarray(np.stack([60 + 60 * xx / w, 80 + 40 * yy / h, 110 + 50 * (1 - yy / h)], -1).astype("uint8"), "RGB")
put_image(os.path.join(assets, "spark.png"), 20, (500, 300), "RGBA")
recipe = copy.deepcopy(DEF)
recipe["overlays"] = list(recipe.get("overlays", [])) + [
    {"image": "spark.png", "x": 100, "y": 60, "opacity": 0.8, "blend": "screen", "black_clear": True, "scale": 1.5},
    {"image": "spark.png", "x": 700, "y": 300, "opacity": 1.0, "flip": True}]
TITLES = ["The One Where the Sample Title Is Two Lines Long Indeed", "Pilot", "Another Name"]


def card(rec, title, key=None, crop=None, still_=still, side=None):
    ctx = render.context("Show", 1, 3, title)
    if side:
        ctx["side"] = side
    boxes, kw = [], ({"base_key": key} if key else {})
    im, warn = render.render(rec, still_, ctx, crop, boxes, **kw)
    return im.tobytes(), boxes, warn


def both(label, rec, title, key="k", **kw):
    got = card(rec, title, key, **kw)
    render._TOPS.clear()  # the comparison is a draw with nothing kept
    want = card(rec, title, None, **kw)
    render._TOPS.clear()
    check(label, got, want)


render._BASES.clear()
for rep in range(2):
    for t in TITLES:  # text-only changes on one background
        both(f"card: text-only change ({t[:8]}, pass {rep})", recipe, t)
check("card: background kept", len(render._BASES), 1)
r2 = copy.deepcopy(recipe)
r2["overlays"][-1]["opacity"] = 0.4
both("card: overlay opacity change not stale", r2, TITLES[0])
r3 = copy.deepcopy(recipe)
r3["overlays"][-2]["x"] = 250
both("card: overlay position change not stale", r3, TITLES[0])
r4 = copy.deepcopy(recipe)
r4["image"] = {"blur": 6, "brightness": 0.7}
both("card: picture effect change not stale", r4, TITLES[0])
r5 = copy.deepcopy(recipe)
r5["overlays"][-1]["hidden"] = True
both("card: hidden overlay not stale", r5, TITLES[0])
both("card: crop change not stale", recipe, TITLES[0], crop={"zoom": 1.4, "x": 0.2, "y": 0.1})
both("card: text side not cached", recipe, TITLES[0], side="left")
check("card: side card leaves the kept background alone", len(render._BASES) <= 3, True)
other = Image.fromarray(np.full((h, w, 3), 90, "uint8"), "RGB")
check("card: a different picture under another key", card(recipe, TITLES[0], "other", still_=other), card(recipe, TITLES[0], None, still_=other))
# a replaced overlay picture is not served from either kept copy
card(recipe, TITLES[0], "k")
put_image(os.path.join(assets, "spark.png"), 21, (500, 300), "RGBA")
both("card: replaced overlay file not stale", recipe, TITLES[0])
put_image(os.path.join(assets, "spark.png"), 22, (320, 200), "RGBA")
both("card: replaced overlay file (other size) not stale", recipe, TITLES[0])
# an overlay that can't be found warns each time, with the same boxes as an uncached draw
rm = copy.deepcopy(recipe)
rm["overlays"][-1]["image"] = "nope.png"
ws = [card(rm, TITLES[1], "k")[2] for _ in range(3)]
check("card: missing overlay warns every time", ws, [["Overlay image not found: nope.png"]] * 3)
both("card: missing overlay draws as before", rm, TITLES[1])
both("card: no picture chosen", recipe, TITLES[1], still_=None)
no_boxes = render.render(recipe, still, render.context("Show", 1, 3, "Pilot"), None, None, base_key="k")
no_boxes2 = render.render(recipe, still, render.context("Show", 1, 3, "Pilot"), None, None)
check("card: without a boxes list", (no_boxes[0].tobytes(), no_boxes[1]), (no_boxes2[0].tobytes(), no_boxes2[1]))
b_a = card(recipe, TITLES[0], "k")[1]
b_b = card(recipe, TITLES[0], "k")[1]
b_b[0]["bbox"][0] = -999  # a caller changing its boxes doesn't change what is kept
check("card: kept boxes not changed by a caller", card(recipe, TITLES[0], "k")[1], b_a)

# ---------------------------------------------------------------- line_advances
fp = os.path.join(render.FONT_DIRS[1], "Montserrat-ExtraBold.ttf")
cases = []
for size in (40, 63.25, 120):
    for text in ("Hello World", "Pilot", "AV To Ty.", "Café Étoile", "", "x", "a  b"):
        for tr, wd, opt in ((0, 0, False), (3.5, 0, False), (-2, 7.25, True), (1, 2, False)):
            cases.append((text, render.get_font("Montserrat ExtraBold", size, []), tr, wd, opt))
bad = 0
for text, font, tr, wd, opt in cases:
    want = render._line_advances(text, font, tr, wd, opt)
    for _ in range(2):
        got = render.line_advances(text, font, tr, wd, opt)
        bad += got != want
check("line_advances: memo equals uncached", bad, 0)
a = render.line_advances("Hello World", cases[0][1], 0, 0, False)
a.append(1)
a[0] = 99
check("line_advances: answer is a fresh list each time", render.line_advances("Hello World", cases[0][1], 0, 0, False),
      render._line_advances("Hello World", cases[0][1], 0, 0, False))
# Optical kerning (the Kerning choice in Adjust sets spec["kerning"] = "optical"): wider or narrower than the font's own pair spacing
pf = render.get_font("Montserrat ExtraBold", 80, [])
check("kerning: optical changes a line's width", render.line_width("AVATAR Ty To", pf, 0, 0, True) != render.line_width("AVATAR Ty To", pf, 0, 0, False), True)
opt_rec, own_rec = copy.deepcopy(recipe), copy.deepcopy(recipe)
opt_rec["title"]["kerning"] = "optical"
own_rec["title"].pop("kerning", None)
check("kerning: the title is drawn differently with Optical", card(opt_rec, "AVATAR Ty To")[0] != card(own_rec, "AVATAR Ty To")[0], True)
opt_rec["texts"][2]["kerning"] = "optical"
check("kerning: a text layer reads it too", card(opt_rec, "Pilot")[0] != card({**opt_rec, "texts": own_rec["texts"]}, "Pilot")[0], True)
# Kerning "Off": no pair spacing, each letter moves on by its own width. Needs a font that really has pair kerning here.
kfont = None
for fname in ("Montserrat ExtraBold", "Montserrat Regular", "Montserrat SemiBold", "BarlowCondensed-Bold"):
    kf = render.get_font(fname, 80, [])
    if kf.getlength("AV") != kf.getlength("A") + kf.getlength("V"):
        kfont = kf
        break
if kfont is None:
    print("SKIP kerning off: none of the built-in fonts has pair kerning under the layout engine in use")
else:
    def old_advances(text, font, tr, wd, optical):  # the spacing as it was before Off existed
        text = render.glyph_safe(text, font)
        path = getattr(font, "path", None) if optical else None
        xs, x = [], 0.0
        for i, ch in enumerate(text):
            xs.append(x)
            if i + 1 < len(text):
                pair = font.getlength(text[i] + text[i + 1]) - font.getlength(text[i + 1])
                near = text[i].isspace() or text[i + 1].isspace()
                x += pair + (0 if render.unicodedata.combining(text[i + 1]) or near else tr)
                if path and not near and not render.unicodedata.combining(text[i + 1]):
                    x += render.optical_kern(path, text[i], text[i + 1]) / 1000 * font.size
                if text[i].isspace():
                    x += wd
            else:
                x += font.getlength(ch)
        return xs + [x]
    t = "AVATAR To Café"
    off = render.line_advances(t, kfont, 2, 5, "off")
    check("kerning off: differs from the font's own", off != render.line_advances(t, kfont, 2, 5, ""), True)
    check("kerning off: the pair AV is the two plain widths",
          round(render.line_advances("AV", kfont, 0, 0, "off")[1], 6), round(kfont.getlength("A"), 6))
    check("kerning off: tracking still applies", round(render.line_width("AVA", kfont, 10, 0, "off") - render.line_width("AVA", kfont, 0, 0, "off"), 6), 20.0)
    check("kerning off: word spacing still applies", round(render.line_width("A V", kfont, 0, 9, "off") - render.line_width("A V", kfont, 0, 0, "off"), 6), 9.0)
    for mode, want_opt in (("", False), (False, False), (None, False), (True, True), ("optical", True)):
        check(f"kerning: {mode!r} unchanged", render.line_advances(t, kfont, 2, 5, mode), old_advances(t, kfont, 2, 5, want_opt))
    check("kerning: the three modes are kept apart in the memo", len({tuple(render.line_advances(t, kfont, 2, 5, m)) for m in ("", "optical", "off")}), 3)
    check("kerning: kerning_mode maps", [render.kerning_mode(v) for v in (None, "", "optical", "off", True, False, "x")], ["", "", "optical", "off", "optical", "", ""])
    off_rec = copy.deepcopy(recipe)
    off_rec["title"]["kerning"] = "off"
    check("kerning: the title is drawn differently with Off", card(off_rec, "AVATAR Ty To")[0] != card(own_rec, "AVATAR Ty To")[0], True)

f1 = render.get_font("Montserrat ExtraBold", 80, [])
f2 = render.unhinted(f1)
check("line_advances: unhinted copy has its own file", getattr(f2, "path", None) != getattr(f1, "path", None) or f2 is f1, True)
check("line_advances: unhinted memo equals uncached", render.line_advances("Hello", f2, 1, 0, False), render._line_advances("Hello", f2, 1, 0, False))
check("line_advances: font without a path", render.line_advances("Hi", render.ImageFont.load_default(), 0, 0, False)
      == render._line_advances("Hi", render.ImageFont.load_default(), 0, 0, False), True)

# ---------------------------------------------------------------- /api/fonts
M.recipe_dir()
D._FONTS_ANSWER.update(sig=None, value=None)
first = D.api_fonts()
check("fonts: first answer equals the uncached one", first, D._fonts_answer())
check("fonts: second answer equals the first", D.api_fonts(), first)
check("fonts: answer was kept", D._FONTS_ANSWER["sig"] is not None, True)
second = D.api_fonts()
second["files"].append("scribble")  # a caller changing the answer doesn't change what is kept
check("fonts: kept answer not changed by a caller", D.api_fonts(), first)
shutil.copy(fp, os.path.join(fonts, "Added Font.otf"))
after_add = D.api_fonts()
check("fonts: an added font changes the answer", "Added Font.otf" in after_add["files"] and "Added Font.otf" not in first["files"], True)
check("fonts: after adding equals the uncached one", after_add, D._fonts_answer())
os.remove(os.path.join(fonts, "Added Font.otf"))
check("fonts: a removed font changes the answer back", D.api_fonts(), first)
rp = os.path.join(M.recipe_dir(), "Test Look.json")
r = copy.deepcopy(DEF)
r["title"]["font"] = "Some Missing Font"
with open(rp, "w") as f:
    json.dump(r, f)
after_recipe = D.api_fonts()
check("fonts: a new template changes the answer", [m["font"] for m in after_recipe["missing"]], ["Some Missing Font"])
check("fonts: after the template equals the uncached one", after_recipe, D._fonts_answer())
r["title"]["font"] = "Montserrat ExtraBold"
with open(rp, "w") as f:
    json.dump(r, f, indent=2)
after_edit = D.api_fonts()
check("fonts: an edited template changes the answer", after_edit["missing"], [])
check("fonts: after the edit equals the uncached one", after_edit, D._fonts_answer())
os.remove(rp)
check("fonts: a deleted template changes the answer", D.api_fonts(), first)

# ---------------------------------------------------------------- renaming a font
def raises(fn, *a):
    try:
        fn(*a)
    except M.HTTPException as ex:
        return ex.status_code
    return None


def put_recipe(name, **fonts):
    r = copy.deepcopy(DEF)
    r["title"]["font"] = fonts["title"]
    r["texts"] = [{"id": "t1", "text": "x", "font": fonts["text"], "size": 20, "hidden": True}]
    p = os.path.join(M.recipe_dir(), name + ".json")
    with open(p, "w") as f:
        json.dump(r, f)
    os.utime(p, (1_700_000_000, 1_700_000_000))
    return p


shutil.copy(fp, os.path.join(fonts, "Old Face.otf"))
render.font_index(refresh=True)
ps = sorted(n for n in D._font_own_names(os.path.join(fonts, "Old Face.otf")) if "-" in n)[0]
pa = put_recipe("Rename A", title="Old Face", text="Old Face.otf")
pb = put_recipe("Rename B", title=ps, text=ps)
check("rename: empty name refused", raises(D.api_font_rename, "Old Face.otf", {"name": "  "}), 400)
check("rename: missing font is 404", raises(D.api_font_rename, "Nope.otf", {"name": "X"}), 404)
check("rename: built-in refused", raises(D.api_font_rename, "Montserrat-ExtraBold.ttf", {"name": "X"}), 400)
shutil.copy(fp, os.path.join(fonts, "Other Face.otf"))
check("rename: duplicate is 409", raises(D.api_font_rename, "Old Face.otf", {"name": "other face.TTF"}), 409)
check("rename: built-in name is 409", raises(D.api_font_rename, "Old Face.otf", {"name": "Montserrat-ExtraBold"}), 409)
os.remove(os.path.join(fonts, "Other Face.otf"))
check("rename: unchanged does nothing", D.api_font_rename("Old Face.otf", {"name": "Old Face.otf"}), {"ok": True, "name": "Old Face.otf", "updated": 0})
res = D.api_font_rename("Old Face.otf", {"name": " New/Face.otf "})
check("rename: answer", (res["ok"], res["name"]), (True, "New\u2215Face.otf"))
res = D.api_font_rename(res["name"], {"name": "New Face"})
check("rename: answer 2", (res["name"], res["updated"]), ("New Face.otf", 1))
check("rename: file moved", sorted(f for f in os.listdir(fonts) if f.startswith(("Old", "New"))), ["New Face.otf"])
ra, rb = json.load(open(pa)), json.load(open(pb))
check("rename: stem reference rewritten", ra["title"]["font"], "New Face")
check("rename: file name reference rewritten", ra["texts"][0]["font"], "New Face.otf")
check("rename: PostScript name reference left alone", (rb["title"]["font"], rb["texts"][0]["font"]), (ps, ps))
check("rename: recipe modified time kept", int(os.path.getmtime(pa)), 1_700_000_000)
check("rename: new name resolves", render.resolve_font("New Face"), os.path.join(fonts, "New Face.otf"))
os.remove(pa)
os.remove(pb)

# a rename that fails part-way changes nothing
shutil.copy(fp, os.path.join(fonts, "Fail Face.otf"))
# both copies share one PostScript name; list the folder in reverse so "New Face.otf" always wins it
_real_listdir = os.listdir
os.listdir = lambda *a, **k: sorted(_real_listdir(*a, **k), reverse=True)
try:
    render.font_index(refresh=True)
finally:
    os.listdir = _real_listdir
pc = put_recipe("Rename C", title="Fail Face", text="Fail Face")
pd = put_recipe("Rename D", title="Fail Face", text="Fail Face.otf")
before = [open(x, "rb").read() for x in (pc, pd)]
real_write = M.write_json
calls = []


def flaky(path, obj):
    calls.append(path)
    if len(calls) == 2:
        raise OSError("disk full")
    return real_write(path, obj)


M.write_json = flaky
try:
    code = raises(D.api_font_rename, "Fail Face.otf", {"name": "Fixed Face"})
finally:
    M.write_json = real_write
check("rename: a failing rewrite answers an error", code, 500)
check("rename: failing rewrite leaves the font where it was", os.path.exists(os.path.join(fonts, "Fail Face.otf")) and not os.path.exists(os.path.join(fonts, "Fixed Face.otf")), True)
check("rename: failing rewrite leaves recipes as they were", [open(x, "rb").read() for x in (pc, pd)], before)
check("rename: failing rewrite keeps modified times", [int(os.path.getmtime(x)) for x in (pc, pd)], [1_700_000_000] * 2)
check("rename: a too long name is 400", raises(D.api_font_rename, "Fail Face.otf", {"name": "x" * 300}), 400)
check("rename: a NUL byte is 400", raises(D.api_font_rename, "Fail Face.otf", {"name": "a\x00b"}), 400)
check("rename: another font's PostScript name is 409", raises(D.api_font_rename, "Fail Face.otf", {"name": ps}), 409)
check("rename: nothing changed after the refusals", [open(x, "rb").read() for x in (pc, pd)], before)
os.remove(pc)
os.remove(pd)

# a font's title (shown name) is kept apart from its file
tfile = os.path.join(M.settings.DATA, "fonts_titles.json")
fa = os.path.join(fonts, "Fail Face.otf")
own_title = render.font_display_name(fa)
fa_bytes = open(fa, "rb").read()
check("title: refused with a NUL", raises(D.api_font_rename, "Fail Face.otf", {"title": "a\x00b"}), 400)
check("title: refused with a newline", raises(D.api_font_rename, "Fail Face.otf", {"title": "a\nb"}), 400)
check("title: refused when too long", raises(D.api_font_rename, "Fail Face.otf", {"title": "t" * 121}), 400)
check("title: refusals wrote nothing", os.path.exists(tfile), False)
res = D.api_font_rename("Fail Face.otf", {"title": "  My Pretty Title "})
check("title: title-only answer", res, {"ok": True, "name": "Fail Face.otf", "updated": 0})
check("title: shown in the list", D._fonts_answer()["names"]["Fail Face.otf"], "My Pretty Title")
check("title: api_fonts equals the uncached answer", D.api_fonts(), D._fonts_answer())
check("title: font file untouched", open(fa, "rb").read(), fa_bytes)
check("title: the title does not find the font", render.resolve_font("My Pretty Title"), None)
before_t = open(tfile, "rb").read()
D.api_font_rename("Fail Face.otf", {"title": "My Pretty Title"})
check("title: same title writes nothing", open(tfile, "rb").read(), before_t)
D.api_font_rename("Fail Face.otf", {"title": ""})
check("title: empty clears it", (D._fonts_answer()["names"]["Fail Face.otf"], D._font_titles()), (own_title, {}))
check("title: api_fonts equals the uncached answer after clearing", D.api_fonts(), D._fonts_answer())
D.api_font_rename("Fail Face.otf", {"title": "Another"})
D.api_font_rename("Fail Face.otf", {"title": own_title})
check("title: equal to its own title clears it", D._font_titles(), {})
D.api_font_rename("Fail Face.otf", {"title": "Moves With Me"})
res = D.api_font_rename("Fail Face.otf", {"name": "Moved Face"})
check("title: renaming alone moves the title", (res["name"], D._font_titles()), ("Moved Face.otf", {"Moved Face.otf": "Moves With Me"}))
res = D.api_font_rename("Moved Face.otf", {"name": "Moved Again", "title": "Both Changed"})
check("title: title and file name together", (res["name"], D._font_titles(), D._fonts_answer()["names"]["Moved Again.otf"]), ("Moved Again.otf", {"Moved Again.otf": "Both Changed"}, "Both Changed"))
check("title: no title for the old name", "Moved Face.otf" in D._fonts_answer()["names"], False)
# a failure while writing the titles file puts back the font and the titles
before_t = open(tfile, "rb").read()
calls.clear()


def flaky_titles(path, obj):
    calls.append(path)
    if path == tfile:
        raise OSError("disk full")
    return real_write(path, obj)


M.write_json = flaky_titles
try:
    code = raises(D.api_font_rename, "Moved Again.otf", {"name": "Never Face", "title": "Never"})
finally:
    M.write_json = real_write
check("title: failing write answers an error", code, 500)
check("title: failing write keeps the font and the titles", (os.path.exists(os.path.join(fonts, "Moved Again.otf")), os.path.exists(os.path.join(fonts, "Never Face.otf")), open(tfile, "rb").read()), (True, False, before_t))
D.api_font_delete("Moved Again.otf")
check("title: removing the font removes its title", (D._font_titles(), D.api_fonts()["names"].get("Moved Again.otf")), ({}, None))
D._FONTS_ANSWER["sig"] = None
M.write_json(tfile, {"Ghost.otf": "No such file"})
check("title: a title for a missing font is ignored", "Ghost.otf" in D._fonts_answer()["names"], False)
D.api_font_delete("Ghost.otf")
check("title: removing a missing font still removes its title", D._font_titles(), {})
open(tfile, "w").write("{not json")
check("title: a damaged titles file reads as none", D._font_titles(), {})
os.remove(tfile)

if fails:
    print(len(fails), "failed")
    sys.exit(1)
shutil.rmtree(root, ignore_errors=True)
print("speedups: all passed")
