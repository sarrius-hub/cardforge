"""Tests for Show settings → Seasons are called "Series": python3 scripts/test_season_word.py
The wording helper, a drawn card (Default template) and the poster label, both ways. No server, Sonarr or NAS."""
import json
import os
import sys
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PIL import Image, ImageChops  # noqa: E402

from app import postertemplates as PT, render  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


# the helper: case and plural kept, off changes nothing
R = render.reword_season
check("helper Season", R("Season 3"), "Series 3")
check("helper SEASON", R("SEASON {season}"), "SERIES {season}")
check("helper season", R("season {season2}"), "series {season2}")
check("helper plural", R("All Seasons"), "All Series")
check("helper plural upper", R("SEASONS"), "SERIES")
check("helper off", R("Season 3", False), "Season 3")
check("helper not inside a word", R("Seasoned Reasons"), "Seasoned Reasons")

# Miniseries: never a number, case kept, plural too
check("mini Season", R("Season {season}", "mini"), "Miniseries")
check("mini SEASON", R("SEASON {season}", "mini"), "MINISERIES")
check("mini lower, season2", R("season {season2}", "mini"), "miniseries")
check("mini plural", R("All Seasons", "mini"), "All Miniseries")
check("mini bare number token stays", R("S{season}", "mini"), "S{season}")
check("mini not inside a word", R("Seasoned", "mini"), "Seasoned")
check("season_name", [render.season_name(n, s) for s, n in ((False, 3), (True, 3), ("mini", 1), ("mini", 2), ("mini", 7), ("mini", 0), (True, 0))],
      ["Season 3", "Series 3", "Miniseries", "Miniseries", "Miniseries", "Specials", "Specials"])

# the card: Default's "Season {season}" text. Off (and a show with no setting) draws exactly as before; Series draws differently
with open(os.path.join(os.path.dirname(render.__file__), "builtin", "recipes", "Default.json")) as f:
    recipe = json.load(f)
still = Image.new("RGB", (1280, 720), (70, 90, 120))
ctx = render.context("Show", 2, 4, "A Title")
ctx.update(plural=False, season="2", special=False, season_label="")


def card(**extra):
    img, _ = render.render(recipe, still, {**ctx, **extra}, None, [])
    return img


plain, off, series = card(), card(series=False), card(series=True)
same = lambda a, b: ImageChops.difference(a, b).getbbox() is None  # noqa: E731
check("card: no setting = off", same(plain, off), True)
check("card: Series differs", same(plain, series), False)
# the drawn words: Series reads Series (the same as a template that says Series itself)
spelled = json.loads(json.dumps(recipe))
for t in spelled["texts"]:
    t["text"] = t["text"].replace("Season", "Series")
img, _ = render.render(spelled, still, ctx, None, [])
check("card: Series = a template that says Series", same(series, img), True)
# Specials (season 0) read "Special" in both modes
check("card: specials unchanged", same(card(special=True), card(special=True, series=True)), True)

# Miniseries cards: every season draws "Miniseries" (a template that says that itself), never a number
def mini_card(n):
    c = render.context("Show", n, 4, "A Title")
    c.update(plural=False, season=str(n), special=False, season_label="", series="mini")
    img, _ = render.render(recipe, still, c, None, [])
    return img


def said(n, text):
    sp = json.loads(json.dumps(recipe))
    for t in sp["texts"]:
        t["text"] = t["text"].replace("Season {season}", text)
    c = render.context("Show", n, 4, "A Title")
    c.update(plural=False, season=str(n), special=False, season_label="")
    img, _ = render.render(sp, still, c, None, [])
    return img


check("card: Miniseries S1 = a template that says Miniseries", same(mini_card(1), said(1, "Miniseries")), True)
check("card: Miniseries S2 = a template that says Miniseries", same(mini_card(2), said(2, "Miniseries")), True)
check("card: Miniseries S1 and S2 are the same picture", same(mini_card(1), mini_card(2)), True)
check("card: Miniseries differs from Season", same(mini_card(1), card()), False)
check("card: Miniseries special unchanged", same(card(special=True), card(special=True, series="mini")), True)

# the poster label (SEASON TEN / SERIES TEN)
check("poster label", PT.season_label(10), "SEASON TEN")
check("poster label series", PT.season_label(10, True), "SERIES TEN")
check("poster label specials", PT.season_label(0, True), "SPECIALS")
check("poster label mini 1", PT.season_label(1, "mini"), "MINISERIES")
check("poster label mini 2", PT.season_label(2, "mini"), "MINISERIES")
check("poster label mini specials", PT.season_label(0, "mini"), "SPECIALS")

print("FAILED: " + ", ".join(fails) if fails else "season word: all passed")
sys.exit(1 if fails else 0)
