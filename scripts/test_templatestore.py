"""Unit tests for the shared template store (app/templatestore.py): python3 scripts/test_templatestore.py
Uses a temporary data folder; no server, Sonarr or NAS. Both kinds of template are covered: card templates (the real
endpoints) and a poster-style kind whose pictures live in a folder named like the template."""
import io
import json
import os
import sys
import tempfile
import zipfile

os.environ["DATA_DIR"] = tempfile.mkdtemp()
os.environ["FONTS_DIR"] = os.path.join(os.environ["DATA_DIR"], "fonts")
os.makedirs(os.environ["FONTS_DIR"])
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import main as M  # noqa: E402
from app import settings as _settings; _settings.save({"SETUP_DONE": "1"})  # an installed app, not one in first-run setup  # noqa: E402
from app import templatestore as TS  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


def raises(label, fn, status):
    try:
        fn()
    except HTTPException as ex:
        check(label, ex.status_code, status)
        return
    check(label, "no error", status)


# ---- card templates, through the real endpoints
c = TestClient(M.app, headers={"X-CardForge": "1"})
M.recipe_dir()
M.write_json(M.dpath("shows", "7.json"), {"recipe": "Mine", "templates": ["Mine", "Other"], "episodes": {"S01E01": {"recipe": "Mine"}, "S01E02": {}}})
check("copy Default", c.post("/api/recipes/Default/copy", json={"name": "Mine", "sid": 7}).json()["name"], "Mine")
check("copy sets name", M.load_recipe("Mine")["name"], "Mine")
check("copy twice refused", c.post("/api/recipes/Default/copy", json={"name": "Mine"}).status_code, 400)
check("copy of nothing", c.post("/api/recipes/Nope/copy", json={"name": "X"}).status_code, 404)
check("rename Default refused", c.post("/api/recipes/Default/rename", json={"name": "X"}).status_code, 400)
check("delete Default refused", c.delete("/api/recipes/Default").status_code, 400)
check("rename", c.post("/api/recipes/Mine/rename", json={"name": "Mine 2"}).json(), {"ok": True, "name": "Mine 2"})
cfg = M.show_cfg(7)
check("shows follow a rename", (cfg["recipe"], cfg["templates"], cfg["episodes"]["S01E01"]["recipe"]), ("Mine 2", ["Mine 2", "Other"], "Mine 2"))
check("old file gone", os.path.exists(os.path.join(M.recipe_dir(), "Mine.json")), False)
check("download is a zip", zipfile.ZipFile(io.BytesIO(c.get("/api/recipes/Mine 2/download").content)).namelist()[-1], "fonts.txt")
# Download template: fonts are left out unless asked for
names = lambda r: zipfile.ZipFile(io.BytesIO(r.content)).namelist()  # noqa: E731
open(os.path.join(os.environ["FONTS_DIR"], "My Own.ttf"), "wb").write(b"not really a font")
rec = M.load_recipe("Mine 2")
rec["texts"][0]["font"] = "My Own"  # one of his own fonts, as well as the built-in ones the Default template uses
M.write_json(os.path.join(M.recipe_dir(), "Mine 2.json"), rec)
plain = c.get("/api/recipes/Mine 2/download")
check("no fonts by default", [n for n in names(plain) if n.startswith("fonts/")], [])
note = zipfile.ZipFile(io.BytesIO(plain.content)).read("fonts.txt").decode().splitlines()
check("fonts.txt says not included", note[0], "Fonts this template uses (not included):")
check("fonts=0 is the same", names(c.get("/api/recipes/Mine 2/download?fonts=0")), names(plain))
withf = c.get("/api/recipes/Mine 2/download?fonts=1")
zf = zipfile.ZipFile(io.BytesIO(withf.content))
check("fonts included on request", sorted(n for n in zf.namelist() if n.startswith("fonts/")),
      sorted(["fonts/BarlowCondensed-Bold.ttf", "fonts/Montserrat-Regular.ttf", "fonts/Montserrat-SemiBold.ttf", "fonts/My Own.ttf"]))
check("the file is the font's own", zf.read("fonts/My Own.ttf"), b"not really a font")
check("everything else still there", [n for n in names(plain) if n != "fonts.txt"] == [n for n in zf.namelist() if not n.startswith("fonts/") and n != "fonts.txt"], True)
lines = zf.read("fonts.txt").decode().splitlines()
check("fonts.txt notes what was included", (len(lines), all("included as fonts/" in x and "not included" not in x for x in lines[1:])), (5, True))
# a font name that isn't a font in the fonts folders must not pull in another file
secret = os.path.join(os.environ["DATA_DIR"], "secret.txt")
open(secret, "wb").write(b"do not share")
open(os.path.join(os.environ["DATA_DIR"], "outside.ttf"), "wb").write(b"a font-looking file outside the fonts folder")
rec = M.load_recipe("Mine 2")
rec["texts"][1]["font"] = "../secret.txt"
rec["texts"][2]["font"] = secret
rec["title"]["font"] = os.path.join(os.environ["DATA_DIR"], "outside.ttf")
M.write_json(os.path.join(M.recipe_dir(), "Mine 2.json"), rec)
bad = zipfile.ZipFile(io.BytesIO(c.get("/api/recipes/Mine 2/download?fonts=1").content))
check("only the font in the fonts folder", sorted(n for n in bad.namelist() if n.startswith("fonts/")), ["fonts/My Own.ttf"])
check("no outside.ttf or secret.txt", [n for n in bad.namelist() if "outside" in n or "secret" in n], [])
check("nothing of the secret anywhere", any(b"do not share" in bad.read(n) or b"outside the fonts folder" in bad.read(n) for n in bad.namelist()), False)
txt = bad.read("fonts.txt").decode()
check("fonts.txt says they weren't included", (txt.count("not included (CardForge doesn't have this font)"), "../secret.txt - not included" in txt), (3, True))

# poster templates: the same flag
M.write_json(os.path.join(M.postertemplates.tdir(), "Pst.json"), {"name": "Pst", "title": {"font": "My Own", "text": "{title}"}, "label": {"font": "No Such Font"}, "overlays": [], "logos": []})
pp = c.get("/api/poster-templates/Pst/download")
check("poster: no fonts by default", [n for n in names(pp) if n.startswith("fonts/")], [])
pw = zipfile.ZipFile(io.BytesIO(c.get("/api/poster-templates/Pst/download?fonts=1").content))
check("poster: fonts on request", [n for n in pw.namelist() if n.startswith("fonts/")], ["fonts/My Own.ttf"])
check("poster: a font CardForge lacks is said so", pw.read("fonts.txt").decode().splitlines()[1:],
      ["My Own - included as fonts/My Own.ttf", "No Such Font - not included (CardForge doesn't have this font)"])
check("delete", c.delete("/api/recipes/Mine 2").status_code, 200)
cfg = M.show_cfg(7)
check("shows forget a delete", (cfg.get("recipe"), cfg["templates"], cfg["episodes"]["S01E01"]), (None, ["Other"], {}))

# ---- a kind with a pictures folder (poster templates)
root = tempfile.mkdtemp()
seen = []
P = TS.Kind("poster template", lambda: root, lambda n: n.strip(), lambda n: os.path.join(root, "psd", n + ".psd"),
            pictures_dir=lambda n: os.path.join(root, n), retarget=lambda o, n: seen.append((o, n)),
            not_found=lambda n: HTTPException(404, "no"), taken=lambda n: HTTPException(409, "taken"), indent=1, ensure_ascii=True)
pic = os.path.join(root, "A", "x.png")
os.makedirs(os.path.dirname(pic))
open(pic, "wb").write(b"png")
os.makedirs(os.path.join(root, "psd"))
open(os.path.join(root, "psd", "A.psd"), "wb").write(b"psd")
TS.write(P, "A", {"name": "A", "imported_from": "x", "overlays": [{"image": pic, "box": [0, 0, 1, 1]}], "logos": [{"image": "/elsewhere/y.png"}]})
check("names", TS.names(P), ["A"])
check("copy", TS.copy(P, "A", "B"), "B")
b = TS.read(P, "B")
check("copy repoints its pictures", b["overlays"][0]["image"], os.path.join(root, "B", "x.png"))
check("copy leaves other paths", b["logos"][0]["image"], "/elsewhere/y.png")
check("copy has its own pictures", os.path.isfile(os.path.join(root, "B", "x.png")) and os.path.isfile(pic), True)
check("copy has its own PSD", os.path.isfile(os.path.join(root, "psd", "B.psd")), True)
raises("copy onto a name in use", lambda: TS.copy(P, "A", "B"), 409)
raises("copy of nothing", lambda: TS.copy(P, "Z", "C"), 404)
check("rename", TS.rename(P, "B", "C"), "C")
check("rename moves pictures", (os.path.isdir(os.path.join(root, "B")), TS.read(P, "C")["overlays"][0]["image"]), (False, os.path.join(root, "C", "x.png")))
check("rename moves the PSD", (os.path.isfile(os.path.join(root, "psd", "B.psd")), os.path.isfile(os.path.join(root, "psd", "C.psd"))), (False, True))
check("rename tells whoever names it", seen, [("B", "C")])
TS.delete(P, "C")
check("delete removes all of it", [os.path.exists(os.path.join(root, x)) for x in ("C.json", "C", "psd/C.psd")], [False, False, False])
check("delete tells whoever names it", seen[-1], ("C", None))
buf = io.BytesIO()
with zipfile.ZipFile(buf, "w") as z:
    TS.zip_into(P, z, "A", TS.read(P, "A"), ["Zed", "alpha", "Zed"])
z = zipfile.ZipFile(buf)
check("zip lists", sorted(z.namelist()), ["A.json", "A.psd", "fonts.txt"])
check("zip fonts", z.read("fonts.txt").decode().splitlines()[1:], ["alpha", "Zed"])

# fonts in the zip, for any kind: found ones once each, missing ones said so
fdir = tempfile.mkdtemp()
fa = os.path.join(fdir, "Zed Regular.ttf")
open(fa, "wb").write(b"zed")
buf = io.BytesIO()
with zipfile.ZipFile(buf, "w") as z:
    TS.zip_into(P, z, "A", TS.read(P, "A"), ["Zed", "Zed Alias", "Gone", "Zed"], font_path=lambda f: fa if f.startswith("Zed") else None)
z = zipfile.ZipFile(buf)
check("zip with fonts", sorted(z.namelist()), ["A.json", "A.psd", "fonts.txt", "fonts/Zed Regular.ttf"])
check("one file for two names", z.read("fonts/Zed Regular.ttf"), b"zed")
check("fonts.txt with fonts", z.read("fonts.txt").decode().splitlines()[1:],
      ["Gone - not included (CardForge doesn't have this font)", "Zed - included as fonts/Zed Regular.ttf", "Zed Alias - included as fonts/Zed Regular.ttf"])

# two different files with one name: the second gets its own name in the zip and fonts.txt names the right one
d1, d2 = tempfile.mkdtemp(), tempfile.mkdtemp()
f1, f2 = os.path.join(d1, "Same.ttf"), os.path.join(d2, "Same.ttf")
open(f1, "wb").write(b"first")
open(f2, "wb").write(b"second")
buf = io.BytesIO()
with zipfile.ZipFile(buf, "w") as z:
    TS.zip_into(P, z, "A", TS.read(P, "A"), ["One", "Two"], font_path=lambda f: f1 if f == "One" else f2)
z = zipfile.ZipFile(buf)
check("same name, both kept", (z.read("fonts/Same.ttf"), z.read("fonts/Same (2).ttf")), (b"first", b"second"))
check("fonts.txt matches the files", z.read("fonts.txt").decode().splitlines()[1:], ["One - included as fonts/Same.ttf", "Two - included as fonts/Same (2).ttf"])
# font_file_in: only a font file inside a fonts folder
check("font_file_in: inside", TS.font_file_in("x", lambda n: f1, [d1]), f1)
check("font_file_in: outside", TS.font_file_in("x", lambda n: f2, [d1]), None)
check("font_file_in: not a font", TS.font_file_in("x", lambda n: secret, [os.path.dirname(secret)]), None)
check("font_file_in: ../ out of the folder", TS.font_file_in("x", lambda n: os.path.join(d1, "..", os.path.basename(d2), "Same.ttf"), [d1]), None)

print("store tests:", "FAILED " + ", ".join(fails) if fails else "all passed")
sys.exit(1 if fails else 0)
