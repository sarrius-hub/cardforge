"""Export all (Design -> Card templates / Poster templates / Fonts) and its way back in: python3 scripts/test_exportall.py
Temporary folders only. Machine A exports; machine B imports the bundle through the real endpoints."""
import io
import os
import shutil
import sys
import tempfile
import zipfile

ROOT = tempfile.mkdtemp()
os.environ["DATA_DIR"] = os.path.join(ROOT, "start")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fastapi.testclient import TestClient  # noqa: E402

from app import main as M  # noqa: E402
from app import postertemplates as PT  # noqa: E402
from app import render, settings  # noqa: E402
settings.save({"SETUP_DONE": "1"})
c = TestClient(M.app, headers={"X-CardForge": "1"})
fails = []
FONT = os.path.join(os.path.dirname(render.__file__), "builtin", "fonts", "Montserrat-Regular.ttf")


def check(label, got, want=True):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", str(got)[:400], "\n   want", str(want)[:400])


def machine(name):
    base = os.path.join(ROOT, name)
    for d in ("data", "fonts", "assets"):
        os.makedirs(os.path.join(base, d), exist_ok=True)
    settings.DATA = os.path.join(base, "data")
    render.FONT_DIRS[0] = os.path.join(base, "fonts")
    render.ASSET_DIRS[0] = os.path.join(base, "assets")
    render._font.cache_clear()
    render.font_index(refresh=True)
    settings.save({"SETUP_DONE": "1"})
    M.recipe_dir()
    PT.tdir()


def names(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return sorted(z.namelist())


machine("A")
shutil.copy(FONT, os.path.join(render.FONT_DIRS[0], "My Font.ttf"))
render.font_index(refresh=True)
for n in ("Alpha", "Beta"):
    check("copy " + n, c.post("/api/recipes/Default/copy", json={"name": n}).status_code, 200)
for n in ("Poster One", "Poster Two"):
    check("poster " + n, c.post("/api/poster-templates/new", json={"name": n}).status_code, 200)

r = c.get("/api/recipes/export-all")
check("cards export", r.status_code, 200)
check("cards bundle holds one zip per template, no Default", names(r.content), ["Alpha (template).zip", "Beta (template).zip"])
card_bundle = r.content
check("cards export with fonts", c.get("/api/recipes/export-all?fonts=1").status_code, 200)
r = c.get("/api/poster-templates/export-all")
check("posters export", r.status_code, 200)
check("posters bundle", names(r.content), ["Poster One (poster template).zip", "Poster Two (poster template).zip"])
poster_bundle = r.content
r = c.get("/api/fonts/export-all")
check("fonts export", (r.status_code, names(r.content)), (200, ["My Font.ttf"]))
font_zip = r.content

machine("B")
check("no fonts to export on a fresh machine", c.get("/api/fonts/export-all").status_code, 404)
r = c.post("/api/recipes/import", files={"file": ("Card templates.zip", card_bundle)})
check("cards import", r.status_code, 200)
check("cards imported", sorted(r.json().get("bundle", {}).get("imported", [])), ["Alpha", "Beta"])
check("cards on B", {"Alpha", "Beta"} <= set(c.get("/api/recipes").json()))
r = c.post("/api/recipes/import", files={"file": ("Card templates.zip", card_bundle)})
check("second import skips, replaces nothing", (sorted(r.json()["bundle"]["skipped"]), r.json()["bundle"]["imported"]), (["Alpha", "Beta"], []))
r = c.post("/api/poster-templates", files={"file": ("Poster templates.zip", poster_bundle)})
check("posters import", (r.status_code, sorted(r.json().get("bundle", {}).get("imported", []))), (200, ["Poster One", "Poster Two"]))
r = c.post("/api/fonts", files={"file": ("Fonts.zip", font_zip)})
check("fonts import", (r.status_code, r.json().get("added")), (200, ["My Font"]))
# a normal template zip still imports as one template
machine("C")
one = c.get("/api/recipes/Default/download")
r = c.post("/api/recipes/import", files={"file": ("one.zip", one.content)}, data={"name": "Solo"})
check("single zip unchanged", (r.status_code, r.json().get("name"), "bundle" in r.json()), (200, "Solo", False))
bad = io.BytesIO()
with zipfile.ZipFile(bad, "w") as z:
    z.writestr("junk.zip", b"not a zip")
r = c.post("/api/recipes/import", files={"file": ("b.zip", bad.getvalue())})
check("a bad member is reported, others unaffected", (r.status_code, len(r.json()["bundle"]["failed"])), (200, 1))

print("FAILED" if fails else "all passed", len(fails))
sys.exit(1 if fails else 0)
