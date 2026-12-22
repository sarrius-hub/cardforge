"""Checks for: a blended layer is kept on PSD import, text typed in capitals gets caps, and the Bevel & Emboss effect
(drawing, PSD import, scaled drawing). Uses only the built-in fonts and made-up pictures."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("DATA_DIR", "/tmp/cf_test_bevel")
import numpy as np
from PIL import Image
from app import psdimport, render


class Mode:
    def __init__(self, name):
        self.name = name


class FakeLayer:
    def __init__(self, name, blend="NORMAL", w=1280, h=720, opacity=255):
        self.name, self.blend_mode, self.width, self.height, self.opacity = name, Mode(blend), w, h, opacity

    def has_effects(self):
        return False


# ---- Change 2: a blended full-frame layer is design, not a sample still
full = Image.new("RGBA", (1280, 720), (255, 255, 255, 255))
assert psdimport._stand_in_still(FakeLayer("Layer 4"), full, 1280, 720), "a plain opaque full-frame picture is still a stand-in"
assert not psdimport._stand_in_still(FakeLayer("Layer 4", "SCREEN"), full, 1280, 720), "a Screen layer must be kept"
assert not psdimport._stand_in_still(FakeLayer("sparks", "LINEAR_DODGE"), full, 1280, 720)
assert psdimport._stand_in_still(FakeLayer("S01E03 snapshot", "SCREEN"), full, 1280, 720), "a still-named layer still goes"
print("blended layers: all checks pass")


# ---- Change 3: caps from typed text (card import only)
assert psdimport._typed_caps("THE LAST AIRBENDER")
assert psdimport._typed_caps("TV 2")
assert psdimport._typed_caps("S1 E2")          # S and E: two letters, both capitals
assert not psdimport._typed_caps("The Last Airbender")
assert not psdimport._typed_caps("A")          # one letter only
assert not psdimport._typed_caps("12 34")
assert not psdimport._typed_caps("")
assert not psdimport._typed_caps(None)
import inspect
assert "_typed_caps" not in inspect.getsource(psdimport._text_spec), "_text_spec must stay as it was"
assert "_typed_caps" in inspect.getsource(psdimport.import_psd)
print("caps from typed text: all checks pass")

# ---- Change 1: Bevel & Emboss
import copy, time, json


def draw(spec, w=900, h=400, bg=(120, 120, 120)):
    canvas = Image.new("RGB", (w, h), bg)
    base = {"font": "Montserrat-ExtraBold", "size": 260, "color": "#808080", "align": "center", "x": w / 2, "_boost": False}
    render.text_block(canvas, dict(base, **spec), ["HO"], [300], 1.0, [])
    return canvas


BV = {"style": "inner", "technique": "chisel_hard", "depth": 200, "direction": "up", "size": 6, "soften": 0, "angle": 120,
      "altitude": 30, "highlight": {"color": "#FFFFFF", "blend": "screen", "opacity": 0.9},
      "shadow": {"color": "#000000", "blend": "multiply", "opacity": 0.9}}

plain = draw({})
assert np.array_equal(np.asarray(plain), np.asarray(draw({"bevel": None}))), "bevel None must change nothing"
assert np.array_equal(np.asarray(plain), np.asarray(draw({"bevel": {}}))), "an empty bevel must change nothing"
assert np.array_equal(np.asarray(plain), np.asarray(draw({"bevel": dict(BV, style="outer")}))), "only inner is drawn"
print("no bevel: identical")

# the glyph's mask, to find the edges that face the light
mask = Image.new("L", plain.size, 0)
render.draw_line(mask, "HO", render.get_font("Montserrat-ExtraBold", 260, []), 0, 450, 300, "center", 0, render.kerning_mode(None))
m = np.asarray(mask) > 250
for tech in ("smooth", "chisel_hard", "chisel_soft"):
    got = np.asarray(draw({"bevel": dict(BV, technique=tech)}), float).mean(-1) - np.asarray(plain, float).mean(-1)
    lower_right = m & ~np.roll(m, (-3, -3), (0, 1))  # letter pixels with background 3 px to the lower right
    upper_left = m & ~np.roll(m, (3, 3), (0, 1))
    assert got[upper_left].mean() > 8, (tech, "upper-left edges should lighten", got[upper_left].mean())
    assert got[lower_right].mean() < -8, (tech, "lower-right edges should darken", got[lower_right].mean())
    assert np.abs(got[np.asarray(mask) == 0]).max() < 1e-6, "nothing outside the letters"
    if tech == "chisel_hard":  # the flat middle of a thick stroke is as it was
        deep = m.copy()
        for d in (14,):
            for sy, sx in ((d, d), (-d, -d), (d, -d), (-d, d), (d, 0), (-d, 0), (0, d), (0, -d)):
                deep &= np.roll(m, (sy, sx), (0, 1))
        assert deep.sum() > 100 and np.abs(got[deep]).max() < 1e-3, "flat middle changed"
down = np.asarray(draw({"bevel": dict(BV, direction="down")}), float).mean(-1) - np.asarray(plain, float).mean(-1)
assert down[m & ~np.roll(m, (3, 3), (0, 1))].mean() < -8, "direction down flips the lighting"
print("bevel shading: all checks pass")

# bad values never crash and never take long
t0 = time.time()
bad = [dict(BV, size=0), dict(BV, size=0.4), dict(BV, size=float("nan")), dict(BV, size="x"), dict(BV, size=None), dict(BV, size=[1]),
       dict(BV, depth=99999), dict(BV, depth="x"), dict(BV, depth=float("inf")), dict(BV, soften=99999), dict(BV, soften=-5),
       dict(BV, size=99999), dict(BV, angle="x"), dict(BV, altitude=float("nan")), dict(BV, altitude=500), dict(BV, technique="zzz"),
       dict(BV, highlight={"color": "nonsense", "blend": "dodge", "opacity": "x"}), dict(BV, shadow={"color": 7, "opacity": float("nan")}),
       dict(BV, highlight="red"), dict(BV, shadow=None), "text", 5, ["a"], {"size": 3}]
for b in bad:
    draw({"bevel": b})
    draw({"bevel": dict(b, technique="smooth") if isinstance(b, dict) else b})
    draw({"bevel": dict(b, technique="chisel_soft") if isinstance(b, dict) else b})
assert time.time() - t0 < 60, "bad values took too long"
assert np.array_equal(np.asarray(draw({"bevel": dict(BV, size=0)})), np.asarray(plain)), "size 0 draws nothing"
big = draw({"bevel": dict(BV, size=250, depth=1000, soften=250)})  # clamped, works
print("bevel bad values: all checks pass (%.1f s)" % (time.time() - t0))

# an empty mask, the card's edge and RGBA canvas
c = Image.new("RGB", (100, 50), "gray"); render.paint_bevel(c, Image.new("L", (100, 50), 0), BV)
c = Image.new("RGBA", (200, 100), (10, 20, 30, 200)); mk = Image.new("L", (200, 100), 0); mk.paste(255, (0, 0, 60, 60)); render.paint_bevel(c, mk, BV)
assert c.getchannel("A").getextrema() == (200, 200), "alpha kept"

# scaled drawing
r = {"width": 1280, "height": 720, "overlays": [], "texts": [{"text": "x", "size": 40, "bevel": dict(BV, size=4, soften=2)}],
     "title": {"font": "Montserrat-ExtraBold", "size": 80, "bevel": dict(BV, size=8, soften=4)}}
sc = render.scaled_recipe(r, 0.5)
assert sc is not None, render.SCALED_UNKNOWN
assert sc["title"]["bevel"]["size"] == 4 and sc["title"]["bevel"]["soften"] == 2 and sc["title"]["bevel"]["depth"] == 200
assert sc["title"]["bevel"]["highlight"] == BV["highlight"] and sc["texts"][0]["bevel"]["size"] == 2
assert render.scaled_recipe(dict(r, title=dict(r["title"], bevel=dict(BV, wobble=1))), 0.5) is None, "unknown bevel key -> full size"
assert render.scaled_recipe(dict(r, title=dict(r["title"], bevel="x")), 0.5) is None
assert render.scaled_recipe(dict(r, title=dict(r["title"], bevel=None)), 0.5)["title"]["bevel"] is None
print("scaled recipe: all checks pass")

# the title's stacked "under" copies don't get the bevel
seen = []
orig = render.text_block
render.text_block = lambda canvas, spec, *a, **k: (seen.append(spec.get("bevel")), orig(canvas, spec, *a, **k))[1]
try:
    rec = {"width": 640, "height": 360, "overlays": [], "texts": [],
           "title": {"font": "Montserrat-ExtraBold", "size": 60, "color": "#FFFFFF", "x": 320, "bevel": dict(BV, size=3),
                     "one_line": {"baseline": 200}, "under": [{"font": "Montserrat-ExtraBold", "color": "#FF0000", "dx": 3, "dy": 3}]}}
    render.render(rec, Image.new("RGB", (640, 360), "gray"), render.context("S", 1, 1, "Hi"))
finally:
    render.text_block = orig
assert len(seen) == 2 and seen[0] is None and seen[1] is not None, seen
print("under copies: no bevel")

# PSD import mapping with a fake effect
class N:
    def __init__(self, name): self.name = name

class FakeBevel:
    def __init__(self, **kw):
        d = dict(enabled=True, bevel_style=N("INNER_BEVEL"), bevel_type=N("PRECISE_MATTE"), direction=N("STAMP_IN"), depth=320.0, size=4.0,
                 soften=1.0, angle=120.0, altitude=35.0, use_global_light=False, highlight_mode=N("SCREEN"), shadow_mode=N("MULTIPLY"),
                 highlight_opacity=85.0, shadow_opacity=80.0, use_shape=False, use_texture=False,
                 contour={b"Nm  ": "Linear\x00"}, highlight_color={b"Rd  ": 255.0, b"Grn ": 243.0, b"Bl  ": 196.0},
                 shadow_color={b"Rd  ": 43.0, b"Grn ": 28.0, b"Bl  ": 6.0})
        d.update(kw)
        self.__dict__.update(d)
FakeBevel.__name__ = "BevelEmboss"

class FakeInner:
    enabled = True
FakeInner.__name__ = "InnerGlow"

class FakeText:
    name = "title_1_line"
    def __init__(self, *effects): self.effects = list(effects)
    def has_effects(self): return True

notes = []
sh, st, extra = psdimport._effects(FakeText(FakeBevel()), notes)
b = extra["bevel"]
assert b == {"style": "inner", "technique": "chisel_hard", "depth": 320.0, "direction": "up", "size": 4.0, "soften": 1.0, "angle": 120.0,
             "altitude": 35.0, "highlight": {"color": "#FFF3C4", "blend": "screen", "opacity": 0.85},
             "shadow": {"color": "#2B1C06", "blend": "multiply", "opacity": 0.8}}, b
assert not notes, notes
for kw, key, want in ((dict(bevel_type=N("SOFT_MATTE")), "technique", "smooth"), (dict(bevel_type=N("SLOPE_LIMIT_MATTE")), "technique", "chisel_soft"),
                      (dict(bevel_type=None), "technique", "smooth"), (dict(direction=N("STAMP_OUT")), "direction", "down"),
                      (dict(direction=None), "direction", "up"), (dict(bevel_style=None), "style", "inner")):
    n2 = []
    got = psdimport._effects(FakeText(FakeBevel(**kw)), n2)[2]["bevel"]
    assert got[key] == want, (kw, got)
n2 = []
got = psdimport._effects(FakeText(FakeBevel(highlight_mode=N("COLOR_DODGE"), contour={b"Nm  ": "Cone\x00"}, use_shape=True, use_texture=True)), n2)[2]["bevel"]
assert got["highlight"]["blend"] == "normal" and len(n2) == 4, n2
for style in ("OUTER_BEVEL", "EMBOSS", "PILLOW_EMBOSS", "STROKE_EMBOSS"):
    n3 = []
    ex = psdimport._effects(FakeText(FakeBevel(bevel_style=N(style))), n3)[2]
    assert "bevel" not in ex and any("isn't reproduced" in x for x in n3), (style, n3)
off = psdimport._effects(FakeText(FakeBevel(enabled=False)), [])[2]
assert "bevel" not in off
# global light: the angle is already the document's (psd_tools); the altitude comes from the document's resource
class Res:
    def get_data(self, key, default=None): return 52.0
gl = FakeBevel(use_global_light=True); gl._image_resources = Res()
assert psdimport._effects(FakeText(gl), [])[2]["bevel"]["altitude"] == 52.0
print("PSD bevel mapping: all checks pass")

# a carried bevel means the sampled-shading fallback is not used for that text
import inspect
src = inspect.getsource(psdimport.import_psd)
assert "_wants_shading(" in src and "_pick_bevel(" in src and 'title["bevel"] = bv' in src
assert '"bevel"' in inspect.getsource(psdimport._optical_matches)
print("no shading with a bevel; title copies the bevel: checks pass")

# ---- review fixes
# Soften tops out at 16 as in Photoshop: any larger value draws as 16
a16 = np.asarray(draw({"bevel": dict(BV, soften=16)}))
assert np.array_equal(a16, np.asarray(draw({"bevel": dict(BV, soften=250)}))), "soften is capped at 16"
assert not np.array_equal(a16, np.asarray(draw({"bevel": dict(BV, soften=0)})))

# the text's opacity fades the bevel (opacity 0 shows none of it)
def bevel_part(op):
    d = np.asarray(draw({"bevel": BV, "opacity": op}), float) - np.asarray(draw({"opacity": op}), float)
    return np.abs(d).sum()
assert bevel_part(0.5) < bevel_part(1.0) * 0.6 and bevel_part(0.5) > 0 and bevel_part(0) == 0
print("soften cap and text opacity: checks pass")

# the 8-bit erosion: a plus step and a square step on a small mask, against the plain definition
m8 = Image.new("L", (40, 30), 0); m8.paste(255, (8, 6, 30, 22)); m8.putpixel((20, 14), 0); m8.putpixel((9, 7), 128)
a8 = np.asarray(m8)
pad = np.pad(a8, 1)
sq = np.min([pad[1 + dy:31 + dy, 1 + dx:41 + dx] for dy in (-1, 0, 1) for dx in (-1, 0, 1)], axis=0)
pl = np.min([pad[1 + dy:31 + dy, 1 + dx:41 + dx] for dy, dx in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1))], axis=0)
assert np.array_equal(np.asarray(render._erode8(m8, False)), sq) and np.array_equal(np.asarray(render._erode8(m8, True)), pl)
print("erosion: matches the definition")

# a Bevel & Emboss that can't be read leaves a note (so the sampled shading can stand in), and nothing is carried
class Broken(FakeBevel):
    @property
    def bevel_type(self): raise ValueError("bad descriptor")
Broken.__name__ = "BevelEmboss"
notes = []
ex = psdimport._effects(FakeText(Broken()), notes)[2]
assert "bevel" not in ex and notes == ["'title_1_line': its Bevel & Emboss couldn't be read"], notes
assert psdimport._wants_shading("title_1_line", ex, True), "the fallback then runs"
print("unreadable bevel: note and fallback")

# bevel + Inner Glow: the bevel is kept, no sampled shading, the Inner Glow's note stays
notes = []
sh, st, ex = psdimport._effects(FakeText(FakeBevel(), FakeInner()), notes)
assert "bevel" in ex and any("Inner Glow" in n and "isn't reproduced" in n for n in notes), (ex.keys(), notes)
assert not psdimport._wants_shading("title_1_line", ex, len(notes) > 0), "no rendered shading beside a carried bevel"
assert psdimport._wants_shading("title_1_line", {}, True) and not psdimport._wants_shading("season", {}, True)

# the bevel is taken from the layer the look came from
one_b, two_b = {"bevel": {"size": 2}}, {"bevel": {"size": 9}}
assert psdimport._pick_bevel(one_b, two_b, False) == {"size": 2}
assert psdimport._pick_bevel({}, two_b, False) == {"size": 9}
assert psdimport._pick_bevel({}, two_b, True) is None, "one-line layer was sampled: the other layout's bevel isn't added again"
assert psdimport._pick_bevel({}, None, False) is None
print("inner glow, shading and title bevel choice: checks pass")
