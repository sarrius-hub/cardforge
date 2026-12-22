"""Title font per season / per card (show setting season_title_fonts, episode setting title_font): python3 scripts/test_titlefont.py
Temporary DATA_DIR, no Sonarr, no server. Checks: only the title changes (other texts identical), the loaded template is never changed,
card_key / design_key stay exactly as they were when nothing is set and change when a font is set, the card's own font beats the season's,
the settings round trip through the API (show, episode, bulk), and a font that isn't installed or isn't text is refused."""
import contextlib
import copy
import io
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
os.environ["SETUP_CODE"] = "ABC123"
for k in ("SONARR_URL", "SONARR_API_KEY", "RESET_PASSWORD", "CARDFORGE_IN_DOCKER"):
    os.environ.pop(k, None)
root = tempfile.mkdtemp(prefix="cftf_")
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
    from app import main as M, showroutes as SH, render  # noqa: E402
    c = TestClient(M.app, headers={"X-CardForge": "1"})
    c.__enter__()
M.settings.save({"SETUP_DONE": "1"})
M.series = lambda sid: {"title": "Show"}
M.progress_one = lambda *a, **k: None
M.season_mode = lambda *a, **k: False

SID = 5
BOLD, REG = "Montserrat-ExtraBold.ttf", "Montserrat-Regular.ttf"
still = os.path.join(root, "still.jpg")
Image.new("RGB", (1920, 1080), (90, 120, 150)).save(still)


def ep(season=1, title="A Long Enough Title", **more):
    return {"code": f"S{season:02d}E01", "season": season, "episodes": [1], "title": title, "recipe": None, "crop": {}, "episode_label": None,
            "season_label": None, "no_text": False, "side": None, "still": {"path": still}, **more}


def draw(e):
    img, warn = M.render_ep(SID, e)
    return img


def differs(a, b):
    return ImageChops.difference(a.convert("RGB"), b.convert("RGB")).getbbox()


# ---- drawing
M.save_show_cfg(SID, {"episodes": {}})
loaded = copy.deepcopy(M.load_recipe("Default"))
plain = draw(ep())
plain2 = draw(ep(season=2))
M.save_show_cfg(SID, {"episodes": {}, "season_title_fonts": {"1": REG}})
season_font = draw(ep())
check("a season's title font changes the title", differs(plain, season_font) is not None)
check("another season is not touched", differs(draw(ep(season=2)), plain2) is None)
check("the loaded template is never changed", M.load_recipe("Default") == loaded)
no_title_plain = (M.save_show_cfg(SID, {"episodes": {}}), draw(ep(title="")))[1]
M.save_show_cfg(SID, {"episodes": {}, "season_title_fonts": {"1": REG}})
check("with no title the card is the same (other texts untouched)", differs(no_title_plain, draw(ep(title=""))) is None)
own = draw(ep(title_font=BOLD))
M.save_show_cfg(SID, {"episodes": {}})
check("a card's own font gives the same card as the season's would", differs(own, draw(ep(title_font=BOLD))) is None)
M.save_show_cfg(SID, {"episodes": {}, "season_title_fonts": {"1": REG}})
check("the card's own font beats the season's", differs(draw(ep(title_font=BOLD)), season_font) is not None and differs(draw(ep(title_font=BOLD)), own) is None)
check("a card's own font differs from the template's", differs(plain, own) is not None)
M.save_show_cfg(SID, {"episodes": {}, "season_title_fonts": {"0": REG}})
check("Specials (season 0) work the same", differs(draw(ep(season=0)), plain) is not None)
# a preview at a smaller size goes through the same override
M.save_show_cfg(SID, {"episodes": {}})
small_plain = M.render_ep(SID, ep(), preview=True, fit=640)[0]
M.save_show_cfg(SID, {"episodes": {}, "season_title_fonts": {"1": REG}})
small_font = M.render_ep(SID, ep(), preview=True, fit=640)[0]
check("a small preview follows the title font too", differs(small_plain, small_font) is not None)

# ---- keys
M.save_show_cfg(SID, {"episodes": {}})
cfg = M.show_cfg(SID)
k0, d0 = SH.card_key(SID, ep(), cfg), M.design_key(SID, ep(), cfg)
cfg2 = {**cfg, "season_title_fonts": {}}
check("an empty list leaves both keys exactly as they were", SH.card_key(SID, ep(), cfg2) == k0 and M.design_key(SID, ep(), cfg2) == d0)
check("a title_font of null or empty leaves them too", SH.card_key(SID, ep(title_font=None), cfg) == k0 and SH.card_key(SID, ep(title_font=""), cfg) == k0)
cfg3 = {**cfg, "season_title_fonts": {"1": REG}}
check("a season's font changes the keys", SH.card_key(SID, ep(), cfg3) != k0 and M.design_key(SID, ep(), cfg3) != d0)
check("another season's keys stay", SH.card_key(SID, ep(season=2), cfg3) == SH.card_key(SID, ep(season=2), cfg))
check("a card's own font changes the keys, and differs per font", SH.card_key(SID, ep(title_font=BOLD), cfg) not in (k0, SH.card_key(SID, ep(title_font=REG), cfg)))
check("the same font by season or by card gives the same key", SH.card_key(SID, ep(title_font=REG), cfg) == SH.card_key(SID, ep(), cfg3))

# ---- the switch (season_title_fonts_on)
M.save_show_cfg(SID, {"episodes": {}, "season_title_fonts": {"1": REG}, "season_title_fonts_on": False})
cfg_off = M.show_cfg(SID)
check("switch off: the season font is ignored when drawing", differs(draw(ep()), plain) is None)
check("switch off: the card's key is the plain one", SH.card_key(SID, ep(), cfg_off) == k0 and M.design_key(SID, ep(), cfg_off) == d0)
check("switch off: the saved list is kept", cfg_off.get("season_title_fonts") == {"1": REG})
check("switch off: a card's own font still applies", differs(draw(ep(title_font=BOLD)), own) is None)
M.save_show_cfg(SID, {"episodes": {}, "season_title_fonts": {"1": REG}, "season_title_fonts_on": True})
check("switch on: the season font applies", differs(draw(ep()), season_font) is None and differs(draw(ep()), plain) is not None)
M.save_show_cfg(SID, {"episodes": {}, "season_title_fonts": {"1": REG}})
check("migration: a list with no switch value stays on", M.season_fonts_on(M.show_cfg(SID)) and differs(draw(ep()), season_font) is None)
check("no list and no switch is off", not M.season_fonts_on({}) and not M.season_fonts_on({"season_title_fonts": {}}))
check("an explicit true with no list is on, false is off", M.season_fonts_on({"season_title_fonts_on": True}) and not M.season_fonts_on({"season_title_fonts_on": False, "season_title_fonts": {"1": REG}}))
M.save_show_cfg(SID, {"episodes": {}, "season_title_fonts": {"1": REG}})
r = c.put(f"/api/show/{SID}", json={"season_title_fonts_on": False})
check("PUT writes an explicit false and keeps the list", r.status_code == 200 and M.show_cfg(SID).get("season_title_fonts_on") is False and M.show_cfg(SID).get("season_title_fonts") == {"1": REG}, r.text[:100])
check("and then the show draws plain", differs(draw(ep()), plain) is None)
r = c.put(f"/api/show/{SID}", json={"season_title_fonts_on": True})
check("PUT turns it on again with the list intact", r.status_code == 200 and M.show_cfg(SID).get("season_title_fonts_on") is True and differs(draw(ep()), season_font) is None)
check("a switch that isn't true or false is refused", c.put(f"/api/show/{SID}", json={"season_title_fonts_on": "yes"}).status_code == 400)
check("both lists know the switch", "season_title_fonts_on" in SH.SHOW_PUT_KEYS and "season_title_fonts_on" in __import__("app.plugins", fromlist=["x"]).CORE_SHOW_KEYS)
M.save_show_cfg(SID, {"episodes": {}})

# ---- API
r = c.put(f"/api/show/{SID}", json={"season_title_fonts": {"1": REG, "0": REG, "2": ""}})
check("PUT show accepts season_title_fonts", r.status_code == 200, r.text[:100])
check("kept without empty rows", M.show_cfg(SID).get("season_title_fonts") == {"1": REG, "0": REG}, str(M.show_cfg(SID).get("season_title_fonts")))
check("a font not installed is refused with a plain message", (r := c.put(f"/api/show/{SID}", json={"season_title_fonts": {"1": "Nope.ttf"}})).status_code == 400 and "isn’t installed" in r.text, r.text[:100])
check("a refused PUT changed nothing", M.show_cfg(SID).get("season_title_fonts") == {"1": REG, "0": REG})
check("not text is refused", c.put(f"/api/show/{SID}", json={"season_title_fonts": {"1": 5}}).status_code == 400)
check("a long name is refused", c.put(f"/api/show/{SID}", json={"season_title_fonts": {"1": "x" * 201}}).status_code == 400)
check("a bad season is refused", c.put(f"/api/show/{SID}", json={"season_title_fonts": {"one": REG}}).status_code == 400)
check("a list that isn't a list is refused", c.put(f"/api/show/{SID}", json={"season_title_fonts": "x"}).status_code == 400)
check("null clears the list", c.put(f"/api/show/{SID}", json={"season_title_fonts": None}).status_code == 200 and "season_title_fonts" not in M.show_cfg(SID))
check("both lists know the setting", "season_title_fonts" in SH.SHOW_PUT_KEYS and "season_title_fonts" in __import__("app.plugins", fromlist=["x"]).CORE_SHOW_KEYS)

r = c.put(f"/api/show/{SID}/ep/1/S01E01", json={"title_font": BOLD})
check("PUT episode sets title_font", r.status_code == 200 and M.show_cfg(SID)["episodes"]["S01E01"]["title_font"] == BOLD, r.text[:100])
check("a font not installed is refused for an episode", c.put(f"/api/show/{SID}/ep/1/S01E01", json={"title_font": "Nope.ttf"}).status_code == 400)
check("PUT episode with empty string clears it", c.put(f"/api/show/{SID}/ep/1/S01E01", json={"title_font": ""}).status_code == 200 and not M.show_cfg(SID)["episodes"]["S01E01"]["title_font"])
check("the light episode carries title_font", M._light_ep(1, [], [1], "S01E01", {"title_font": BOLD}, "T")["title_font"] == BOLD)
r = c.post(f"/api/show/{SID}/season/1/bulk", json={"codes": ["S01E02", "S01E03"], "set": {"title_font": REG}})
e = M.show_cfg(SID)["episodes"]
check("bulk sets title_font on every code", r.status_code == 200 and e["S01E02"]["title_font"] == REG and e["S01E03"]["title_font"] == REG, r.text[:100])
check("bulk with a font not installed is refused and writes nothing", c.post(f"/api/show/{SID}/season/1/bulk", json={"codes": ["S01E04"], "set": {"title_font": "Nope.ttf"}}).status_code == 400 and "S01E04" not in M.show_cfg(SID)["episodes"])
r = c.post(f"/api/show/{SID}/season/1/bulk", json={"codes": ["S01E02"], "set": {"title_font": None}})
check("bulk with null clears it", r.status_code == 200 and not M.show_cfg(SID)["episodes"]["S01E02"]["title_font"] and M.show_cfg(SID)["episodes"]["S01E03"]["title_font"] == REG)
check("bulk setting only a skip doesn't touch title_font", c.post(f"/api/show/{SID}/season/1/bulk", json={"codes": ["S01E03"], "set": {"skip": True}}).status_code == 200 and M.show_cfg(SID)["episodes"]["S01E03"]["title_font"] == REG)


# ---- review fixes
# stacked title layers follow the font; the cached template is never changed
stk = copy.deepcopy(M.load_recipe("Default"))
stk["title"]["under"] = [{"dx": 2, "dy": 2, "color": "#000000"}, {"dx": 4, "dy": 4, "font": BOLD, "color": "#ffffff"}]
orig_stk = copy.deepcopy(stk)
out = M.with_title_font(stk, REG)
check("every stacked layer takes the font", [u["font"] for u in out["title"]["under"]] == [REG, REG] and out["title"]["font"] == REG)
check("the template given is not mutated", stk == orig_stk)
check("no font returns the same template", M.with_title_font(stk, "") is stk)
M.save_show_cfg(SID, {"episodes": {}})
base_stk = M.render_ep(SID, ep(), stk)[0]
M.save_show_cfg(SID, {"episodes": {}, "season_title_fonts": {"1": REG}})
check("a stacked-title card draws differently with a font set", differs(base_stk, M.render_ep(SID, ep(), stk)[0]) is not None)
all_reg = copy.deepcopy(stk)
all_reg["title"]["font"] = REG
all_reg["title"]["under"] = [{**u, "font": REG} for u in all_reg["title"]["under"]]
check("same as a template written with that font", differs(M.render_ep(SID, ep(), stk)[0], M.render_ep(SID, ep(), all_reg, title_font=False)[0]) is None)
check("title_font=False draws the template as it is", differs(M.render_ep(SID, ep(), stk, title_font=False)[0], base_stk) is None)

# a plugin-drawn layout is untouched, and its key has no font flag
prof = {**M.load_recipe("Default"), "profile": "nobody"}
check("a plugin layout is returned as it is", M.with_title_font(prof, REG) is prof)
M.save_show_cfg(SID, {"episodes": {}, "season_title_fonts": {"1": REG}})
cfgp = M.show_cfg(SID)
check("a template that changes gets the flag in its key", "tfont:" + REG in M._card_inputs(SID, ep(), cfgp)[1])
_orig_load = M.load_recipe
M.load_recipe = lambda name: prof
check("a plugin layout's key has no flag", not any(str(x).startswith("tfont:") for x in M._card_inputs(SID, ep(), cfgp)[1]))
M.load_recipe = _orig_load

# safe font names
for bad in ("../x.ttf", "/etc/passwd", "a/b.ttf", "a\\b.ttf", ".", "..", "Montserrat-Regular", "x.txt", "Montserrat-Regular.ttf\x00"):
    check(f"refused: {bad!r}", c.put(f"/api/show/{SID}", json={"season_title_fonts": {"1": bad}}).status_code == 400)
check("upper-case file name resolves to the real file", SH.installed_font(REG.upper()) == REG)
for ks in ("\u00b2", "\u0661", "1.5", "-1", " 1"):
    check(f"season {ks!r} is a 400, not a 500", c.put(f"/api/show/{SID}", json={"season_title_fonts": {ks: REG}}).status_code == 400)

# a saved font that is gone doesn't block saving; a new missing one does
M.save_show_cfg(SID, {"episodes": {"S01E01": {"title_font": "Gone.ttf"}}, "season_title_fonts": {"1": "Gone.ttf"}})
r = c.put(f"/api/show/{SID}", json={"season_title_fonts": {"1": "Gone.ttf", "2": REG}})
check("the stored missing font is accepted again", r.status_code == 200 and M.show_cfg(SID)["season_title_fonts"] == {"1": "Gone.ttf", "2": REG}, r.text[:100])
check("a NEW missing font is still refused", c.put(f"/api/show/{SID}", json={"season_title_fonts": {"3": "Gone.ttf"}}).status_code == 400)
check("an episode keeps its stored missing font", c.put(f"/api/show/{SID}/ep/1/S01E01", json={"title_font": "Gone.ttf"}).status_code == 200)
check("another episode can't take it", c.put(f"/api/show/{SID}/ep/1/S01E02", json={"title_font": "Gone.ttf"}).status_code == 400)

# Design -> Fonts rename follows the shows' settings; "used by" lists them
fd = render.FONT_DIRS[0]
os.makedirs(fd, exist_ok=True)
import shutil  # noqa: E402
shutil.copy(os.path.join(render.FONT_DIRS[1], REG), os.path.join(fd, "Mine.ttf"))
render.font_index(refresh=True)
M.save_show_cfg(SID, {"episodes": {"S01E01": {"title_font": "Mine.ttf"}, "S01E02": {"title_font": BOLD}}, "season_title_fonts": {"1": "Mine.ttf", "2": BOLD}})
used = c.get("/api/fonts").json()["used"]
check("Design → Fonts counts a show's title fonts", any(x.startswith("Show: ") for x in used.get("Mine.ttf", [])), str(used.get("Mine.ttf")))
r = c.post("/api/fonts/Mine.ttf/rename", json={"name": "Renamed"})
cfg = M.show_cfg(SID)
check("rename rewrites the season list and the cards' own fonts", r.status_code == 200 and cfg["season_title_fonts"] == {"1": "Renamed.ttf", "2": BOLD}
      and cfg["episodes"]["S01E01"]["title_font"] == "Renamed.ttf" and cfg["episodes"]["S01E02"]["title_font"] == BOLD, r.text[:150] + str(cfg))

# the card editor's preview of a template object does not apply the override
seen = []
_orig_render = M.render_ep
M.render_ep = lambda *a, **k: (seen.append(k.get("title_font", True)), _orig_render(*a, **k))[1]
SH.ep_for_render = lambda sid, season, code: ep()
r1 = c.post("/api/preview", json={"sid": SID, "season": 1, "code": "S01E01", "recipe": M.load_recipe("Default")})
r2 = c.post("/api/preview", json={"sid": SID, "season": 1, "code": "S01E01"})
check("preview with a template object skips the override, a named one keeps it", r1.status_code == 200 and r2.status_code == 200 and seen == [False, True], str(seen) + r1.text[:80] + r2.text[:80])
M.render_ep = _orig_render

print("\n" + ("ALL PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
