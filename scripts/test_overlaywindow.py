"""Test: an overlay picture is cut to the part under the card before it is made see-through, with identical pixels:
python3 scripts/test_overlaywindow.py   (made-up pictures in a temporary folder; the old whole-picture path is kept here as the reference)"""
import itertools
import os
import sys
import tempfile
import time

root = tempfile.mkdtemp()
os.environ.update(DATA_DIR=root)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from app import render as R  # noqa: E402

R._TOPS_CAP = 1_000_000  # the test pictures are smaller than the real 4 MP cap; lowered so they take the big-picture (window) path

fails = []


def check(label, ok):
    if not ok:
        fails.append(label)
        print("FAIL", label)


def old_apply_overlay_image(canvas, ov, p):
    """The apply_overlay of before the window change, for a picture file p (verbatim apart from the file lookup)."""
    sc = float(ov.get("scale", 1) or 1)
    top = R._overlay_picture(p, bool(ov.get("black_clear")), sc, bool(ov.get("flip")))
    x, y = round(ov.get("x", 0)), round(ov.get("y", 0))
    ink = top.getchannel("A").getbbox()
    if not ink:
        return canvas
    x0, y0 = max(0, x + ink[0]), max(0, y + ink[1])
    x1, y1 = min(canvas.width, x + ink[2]), min(canvas.height, y + ink[3])
    if x0 >= x1 or y0 >= y1:
        return canvas
    base = np.asarray(canvas.crop((x0, y0, x1, y1)).convert("RGB"), dtype=np.float32)
    arr = np.asarray(top.crop((x0 - x, y0 - y, x1 - x, y1 - y)), dtype=np.float32)
    mixed = R.blend(base, arr[..., :3], ov.get("blend", "normal"))
    a = arr[..., 3:4] / 255.0 * float(ov.get("opacity", 1.0))
    out = base * (1 - a) + mixed * a
    canvas = canvas.convert("RGB")
    canvas.paste(Image.fromarray(np.clip(out + 0.5, 0, 255).astype("uint8"), "RGB"), (x0, y0))
    return canvas


rng = np.random.RandomState(7)
W, H = 1500, 1000
yy, xx = np.mgrid[0:H, 0:W]
rgb = rng.randint(0, 256, (H, W, 3)).astype("uint8")
rgb[(xx // 150 + yy // 125) % 3 == 0] = 0  # black areas
rgb[:150, :300] = 0
alpha = np.clip((xx / W) * 255, 0, 255).astype("uint8")  # soft alpha across the picture
alpha[750:, :200] = 0  # a fully transparent corner
png = os.path.join(root, "big.png")
jpg = os.path.join(root, "big.jpg")
Image.fromarray(np.dstack([rgb, alpha]), "RGBA").save(png)
Image.fromarray(rgb, "RGB").save(jpg, quality=90)

CW, CH = 640, 360
canvas = Image.fromarray(np.random.RandomState(3).randint(0, 256, (CH, CW, 3)).astype("uint8"), "RGB")

# the picture's place on the card: covering it, partly off each edge, wholly inside (a small one), wholly outside
positions = [(-250, -200), (0, 0), (-1000, -750), (-900, 0), (-100, -650), (450, 150), (-1450, -50),
             (-50, -950), (CW, 0), (0, CH), (-1500, 0), (0, -1000), (5000, 5000)]


def same(a, b):
    return a.mode == b.mode and a.size == b.size and a.tobytes() == b.tobytes()


n = 0
for p, bc, flip, (x, y), blend in itertools.product((png, jpg), (False, True), (False, True), positions,
                                                       ("normal", "hard_light", "multiply", "screen")):
    if blend != "normal" and (x, y) not in positions[:6]:
        continue
    for op in ((1.0, 0.6) if blend == "normal" or (x, y) == positions[0] else (1.0,)):
        ov = {"image": p, "black_clear": bc, "flip": flip, "scale": 1, "x": x, "y": y, "blend": blend, "opacity": op}
        R._TOPS.clear()
        want = old_apply_overlay_image(canvas, ov, p)
        R._TOPS.clear()
        got = R.apply_overlay(canvas, ov, [])
        n += 1
        check(f"identical {os.path.basename(p)} bc={bc} flip={flip} at {x},{y} {blend} {op}", same(got, want))
print("compared", n, "draws")

# a picture wholly off the card leaves the card itself, as before
ov = {"image": png, "scale": 1, "x": 5000, "y": 5000}
check("off-card returns the canvas", R.apply_overlay(canvas, ov, []) is canvas)

# a transparent window (the picture's transparent corner) changes nothing
ov = {"image": png, "scale": 1, "x": 0, "y": -750, "black_clear": True}
check("transparent window", same(R.apply_overlay(canvas, ov, []), old_apply_overlay_image(canvas, ov, png)))

# scale != 1 still goes the whole-picture way, unchanged
small = os.path.join(root, "small.png")
Image.fromarray(np.dstack([rgb[:400, :500], alpha[:400, :500]]), "RGBA").save(small)
for sc in (0.5, 1.5):
    ov = {"image": small, "scale": sc, "x": -30, "y": 20, "black_clear": True, "flip": True, "blend": "screen", "opacity": 0.8}
    R._TOPS.clear()
    want = old_apply_overlay_image(canvas, ov, small)
    R._TOPS.clear()
    check(f"scale {sc} unchanged", same(R.apply_overlay(canvas, ov, []), want))

# other picture kinds (over the lowered cap, so they use the window path)
kinds = {}
g = np.random.RandomState(11)
base8 = g.randint(0, 256, (1100, 1200), dtype="uint8")
base8[:300] = 0
im = Image.fromarray(base8, "L")
kinds["L"] = im
kinds["LA"] = Image.fromarray(np.dstack([base8, np.tile(np.linspace(0, 255, 1200).astype("uint8"), (1100, 1)).astype("uint8")]), "LA")
pal = Image.fromarray(base8 % 7, "P")
pal.putpalette([c for i in range(7) for c in (i * 36, 255 - i * 30, (i * 90) % 256)] + [0] * (768 - 21))
kinds["P+tRNS list"] = pal.copy()
kinds["P+tRNS list"].info["transparency"] = bytes([0, 40, 255, 128, 255, 255, 10])
kinds["P+tRNS index"] = pal.copy()
kinds["P+tRNS index"].info["transparency"] = 3
rgb3 = np.dstack([base8, base8[::-1], base8.T[:1100, :1] * np.ones((1, 1200), "uint8")]).astype("uint8")
kinds["RGB+tRNS"] = Image.fromarray(rgb3, "RGB")
kinds["RGB+tRNS"].info["transparency"] = (0, 0, 0)
kinds["16-bit"] = Image.fromarray((g.randint(0, 65536, (1100, 1200))).astype("uint16"), "I;16")
kinds["CMYK"] = Image.fromarray(g.randint(0, 256, (1100, 1200, 4), dtype="uint8"), "CMYK")
for name, pic in kinds.items():
    ext = "jpg" if name == "CMYK" else "png"
    p = os.path.join(root, name.replace(" ", "_").replace("+", "_") + "." + ext)
    if ext == "png":
        pic.save(p, transparency=pic.info["transparency"]) if "transparency" in pic.info else pic.save(p)
    else:
        pic.save(p, quality=90)
    for bc, flip, (x, y) in itertools.product((False, True), (False, True), ((-300, -200), (2.5, -3.5), (-700, -400))):
        ov = {"image": p, "black_clear": bc, "flip": flip, "scale": 1, "x": x, "y": y, "blend": "normal"}
        R._TOPS.clear()
        want = old_apply_overlay_image(canvas, ov, p)
        R._TOPS.clear()
        check(f"{name} bc={bc} flip={flip} at {x},{y}", same(R.apply_overlay(canvas, ov, []), want))

# a small picture placed inside the card, plain and flipped, fractional places
sm = os.path.join(root, "s300.png")
Image.fromarray(np.dstack([rgb[:200, :300], alpha[:200, :300]]), "RGBA").save(sm)
R._TOPS_CAP = 50_000  # 300x200 = 60000: over this, so it takes the window path
for flip, (x, y) in itertools.product((False, True), ((100, 50), (2.5, -3.5), (-3.5, 2.5), (400, 200))):
    ov = {"image": sm, "black_clear": True, "flip": flip, "scale": 1, "x": x, "y": y}
    R._TOPS.clear()
    want = old_apply_overlay_image(canvas, ov, sm)
    R._TOPS.clear()
    check(f"300x200 flip={flip} at {x},{y}", same(R.apply_overlay(canvas, ov, []), want))
R._TOPS_CAP = 1_000_000

# a picture small enough to be kept whole keeps using the whole-picture cache: a move to another place doesn't decode it again
opens = []
real_open = Image.open


def counting_open(fp, *a, **k):
    opens.append(fp)
    return real_open(fp, *a, **k)


R._TOPS_CAP = 4_000_000
R._TOPS.clear()
R._SIZES.clear()
Image.open = counting_open
try:
    ov = {"image": sm, "black_clear": True, "scale": 1, "x": 100, "y": 50}
    first = R.apply_overlay(canvas, ov, [])
    n1 = len(opens)
    for x, y in ((120, 60), (-30, 10), (300, 100)):
        ov = {"image": sm, "black_clear": True, "scale": 1, "x": x, "y": y}
        got = R.apply_overlay(canvas, ov, [])
        check(f"small picture at {x},{y} identical", same(got, old_apply_overlay_image(canvas, ov, sm)))
    check("small picture: no decode after the first draw", len(opens) == n1)
    check("small picture is kept whole", any(k[:3] == (sm, os.stat(sm).st_mtime_ns, os.stat(sm).st_size) and len(k) == 6 for k in R._TOPS))
finally:
    Image.open = real_open
R._TOPS_CAP = 1_000_000

# the window is kept: the second draw doesn't open the file again, and is faster
opens = []

ov = {"image": jpg, "scale": 1, "x": -250, "y": -200, "black_clear": True, "flip": True}
R._TOPS.clear()
R._SIZES.clear()
Image.open = counting_open
try:
    t = time.perf_counter()
    first = R.apply_overlay(canvas, ov, [])
    t1 = time.perf_counter() - t
    n1 = len(opens)
    t = time.perf_counter()
    second = R.apply_overlay(canvas, ov, [])
    t2 = time.perf_counter() - t
    n2 = len(opens)
finally:
    Image.open = real_open
check("first draw opens the file (size + window)", n1 >= 1)
check("second draw opens nothing (size and window both remembered)", n2 == n1)
check("second draw is faster", t2 < t1)
check("cached draw identical", same(first, second))
check("kept picture is no bigger than the card", all(v.width <= CW and v.height <= CH for v in R._TOPS.values()))

# a changed file (new mtime) is read again
Image.fromarray(255 - rgb, "RGB").save(jpg, quality=90)
st = os.stat(jpg)
os.utime(jpg, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
third = R.apply_overlay(canvas, ov, [])
R._TOPS.clear()
check("changed file is re-read", same(third, old_apply_overlay_image(canvas, ov, jpg)) and not same(third, second))

if fails:
    print(len(fails), "FAILED")
    sys.exit(1)
print("overlay window: all ok")
