"""Tests that a drawn (parametric) gradient gets a box for the editor's corner grips, and that the box changes no pixels:
the card is the same with and without the editor asking for boxes. python3 scripts/test_gradient_box.py (PYTHONPATH=. if needed).
Temporary folders; no server, Sonarr or NAS."""
import copy
import os
import shutil
import sys
import tempfile

root = tempfile.mkdtemp()
os.environ.update(DATA_DIR=os.path.join(root, "data"), ASSETS_DIR=os.path.join(root, "assets"), FONTS_DIR=os.path.join(root, "fonts"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PIL import Image, ImageChops  # noqa: E402

from app import render  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


still = Image.new("RGB", (400, 300), (90, 120, 150))
ctx = render.context("Show", 1, 1, "A Title")


def draw(overlays, boxes):
    recipe = {"name": "grad-test", "width": 400, "height": 300, "overlays": copy.deepcopy(overlays), "texts": []}
    return render.render(recipe, still, ctx, None, boxes)[0].convert("RGB")


grad = {"y": 100, "height": 120, "color": "#000000", "alpha_top": 0.0, "alpha_bottom": 0.9}
boxes = []
a = draw([grad], boxes)
check("the band: full width, from y down by height", [(b["id"], b["bbox"]) for b in boxes], [("ov0", [0, 100, 400, 220])])
check("a band under half the card has a handle (not big)", boxes[0]["big"], False)
b = draw([grad], None)
check("asking for boxes changes no pixels", ImageChops.difference(a, b).getbbox() is None, True)

boxes = []
draw([dict(grad, y=50, height=250)], boxes)
check("a band over half the card is big", boxes[0]["big"], True)
boxes = []
draw([dict(grad, y=250, height=500)], boxes)
check("kept on the card", boxes[0]["bbox"], [0, 250, 400, 300])
boxes = []
draw([{"y": 100, "color": "#000000"}], boxes)
check("no height: down to the bottom", boxes[0]["bbox"], [0, 100, 400, 300])
boxes = []
draw([dict(grad, hidden=True), dict(grad, y=300)], boxes)
check("a hidden one and one off the card have none", boxes, [])
boxes = []
draw([grad, dict(grad, y=0, height=40)], boxes)
check("ids follow list places", [x["id"] for x in boxes], ["ov0", "ov1"])
# the same card from the kept background (base_key) as drawn fresh
boxes1, boxes2 = [], []
recipe = {"name": "grad-test", "width": 400, "height": 300, "overlays": [grad], "texts": []}
render.render(recipe, still, ctx, None, boxes1, base_key="k")
render.render(recipe, still, ctx, None, boxes2, base_key="k")
check("the kept background answers the same box", boxes1, boxes2)

if fails:
    print(len(fails), "failed")
    sys.exit(1)
shutil.rmtree(root, ignore_errors=True)
print("gradient box: all passed")
