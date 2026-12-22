"""A template per season (show setting season_templates) and adding a template the show doesn't have yet: python3 scripts/test_seasontemplates.py
Temporary DATA_DIR, no Sonarr, no server. Checks: which template a card gets (the episode's own, else its season's, else the main one),
card_key stays exactly as it was when no season template applies and changes when one does, the setting's round trip through the API,
a template that isn't one of the show's is refused, taking a template off the show clears the seasons that used it, the bulk menu keeps
an explicit main template in a season that has its own, and a renamed or deleted template is followed."""
import contextlib
import copy
import io
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
os.environ["SETUP_CODE"] = "ABC123"
for k in ("SONARR_URL", "SONARR_API_KEY", "RESET_PASSWORD", "CARDFORGE_IN_DOCKER"):
    os.environ.pop(k, None)
root = tempfile.mkdtemp(prefix="cfst_")
os.environ.update(DATA_DIR=os.path.join(root, "data"), TV_DIR=os.path.join(root, "tv"), FONTS_DIR=os.path.join(root, "fonts"))
os.makedirs(os.environ["TV_DIR"])
from PIL import Image, ImageChops  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

fails = []


def check(label, ok, extra=""):
    print(("ok    " if ok else "FAIL  ") + label + (f"  [{extra}]" if extra else ""))
    if not ok:
        fails.append(label)


with contextlib.redirect_stdout(io.StringIO()):
    from app import main as M, showroutes as SH  # noqa: E402
    c = TestClient(M.app, headers={"X-CardForge": "1"})
    c.__enter__()
M.settings.save({"SETUP_DONE": "1"})
M.series = lambda sid: {"title": "Show"}
M.progress_one = lambda *a, **k: None
M.season_mode = lambda *a, **k: False

SID = 7
still = os.path.join(root, "still.jpg")
Image.new("RGB", (1920, 1080), (90, 120, 150)).save(still)
# two more templates: copies of Default with another title colour, so their cards differ
for name, colour in (("Main", "#FF0000"), ("Second", "#00FF00"), ("Third", "#0000FF")):
    r = copy.deepcopy(M.load_recipe("Default"))
    r["title"]["color"] = colour
    M.write_json(os.path.join(M.recipe_dir(), name + ".json"), r)


def ep(season=1, **more):
    return {"code": f"S{season:02d}E01", "season": season, "episodes": [1], "title": "A Title", "recipe": None, "crop": {}, "episode_label": None,
            "season_label": None, "no_text": False, "side": None, "still": {"path": still}, **more}


def same(a, b):
    return ImageChops.difference(a.convert("RGB"), b.convert("RGB")).getbbox() is None


def draw(e):
    return M.render_ep(SID, e)[0]


# ---- which template
cfg = {"episodes": {}, "recipe": "Main", "templates": ["Second", "Third"]}
M.save_show_cfg(SID, cfg)
check("no season template: the main one", M.template_name(cfg, ep()) == "Main")
key_plain, main_card = SH.card_key(SID, ep(), M.show_cfg(SID)), draw(ep())
key_plain2 = SH.card_key(SID, ep(season=2), M.show_cfg(SID))
cfg["season_templates"] = {"2": "Second", "0": "Third"}
M.save_show_cfg(SID, cfg)
cfg = M.show_cfg(SID)
check("a season's template is used for that season", M.template_name(cfg, ep(season=2)) == "Second")
check("Specials (season 0) work the same", M.template_name(cfg, ep(season=0)) == "Third")
check("another season keeps the main one", M.template_name(cfg, ep()) == "Main")
check("the episode's own template beats the season's", M.template_name(cfg, ep(season=2, recipe="Third")) == "Third")
check("a saved episode record (no season number) with the season passed in", M.template_name(cfg, {}, 2) == "Second" and M.template_name(cfg, {}, 1) == "Main")
check("no show template at all: Default", M.template_name({}, ep()) == "Default")
check("a broken season list is ignored", M.template_name({"recipe": "Main", "season_templates": ["x"]}, ep()) == "Main")
second = (M.save_show_cfg(SID, {"episodes": {}, "recipe": "Second"}), draw(ep(season=2)))[1]
M.save_show_cfg(SID, cfg)
check("the season's card is drawn with the season's template", same(draw(ep(season=2)), second) and not same(draw(ep(season=2)), main_card))
check("a card in another season is drawn as before", same(draw(ep()), main_card))
check("card_key of a season with no template of its own is exactly as it was", SH.card_key(SID, ep(), cfg) == key_plain)
check("card_key changes for the season that got a template", SH.card_key(SID, ep(season=2), cfg) != key_plain2)

# ---- the API
M.save_show_cfg(SID, {"episodes": {}, "recipe": "Main"})
r = c.put(f"/api/show/{SID}", json={"templates": ["Main", "Second"]})
check("a template from Design can be added to the show", r.status_code == 200 and M.show_templates(M.show_cfg(SID)) == ["Main", "Second"], r.text)
r = c.put(f"/api/show/{SID}", json={"season_templates": {"2": "Second"}})
check("a season's template is saved", r.status_code == 200 and M.show_cfg(SID).get("season_templates") == {"2": "Second"}, r.text)
r = c.put(f"/api/show/{SID}", json={"season_templates": {"1": "Third"}})
check("a template that isn't on the show is refused", r.status_code == 400 and M.show_cfg(SID).get("season_templates") == {"2": "Second"}, r.text)
for bad in ({"x": "Second"}, ["Second"], {"1": 5}, "Second"):
    r = c.put(f"/api/show/{SID}", json={"season_templates": bad})
    check(f"refused: {json.dumps(bad)}", r.status_code == 400, r.text)
r = c.put(f"/api/show/{SID}", json={"templates": ["Main", "Second", "Third"], "season_templates": {"2": "Second", "3": "Third", "1": ""}})
check("templates and seasons in one request; an empty choice is no choice", r.status_code == 200 and M.show_cfg(SID).get("season_templates") == {"2": "Second", "3": "Third"}, r.text)
r = c.put(f"/api/show/{SID}", json={"templates": "Second"})
check("templates that aren't a list are refused", r.status_code == 400, r.text)

r = c.put(f"/api/show/{SID}", json={"season_templates": {"2": "Second", "3": "Third", "1": "Main"}})
check("the main template as a season's choice is no choice", r.status_code == 200 and M.show_cfg(SID).get("season_templates") == {"2": "Second", "3": "Third"}, r.text)
r = c.put(f"/api/show/{SID}", json={"recipe": "Third"})
check("a new main template: the season that had it follows the main one from now on", r.status_code == 200 and M.show_cfg(SID).get("season_templates") == {"2": "Second"}, r.text)
c.put(f"/api/show/{SID}", json={"recipe": "Main", "season_templates": {"2": "Second", "3": "Third"}})

# the bulk menu: the template these cards get anyway keeps no choice of their own; the main one in a season with its own is kept
M.set_ep(SID, "S02E01", title="x")
M.set_ep(SID, "S01E01", title="x")
c.post(f"/api/show/{SID}/season/2/bulk", json={"codes": ["S02E01"], "set": {"recipe": "Second"}})
check("bulk: the season's own template keeps no choice", not M.show_cfg(SID)["episodes"]["S02E01"].get("recipe"))
c.post(f"/api/show/{SID}/season/2/bulk", json={"codes": ["S02E01"], "set": {"recipe": "Main"}})
check("bulk: the main template is kept in a season with its own", M.show_cfg(SID)["episodes"]["S02E01"].get("recipe") == "Main")
c.post(f"/api/show/{SID}/season/1/bulk", json={"codes": ["S01E01"], "set": {"recipe": "Main"}})
check("bulk: the main template keeps no choice in a plain season", not M.show_cfg(SID)["episodes"]["S01E01"].get("recipe"))

# taking a template off the show
r = c.put(f"/api/show/{SID}", json={"templates": ["Main", "Second"]})
check("a template taken off the show is no season's template any more", r.status_code == 200 and M.show_cfg(SID).get("season_templates") == {"2": "Second"}, r.text)
check("the template itself is still there", os.path.exists(os.path.join(M.recipe_dir(), "Third.json")))
r = c.put(f"/api/show/{SID}", json={"templates": ["Main"]})
check("the last one too: no season templates left", r.status_code == 200 and "season_templates" not in M.show_cfg(SID), r.text)

# ---- a renamed or deleted template
M.save_show_cfg(SID, {"episodes": {}, "recipe": "Main", "templates": ["Second", "Third"], "season_templates": {"1": "Second", "2": "Third"}})
M._recipe_renamed("Second", "Second B")
check("a renamed template is followed", M.show_cfg(SID).get("season_templates") == {"1": "Second B", "2": "Third"})
M._recipe_renamed("Third", None)
check("a deleted template is let go", M.show_cfg(SID).get("season_templates") == {"1": "Second B"})
M._recipe_renamed("Second B", None)
check("the last one deleted: no list left", "season_templates" not in M.show_cfg(SID))

print("\nseason templates tests:", "all passed" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
