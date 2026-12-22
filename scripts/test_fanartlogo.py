"""The poster editor's second place for a title logo, fanart.tv (/api/poster/{key}/logos/fanart): only for a show or season, only a
PNG, nothing when there's no key or no logo or fanart.tv can't be reached, and never an error: python3 scripts/test_fanartlogo.py
Stand-ins for Sonarr, TMDB and fanart.tv; temporary DATA_DIR."""
import os
import sys
import tempfile

root = tempfile.mkdtemp()
tv, bk, data = (os.path.join(root, n) for n in ("tv", "backup", "data"))
for d in (tv, bk, data):
    os.makedirs(d)
os.environ.update(DATA_DIR=data, TV_DIR=tv, BACKUP_DIR=bk)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import httpx  # noqa: E402

from app import fontfind, posters  # noqa: E402
from app import main as M  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", str(got)[:300], "\n   want", str(want)[:300])


subject = {"kind": "show", "sid": 7}
def no_subject(key):
    raise AssertionError("the endpoint must read the key only (no TMDB call)")


posters.subject = no_subject
_endpoint = posters.api_poster_logos_fanart
posters.api_poster_logos_fanart = lambda key: (posters._FANART_CACHE.clear(), _endpoint(key))[1]  # (each check below changes the stand-ins: no remembered answer)
M.series = lambda sid: {"tvdbId": 12345, "title": "X"}
seen = []
asked = []


def logo(answer):
    def f(tvdb, png_only=False, who=''):
        seen.append((tvdb, png_only))
        asked.append(who)
        if isinstance(answer, Exception):
            raise answer
        return answer
    return f


png = "https://assets.fanart.tv/fanart/tv/12345/hdtvlogo/x-1.png"
fontfind.fanart_logo = logo(png)
got = posters.api_poster_logos_fanart("tv-7")
check("a show gets its fanart.tv logo, labelled", got, [{"url": png, "thumb": png, "label": "fanart.tv · best match", "source": "fanart.tv"}])
check("looked up by the show's TVDB id, PNG only", seen, [(12345, True)])
check("a season gets the show's logo", len(posters.api_poster_logos_fanart("tv-7-s2")), 1)
for key in ("movie-603", "collection-2344", "tpl-VGVzdA"):
    seen.clear()
    check(f"{key} gets nothing (and fanart.tv isn't asked)", (posters.api_poster_logos_fanart(key), seen), ([], []))
for key in ("", "nonsense", "tv-x", "tv-7-s", "../etc"):
    check(f"a bad key ({key!r}) is nothing, not an error", posters.api_poster_logos_fanart(key), [])
fontfind.fanart_logo = logo(None)
check("no key or no logo: nothing offered", posters.api_poster_logos_fanart("tv-7"), [])
fontfind.fanart_logo = logo("https://assets.fanart.tv/fanart/tv/12345/clearlogo/x.jpg")
check("only a PNG is offered (a JPEG has no see-through background)", posters.api_poster_logos_fanart("tv-7"), [])
fontfind.fanart_logo = logo(httpx.ConnectError("down"))
check("fanart.tv unreachable: nothing, no error", posters.api_poster_logos_fanart("tv-7"), [])
fontfind.fanart_logo = logo(png)
M.series = lambda sid: (_ for _ in ()).throw(M.HTTPException(404, "no such show"))
check("a show Sonarr doesn't know: nothing, no error", posters.api_poster_logos_fanart("tv-7"), [])
M.series = lambda sid: (_ for _ in ()).throw(RuntimeError("Sonarr is down"))
check("Sonarr failing in any way: nothing, no error", posters.api_poster_logos_fanart("tv-7"), [])
M.series = lambda sid: {"tvdbId": 12345}
fontfind.fanart_logo = logo(ValueError("odd answer"))
check("anything fanart.tv's side raises: nothing, no error", posters.api_poster_logos_fanart("tv-7"), [])

# fanart_logo itself: the best PNG when the best of all isn't one; Find font (no png_only) still takes the best of all
real = httpx.get
answer = {"hdtvlogo": [{"url": "https://assets.fanart.tv/x/best.jpg", "lang": "en", "likes": "9"}, {"url": "second.png", "lang": "en", "likes": "3"}],
          "clearlogo": [{"url": "https://assets.fanart.tv/x/old.png", "lang": "en", "likes": "1"}]}


class Reply:
    status_code = 200
    headers = {"content-type": "application/json"}

    def json(self):
        return answer


import app.settings as _s  # noqa: E402
_s.load = lambda: {"FANART_API_KEY": "KEY"}
httpx.get = lambda *a, **k: Reply()
fontfind_real = __import__("importlib").reload(fontfind)
check("Find font: the best logo of any type, as before", fontfind_real.fanart_logo(1), "https://assets.fanart.tv/x/best.jpg")
check("poster editor: the best PNG instead", fontfind_real.fanart_logo(1, png_only=True), "https://assets.fanart.tv/fanart/tv/1/hdtvlogo/second.png")
answer = {"hdtvlogo": [{"url": "https://assets.fanart.tv/x/best.jpg", "lang": "en"}]}
check("no PNG at all: nothing", fontfind_real.fanart_logo(1, png_only=True), None)
httpx.get = real

# the log line says who asked
class Refuse:
    status_code = 403
    headers = {"content-type": "text/plain"}
    text = "no"


httpx.get = lambda *a, **k: Refuse()
logged = []
fontfind_real.print = lambda *a, **k: logged.append(" ".join(str(x) for x in a))
fontfind_real.fanart_logo(1)
fontfind_real.fanart_logo(1, png_only=True, who="Poster editor")
check("a refusal names who asked (Find font, Poster editor), once per key tried", [x.split(" answered")[0] for x in logged],
      ["CardForge: Find font: fanart.tv"] * 2 + ["CardForge: Poster editor: fanart.tv"] * 2)
httpx.get = real

# reopening the Title tab: the same answer for a minute, nothing asked of fanart.tv again; a changed key is a new question.
# The clock is ours (posters.time), so the minute can be crossed exactly.
class Clock:
    now = 1000.0
    def __getattr__(self, name):
        return getattr(time, name)
    def time(self):
        return self.now


import time  # noqa: E402
clock = Clock()
posters.time = clock
posters.api_poster_logos_fanart = _endpoint
posters._FANART_CACHE.clear()
seen.clear()
asked.clear()
M.series = lambda sid: {"tvdbId": 12345}
fontfind.fanart_logo = logo(png)
_s.load = lambda: {"FANART_API_KEY": "KEY"}
first = posters.api_poster_logos_fanart("tv-7")
second = posters.api_poster_logos_fanart("tv-7-s2")  # another season of the same show
check("the second look is the remembered answer, and fanart.tv was asked once, as the poster editor", (second == first and len(first) == 1, len(seen), asked), (True, 1, ["Poster editor"]))
# a "no logo / can't be reached" answer (fanart_logo answers None) is remembered too: a slow failure isn't repeated
M.series = lambda sid: {"tvdbId": 77777}
fontfind.fanart_logo = logo(None)
n0 = len(seen)
r1 = posters.api_poster_logos_fanart("tv-9")
r2 = posters.api_poster_logos_fanart("tv-9")
check("a None answer is remembered: asked once for two looks, both empty", (r1, r2, len(seen) - n0), ([], [], 1))
# ... and it expires with the rest
clock.now = 1000 + 59
posters.api_poster_logos_fanart("tv-9")
check("59 seconds later it is still remembered", len(seen) - n0, 1)
fontfind.fanart_logo = logo(png)
clock.now = 1000 + 61
r3 = posters.api_poster_logos_fanart("tv-9")
check("61 seconds after the answer, it is asked again (and the new answer is shown)", (len(r3), len(seen) - n0), (1, 2))
clock.now = 1000 + 61 + 30
fontfind.fanart_logo = logo(None)
check("the new answer is remembered from then on (30 seconds later: the same one)", (len(posters.api_poster_logos_fanart("tv-9")), len(seen) - n0), (1, 2))
# the first show's answer (made at 1000) has expired by now as well
M.series = lambda sid: {"tvdbId": 12345}
fontfind.fanart_logo = logo(png)
n1 = len(seen)
posters.api_poster_logos_fanart("tv-7")
check("the show asked at 1000 is asked again at 1091", len(seen) - n1, 1)
_s.load = lambda: {"FANART_API_KEY": "NEW"}
check("a changed key is a new question", (len(posters.api_poster_logos_fanart("tv-7")), len(seen) - n1), (1, 2))
M.series = lambda sid: {"tvdbId": 99999}
n2 = len(seen)
check("another show is its own answer", (len(posters.api_poster_logos_fanart("tv-8")), len(seen) - n2), (1, 1))
# a lookup that raises never raises out of the endpoint, and is not remembered (it is asked again next time)
fontfind.fanart_logo = logo(ValueError("odd"))
posters._FANART_CACHE.clear()
n3 = len(seen)
check("a failure still never raises, and isn't remembered as an answer", (posters.api_poster_logos_fanart("tv-8"), list(posters._FANART_CACHE)), ([], []))
posters.api_poster_logos_fanart("tv-8")
check("a raised failure is asked again next time", len(seen) - n3, 2)
posters.time = time

if fails:
    print(len(fails), "FAILED")
    sys.exit(1)
print("fanart.tv logo tests: all passed")
