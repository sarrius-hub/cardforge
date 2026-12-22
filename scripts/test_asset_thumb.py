"""Tests for /api/asset-thumb (the Layers list's pictures in Adjust): a bare file name from the template picture folders gives a
small PNG with the shape kept; paths, "..", absolute paths, symlinks out of the folders and missing names are refused.
python3 scripts/test_asset_thumb.py   (PYTHONPATH=. if needed). Temporary folders; no server, Sonarr or NAS."""
import io
import os
import shutil
import sys
import tempfile

root = tempfile.mkdtemp()
assets, outside = os.path.join(root, "assets"), os.path.join(root, "outside")
for d in (assets, outside, os.path.join(root, "data"), os.path.join(root, "fonts")):
    os.makedirs(d)
os.environ.update(DATA_DIR=os.path.join(root, "data"), ASSETS_DIR=assets, FONTS_DIR=os.path.join(root, "fonts"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

from app import main as M  # noqa: E402
from app import settings as _settings; _settings.save({"SETUP_DONE": "1"})  # an installed app, not one in first-run setup  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


c = TestClient(M.app)
Image.new("RGBA", (600, 200), (255, 0, 0, 128)).save(os.path.join(assets, "wide.png"))
Image.new("RGB", (100, 300), (0, 255, 0)).save(os.path.join(assets, "tall.jpg"))
Image.new("RGB", (50, 50), (0, 0, 255)).save(os.path.join(outside, "secret.png"))
open(os.path.join(assets, "notpic.png"), "w").write("not a picture")
try:
    os.symlink(os.path.join(outside, "secret.png"), os.path.join(assets, "link.png"))
    can_link = True
except OSError:
    can_link = False

r = c.get("/api/asset-thumb", params={"name": "wide.png", "w": 96})
check("a bare name works", r.status_code, 200)
check("it is a PNG", r.headers["content-type"], "image/png")
check("it can be kept for a while", "max-age" in r.headers.get("cache-control", ""), True)
im = Image.open(io.BytesIO(r.content))
check("the wide picture keeps its shape (600x200 -> 96x32)", im.size, (96, 32))
check("see-through is kept", im.mode, "RGBA")
check("and so is the colour", im.getpixel((10, 10))[:3], (255, 0, 0))
im = Image.open(io.BytesIO(c.get("/api/asset-thumb", params={"name": "tall.jpg", "w": 96}).content))
check("the tall picture keeps its shape (100x300 -> 32x96)", im.size, (32, 96))
im = Image.open(io.BytesIO(c.get("/api/asset-thumb", params={"name": "tall.jpg", "w": 5000}).content))
check("the size is limited (400)", max(im.size) <= 400, True)
check("a small picture isn't enlarged", Image.open(io.BytesIO(c.get("/api/asset-thumb", params={"name": "tall.jpg", "w": 400}).content)).size, (100, 300))
check("asked twice: the same answer", c.get("/api/asset-thumb", params={"name": "wide.png"}).content, c.get("/api/asset-thumb", params={"name": "wide.png"}).content)
# the built-in folder is searched too
check("a built-in picture works", c.get("/api/asset-thumb", params={"name": "v2-gradient.png"}).status_code, 200)

secret = os.path.join(outside, "secret.png")
for label, name in [("../ path", "../outside/secret.png"), ("..", ".."), ("sub/path", "a/b.png"), ("absolute path", secret), ("backslash", "a\\b.png"),
                    ("encoded ..", "%2e%2e/outside/secret.png"), ("dots in the name", "x..png"), ("empty", ""), ("null byte", "wide.png\x00.txt")]:
    check("refused: " + label, c.get("/api/asset-thumb", params={"name": name}).status_code in (400, 404, 422), True)
check("a missing name is 404", c.get("/api/asset-thumb", params={"name": "nope.png"}).status_code, 404)
check("no name is refused", c.get("/api/asset-thumb").status_code, 422)
check("a file that isn't a picture is 404, not an error", c.get("/api/asset-thumb", params={"name": "notpic.png"}).status_code, 404)
if can_link:
    check("a link out of the folders is 404", c.get("/api/asset-thumb", params={"name": "link.png"}).status_code, 404)
check("a folder name is 404", c.get("/api/asset-thumb", params={"name": "."}).status_code in (400, 404), True)

if fails:
    print(len(fails), "failed")
    sys.exit(1)
shutil.rmtree(root, ignore_errors=True)
print("asset thumb: all passed")
