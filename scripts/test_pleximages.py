"""Test: the Plex Images plugin (external-plugins/pleximages/): python3 scripts/test_pleximages.py
No network: the season page is a small stand-in written like the real watch.plex.tv page (aria-label per episode, a second copy of the
episode in a carousel, Plex's resizer address around the original metadata-static picture). What this shows is the plugin's reading rules and
its registration; it does not show that watch.plex.tv still looks like the stand-in."""
import importlib.util
import os
import sys
import tempfile
import urllib.parse

tmp = tempfile.mkdtemp(prefix="cfpleximages_")
os.environ.update(DATA_DIR=os.path.join(tmp, "data"), TV_DIR=os.path.join(tmp, "tv"))
os.makedirs(os.environ["TV_DIR"])
here = os.path.dirname(os.path.abspath(__file__))
if os.path.isdir(os.path.join(here, "..", "app")):
    sys.path.insert(0, os.path.join(here, ".."))
sys.path.insert(0, here)

from fastapi import FastAPI  # noqa: E402
from PIL import Image  # noqa: E402

from app import plugins, render  # noqa: E402
import extplugins  # noqa: E402

fails = []


def check(label, ok, extra=""):
    print(("ok    " if ok else "FAIL  ") + label + (f"  [{extra}]" if extra else ""))
    if not ok:
        fails.append(label)


PICS = {1: "https://metadata-static.plex.tv/b/aa/p1.jpg", 2: "https://metadata-static.plex.tv/b/aa/p2.jpg"}


def photo(u, size="large-1920"):
    return f"https://images.plex.tv/photo?size={size}&amp;scale=1&amp;url=" + urllib.parse.quote(u, safe="")


def episode(n, title):
    return (f'<li><a aria-label="Some Show - Season 1 \u2022 Episode {n} - {title}" class="x" href="/show/some-show/season/1/episode/{n}"></a>'
            f'<img alt="" src="{photo(PICS[n])}"></li>')


# the page lists the episodes twice (a carousel, then the list); the second copy of 1 has no picture of its own
PAGE = ('<html>' + episode(1, "Pilot") + episode(2, "Miss &amp; Right") +
        '<a aria-label="Some Show - Season 1 \u2022 Episode 1 - Pilot"></a><img src="https://images.plex.tv/photo?url=x"></html>')

spec = importlib.util.spec_from_file_location("pw_under_test", os.path.join(extplugins.folder(), "pleximages", "plugin.py"))
pw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pw)

calls = []


class Resp:
    def __init__(self, code, text=""):
        self.status_code, self.text = code, text

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


def fake_get(url, **kw):
    calls.append(url)
    return Resp(200, PAGE) if url.endswith("/show/some-show/season/1") else Resp(404)


pw.httpx.get = fake_get

# ---- registration through the real loader
app = FastAPI()
plugins.load_all(app, [(extplugins.folder(), "built in")])
rec = next((r for r in plugins.panel() if r["id"] == "pleximages"), None)
check("it loads with no error", rec is not None and not rec.get("error"), str(rec)[:200])
srcs = [s for s in plugins.image_sources() if s["id"] == "pleximages"]
check("it declares one image source, Plex Images, order 95", len(srcs) == 1 and srcs[0]["name"] == "Plex Images" and srcs[0]["order"] == 95, str(srcs)[:200])
check("its paste-a-link box is plex_url for watch.plex.tv", srcs and srcs[0]["url_field"]["key"] == "plex_url" and "plex" in srcs[0]["url_field"]["host"])

# ---- reading
check("the show comes from a pasted link only",
      pw.plex_slug("https://watch.plex.tv/show/Some-Show") == "some-show" and pw.plex_slug("https://watch.plex.tv/show/some-show/season/2/episode/3") == "some-show"
      and pw.plex_slug("https://example.com/show/some-show") is None and pw.plex_slug("") is None)


class Api:
    UA = {"User-Agent": "t"}
    lookup_dir = os.path.join(tmp, "lookups")

    def cand(self, source, ref, label="", width=0, height=0, **extra):
        return {"source": source, "ref": ref, "label": label, "width": width, "height": height}

    def norm(self, t):
        import re
        return re.sub(r"[^a-z0-9]", "", t.lower())


pw._api = Api()
eps = pw.plex_episodes("some-show", 1)
check("two episodes, each with the original metadata-static picture (not the resizer's address)",
      [(e["episode"], e["img"]) for e in eps] == [(1, PICS[1]), (2, PICS[2])], str(eps))
check("a title with &amp; is read as plain text", eps[1]["title"] == "Miss & Right", eps[1]["title"])
n = len(calls)
pw.plex_episodes("some-show", 1)
check("the season page is kept for a day (no second request)", len(calls) == n)
check("only the season page is asked for", calls == ["https://watch.plex.tv/show/some-show/season/1"], str(calls))
got = pw.plex_stills("some-show", 1, 9, "Miss & Right")
check("an episode is found by title first", [c["ref"] for c in got] == [PICS[2]], str(got))
got = pw.plex_stills("some-show", 1, 1, "Another title")
check("else by episode number", [c["ref"] for c in got] == [PICS[1]], str(got))
check("a season Plex doesn't have gives no pictures, no error", pw.plex_stills("some-show", 5, 1, "x") == [])
check("no link means no request and no pictures", pw.plex_stills(None, 1, 1, "x") == [])

# ---- a 4:3 picture fills a 16:9 card (the card drawing's own cover, no stretching, no bars)
src = Image.new("RGB", (400, 300), (10, 20, 30))
for x in range(400):
    for y in (0, 299):
        src.putpixel((x, y), (255, 0, 0))   # top and bottom rows: cut off when zoomed to fill
out = render.cover(src, 1920, 1080, None)
check("400x300 covers 1920x1080 exactly", out.size == (1920, 1080))
check("the picture is zoomed to fill (top and bottom cut, no bars)", out.getpixel((960, 0)) != (255, 0, 0) and out.getpixel((0, 540)) == (10, 20, 30) and out.getpixel((1919, 540)) == (10, 20, 30))

print()
print("pleximages: all passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
