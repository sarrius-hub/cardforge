"""The card editor's preview says when a plugin's card layout drew it (header X-Plugin-Layout: 1), so the page doesn't hold back a pan
(the plugin may put the still in a box of another shape): python3 scripts/test_preview_pluginlayout.py
Temporary data folder; the drawing and the episode are stand-ins, the plugin test is plugins.card_profile_for / the recipe's "profile"."""
import os
import sys
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PIL import Image  # noqa: E402

from app import main as M  # noqa: E402
from app import plugins, showroutes  # noqa: E402

fails = []


def check(label, got, want=True):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


showroutes.ep_for_render = lambda sid, season, code: {"code": code}
M.render_ep = lambda sid, ep, recipe=None, boxes=None, preview=False, fit=None, title_font=True: (Image.new("RGB", (64, 36)), [])
real_for = plugins.card_profile_for
plugins.card_profile_for = lambda r: {"id": "stand-in"} if isinstance(r, dict) and r.get("layout") == "fancy" else None
body = lambda recipe: {"sid": 1, "season": 1, "code": "S01E01", "recipe": recipe}  # noqa: E731
try:
    check("a plain recipe: no header", "x-plugin-layout" in showroutes.api_preview(body({"width": 1280, "height": 720})).headers, False)
    check("a recipe with a profile: header", showroutes.api_preview(body({"profile": "whatever"})).headers.get("x-plugin-layout"), "1")
    check("a recipe a plugin's detect matches: header", showroutes.api_preview(body({"layout": "fancy"})).headers.get("x-plugin-layout"), "1")
    plugins.card_profile_for = real_for
    check("plain again: no header", "x-plugin-layout" in showroutes.api_preview(body({"width": 1280, "height": 720})).headers, False)
finally:
    plugins.card_profile_for = real_for
print("preview plugin layout:", "FAILED " + ", ".join(fails) if fails else "all passed")
sys.exit(1 if fails else 0)
