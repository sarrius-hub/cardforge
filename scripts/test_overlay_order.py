"""Tests that the order of a template's pictures (the Layers list in Adjust) is the order they are drawn in:
the later picture in the list is on top; a hidden one isn't drawn; the order changes the card and nothing else does.
python3 scripts/test_overlay_order.py   (PYTHONPATH=. if needed). Temporary folders; no server, Sonarr or NAS."""
import copy
import os
import shutil
import sys
import tempfile

root = tempfile.mkdtemp()
assets = os.path.join(root, "assets")
os.makedirs(assets)
os.environ.update(DATA_DIR=os.path.join(root, "data"), ASSETS_DIR=assets, FONTS_DIR=os.path.join(root, "fonts"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PIL import Image, ImageChops  # noqa: E402

from app import render  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


RED, BLUE = (255, 0, 0), (0, 0, 255)
Image.new("RGB", (200, 200), RED).save(os.path.join(assets, "red.png"))
Image.new("RGB", (200, 200), BLUE).save(os.path.join(assets, "blue.png"))
SPOT = (150, 150)  # inside both pictures
still = Image.new("RGB", (400, 300), (10, 10, 10))
ctx = render.context("Show", 1, 1, "A Title")


def pic(name, x, y):
    return {"image": name, "x": x, "y": y, "w": 200, "h": 200, "scale": 1, "blend": "normal", "opacity": 1, "label": name}


def card(overlays):
    recipe = {"name": "order-test", "width": 400, "height": 300, "overlays": copy.deepcopy(overlays), "texts": []}
    img, _ = render.render(recipe, still, ctx, None, [])
    return img.convert("RGB")


red, blue = pic("red.png", 100, 50), pic("blue.png", 100, 50)
a, b = card([red, blue]), card([blue, red])
check("blue last: blue shows where they overlap", a.getpixel(SPOT), BLUE)
check("red last: red shows where they overlap", b.getpixel(SPOT), RED)
check("the two orders draw different cards", ImageChops.difference(a, b).getbbox() is None, False)
# a place where only one of the two reaches: it never depends on the order
red2, blue2 = pic("red.png", 0, 0), pic("blue.png", 100, 50)
c, d = card([red2, blue2]), card([blue2, red2])
check("only-red part is red in both orders", (c.getpixel((20, 20)), d.getpixel((20, 20))), (RED, RED))
check("only-blue part is blue in both orders", (c.getpixel((290, 240)), d.getpixel((290, 240))), (BLUE, BLUE))
check("the overlap follows the order", (c.getpixel(SPOT), d.getpixel(SPOT)), (BLUE, RED))

# a hidden picture isn't drawn, wherever it is in the list
hid = dict(blue, hidden=True)
check("hidden last: the one below shows", card([red, hid]).getpixel(SPOT), RED)
check("hidden first: the other shows", card([hid, red]).getpixel(SPOT), RED)
check("hidden = left out", ImageChops.difference(card([red, hid]), card([red])).getbbox() is None, True)
# hiding the top one then showing it again gives the picture it had
check("shown again", ImageChops.difference(card([red, dict(hid, hidden=False)]), a).getbbox() is None, True)
# the same order twice gives the same card
check("same order, same card", ImageChops.difference(card([red, blue]), a).getbbox() is None, True)

# the editor's boxes name pictures by their place in the list (ov0 is the bottom one), hidden ones included
boxes = []
recipe = {"name": "order-test", "width": 400, "height": 300, "overlays": [copy.deepcopy(hid), copy.deepcopy(red)], "texts": []}
render.render(recipe, still, ctx, None, boxes)
check("boxes: ids follow list places (the hidden ov0 has none)", [x["id"] for x in boxes], ["ov1"])

if fails:
    print(len(fails), "failed")
    sys.exit(1)
shutil.rmtree(root, ignore_errors=True)
print("overlay order: all passed")
