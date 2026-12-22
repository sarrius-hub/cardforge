"""Unit tests for saving a poster template's pictures (app/postertemplates.py): python3 scripts/test_postertemplates.py
Uses a temporary data folder; no server, Sonarr or NAS."""
import json
import os
import sys
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fastapi import HTTPException  # noqa: E402
from PIL import Image  # noqa: E402

from app import postertemplates as PT  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


def pic(name, box=(0, 0, 100, 100), **kw):
    f = os.path.join(PT.tdir(), name + ".png")
    if not os.path.exists(f):
        Image.new("RGBA", (10, 10)).save(f)
    return {"name": name, "image": f, "box": list(box), **kw}


def start(overlays):
    with open(PT.tpath("T"), "w") as f:
        json.dump({"title": None, "label": None, "overlays": overlays, "logos": []}, f)


def saved(key="overlays"):
    with open(PT.tpath("T")) as f:
        return json.load(f)[key]


A, B, C = pic("A"), pic("B"), pic("C")

# reorder: the saved order is the order the editor sent
start([A, B, C])
check("reorder: nothing missing", PT.save_from_design("T", {"overlays": [C, A, B]}), [])
check("reorder: order kept", [o["name"] for o in saved()], ["C", "A", "B"])

# hidden and moved: kept as sent
PT.save_from_design("T", {"overlays": [{**A, "hidden": True, "box": [5, 6, 70, 80]}]})
check("hidden and moved", saved(), [{"name": "A", "image": A["image"], "box": [5.0, 6.0, 70.0, 80.0], "hidden": True}])

# a picture whose file has gone: kept, and reported
start([A, B])
os.remove(B["image"])
check("missing file: reported", PT.save_from_design("T", {"overlays": [A, B]}), ["B"])
check("missing file: kept", [o["name"] for o in saved()], ["A", "B"])

# a picture the template never had, with no file: refused, nothing written
before = saved()
try:
    PT.save_from_design("T", {"overlays": [A, pic("N", box=(0, 0, 10, 10)) | {"image": "/etc/passwd"}]})
    check("unknown file: refused", "saved", "refused")
except HTTPException as e:
    check("unknown file: refused with 400", e.status_code, 400)
check("unknown file: template untouched", saved(), before)

# a damaged box: refused, nothing written
try:
    PT.save_from_design("T", {"overlays": [A, {**A, "name": "Z", "box": [0, 0, 0, 5]}]})
    check("damaged box: refused", "saved", "refused")
except HTTPException as e:
    check("damaged box: names it", "Z" in e.detail, True)
check("damaged box: template untouched", saved(), before)

# removing a picture on purpose still works
PT.save_from_design("T", {"overlays": [A]})
check("removed on purpose", [o["name"] for o in saved()], ["A"])

# a turned picture: its angle is kept on save (clockwise degrees, -180 to 180), a straight one stores no angle at all
PT.save_from_design("T", {"overlays": [{**A, "angle": 37.46}, {**pic("B"), "angle": 270}, {**pic("C"), "angle": 0}, {**pic("D"), "angle": 360}]})
check("turn: kept to a tenth", saved()[0].get("angle"), 37.5)
check("turn: 270 is -90", saved()[1].get("angle"), -90.0)
check("turn: none stored when straight", ["angle" in o for o in saved()[2:]], [False, False])
check("turn: nothing else changed", {k: v for k, v in saved()[0].items() if k != "angle"}, {"name": "A", "image": A["image"], "box": [0.0, 0.0, 100.0, 100.0], "hidden": False})
check("turn: JSON tab accepts a number", PT.check_template("T", {"name": "T", "overlays": [{**A, "angle": 12}], "logos": []}), [])
check("turn: JSON tab refuses text", len(PT.check_template("T", {"name": "T", "overlays": [{**A, "angle": "left"}], "logos": []})), 1)
tp = {"name": "T", "kind": "style", "overlays": [{**A, "angle": 12}], "logos": [{**pic("L"), "angle": -30}], "title": None, "label": None}
ap = PT.apply({"overlays": [], "logo": {}, "label": {}}, tp, {}, "L")
check("turn: applied to a poster", ap["overlays"][0].get("angle"), 12.0)
check("turn: corner logo turn applied", (ap["corner"] or {}).get("angle"), -30.0)

# drawing: a picture turned 90 degrees about the middle of its box, and 0 draws exactly as before
from app import posters as P  # noqa: E402

def drawn(angle):
    f = os.path.join(PT.tdir(), "bar.png")
    Image.new("RGBA", (200, 40), (255, 0, 0, 255)).save(f)
    canvas = Image.new("RGBA", (400, 400), (0, 0, 0, 255))
    P.overlay(canvas, {"image": f, "box": [100, 180, 200, 40], **({"angle": angle} if angle is not None else {})}, [])
    return canvas

check("draw: straight is unchanged", drawn(0).tobytes() == drawn(None).tobytes(), True)
c90 = drawn(90)
check("draw: 90 degrees stands the bar up about its middle", [c90.getpixel((200, 120))[:3], c90.getpixel((200, 280))[:3], c90.getpixel((120, 200))[:3]], [(255, 0, 0), (255, 0, 0), (0, 0, 0)])
c45 = drawn(45)
check("draw: 45 degrees runs the bar from top left to bottom right", [c45.getpixel((165, 165))[:3], c45.getpixel((235, 235))[:3], c45.getpixel((235, 165))[:3]], [(255, 0, 0), (255, 0, 0), (0, 0, 0)])

# the title lifted off the poster while it is dragged: a logo picture with a shadow must stay see-through, not turn black
fx = P._effects({"on": True, "color": "#000000", "opacity": 85, "blur": 20, "distance": 3, "angle": 90}, {})
lift = Image.new("RGBA", (400, 600), (0, 0, 0, 0)); mk = Image.new("L", (400, 600), 0); mk.paste(Image.new("L", (100, 30), 255), (150, 280))
P._paint_effects(lift, mk, fx)
bb = lift.getchannel("A").getbbox()
check("lifted logo with a shadow: only the logo and its shadow are drawn", bb is not None and bb[2] - bb[0] < 200 and bb[3] - bb[1] < 100 and lift.getpixel((5, 5))[3] == 0, True)

# ---- Duplicate, Rename and Update posters
from app import main as M  # noqa: E402
dd = os.path.join(PT.tdir(), "Orig"); os.makedirs(dd, exist_ok=True)
Image.new("RGBA", (10, 10), (255, 0, 0, 255)).save(os.path.join(dd, "a.png"))
with open(PT.tpath("Orig"), "w") as f:
    json.dump({"name": "Orig", "kind": "style", "title": None, "label": None, "logos": [],
               "overlays": [{"name": "a", "image": os.path.join(dd, "a.png"), "box": [0, 0, 10, 10], "hidden": False}]}, f)
r = PT.api_duplicate("Orig", {"name": "Copy"})
cp = PT.load_template("Copy")
check("duplicate: new name and key", [r["name"], cp["name"], r["key"] == PT.tpl_key("Copy")], ["Copy", "Copy", True])
check("duplicate: its pictures are its own copies", [cp["overlays"][0]["image"].startswith(os.path.join(PT.tdir(), "Copy") + os.sep), os.path.isfile(cp["overlays"][0]["image"]), PT.picture_ok(cp["overlays"][0]["image"])], [True, True, True])
check("duplicate: the original is untouched", PT.load_template("Orig")["overlays"][0]["image"], os.path.join(dd, "a.png"))
for bad in ("Copy", "Orig", ""):
    try:
        PT.api_duplicate("Orig", {"name": bad}); check("duplicate: refuses '" + bad + "'", "made", "refused")
    except HTTPException:
        pass

# a poster that uses Orig follows a rename, and Update posters re-applies the template
pk = "tv-1-s1"
P.store(pk, design={"template": "Orig", "overlays": [{"name": "a", "image": os.path.join(dd, "a.png"), "box": [0, 0, 10, 10]}]})
P.store("tv-2", design={"template": "Other"})
check("posters using: only the ones with the template", [k for k, _ in PT._posters_using("Orig")], [pk])
P.subject = lambda key: {"kind": "season", "sid": 1, "season": 1, "title": "Show", "year": None, "label": "Season 1"}
with open(PT.tpath("Orig")) as f:
    o = json.load(f)
o["overlays"][0]["box"] = [3, 4, 20, 20]
with open(PT.tpath("Orig"), "w") as f:
    json.dump(o, f)
check("update posters: counts", PT.api_update_posters("Orig"), {"updated": 1, "skipped": []})
check("update posters: the poster has the new box", M.read_json(P.design_path(pk), {})["design"]["overlays"][0]["box"], [3, 4, 20, 20])
check("update posters: others untouched", M.read_json(P.design_path("tv-2"), {})["design"]["template"], "Other")
r = PT.api_rename("Orig", {"name": "Renamed"})
check("rename: answers the new name and the poster count", [r["name"], r["posters"]], ["Renamed", 1])
check("rename: the old one is gone", [os.path.isfile(PT.tpath("Orig")), os.path.isdir(dd)], [False, False])
rp = M.read_json(P.design_path(pk), {})["design"]
check("rename: the poster follows", [rp["template"], rp["overlays"][0]["image"].startswith(os.path.join(PT.tdir(), "Renamed") + os.sep), PT.picture_ok(rp["overlays"][0]["image"])], ["Renamed", True, True])
check("rename: still the same template", PT.load_template("Renamed")["overlays"][0]["box"], [3, 4, 20, 20])

# ---- picture opacity and blend, and the background colour
def solid(rgba):
    f = os.path.join(PT.tdir(), "solid-%d-%d-%d-%d.png" % rgba); Image.new("RGBA", (100, 100), rgba).save(f); return f
def paint_one(o):
    cv = Image.new("RGBA", (400, 400), (100, 100, 100, 255)); P.overlay(cv, {"image": solid((200, 50, 50, 255)), "box": [0, 0, 100, 100], **o}, []); return cv
check("opacity: plain is solid", paint_one({}).getpixel((50, 50))[:3], (200, 50, 50))
check("opacity: 50% mixes with what is under", paint_one({"opacity": 0.5}).getpixel((50, 50))[:3], (150, 75, 75))
check("opacity: elsewhere untouched", paint_one({"opacity": 0.5}).getpixel((300, 300))[:3], (100, 100, 100))
mult = paint_one({"blend": "multiply"}).getpixel((50, 50))[:3]
check("blend: multiply darkens by the picture", mult, (78, 20, 20))
check("blend: screen lightens", paint_one({"blend": "screen"}).getpixel((50, 50))[:3], (222, 130, 130))
check("blend: multiply at 50%", paint_one({"blend": "multiply", "opacity": 0.5}).getpixel((50, 50))[:3], (89, 60, 60))
cv = Image.new("RGBA", (400, 400), (100, 100, 100, 255)); P.overlay(cv, {"image": solid((200, 50, 50, 255)), "box": [350, 350, 100, 100], "blend": "multiply"}, [])
check("blend: a picture partly off the poster is fine", [cv.getpixel((375, 375))[:3], cv.getpixel((399, 399))[3]], [(78, 20, 20), 255])
start([pic("A")])
PT.save_from_design("T", {"overlays": [{**pic("A"), "opacity": 0.4, "blend": "screen"}, {**pic("B"), "opacity": 1, "blend": "normal"}, {**pic("C"), "blend": "bogus", "opacity": "x"}], "canvas": "#102030"})
sv = saved("overlays")
check("save: opacity and blend kept, plain ones store nothing", [{k: o.get(k) for k in ("opacity", "blend")} for o in sv], [{"opacity": 0.4, "blend": "screen"}, {"opacity": None, "blend": None}, {"opacity": None, "blend": None}])
check("save: background colour kept", saved("canvas"), "#102030")
PT.save_from_design("T", {"overlays": [A], "canvas": "red"})
check("save: a bad colour is ignored", saved("canvas"), "#102030")
tp = {**PT.load_template("T"), "name": "T", "overlays": sv}
ap = PT.apply({"overlays": [], "logo": {}, "label": {}}, tp, {"kind": "season", "season": 1})
check("apply: the poster gets opacity, blend and background", [ap["canvas"], ap["overlays"][0].get("blend"), ap["overlays"][0].get("opacity")], ["#102030", "screen", 0.4])
bad = {**PT.load_template("T"), "name": "T"}; bad["overlays"] = [{**pic("A"), "opacity": 3, "blend": "dodge"}]
check("check: JSON with a bad opacity and blend is told so", len(PT.check_template("T", bad)), 2)
good = {**PT.load_template("T"), "name": "T"}; good["overlays"] = sv
check("check: good opacity and blend pass", PT.check_template("T", good), [])

# ---- the title's width and line spacing, and the label's shadow, are part of a template
start([])
PT.save_from_design("T", {"logo": {"style": "text", "font": "F", "size": 100, "spacing": 2, "color": "#FFFFFF", "x": 50, "y": 70, "upper": True, "width": 60, "line": 110},
                          "label": {"on": True, "text": "SEASON ONE", "font": "F", "size": 30, "spacing": 5, "color": "#FFFFFF", "y": 90, "shadow": True}})
tt = PT.load_template("T"); tt["name"] = "T"
ap = PT.apply({"overlays": [], "logo": {}, "label": {}}, tt, {"kind": "season", "season": 1})
check("title width, line spacing and label shadow apply", [ap["logo"]["width"], ap["logo"]["line"], ap["label"]["shadow"]], [60, 110, True])
del tt["title"]["width"], tt["title"]["line"], tt["label"]["shadow"]
ap = PT.apply({"overlays": [], "logo": {}, "label": {}}, tt, {"kind": "season", "season": 1})
check("an older template keeps the old values", [ap["logo"]["width"], ap["logo"]["line"], ap["label"]["shadow"]], [90, 92, False])
tt["title"]["width"] = "wide"
check("check: a bad title width is told", len(PT.check_template("T", {**tt, "kind": "style"})), 1)


# ---- Preview as (a season, a show or a movie): a label that isn't shown for the sample isn't lost, and its wording stays
def with_label(text):
    with open(PT.tpath("T"), "w") as f:
        json.dump({"title": None, "overlays": [], "logos": [], "label": {"text": text, "font": "F", "size": 30, "spacing": 5, "color": "#FFFFFF", "y": 90}}, f)
def lab():
    with open(PT.tpath("T")) as f:
        return json.load(f)["label"]
base = {"logo": {"style": "none"}}
with_label("Season Ten")
PT.save_from_design("T", {**base, "sample": {"kind": "show"}, "label": {"on": False, "text": "", "font": "F", "size": 44, "spacing": 5, "color": "#FFFFFF", "y": 90}})
check("preview as a show: a season label that isn't shown is kept, with its new size", [lab()["text"], lab()["size"]], ["Season Ten", 44])
PT.save_from_design("T", {**base, "sample": {"kind": "season"}, "label": {"on": False, "text": "", "font": "F", "size": 30, "spacing": 5, "color": "#FFFFFF", "y": 90}})
check("preview as a season: switching the label off removes it", saved("label"), None)
with_label("Season Ten")
PT.save_from_design("T", {**base, "sample": {"kind": "season"}, "label": {"on": True, "text": "SEASON ONE", "font": "F", "size": 30, "spacing": 5, "color": "#FFFFFF", "y": 90}})
check("preview as a season: the wording stays the template's own", lab()["text"], "Season Ten")
with_label("The Complete Series")
PT.save_from_design("T", {**base, "sample": {"kind": "movie"}, "label": {"on": True, "text": "THE COMPLETE SERIES", "font": "F", "size": 30, "spacing": 5, "color": "#FFFFFF", "y": 90}})
check("preview as a movie: a fixed label keeps its own case", lab()["text"], "The Complete Series")
PT.save_from_design("T", {**base, "sample": {"kind": "movie"}, "label": {"on": True, "text": "BOXSET", "font": "F", "size": 30, "spacing": 5, "color": "#FFFFFF", "y": 90}})
check("preview as a movie: new wording typed by hand is saved", lab()["text"], "BOXSET")

# ---- the label can be aligned left or right
with_label("Season Ten")
PT.save_from_design("T", {**base, "sample": {"kind": "season"}, "label": {"on": True, "text": "SEASON ONE", "font": "F", "size": 30, "spacing": 5, "color": "#FFFFFF", "y": 90, "align": "right"}})
check("label align: right is saved", lab().get("align"), "right")
PT.save_from_design("T", {**base, "sample": {"kind": "season"}, "label": {"on": True, "text": "SEASON ONE", "font": "F", "size": 30, "spacing": 5, "color": "#FFFFFF", "y": 90, "align": None}})
check("label align: centre stores nothing", "align" in lab(), False)
check("label align: a bad value is told", len(PT.check_template("T", {**PT.load_template("T"), "name": "T", "label": {**lab(), "align": "up"}})), 1)
ap = PT.apply({"overlays": [], "logo": {}, "label": {}}, {**PT.load_template("T"), "name": "T", "label": {**lab(), "align": "left"}}, {"kind": "season", "season": 1})
check("label align: a poster gets it", ap["label"]["align"], "left")
def label_x(al):
    d0 = P.default_design({"kind": "season", "title": "X", "label": "S"}); d0["label"].update({"on": True, "text": "SEASON ONE", "align": al, "size": 40}); d0["logo"]["style"] = "none"
    return P.draw(d0)[2]["label"]
c, l, r = label_x(None), label_x("left"), label_x("right")
check("label align: centred, left and right sit where they should", [abs((c[0] + c[2]) / 2 - 500) < 3, abs(l[0] - 60) < 8, abs(r[2] - 940) < 8], [True, True, True])

# ---- gradient: from any side or at an angle, with a far-end colour and opacity
def grad(g, size=(P.W, P.H)):
    cv = Image.new("RGBA", (P.W, P.H), (0, 0, 0, 255)); P.gradient(cv, {"on": True, "color": "#FF0000", "opacity": 100, "height": 100, **g}); return cv
bt = grad({"from": "bottom"})
check("gradient: from the bottom is solid at the bottom and gone at the top", [bt.getpixel((500, 1498))[0] > 250, bt.getpixel((500, 1))[0] < 5], [True, True])
lf = grad({"from": "left"})
check("gradient: from the left", [lf.getpixel((2, 700))[0] > 250, lf.getpixel((997, 700))[0] < 5], [True, True])
tl = grad({"angle": 135})  # from the top left corner area
check("gradient: an angle runs corner to corner", [50 < tl.getpixel((500, 750))[0] < 80, tl.getpixel((2, 2))[0] > tl.getpixel((997, 1497))[0]], [True, True])
two = grad({"from": "left", "color_end": "#0000FF", "opacity_end": 100})
check("gradient: a far-end colour and opacity", [two.getpixel((2, 700))[0] > 250, two.getpixel((997, 700))[2] > 250], [True, True])
check("gradient: an older one (no new keys) is as before", grad({"from": "top"}).getpixel((500, 1))[0] > 250, True)
check("check: gradient from left and a far-end colour pass", PT.check_template("T", {**PT.load_template("T"), "name": "T", "gradient": {"on": True, "from": "left", "angle": 30, "color_end": "#00FF00", "opacity_end": 20}}), [])
check("check: a bad far-end colour and angle are told", len(PT.check_template("T", {**PT.load_template("T"), "name": "T", "gradient": {"color_end": "green", "angle": "x"}})), 2)

# ---- drop shadows: a picture's own, and the label's own settings
def shadowed(o):
    cv = Image.new("RGBA", (400, 400), (255, 255, 255, 255)); P.overlay(cv, {"image": solid((200, 50, 50, 255)), "box": [100, 100, 100, 100], **o}, []); return cv
plain = shadowed({})
check("picture shadow: none by default", plain.getpixel((150, 250))[:3], (255, 255, 255))
sh = shadowed({"shadow": {"color": "#000000", "opacity": 100, "blur": 0, "distance": 50, "angle": 90}})
check("picture shadow: falls below the picture, the picture stays on top", [sh.getpixel((150, 230))[:3], sh.getpixel((150, 150))[:3], sh.getpixel((150, 300))[:3]], [(0, 0, 0), (200, 50, 50), (255, 255, 255)])
check("picture shadow: a normalised shadow keeps only what it should", PT._shadow({"color": "red", "opacity": 500, "blur": -3, "distance": "x", "angle": 10}), {"color": "#000000", "opacity": 100.0, "blur": 0.0, "distance": 10, "angle": 10.0})
start([pic("A")])
PT.save_from_design("T", {"overlays": [{**pic("A"), "shadow": {"color": "#112233", "opacity": 40, "blur": 5, "distance": 6, "angle": 45}}]})
check("picture shadow: saved with the picture", saved("overlays")[0]["shadow"], {"color": "#112233", "opacity": 40.0, "blur": 5.0, "distance": 6.0, "angle": 45.0})
PT.save_from_design("T", {"overlays": [pic("A")]})
check("picture shadow: off stores nothing", "shadow" in saved("overlays")[0], False)
check("check: a bad picture shadow is told", len(PT.check_template("T", {**PT.load_template("T"), "name": "T", "overlays": [{**pic("A"), "shadow": 5}]})), 1)
def label_px(lb):
    d0 = P.default_design({"kind": "season", "title": "X", "label": "S"}); d0["logo"]["style"] = "none"; d0["gradient"]["on"] = False
    d0["label"].update({"on": True, "text": "SEASON ONE", "size": 60, "color": "#FFFFFF", "shadow": True, **lb}); return P.draw(d0)[0]
fixed = label_px({}); own = label_px({"shadow_set": {"color": "#FF0000", "opacity": 100, "blur": 0, "distance": 30, "angle": 90}})
check("label shadow: its own colour and distance are used", [fixed.getpixel((500, 1500 * 94 // 100 + 40))[:3] != (255, 0, 0), any(own.getpixel((x, y))[:3] == (255, 0, 0) for x in range(380, 620, 2) for y in range(1410, 1480, 2))], [True, True])
with_label("Season Ten")
PT.save_from_design("T", {**base, "sample": {"kind": "season"}, "label": {"on": True, "text": "SEASON ONE", "font": "F", "size": 30, "spacing": 5, "color": "#FFFFFF", "y": 90, "shadow": True, "shadow_set": {"color": "#FF0000", "opacity": 50, "blur": 4, "distance": 3, "angle": 90}}})
check("label shadow: saved, and a poster gets it", PT.apply({"overlays": [], "logo": {}, "label": {}}, {**PT.load_template("T"), "name": "T"}, {"kind": "season", "season": 1})["label"]["shadow_set"]["color"], "#FF0000")

# a template saved earlier with the removed "Make black see-through" setting still loads, draws, and drops the key
f = os.path.join(PT.tdir(), "blk.png"); Image.new("RGBA", (100, 100), (0, 0, 0, 255)).save(f)
cv = Image.new("RGBA", (400, 400), (0, 0, 255, 255)); P.overlay(cv, {"image": f, "box": [0, 0, 100, 100], "black_clear": True}, [])
check("old black_clear key: ignored, the picture draws as it is", cv.getpixel((10, 50))[:3], (0, 0, 0))
start([pic("A")])
PT.save_from_design("T", {"overlays": [{**pic("A"), "black_clear": True}]})
check("old black_clear key: not saved again", "black_clear" in saved("overlays")[0], False)

# ---- extra texts
def texts_poster(texts, only=None):
    d0 = P.default_design({"kind": "season", "title": "X", "label": "S"}); d0["logo"]["style"] = "none"; d0["label"]["on"] = False; d0["gradient"]["on"] = False
    d0["texts"] = texts; return P.draw(d0, only=only)
T1 = {"text": "HELLO THERE", "font": "F", "size": 60, "spacing": 2, "color": "#FFFFFF", "upper": True, "x": 50, "y": 30, "width": 80}
img, _, bx = texts_poster([T1, {**T1, "text": "second", "y": 60, "align": "left", "x": 10}, {**T1, "text": "gone", "hidden": True}])
check("texts: drawn, with their ids; a hidden one isn't", sorted(bx), ["text0", "text1"])
check("texts: place and alignment", [abs((bx["text0"][0] + bx["text0"][2]) / 2 - 500) < 4, abs(bx["text1"][0] - 100) < 8, abs((bx["text1"][1] + bx["text1"][3]) / 2 - 900) < 40], [True, True, True])
img, _, bx = texts_poster([T1, {**T1, "y": 60}], only="text1")
check("texts: only one on its own, see-through", [sorted(bx), img.mode, img.getpixel((5, 5))[3]], [["text1"], "RGBA", 0])
check("texts: a clean item", PT._text_item({"text": "A", "size": 9999, "color": "x", "align": "up", "x": "n"}), {"text": "A", "font": "", "size": 600.0, "spacing": 0.0, "color": "#FFFFFF", "upper": False, "x": 50.0, "y": 50.0, "width": 80.0, "shadow": False, "hidden": False})
start([])
PT.save_from_design("T", {"texts": [T1, {**T1, "text": "two", "align": "right", "shadow": True, "shadow_set": {"color": "#000000", "opacity": 50, "blur": 4, "distance": 2, "angle": 90}}, "junk"]})
check("texts: saved with the template (a junk entry is dropped)", [len(saved("texts")), saved("texts")[1]["align"], saved("texts")[1]["shadow_set"]["opacity"]], [2, "right", 50.0])
tpx = {**PT.load_template("T"), "name": "T"}
check("texts: a poster gets them", [x["text"] for x in PT.apply({"overlays": [], "logo": {}, "label": {}, "texts": [{"text": "own"}]}, tpx, {"kind": "season", "season": 1})["texts"]], ["HELLO THERE", "two"])
check("texts: a template with none leaves the poster's own", PT.apply({"overlays": [], "logo": {}, "label": {}, "texts": [{"text": "own"}]}, {**tpx, "texts": []}, {"kind": "season", "season": 1})["texts"], [{"text": "own"}])
check("texts: their fonts count for 'fonts to add'", [x["font"] for x in PT.template_fonts(tpx)], ["F", "F"])
check("check: good texts pass", PT.check_template("T", tpx), [])
check("check: bad texts are told", len(PT.check_template("T", {**tpx, "texts": [{"size": "big", "color": "red"}, 5]})), 3)

# ---- pictures for some kinds of poster only
start([])
PT.save_from_design("T", {"overlays": [{**pic("A"), "kinds": ["show", "movie"]}, pic("B"), {**pic("C"), "kinds": ["season", "specials"]}, {**pic("D"), "kinds": ["show", "season", "specials", "movie", "collection"]}]})
tk = {**PT.load_template("T"), "name": "T"}
with open(PT.tpath("T"), "w") as f:
    json.dump(tk, f)
names = lambda kind, season=None: [o["name"] for o in PT.apply({"overlays": [], "logo": {}, "label": {}}, tk, {"kind": kind, "season": season})["overlays"]]
check("kinds: a show", names("show"), ["A", "B", "D"])
check("kinds: a season", names("season", 1), ["B", "C", "D"])
check("kinds: Specials is its own kind", names("season", 0), ["B", "C", "D"])
check("kinds: a movie, and a collection", [names("movie"), names("collection")], [["A", "B", "D"], ["B", "D"]])
check("kinds: a poster's copy doesn't carry them", [("kinds" in o) for o in PT.apply({"overlays": [], "logo": {}, "label": {}}, tk, {"kind": "show"})["overlays"]], [False, False, False])
check("kinds: all of them is stored as none", "kinds" in tk["overlays"][3], False)
sd = PT.sample_design("T")
check("kinds: the editor's sample lists them all, with their kinds", [(o["name"], o.get("kinds")) for o in sd["overlays"]], [("A", ["show", "movie"]), ("B", None), ("C", ["season", "specials"]), ("D", None)])
PT.save_from_design("T", {"overlays": [{**pic("A"), "kinds": ["movie", "bogus"]}, {**pic("B"), "kinds": []}]})
check("kinds: saved (bad ones dropped, empty = all)", [o.get("kinds") for o in saved("overlays")], [["movie"], None])
check("check: bad kinds are told", len(PT.check_template("T", {**PT.load_template("T"), "name": "T", "overlays": [{**pic("A"), "kinds": ["tv"]}]})), 1)
def painted(kind):
    f = os.path.join(PT.tdir(), "red.png"); Image.new("RGBA", (10, 10), (255, 0, 0, 255)).save(f)
    d0 = P.default_design({"kind": "season", "title": "X", "label": "S"}); d0["logo"]["style"] = "none"; d0["label"]["on"] = False; d0["gradient"]["on"] = False
    d0["overlays"] = [{"name": "R", "image": f, "box": [0, 0, 100, 100], "kinds": ["movie"]}]; d0["sample"] = {"kind": kind} if kind else None
    return P.draw(d0)[0].getpixel((50, 50))
check("kinds: the sample preview leaves out a picture for another kind", [painted("season"), painted("movie"), painted(None)], [(0, 0, 0), (255, 0, 0), (255, 0, 0)])

# a locked picture: the lock is kept on save and on the way back to the editor; an unlocked one stores nothing
start([A, B])
PT.save_from_design("T", {"overlays": [{**A, "locked": True}, {**B, "locked": False}]})
check("locked: stored only when on", [o.get("locked") for o in saved()], [True, None])
check("locked: kept in the saved file for the editor to load", [o.get("locked") for o in PT.load_template("T")["overlays"]], [True, None])

print("poster template tests: " + ("all passed" if not fails else f"{len(fails)} FAILED"))
sys.exit(1 if fails else 0)
