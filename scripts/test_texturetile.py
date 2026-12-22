"""Test: a big texture picture's shrunken copy is kept in imgcache/texturetiles/ and gives identical pixels:
python3 scripts/test_texturetile.py   (made-up pictures in a temporary folder)"""
import copy
import json
import os
import shutil
import sys
import tempfile
from unittest import mock

root = tempfile.mkdtemp()
assets = os.path.join(root, "assets")
os.makedirs(assets)
os.environ.update(DATA_DIR=root, ASSETS_DIR=assets)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from app import render as R  # noqa: E402

fails = []


def check(label, ok, extra=""):
    if not ok:
        fails.append(label)
        print("FAIL", label, extra)


tiles = os.path.join(root, "imgcache", "texturetiles")


def tilefiles():
    return sorted(f for f in os.listdir(tiles) if not f.startswith(".")) if os.path.isdir(tiles) else []


rng = np.random.default_rng(5)
yy, xx = np.mgrid[0:4200, 0:3000]
arr = np.stack([xx / 3000 * 255, yy / 4200 * 255, (xx + yy) % 256], axis=2).astype("uint8")
arr = (arr.astype(int) + rng.integers(0, 40, arr.shape)).clip(0, 255).astype("uint8")
big = os.path.join(assets, "big.jpg")
Image.fromarray(arr).save(big, quality=90)  # 12.6 MP: over the 4 MP line
Image.fromarray(arr[:1000, :1000]).save(os.path.join(assets, "small.jpg"), quality=90)  # 1 MP

DEFAULT = os.path.join(os.path.dirname(os.path.abspath(R.__file__)), "builtin", "recipes", "Default.json")
rec = json.load(open(DEFAULT))


def with_tex(name, sc=0.25):
    r = copy.deepcopy(rec)
    r["title"]["texture"] = {"image": name, "scale": sc, "x": 3, "y": -7, "blend": "normal", "opacity": 1}
    return r


def draw(r):
    ctx = R.context("Show", 1, 5, "Pilot")
    out, _ = R.render(r, None, ctx, None, None)
    return np.asarray(out.convert("RGB")).copy()


def layer(name, sc, size=(1280, 720)):
    return R.texture_layer({"image": name, "scale": sc, "x": 0, "y": 0}, size, [])


def reference(path, sc, size, x0=0, y0=0):
    """The old path, written out: decode, LANCZOS, tile."""
    img = Image.open(path).convert("RGBA")
    img = img.resize((max(1, round(img.width * sc)), max(1, round(img.height * sc))), Image.LANCZOS)
    full = Image.new("RGBA", size, (0, 0, 0, 0))
    tw, th = img.size
    for y in range(y0 % th - th if y0 % th else 0, size[1], th):
        for x in range(x0 % tw - tw if x0 % tw else 0, size[0], tw):
            full.paste(img, (x, y))
    return full


# (1) built, kept, and read back: identical
R._TEX.clear()
a = layer("big.jpg", 0.25)
check("first draw writes one tile", len(tilefiles()) == 1, str(tilefiles()))
check("first draw equals the old path", np.array_equal(np.asarray(a), np.asarray(reference(big, 0.25, (1280, 720)))))
R._TEX.clear()
b = layer("big.jpg", 0.25)
check("tile read equals the built one", np.array_equal(np.asarray(a), np.asarray(b)))
direct = R._tile_read(big, 0.25, os.stat(big))
built = Image.open(big).convert("RGBA").resize((750, 1050), Image.LANCZOS)
check("tile image equals the freshly built one", direct is not None and direct.mode == "RGBA" and direct.tobytes() == built.tobytes())

tpl = with_tex("big.jpg")
R._TEX.clear()
with mock.patch.object(R, "_tile_read", lambda *a: None), mock.patch.object(R, "_tile_write", lambda *a: None):
    plain = draw(tpl)
R._TEX.clear()
via_tile = draw(tpl)
check("card via the tile is pixel-identical", np.array_equal(plain, via_tile))
check("the test card really shows the texture", not np.array_equal(plain, draw(rec)))

# (2) after _TEX is cleared the big file is not opened again
R._TEX.clear()
opened = []
real_open = Image.open


def counting(fp, *a, **k):
    if isinstance(fp, str) and os.path.basename(fp) == "big.jpg":
        opened.append(fp)
    return real_open(fp, *a, **k)


with mock.patch.object(Image, "open", counting):
    layer("big.jpg", 0.25)
check("a warm tile: the big file is not decoded", not opened, str(opened))

# (3) another scale: another tile; an edited source: new pixels, the stale tile goes
layer("big.jpg", 0.5)
check("another scale: another tile", len(tilefiles()) == 2, str(tilefiles()))
Image.fromarray(255 - arr).save(big, quality=90)
os.utime(big, (1_700_000_000, 1_700_000_000))
R._TEX.clear()
c = layer("big.jpg", 0.25)
check("edited source: new pixels", np.array_equal(np.asarray(c), np.asarray(reference(big, 0.25, (1280, 720)))) and not np.array_equal(np.asarray(a), np.asarray(c)))
check("edited source: only the new tile is left", len(tilefiles()) == 1, str(tilefiles()))

# (4) a corrupt tile is ignored and replaced
f = os.path.join(tiles, tilefiles()[0])
with open(f, "wb") as fh:
    fh.write(b"not a png at all")
R._TEX.clear()
d = layer("big.jpg", 0.25)
check("corrupt tile: still draws right", np.array_equal(np.asarray(c), np.asarray(d)))
check("corrupt tile: replaced by a good one", R._tile_read(big, 0.25, os.stat(big)) is not None)
with open(f, "wb") as fh:
    fh.write(b"")
R._TEX.clear()
check("empty tile: still draws right", np.array_equal(np.asarray(c), np.asarray(layer("big.jpg", 0.25))))

# (5) a small texture writes nothing, nor does scale 1
before = tilefiles()
R._TEX.clear()
layer("small.jpg", 0.25)
check("small texture: no tile", tilefiles() == before, str(tilefiles()))
layer("big.jpg", 1.0, (200, 200))
check("scale 1: no tile", tilefiles() == before, str(tilefiles()))

# (6) an unwritable or missing cache never fails a draw
shutil.rmtree(os.path.join(root, "imgcache"))
with open(os.path.join(root, "imgcache"), "w") as fh:
    fh.write("a file where the folder should be")
R._TEX.clear()
e = layer("big.jpg", 0.25)
check("imgcache is a file: draw still right", np.array_equal(np.asarray(c), np.asarray(e)))
os.remove(os.path.join(root, "imgcache"))
with mock.patch.object(os, "replace", side_effect=OSError("disk full")):
    R._TEX.clear()
    g = layer("big.jpg", 0.25)
check("write fails: draw still right", np.array_equal(np.asarray(c), np.asarray(g)))
check("write fails: no part file left", not [x for x in os.listdir(tiles) if x.endswith(".part")])

# (7) the picture is replaced while the old one is being shrunk: the old pixels are never kept under the new name
rp = os.path.join(assets, "race.png")
Image.new("RGB", (2500, 2000), (255, 0, 0)).save(rp)
real_resize = Image.Image.resize
done = []


def racing(self, *a, **k):
    out = real_resize(self, *a, **k)
    if not done:
        done.append(1)
        Image.new("RGB", (2500, 2000), (0, 0, 255)).save(rp)
        os.utime(rp, (1_800_000_000, 1_800_000_000))
    return out


R._TEX.clear()
with mock.patch.object(Image.Image, "resize", racing):
    first = layer("race.png", 0.25, (100, 100))
check("race: the draw in flight used the old picture (red)", first.getpixel((5, 5))[:3] == (255, 0, 0), str(first.getpixel((5, 5))))
R._TEX.clear()
second = layer("race.png", 0.25, (100, 100))
check("race: the next draw shows the new picture (blue)", second.getpixel((5, 5))[:3] == (0, 0, 255), str(second.getpixel((5, 5))))

# (8) the tile folder is kept small: oldest go first, the new one stays
old_f, old_b = R._TILE_MAX_FILES, R._TILE_MAX_BYTES
R._TILE_MAX_FILES = 3
for i, sc in enumerate((0.2, 0.21, 0.22, 0.23, 0.24, 0.26)):
    R._TEX.clear()
    layer("big.jpg", sc, (100, 100))
    for n in tilefiles():  # spread the file times so "oldest" is clear
        os.utime(os.path.join(tiles, n), (1_700_000_000 + i, 1_700_000_000 + i)) if n != tilefiles()[-1] else None
check("folder: at most 3 tiles", len(tilefiles()) <= 3, str(tilefiles()))
check("folder: the newest tile is kept", R._tile_read(big, 0.26, os.stat(big)) is not None)
R._TILE_MAX_FILES, R._TILE_MAX_BYTES = 40, 1  # a size limit smaller than any tile: only the one just written stays
R._TEX.clear()
layer("big.jpg", 0.27, (100, 100))
check("folder: size limit leaves only the new tile", len(tilefiles()) == 1 and R._tile_read(big, 0.27, os.stat(big)) is not None, str(tilefiles()))
R._TILE_MAX_FILES, R._TILE_MAX_BYTES = old_f, old_b

# a texture with "center" is placed so one copy of the picture is centred on the given point (+ x, y); without it, from the corner as always
R._TEX.clear()
cl = R.texture_layer({"image": "small.jpg", "scale": 0.1, "x": 0, "y": 0, "center": True}, (400, 300), [], (200.0, 150.0))
ref = R.texture_layer({"image": "small.jpg", "scale": 0.1, "x": 150, "y": 100}, (400, 300), [])  # 100 px tile: corner at (150, 100)
check("center: tile centred on the point", np.array_equal(np.asarray(cl), np.asarray(ref)))
no_c = R.texture_layer({"image": "small.jpg", "scale": 0.1, "x": 0, "y": 0}, (400, 300), [], (200.0, 150.0))
check("no center flag: point ignored", np.array_equal(np.asarray(no_c), np.asarray(layer("small.jpg", 0.1, (400, 300)))))
m = Image.new("L", (400, 300), 0)
m.paste(255, (60, 200, 140, 260))
cv = Image.new("RGB", (400, 300), (0, 0, 0))
R.paint_texture(cv, m, {"image": "small.jpg", "scale": 0.1, "center": True}, 1, [])
check("paint_texture uses the mask's box", cv.getbbox() == (60, 200, 140, 260), str(cv.getbbox()))

outside = [n for n in os.listdir(root) if n not in ("assets", "imgcache")]
check("nothing outside imgcache", not outside, str(outside))

if fails:
    print(len(fails), "FAILED")
    sys.exit(1)
print("texture tile: all ok")
