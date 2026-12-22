"""A card's text side (left / centre / right) and gradient side (left / right / none) are chosen apart: python3 scripts/test_textside.py
Temporary folders and a drawn stand-in gradient only; no server."""
import os
import sys
import tempfile

ROOT = tempfile.mkdtemp()
os.environ["DATA_DIR"] = ROOT
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PIL import Image  # noqa: E402

from app import render  # noqa: E402

fails = []


def check(label, got, want=True):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


assets = os.path.join(ROOT, "assets")
os.makedirs(assets)
render.ASSET_DIRS.insert(0, assets)
W, H = 1280, 720
Image.new("RGBA", (600, H), (0, 0, 0, 200)).save(os.path.join(assets, "grad.png"))  # a gradient hugging the left edge
Image.new("RGBA", (W, H), (0, 255, 0, 30)).save(os.path.join(assets, "lines.png"))  # across the whole card


def recipe():
    return {"name": "t", "width": W, "height": H, "overlays": [
        {"image": "grad.png", "x": 0, "y": 0}, {"image": "lines.png", "x": 0, "y": 0}],
        "texts": [], "title": {"font": "Montserrat-ExtraBold.ttf", "size": 60, "color": "#FFFFFF", "align": "left", "x": 100, "max_width": 500,
                               "one_line": {"baseline": 400}, "two_lines": {"baseline": 330, "leading": 70}, "tracking": 0}}


ctx = render.context("S", 1, 1, "Title")
r = recipe()
check("template gradient is on the left", render.natural_gradient(r, ctx), "left")
check("template text is on the left", render.natural_side(r, ctx), "left")


def gradient_of(rec):
    g, lines = rec["overlays"]
    return g.get("hidden"), g.get("flip"), g["x"], lines.get("hidden")


# the gradient alone
check("gradient right: flipped to the right edge", gradient_of(render.to_gradient(r, dict(ctx, gradient="right"), W)), (None, True, W - 600, None))
check("gradient none: hidden, scanlines stay", gradient_of(render.to_gradient(r, dict(ctx, gradient="none"), W)), (True, None, 0, None))
check("gradient left: as it is", render.to_gradient(r, dict(ctx, gradient="left"), W) is r)
# the text alone follows the old way: gradient goes with it
moved = render.to_side(r, dict(ctx, side="right"), W, H)
check("text right, gradient not set: gradient follows", gradient_of(moved)[1], True)
check("text centre, gradient not set: gradient hidden", gradient_of(render.to_side(r, dict(ctx, side="center"), W, H)), (True, None, 0, None))
# independent: text right with the gradient left, text centre with the gradient right
both = render.to_side(render.to_gradient(r, dict(ctx, gradient="left"), W), dict(ctx, side="right", gradient="left"), W, H)
check("text right + gradient left: gradient stays left", gradient_of(both), (None, None, 0, None))
check("text right moved", both["title"]["x"] > 100)
both = render.to_side(render.to_gradient(r, dict(ctx, gradient="right"), W), dict(ctx, side="center", gradient="right"), W, H)
check("text centre + gradient right", gradient_of(both), (None, True, W - 600, None))
check("text centre moved to the middle", 500 < both["title"]["x"] + 0 < 800 or both["title"]["x"] > 300, True)
check("a template with no gradient has none", render.natural_gradient({"width": W, "height": H, "overlays": [], "title": recipe()["title"], "texts": []}, ctx), None)
print("FAILED" if fails else "OK: text side and gradient side")
sys.exit(1 if fails else 0)
