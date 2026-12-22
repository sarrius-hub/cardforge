"""Import of a template zip (Design -> Card templates / Poster templates -> Import; app/templatezip.py): python3 scripts/test_templatezip_import.py
Temporary folders only; no server, Sonarr or NAS. "Machines" are separate data / fonts / pictures folders that the test switches between:
a template is exported on machine A (the real export code, with fonts) and imported on machine B, C ... through the real endpoints."""
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import zipfile

ROOT = tempfile.mkdtemp()
os.environ["DATA_DIR"] = os.path.join(ROOT, "start")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PIL import Image  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import main as M  # noqa: E402
from app import postertemplates as PT  # noqa: E402
from app import render, settings, templatestore, templatezip  # noqa: E402
settings.save({"SETUP_DONE": "1"})  # an installed app, not one in first-run setup
c = TestClient(M.app, headers={"X-CardForge": "1"})

fails = []
BUILTIN_FONT = os.path.join(os.path.dirname(render.__file__), "builtin", "fonts", "Montserrat-Regular.ttf")
OTHER_FONT = os.path.join(os.path.dirname(render.__file__), "builtin", "fonts", "Montserrat-SemiBold.ttf")


def check(label, got, want=True):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", str(got)[:400], "\n   want", str(want)[:400])


def machine(name):
    """Switches to a fresh machine: its own data, fonts and template pictures folders. Returns its data folder."""
    base = os.path.join(ROOT, name)
    for d in ("data", "fonts", "assets"):
        os.makedirs(os.path.join(base, d), exist_ok=True)
    settings.DATA = os.path.join(base, "data")
    render.FONT_DIRS[0] = os.path.join(base, "fonts")
    render.ASSET_DIRS[0] = os.path.join(base, "assets")
    render._font.cache_clear()
    render.font_index(refresh=True)
    settings.save({"SETUP_DONE": "1"})  # an installed app, not one in first-run setup (kept in the data folder)
    M.recipe_dir()  # the built-in Default template copied in, so a before / after listing is steady
    PT.tdir()
    return base


def snapshot(base):
    out = {}
    for root, _, files in os.walk(base):
        for f in files:
            p = os.path.join(root, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, base)] = fh.read()
    return out


def png(path, colour):
    Image.new("RGBA", (24, 16), colour).save(path)
    return open(path, "rb").read()


def make_zip(entries):
    """entries: {name: bytes} or {name: ZipInfo-with-data tuple}."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, v in entries.items():
            if isinstance(v, tuple):
                z.writestr(v[0], v[1])
            else:
                z.writestr(n, v)
    return buf.getvalue()


def post(url, data, filename="t.zip", name=None):
    return c.post(url, files={"file": (filename, data)}, data={"name": name} if name else {})


import re
from fontTools.ttLib import TTFont


def renamed_font(source, ps_name):
    """A copy of a real font whose full and PostScript names are `ps_name` (so a name that another font already has, or a new one)."""
    f = TTFont(source)
    for rec in f["name"].names:
        if rec.nameID in (4, 6):
            rec.string = ps_name
    buf = io.BytesIO()
    f.save(buf)
    return buf.getvalue()


ZING = renamed_font(BUILTIN_FONT, "Zing Test Face")  # a font no other machine has
CARD, POSTER = "/api/recipes/import", "/api/poster-templates"

# ================================================================ machine A: a card template to export
A = machine("A")
open(os.path.join(render.FONT_DIRS[0], "Zing Test.ttf"), "wb").write(ZING)
render.font_index(refresh=True)
a_png = png(os.path.join(render.ASSET_DIRS[0], "band.png"), (200, 30, 30, 255))
b_png = png(os.path.join(render.ASSET_DIRS[0], "grain.png"), (30, 30, 200, 255))
rec = M.load_recipe("Default")
rec["name"] = "Round Trip"
rec["overlays"] = [{"image": "band.png", "x": 0, "y": 100, "opacity": 0.5, "label": "band"}]
rec["title"]["texture"] = {"image": "grain.png", "scale": 1, "x": 0, "y": 0}
rec["texts"][0]["font"] = "Zing Test"
M.write_json(os.path.join(M.recipe_dir(), "Round Trip.json"), rec)
psd_bytes = b"8BPS\x00\x01" + b"\x00" * 40
os.makedirs(os.path.dirname(M.psd_copy("cards", "Round Trip")), exist_ok=True)
open(M.psd_copy("cards", "Round Trip"), "wb").write(psd_bytes)


def card_zip(name, with_fonts=True):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        M._card_zip(z, name, with_fonts)
    return buf.getvalue()


full = card_zip("Round Trip")
zn = zipfile.ZipFile(io.BytesIO(full)).namelist()
check("the export has the pieces", all(n in zn for n in ("Round Trip.json", "Round Trip.psd", "assets/band.png", "assets/grain.png", "fonts/Zing Test.ttf", "fonts.txt")))

# ================================================================ machine B: round trip
B = machine("B")
check("B starts without them", "Zing Test" in render.font_index(), False)
r = post(CARD, full)
check("zip import answers", r.status_code, 200)
j = r.json()
check("imported under its own name", j["name"], "Round Trip")
check("recipe JSON equal", json.load(open(os.path.join(M.recipe_dir(), "Round Trip.json"), encoding="utf-8")), rec)
check("pictures present, same bytes", (open(os.path.join(render.ASSET_DIRS[0], "band.png"), "rb").read(), open(os.path.join(render.ASSET_DIRS[0], "grain.png"), "rb").read()), (a_png, b_png))
check("the font was added", open(os.path.join(render.FONT_DIRS[0], "Zing Test.ttf"), "rb").read(), ZING)
check("the font is known at once", "zing test" in render.font_index())
check("the PSD copy was kept", open(M.psd_copy("cards", "Round Trip"), "rb").read(), psd_bytes)
check("no missing-font note", [n for n in j["notes"] if n.startswith("Upload these fonts")], [])
check("notes say what was added", any("Zing Test.ttf" in n for n in j["notes"]), True)
check("it is in the list", "Round Trip" in c.get("/api/recipes").json())
img, warns = render.render(M.load_recipe("Round Trip"), Image.new("RGB", (1280, 720), "grey"), {"title": "Hello", "season": 1, "episode": 2})
check("it draws with no font warning", (img.size, [w for w in warns if "ont" in str(w)]), ((1280, 720), []))

# the name is taken: 409, nothing changed; a name chosen on the page imports it
before = snapshot(B)
r = post(CARD, full)
check("taken: 409", r.status_code, 409)
check("taken: the name is machine readable", r.json().get("exists"), "Round Trip")
check("taken: plain message", "already exists" in r.json()["error"], True)
check("taken: nothing changed", snapshot(B), before)
r = post(CARD, full, name="Round Trip 2")
check("chosen name imports", (r.status_code, r.json().get("name")), (200, "Round Trip 2"))
check("chosen name is in the JSON", json.load(open(os.path.join(M.recipe_dir(), "Round Trip 2.json"), encoding="utf-8"))["name"], "Round Trip 2")
check("the first one is untouched", json.load(open(os.path.join(M.recipe_dir(), "Round Trip.json"), encoding="utf-8")), rec)
check("Default can't be replaced", post(CARD, make_zip({"Default.json": json.dumps(rec)})).status_code, 409)
# a show gets it as its template through the show page's import
M.write_json(M.dpath("shows", "9.json"), {"episodes": {}})
r = post("/api/show/9/template", make_zip({"Show One.json": json.dumps(dict(rec, name="Show One")), "assets/band.png": a_png}))
check("show import of a zip", (r.status_code, r.json().get("name"), r.json().get("default")), (200, "Show One", "Show One"))
check("show now lists it", M.show_cfg(9)["templates"], ["Show One"])
check("show import: taken is 409 with the name", (post("/api/show/9/template", make_zip({"Show One.json": json.dumps(dict(rec, name="Show One"))})).json().get("exists")), "Show One")

# ================================================================ machine C: clashes
C = machine("C")
mine = png(os.path.join(render.ASSET_DIRS[0], "band.png"), (10, 200, 10, 255))  # his own, different
open(os.path.join(render.FONT_DIRS[0], "Zing Test.ttf"), "wb").write(open(OTHER_FONT, "rb").read())  # his font with that name, different
render.font_index(refresh=True)
r = post(CARD, full)
check("clash import ok", r.status_code, 200)
got = json.load(open(os.path.join(M.recipe_dir(), "Round Trip.json"), encoding="utf-8"))
check("clashing picture got a new name and the reference follows", got["overlays"][0]["image"], "band (2).png")
check("the other picture kept its name", got["title"]["texture"]["image"], "grain.png")
check("the new picture holds the zip's bytes", open(os.path.join(render.ASSET_DIRS[0], "band (2).png"), "rb").read(), a_png)
check("his picture is untouched", open(os.path.join(render.ASSET_DIRS[0], "band.png"), "rb").read(), mine)
check("his font is kept", open(os.path.join(render.FONT_DIRS[0], "Zing Test.ttf"), "rb").read(), open(OTHER_FONT, "rb").read())
notes_c = r.json()["notes"]
check("notes say both", any("band (2).png" in n for n in notes_c) and any("already has a font with the name of" in n and "Zing Test.ttf" in n for n in notes_c), True)
check("pictures that were not in the way are in", open(os.path.join(render.ASSET_DIRS[0], "grain.png"), "rb").read(), b_png)
# a second clash goes to (3), never over (2)
open(os.path.join(render.ASSET_DIRS[0], "band (2).png"), "wb").write(mine)
os.remove(os.path.join(M.recipe_dir(), "Round Trip.json"))
r = post(CARD, full)
check("(3) when (2) is taken", json.load(open(os.path.join(M.recipe_dir(), "Round Trip.json"), encoding="utf-8"))["overlays"][0]["image"], "band (3).png")
check("(2) untouched", open(os.path.join(render.ASSET_DIRS[0], "band (2).png"), "rb").read(), mine)

# the same picture already there: kept, not copied again
D = machine("D")
open(os.path.join(render.ASSET_DIRS[0], "band.png"), "wb").write(a_png)
before_names = sorted(os.listdir(render.ASSET_DIRS[0]))
r = post(CARD, full)
check("same picture: no copy", sorted(os.listdir(render.ASSET_DIRS[0])), sorted(before_names + ["grain.png"]))
check("same picture: reference unchanged", json.load(open(os.path.join(M.recipe_dir(), "Round Trip.json"), encoding="utf-8"))["overlays"][0]["image"], "band.png")

# a zip with no fonts: the missing-font note, like the PSD import's
E = machine("E")
r = post(CARD, make_zip({"Round Trip.json": json.dumps(rec), "assets/band.png": a_png, "assets/grain.png": b_png}))
check("no fonts: note names the missing font", [n for n in r.json()["notes"] if n.startswith("Upload these fonts")], ["Upload these fonts on the Fonts page: Zing Test"])
check("no PSD in the zip: no PSD copy", os.path.exists(M.psd_copy("cards", "Round Trip")), False)
# everything inside one folder, and Finder's junk, is fine
F = machine("F")
r = post(CARD, make_zip({"folder/Round Trip.json": json.dumps(rec), "folder/assets/band.png": a_png, "folder/assets/grain.png": b_png,
                         "__MACOSX/folder/._x": b"junk", "folder/.DS_Store": b"junk", "folder/assets/._band.png": b"junk"}))
check("one folder + Finder junk", (r.status_code, r.json().get("name")), (200, "Round Trip"))

# ================================================================ refusals: each leaves nothing on disk
G = machine("G")
good_json = json.dumps(rec)


def refused(label, data, status=(400, 413), msg=None, url=CARD):
    before = snapshot(G)
    r = post(url, data)
    ok = r.status_code in status and (msg is None or msg in r.json().get("error", ""))
    check("refused: " + label, ok, True)
    if not ok:
        print("   got", r.status_code, r.text[:200])
    check("nothing written: " + label, snapshot(G), before)


def info(name, mode=0o100644, system=3, flags=0):
    zi = zipfile.ZipInfo(name)
    zi.create_system, zi.external_attr, zi.flag_bits = system, mode << 16, flags
    return zi


refused("absolute path", make_zip({"/Round Trip.json": good_json}), msg="top of a drive")
refused("a path with ..", make_zip({"../Round Trip.json": good_json}), msg="goes up")
refused("a path with .. inside", make_zip({"assets/../x.png": a_png, "Round Trip.json": good_json}), msg="goes up")
refused("backslash", make_zip({"x": ("assets\\band.png", a_png), "Round Trip.json": good_json}), msg="backslash")
nul = make_zip({"x": ("assets/bandXpng", a_png), "Round Trip.json": good_json}).replace(b"bandXpng", b"band\x00png")  # zipfile won't write a NUL itself
refused("NUL in a name", nul, msg="hidden character")
refused("symlink entry", make_zip({"x": (info("assets/band.png", 0o120777), "../../etc/passwd"), "Round Trip.json": good_json}), msg="link")
def encrypted(data):
    """The zip with the "encrypted" flag set in every header (zipfile can't write one itself)."""
    b = bytearray(data)
    for sig, off in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        i = b.find(sig)
        while i >= 0:
            b[i + off] |= 1
            i = b.find(sig, i + 4)
    return bytes(b)


refused("password protected", encrypted(make_zip({"Round Trip.json": good_json})), msg="password")
refused("two template files", make_zip({"a.json": good_json, "b.json": good_json}), msg="2 template files")
refused("no template file", make_zip({"assets/band.png": a_png, "fonts.txt": "x"}), msg="no template file")
refused("bad JSON", make_zip({"t.json": "{not json"}), msg="not valid JSON")
refused("JSON that isn't an object", make_zip({"t.json": "[1, 2]"}), msg="isn't a CardForge template")
refused("neither kind", make_zip({"t.json": json.dumps({"foo": 1})}), msg="isn't a CardForge template")
for bad in ("../x.png", "/etc/passwd", "sub/band.png", "C:\\x.png", "a\\b.png"):
    refused("picture named " + bad, make_zip({"t.json": json.dumps(dict(rec, overlays=[{"image": bad}]))}), msg="plain file name")
refused("a fake picture", make_zip({"Round Trip.json": good_json, "assets/band.png": b"this is not a png", "assets/grain.png": b_png}), msg="isn't a picture")
refused("a fake font", make_zip({"Round Trip.json": good_json, "assets/band.png": a_png, "assets/grain.png": b_png, "fonts/Zing.ttf": b"not a font"}), msg="isn't a font")
refused("many entries", make_zip({f"assets/f{i}.png": b"x" for i in range(templatezip.MAX_FILES + 1)} | {"t.json": good_json}), msg="at most")
# a zip bomb by its declared size (the limit is lowered so the test stays small), and by what is really read
old = templatezip.MAX_UNPACKED
templatezip.MAX_UNPACKED = 20000
refused("declared size too big", make_zip({"Round Trip.json": good_json, "fonts/x.ttf": b"\0" * 30000}), msg="unpacks to")
templatezip.MAX_UNPACKED = old
big_pic = io.BytesIO()
Image.new("1", (11000, 11000)).save(big_pic, "PNG")  # 121 megapixels, a small file
refused("too many pixels", make_zip({"Round Trip.json": good_json, "assets/band.png": big_pic.getvalue(), "assets/grain.png": b_png}), msg="too big")
refused("empty zip", make_zip({}), msg="empty")
# not a zip at all, even with a .zip name: it takes the PSD path (as before) and fails there
before = snapshot(G)
r = post(CARD, b"definitely not a zip, nor a PSD", filename="x.zip")
check("a fake .zip falls to the PSD path", (r.status_code, "Couldn't read that PSD" in r.json()["error"]), (400, True))
check("a fake .zip writes nothing", {k: v for k, v in snapshot(G).items() if not k.startswith("data/psd")}, {k: v for k, v in before.items() if not k.startswith("data/psd")})
check("a real zip with another name is still a zip", post(CARD, full, filename="whatever.psd", name="By content").status_code, 200)
check("a template that names a plugin layout imports as it is", post(CARD, make_zip({"P.json": json.dumps(dict(rec, name="P", profile="some-plugin"))})).status_code, 200)
check("... with its profile", json.load(open(os.path.join(M.recipe_dir(), "P.json"), encoding="utf-8")).get("profile"), "some-plugin")

# ================================================================ poster templates
PA = machine("PA")
PT._blank("Poster One")
t = templatestore.read(PT.POSTER, "Poster One")
pdir = os.path.join(PT.tdir(), "Poster One")
os.makedirs(os.path.join(pdir, "sub"))
p1 = png(os.path.join(pdir, "001.png"), (255, 0, 0, 255))
p2 = png(os.path.join(pdir, "sub", "002.png"), (0, 255, 0, 255))
t["overlays"] = [{"name": "band", "image": os.path.join(pdir, "001.png"), "box": [0, 0, 100, 100]}]
t["logos"] = [{"name": "Net - white", "image": os.path.join(pdir, "sub", "002.png"), "box": [10, 10, 80, 40]}]
t["title"]["font"] = "Zing Test"
open(os.path.join(render.FONT_DIRS[0], "Zing Test.ttf"), "wb").write(ZING)
render.font_index(refresh=True)
templatestore.write(PT.POSTER, "Poster One", t)
os.makedirs(os.path.dirname(M.psd_copy("posters", "Poster One")), exist_ok=True)
open(M.psd_copy("posters", "Poster One"), "wb").write(psd_bytes)


def poster_zip(name, fonts=True):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        PT._poster_zip(z, name, fonts)
    return buf.getvalue()


pz = poster_zip("Poster One")
pn = zipfile.ZipFile(io.BytesIO(pz)).namelist()
check("the poster export has the pieces", all(n in pn for n in ("Poster One.json", "Poster One.psd", "Poster One/001.png", "Poster One/sub/002.png", "fonts/Zing Test.ttf")))
PB = machine("PB")
r = post(POSTER, pz)
check("poster zip import answers", (r.status_code, r.json().get("name"), r.json().get("overlays"), r.json().get("logos")), (200, "Poster One", 1, 1))
got = templatestore.read(PT.POSTER, "Poster One")
npd = os.path.join(PT.tdir(), "Poster One")
check("poster pictures point at this machine", (got["overlays"][0]["image"], got["logos"][0]["image"]), (os.path.join(npd, "001.png"), os.path.join(npd, "sub", "002.png")))
check("poster pictures hold the same bytes", (open(os.path.join(npd, "001.png"), "rb").read(), open(os.path.join(npd, "sub", "002.png"), "rb").read()), (p1, p2))
check("poster pictures are usable (the core's own check)", PT.picture_ok(got["overlays"][0]["image"]) and PT.picture_ok(got["logos"][0]["image"]))
t2 = dict(t, overlays=[dict(t["overlays"][0], image=got["overlays"][0]["image"])], logos=[dict(t["logos"][0], image=got["logos"][0]["image"])])
check("poster JSON equal apart from the pictures' folder and missing_fonts", {k: v for k, v in got.items()}, t2)
check("poster font added, PSD kept", (os.path.isfile(os.path.join(render.FONT_DIRS[0], "Zing Test.ttf")), open(M.psd_copy("posters", "Poster One"), "rb").read()), (True, psd_bytes))
check("poster is in the list", any(x["name"] == "Poster One" for x in c.get("/api/poster-templates").json()))
before = snapshot(PB)
r = post(POSTER, pz)
check("poster taken: 409 with the name", (r.status_code, r.json().get("exists")), (409, "Poster One"))
check("poster taken: nothing changed", snapshot(PB), before)
r = post(POSTER, pz, name="Poster Two")
check("poster chosen name", (r.status_code, r.json().get("name")), (200, "Poster Two"))
check("poster two points at its own folder", templatestore.read(PT.POSTER, "Poster Two")["overlays"][0]["image"], os.path.join(PT.tdir(), "Poster Two", "001.png"))
check("poster one untouched", templatestore.read(PT.POSTER, "Poster One"), got)
# a leftover folder with that name but no template file: also taken (never merged into)
os.makedirs(os.path.join(PT.tdir(), "Ghost"))
open(os.path.join(PT.tdir(), "Ghost", "keep.png"), "wb").write(p1)
check("poster name with a leftover folder is taken", post(POSTER, pz, name="Ghost").status_code, 409)
check("leftover folder untouched", os.listdir(os.path.join(PT.tdir(), "Ghost")), ["keep.png"])
# a PSD-less poster zip, no fonts, with a plugin kind it doesn't have: imported as it is
bare = {**t, "name": "Kinded", "kind": "some-plugin-kind"}
bare["overlays"], bare["logos"] = [{"name": "o", "image": "/elsewhere/Kinded/001.png", "box": [0, 0, 10, 10]}], []
r = post(POSTER, make_zip({"Kinded.json": json.dumps(bare), "Kinded/001.png": p1}))
check("poster of a plugin kind imports as it is", (r.status_code, templatestore.read(PT.POSTER, "Kinded").get("kind")), (200, "some-plugin-kind"))
check("the path of another machine was repointed", templatestore.read(PT.POSTER, "Kinded")["overlays"][0]["image"], os.path.join(PT.tdir(), "Kinded", "001.png"))
check("no PSD copy when the zip had none", os.path.exists(M.psd_copy("posters", "Kinded")), False)

PG = machine("PG")
pj = json.dumps({**t, "name": "Poster One"})


def refused_p(label, data, msg=None):
    refused(label, data, msg=msg, url=POSTER)


# the poster's pictures are in the poster's own folder, so the unsafe-path refusals apply to it too
G = PG
refused_p("poster: absolute path", make_zip({"/Poster One.json": pj}), msg="top of a drive")
refused_p("poster: ..", make_zip({"Poster One.json": pj, "Poster One/../x.png": p1}), msg="goes up")
refused_p("poster: symlink", make_zip({"x": (info("Poster One/001.png", 0o120777), "/etc/passwd"), "Poster One.json": pj}), msg="link")
refused_p("poster: two template files", make_zip({"a.json": pj, "b.json": pj}), msg="2 template files")
refused_p("poster: a picture that is not in the zip", make_zip({"Poster One.json": pj}), msg="isn't in the zip")
refused_p("poster: a picture named by a path outside", make_zip({"Poster One.json": json.dumps({**t, "overlays": [{"name": "x", "image": "/etc/passwd", "box": [0, 0, 5, 5]}]})}), msg="isn't in the zip")
refused_p("poster: a fake picture", make_zip({"Poster One.json": pj, "Poster One/001.png": b"nope", "Poster One/sub/002.png": p2}), msg="isn't a picture")
refused_p("poster: a fake font", make_zip({"Poster One.json": pj, "Poster One/001.png": p1, "Poster One/sub/002.png": p2, "fonts/Zing.ttf": b"nope"}), msg="isn't a font")
bad_box = json.dumps({**t, "overlays": [{"name": "x", "image": "/a/Poster One/001.png", "box": [0, 0]}]})
refused_p("poster: the editor's own check (a bad box)", make_zip({"Poster One.json": bad_box, "Poster One/001.png": p1, "Poster One/sub/002.png": p2}), msg="isn't valid")
refused_p("poster: not JSON", make_zip({"t.json": "nope"}), msg="not valid JSON")

# ================================================================ the wrong kind of template
cardz = make_zip({"Round Trip.json": good_json, "assets/band.png": a_png, "assets/grain.png": b_png})  # no PSD, no fonts
posterz = make_zip({"Poster One.json": pj, "Poster One/001.png": p1, "Poster One/sub/002.png": p2})  # no PSD, no fonts
refused("a poster template on the card page", posterz, status=(400,), msg="This is a poster template. Use Import on Design → Poster templates.", url=CARD)
refused("a card template on the poster page", cardz, status=(400,), msg="This is a card template. Use Import on Design → Card templates.", url=POSTER)
refused("a poster template on the show page's import", posterz, status=(400,), msg="This is a poster template.", url="/api/show/9/template")
refused("neither kind on the poster page", make_zip({"t.json": json.dumps({"foo": 1})}), status=(400,), msg="isn't a CardForge template", url=POSTER)
PH = machine("PH")
check("a PSD-less card zip imports on the card page", (post(CARD, cardz).status_code, os.path.exists(M.psd_copy("cards", "Round Trip"))), (200, False))
check("a PSD-less poster zip imports on the poster page", (post(POSTER, posterz).status_code, os.path.exists(M.psd_copy("posters", "Poster One"))), (200, False))
# the PSD import is as it was: a PSD that can't be read is the same refusal
r = post(CARD, b"8BPS junk", filename="x.psd", name="Nothing")
check("PSD import unchanged: bad PSD", (r.status_code, "Couldn't read that PSD" in r.json()["error"]), (400, True))
r = post(POSTER, b"8BPS junk", filename="x.psd", name="Nothing")
check("poster PSD import unchanged: bad PSD", (r.status_code, "Couldn't read" in r.json()["error"]), (400, True))
r = post(POSTER, b"not a zip", filename="x.zip")
check("poster: a fake .zip is not taken for a PSD", (r.status_code, "Choose a Photoshop file" in r.json()["error"]), (400, True))


# ================================================================ review fixes
# ---- 1. a font from a zip can't take over a name that is already in use
H = machine("H")
idx0 = dict(render.font_index(refresh=True))
evil = renamed_font(BUILTIN_FONT, "Montserrat-ExtraBold")  # its PostScript name is a built-in font's
fresh = renamed_font(BUILTIN_FONT, "Brand New Face")
spare = renamed_font(BUILTIN_FONT, "Never Used Face")
r1 = dict(rec, name="Fonty")
r1["texts"] = [dict(rec["texts"][0], font="evil"), dict(rec["texts"][1], font="fresh")]
r1["title"] = dict(rec["title"], font="Brand New Face")
r = post(CARD, make_zip({"Fonty.json": json.dumps(r1), "assets/band.png": a_png, "assets/grain.png": b_png,
                         "fonts/evil.ttf": evil, "fonts/fresh.ttf": fresh, "fonts/spare.ttf": spare}))
check("fonts: import ok", r.status_code, 200)
idx1 = render.font_index()
check("fonts: a name that exists still finds the same file", idx1["montserrat-extrabold"], idx0["montserrat-extrabold"])
check("fonts: nothing that existed changed", {k: v for k, v in idx1.items() if k in idx0} == idx0, True)
check("fonts: the clashing font is not installed", os.path.exists(os.path.join(render.FONT_DIRS[0], "evil.ttf")), False)
check("fonts: the new font it uses is installed", os.path.exists(os.path.join(render.FONT_DIRS[0], "fresh.ttf")), True)
check("fonts: an unused font is not installed", os.path.exists(os.path.join(render.FONT_DIRS[0], "spare.ttf")), False)
nn = r.json()["notes"]
check("fonts: notes say so", (any("evil.ttf" in n and "already has a font" in n for n in nn), any("spare.ttf" in n and "doesn't use" in n for n in nn), any("Added the fonts fresh.ttf" in n for n in nn)), (True, True, True))
# two zip fonts that would both answer to one new name: only the first goes in
r2 = dict(rec, name="Twins")
r2["texts"] = [dict(rec["texts"][0], font="twin-a"), dict(rec["texts"][1], font="twin-b")]
twin = renamed_font(BUILTIN_FONT, "Twin Face")
r = post(CARD, make_zip({"Twins.json": json.dumps(r2), "assets/band.png": a_png, "assets/grain.png": b_png, "fonts/twin-a.ttf": twin, "fonts/twin-b.ttf": twin}))
check("fonts: the second twin is left out", (os.path.exists(os.path.join(render.FONT_DIRS[0], "twin-a.ttf")), os.path.exists(os.path.join(render.FONT_DIRS[0], "twin-b.ttf"))), (True, False))
# the same rule for a poster template's fonts
pt = {**t, "name": "Fonty P", "overlays": [], "logos": [], "title": dict(t["title"], font="evil")}
before_idx = dict(render.font_index(refresh=True))
r = post(POSTER, make_zip({"Fonty P.json": json.dumps(pt), "fonts/evil.ttf": evil, "fonts/spare.ttf": spare}))
check("fonts: poster zip import ok, clashing font not installed", (r.status_code, os.path.exists(os.path.join(render.FONT_DIRS[0], "evil.ttf")), os.path.exists(os.path.join(render.FONT_DIRS[0], "spare.ttf"))), (200, False, False))
check("fonts: poster import changed no name", {k: v for k, v in render.font_index().items() if k in before_idx} == before_idx, True)

# ---- 2. limits
L = machine("L")
for label, change in (("width over 8000", {"width": 8001}), ("height over 8000", {"height": 9000}), ("over 40 MP", {"width": 7000, "height": 6000}),
                      ("width not finite", {"width": float("nan")}), ("negative height", {"height": -5})):
    refused("limit: " + label, make_zip({"t.json": json.dumps(dict(rec, **change))}), msg="")
refused("limit: a huge font size", make_zip({"t.json": json.dumps({**rec, "title": dict(rec["title"], size=1e9)})}), msg="can't be right")
refused("limit: opacity 5", make_zip({"t.json": json.dumps({**rec, "overlays": [dict(rec["overlays"][0], opacity=5)]})}), msg="can't be right")
refused("limit: a size that is text", make_zip({"t.json": json.dumps({**rec, "texts": [dict(rec["texts"][0], size="big")]})}), msg="can't be right")
refused("limit: infinity in a position", make_zip({"t.json": json.dumps({**rec, "texts": [dict(rec["texts"][0], x=float("inf"))]})}), msg="can't be right")
ok = post(CARD, make_zip({"Extra.json": json.dumps({**rec, "name": "Extra", "my_own_note": {"anything": [1, 2]}, "title": dict(rec["title"], future_key="x")}), "assets/band.png": a_png, "assets/grain.png": b_png}))
check("limit: unknown extra keys are allowed", ok.status_code, 200)
check("limit: 8000 x 5000 is allowed", post(CARD, make_zip({"Wide.json": json.dumps({**rec, "name": "Wide", "width": 8000, "height": 5000}), "assets/band.png": a_png, "assets/grain.png": b_png})).status_code, 200)
big_tex = io.BytesIO()
Image.new("1", (5500, 7700)).save(big_tex, "PNG")  # his 42 megapixel texture, as a small file
tex_rec = {**rec, "name": "Tex", "title": dict(rec["title"], texture={"image": "big.png", "scale": 0.25, "x": 0, "y": 0})}
check("limit: a 42 MP texture still imports", post(CARD, make_zip({"Tex.json": json.dumps(tex_rec), "assets/big.png": big_tex.getvalue(), "assets/band.png": a_png, "assets/grain.png": b_png})).status_code, 200)
old_budget = templatezip.MAX_PICTURE_BUDGET
templatezip.MAX_PICTURE_BUDGET = 700  # two pictures of 384 pixels (768) are over it
refused("limit: pictures over the total budget", make_zip({"t.json": json.dumps({**rec, "overlays": [{"image": "band.png"}, {"image": "grain.png"}]}), "assets/band.png": a_png, "assets/grain.png": b_png}), msg="too big together")
templatezip.MAX_PICTURE_BUDGET = old_budget
# picture sizes are read from the header, and agree with what Pillow says
for fmt, kw in (("PNG", {}), ("JPEG", {}), ("WEBP", {}), ("WEBP", {"lossless": True})):
    buf = io.BytesIO()
    Image.new("RGB", (37, 21), (5, 80, 200)).save(buf, fmt, **kw)
    check(f"header size of a {fmt} {kw}", templatezip._header_size(buf.getvalue()), (37, 21))
check("header size of nonsense", templatezip._header_size(b"nonsense" * 10), None)
# nothing is asked to draw beyond the caps, even for a template copied in by hand
M.write_json(os.path.join(M.recipe_dir(), "Huge.json"), {**rec, "name": "Huge", "width": 20000, "height": 20000})
check("limit: the template picture route refuses", c.post("/api/template-preview", json={"recipe": M.load_recipe("Huge")}).status_code, 400)
check("limit: the editor's save refuses", c.put("/api/recipes/Huge", json=M.load_recipe("Huge")).status_code, 400)
try:
    M.render_ep(1, {"code": "S01E01"}, M.load_recipe("Huge"))
    check("limit: render_ep refuses", "drawn", "refused")
except Exception as ex:
    check("limit: render_ep refuses", getattr(ex, "status_code", None), 400)

# ---- 3. a template made while the import runs is never replaced
R = machine("R")
real_index = render.font_index


def make_meanwhile(refresh=False):
    if refresh and not os.path.exists(os.path.join(M.recipe_dir(), "Round Trip.json")):
        M.write_json(os.path.join(M.recipe_dir(), "Round Trip.json"), {"name": "Round Trip", "width": 100, "height": 50, "made": "meanwhile"})
    return real_index(refresh)


render.font_index = make_meanwhile
before = {k: v for k, v in snapshot(R).items() if not k.endswith("Round Trip.json")}
r = post(CARD, full)
render.font_index = real_index
check("race: answered as taken", (r.status_code, r.json().get("exists")), (409, "Round Trip"))
check("race: the other template is untouched", M.load_recipe("Round Trip"), {"name": "Round Trip", "width": 100, "height": 50, "made": "meanwhile"})
check("race: what the import had added is taken away again", {k: v for k, v in snapshot(R).items() if not k.endswith("Round Trip.json")}, before)
check("race: no half-written file left", [f for f in os.listdir(M.recipe_dir()) if f.endswith(".part")], [])
# a poster made meanwhile, and a failing poster import: only its own files go, folders only when empty
PR = machine("PR")
real_missing = PT.missing_now


def poster_meanwhile(tpl):
    if not os.path.exists(PT.tpath("Poster One")):
        templatestore.write(PT.POSTER, "Poster One", {"name": "Poster One", "overlays": [], "logos": [], "made": "meanwhile"})
    return real_missing(tpl)


PT.missing_now = poster_meanwhile
before = {k: v for k, v in snapshot(PR).items() if not k.endswith("Poster One.json")}
r = post(POSTER, pz)
PT.missing_now = real_missing
check("race: poster answered as taken", (r.status_code, r.json().get("exists")), (409, "Poster One"))
check("race: the other poster template is untouched", templatestore.read(PT.POSTER, "Poster One").get("made"), "meanwhile")
check("race: the poster's folders are gone", (os.path.exists(os.path.join(PT.tdir(), "Poster One")), {k: v for k, v in snapshot(PR).items() if not k.endswith("Poster One.json")}), (False, before))
real_check = PT.check_template
PT.check_template = lambda *a, **k: ["forced problem"]
os.remove(PT.tpath("Poster One"))
r = post(POSTER, pz)
PT.check_template = real_check
check("race: a refusal after the pictures were written leaves no folder", (r.status_code, os.path.exists(os.path.join(PT.tdir(), "Poster One"))), (400, False))
src = open(templatezip.__file__).read()
check("rollback never uses rmtree", "rmtree" in src, False)

# ---- 4. big uploads
import asyncio  # noqa: E402
old_zip = templatezip.MAX_ZIP
templatezip.MAX_ZIP = 3000
big_zip = make_zip({"t.json": good_json, "assets/x.png": os.urandom(6000)})
before = snapshot(PR)
r = post(CARD, big_zip)
check("upload: a zip over the limit is refused", (r.status_code, "at most" in r.json()["error"]), (413, True))
check("upload: ... and no spool file is left", [f for f in os.listdir(__import__("tempfile").gettempdir()) if f.startswith(f"cardforge-{os.getpid()}-")], [])
r = post(CARD, b"8BPS" + os.urandom(6000), filename="big.psd", name="Big")  # a PSD is not held to the zip's limit
check("upload: a PSD is not capped", (r.status_code, "Couldn't read that PSD" in r.json()["error"]), (400, True))
templatezip.MAX_ZIP = old_zip
# the number of entries is read from the zip's end record before zipfile builds the list
real_zf = zipfile.ZipFile
class NoZip:  # noqa: E302
    def __init__(self, *a, **k):
        raise AssertionError("zipfile was asked to read the entries")
many = make_zip({f"f{i}.txt": b"x" for i in range(templatezip.MAX_FILES + 5)})
templatezip.zipfile.ZipFile = NoZip
r = post(CARD, many)
templatezip.zipfile.ZipFile = real_zf
check("upload: too many entries is refused before the list is built", (r.status_code, "more than 500" in r.json().get("error", "")), (400, True))

# ---- 5. names
N = machine("N")
r = post(CARD, make_zip({"T.json": json.dumps({**rec, "name": "A\x00B\nC\td\u200b\r"}), "assets/band.png": a_png, "assets/grain.png": b_png}))
check("names: control characters are taken out", (r.status_code, r.json().get("name")), (200, "ABCd"))
long_name = "é" * 300
r = post(CARD, make_zip({"T.json": json.dumps({**rec, "name": long_name}), "assets/band.png": a_png, "assets/grain.png": b_png}))
got_name = r.json().get("name", "")
check("names: capped at 120 characters and 200 bytes", (r.status_code, 0 < len(got_name) <= 120, len(got_name.encode()) <= 200, os.path.exists(os.path.join(M.recipe_dir(), got_name + ".json"))), (200, True, True, True))
r = post(CARD, make_zip({"Stem.json": json.dumps({**rec, "name": "\n\x00"}), "assets/band.png": a_png, "assets/grain.png": b_png}))
check("names: a name that is only control characters falls back to the file's", (r.status_code, r.json().get("name")), (200, "Stem"))
r = post(CARD, make_zip({"\u200b.json": json.dumps({**rec, "name": "\x01"})}))
check("names: nothing usable left is refused plainly (not a 500)", (r.status_code, "isn't a CardForge template" in r.json().get("error", "")), (400, True))
check("names: the name sent by the page is cleaned too", (post(CARD, make_zip({"T.json": good_json}), name="Page\nName\x07").json().get("name")), "PageName")
r = post(POSTER, make_zip({"T.json": json.dumps({**t, "name": "P\nQ\x00R" + "é" * 300, "overlays": [], "logos": []})}))
pn = r.json().get("name", "")
check("names: a poster name too", (r.status_code, pn.startswith("PQR"), len(pn.encode()) <= 200, os.path.isfile(PT.tpath(pn))), (200, True, True, True))

shutil.rmtree(ROOT, ignore_errors=True)
print("template zip import tests:", "FAILED " + ", ".join(fails) if fails else "all passed")
sys.exit(1 if fails else 0)
