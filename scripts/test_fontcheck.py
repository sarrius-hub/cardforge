"""Unit tests for Check font (app/fontcheck.py, the char_map step in render.render and its two endpoints):
python3 scripts/test_fontcheck.py   Uses temporary folders and two tiny fonts made here; no server, Sonarr or NAS."""
import os
import sys
import tempfile

DATA = tempfile.mkdtemp()
FONTS = os.path.join(DATA, "fonts")
os.makedirs(FONTS)
os.environ["DATA_DIR"], os.environ["FONTS_DIR"] = DATA, FONTS
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fontTools.fontBuilder import FontBuilder  # noqa: E402
from fontTools.pens.ttGlyphPen import TTGlyphPen  # noqa: E402


def make_font(name, chars):
    """A font that draws a small box for each of `chars` (and a .notdef), so what it can and can't draw is exactly known."""
    order = [".notdef"] + ["g%04X" % ord(c) for c in chars]
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap({ord(c): "g%04X" % ord(c) for c in chars})
    pen = TTGlyphPen(None)
    pen.moveTo((50, 0)); pen.lineTo((50, 700)); pen.lineTo((550, 700)); pen.lineTo((550, 0)); pen.closePath()
    box = pen.glyph()
    fb.setupGlyf({g: box for g in order})
    fb.setupHorizontalMetrics({g: (600, 50) for g in order})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": name, "styleName": "Regular"})
    fb.setupOS2(sTypoAscender=800, sTypoDescender=-200, usWinAscent=800, usWinDescent=200)
    fb.setupPost()
    fb.save(os.path.join(FONTS, name + ".ttf"))


UP, LOW = "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"
make_font("Both", UP + LOW + " '.,-")   # plain letters, no accents, no &
make_font("Caps", UP + " .")           # capitals only

from app import fontcheck as FC  # noqa: E402
from app import render  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


def chars(res, font):
    return {c["ch"]: c for f in res if f["font"] == font for c in f["chars"]}


def T(*titles):
    return [{"show": "Show", "code": "S01E%02d" % (i + 1), "title": t} for i, t in enumerate(titles)]


def recipe(font, **title):
    return {"width": 640, "height": 360, "texts": [], "title": dict({"font": font, "size": 40, "x": 320, "align": "center", "color": "#ffffff",
            "one_line": {"baseline": 300}, "two_lines": {"baseline": 250, "leading": 45}}, **title)}


# what a font can't draw, and the stand-in for it
res = FC.check(recipe("Both"), T("Salt & Pepper", "Café Éclair", "Straße", "中", "Plain Title", "A|B"))
got = chars(res, "Both")
check("found", res[0]["found"], True)
check("plain text is fine", [c for c in "SaltPepperCfclairStre PlainTitle" if c in got], [])
check("& -> and", got["&"]["suggest"], "and")
check("accent -> base letter", got["é"]["suggest"], "e")
check("capital accent -> base letter", got["É"]["suggest"], "E")
check("sharp s -> its case variant", got["ß"]["suggest"], "SS")
check("no stand-in", got["中"]["suggest"], None)
check("code", got["中"]["code"], "U+4E2D")
check("break mark is not a character", "|" in got, False)
check("which episodes", [(e["code"], e["title"]) for e in got["&"]["eps"]], [("S01E01", "Salt & Pepper")])
res2 = FC.check(recipe("Both"), T("Salt & Pepper", "Tom & Jerry", "Caf\u00e9"))
check("most affected first", [(c["ch"], len(c["eps"])) for c in res2[0]["chars"]], [("&", 2), ("\u00e9", 1)])

# the template's letter case counts: a capitals-only font has no trouble with lower case when the template is ALL CAPS
check("caps template, lower case text", chars(FC.check(recipe("Caps", case="upper"), T("hello there")), "Caps"), {})
lower = chars(FC.check(recipe("Caps"), T("hello")), "Caps")
check("as-written template, capitals-only font", sorted(lower), ["e", "h", "l", "o"])
check("its case variant is the stand-in", lower["h"]["suggest"], "H")

# a font that isn't installed
nf = FC.check(recipe("No Such Font"), T("Caf\u00e9"))
check("missing font", (nf[0]["found"], nf[0]["chars"]), (False, []))

# every font the title uses, and a text that shows {title}; plain texts and hidden ones aren't checked
r = recipe("Both", under=[{"font": "Caps"}, {"font": "Both", "hidden": True}])
r["texts"] = [{"text": "Season {season}", "font": "Caps"}, {"text": "{title}!", "font": "Both", "hidden": True}, {"text": "{title}", "font": "Caps", "case": "upper"}]
check("fonts checked", FC.title_uses(r), [("Both", ""), ("Caps", ""), ("Caps", "upper")])
two = FC.check(r, T("Caf\u00e9"))
check("per font", sorted(f["font"] for f in two), ["Both", "Caps"])
check("one stand-in that suits every font", chars(two, "Both")["\u00e9"]["suggest"], "E")
check("the same stand-in is offered under each font", chars(two, "Caps")["\u00e9"]["suggest"], "E")

# an accepted replacement is shown as such, and used when a card is drawn
rm = dict(recipe("Both"), char_map={"&": "and"})
check("mapped is reported", chars(FC.check(rm, T("A & B")), "Both")["&"]["mapped"], "and")
check("apply_char_map", FC.apply_char_map("Salt & Pepper & Co", {"&": "and", "x": ""}), "Salt and Pepper and Co")
check("apply_char_map: no map / bad map", (FC.apply_char_map("A & B", None), FC.apply_char_map("A & B", {"&": 5}), FC.apply_char_map("", {"&": "x"})), ("A & B", "A & B", ""))


def card(rec, title):
    img, warn = render.render(rec, None, render.context("S", 1, 1, title))
    return img.tobytes(), warn


plain, _ = card(recipe("Both"), "SALT & PEPPER")
mapped, _ = card(rm, "SALT & PEPPER")
spelled, _ = card(recipe("Both"), "SALT and PEPPER")
check("without a map the & is not drawn like 'and'", plain != spelled, True)
check("with the map the card is drawn as if the title said 'and'", mapped == spelled, True)

# the endpoints (Sonarr stood in for by a list of episodes)
from fastapi.testclient import TestClient  # noqa: E402

from app import main as M  # noqa: E402
from app import settings as _settings; _settings.save({"SETUP_DONE": "1"})  # an installed app, not one in first-run setup  # noqa: E402
c = TestClient(M.app, headers={"X-CardForge": "1"})
M.recipe_dir()
M.write_json(os.path.join(M.recipe_dir(), "Mine.json"), recipe("Both"))
M.write_json(M.dpath("shows", "1.json"), {"recipe": "Mine", "episodes": {"S01E02": {"title": "Edited & Fixed"}, "S01E03": {"skip": True}, "S02E01": {"recipe": "Default"}}})
M.write_json(M.dpath("shows", "2.json"), {"recipe": "Default", "episodes": {"S01E01": {"recipe": "Mine"}}})
M._cache["series"] = (M.time.time(), [{"id": i, "title": "Show %d" % i} for i in (1, 2, 4)])
EPS = {1: [(1, 1, "Caf\u00e9"), (1, 2, "Original"), (1, 3, "Skipped \u00e9"), (2, 1, "Other template \u00e9")], 2: [(1, 1, "One \u00f1"), (1, 2, "Two \u00f1")]}
M.sonarr = lambda path, **kw: [{"seasonNumber": s, "episodeNumber": e, "title": t} for s, e, t in EPS.get(kw["seriesId"], [])]
M.series = lambda sid: {"title": "Show %d" % sid}
check("shows using a template", c.get("/api/recipes/Mine/font-check-shows").json(), [{"id": 1, "title": "Show 1"}, {"id": 2, "title": "Show 2"}])
check("Default: a show with no template of its own, and one episode on another", [s["id"] for s in c.get("/api/recipes/Default/font-check-shows").json()], [1, 2, 4])
a = c.post("/api/recipes/Mine/font-check", json={"sid": 1}).json()
check("one show: its titles (edited one in, skipped and other-template ones out)", (a["episodes"], sorted((x["ch"], [e["code"] for e in x["eps"]]) for x in a["fonts"][0]["chars"])),
      (2, [("&", ["S01E02"]), ("\u00e9", ["S01E01"])]))
b = c.post("/api/recipes/Mine/font-check", json={"sid": 2}).json()
check("another show: only the episode on this template", (b["episodes"], [x["ch"] for x in b["fonts"][0]["chars"]]), (1, ["\u00f1"]))
live = c.post("/api/recipes/Mine/font-check", json={"sid": 2, "recipe": recipe("Caps")}).json()
check("the editor's template is the one checked", live["fonts"][0]["font"], "Caps")

# invisible format characters (soft hyphen, zero-width space) are not reported
check("format characters ignored", chars(FC.check(recipe("Both"), T("Soft\u00adHyphen", "Zero\u200bWidth")), "Both"), {})
# a stand-in is checked against every font the title uses, even one that has the character
only = FC.check(dict(recipe("Both"), title=dict(recipe("Both")["title"], under=[{"font": "Caps"}])), T("Mixed \u00e8"))
check("stand-in suits all fonts", chars(only, "Both")["\u00e8"]["suggest"], "E")

# a double episode: one card, its settings under the first episode's code, its title the parts joined
M.write_json(M.dpath("shows", "5.json"), {"recipe": "Mine", "episodes": {"S03E01-E02": {"title": "Caf\u00e9 Double"}, "S03E04": {"skip": True}}})
M._cache["series"][1].append({"id": 5, "title": "Show 5"})
EPS[5] = [(3, 1, "Part A \u00e9", 77), (3, 2, "Part B \u00e9", 77), (3, 3, "Solo \u00f1", 78), (3, 4, "Skipped \u00f1", 79)]
M.sonarr = lambda path, **kw: [{"seasonNumber": s_, "episodeNumber": e, "title": t, **({"episodeFileId": f[0]} if f else {})} for s_, e, t, *f in EPS.get(kw["seriesId"], [])]
five = c.post("/api/recipes/Mine/font-check", json={"sid": 5}).json()
check("double episode: one card, edited title, skipped one left out", (five["episodes"], sorted((x["ch"], [(e["code"], e["title"]) for e in x["eps"]]) for x in five["fonts"][0]["chars"])),
      (2, [("\u00e9", [("S03E01-E02", "Caf\u00e9 Double")]), ("\u00f1", [("S03E03", "Solo \u00f1")])]))

print("font check tests:", "FAILED " + ", ".join(fails) if fails else "all passed")
sys.exit(1 if fails else 0)
