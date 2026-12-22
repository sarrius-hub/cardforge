"""Test: the background warm-up of card previews: python3 scripts/test_warm.py
Temporary folders and a made-up Sonarr answer; no server, Sonarr or NAS. Drawing is replaced by a counting stand-in."""
import os
import sys
import tempfile
import threading
import time

root = tempfile.mkdtemp()
tv, bk, data = (os.path.join(root, n) for n in ("tv", "backup", "data"))
for d in (tv, bk, data):
    os.makedirs(d)
os.environ.update(DATA_DIR=data, TV_DIR=tv, BACKUP_DIR=bk)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PIL import Image  # noqa: E402

from app import main as M  # noqa: E402
from app import showroutes as SH  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", str(got)[:300], "\n   want", str(want)[:300])


pic = os.path.join(root, "pic.jpg")
Image.new("RGB", (64, 36), "red").save(pic)

# 3 seasons x 3 episodes; the third episode of each season has no still
EPS = [{"seasonNumber": s, "episodeNumber": n, "title": f"T{s}{n}", "airDate": "2020-01-01", "episodeFileId": s * 10 + n}
       for s in (1, 2, 3) for n in (1, 2, 3)]
SERIES = [{"id": 1, "title": "Show", "tmdbId": 5, "network": "Other", "path": "/tv/Show",
           "seasons": [{"seasonNumber": s, "statistics": {"episodeFileCount": 3, "totalEpisodeCount": 3}} for s in (1, 2, 3)]}]
M.sonarr = lambda path, **p: {"/episode": EPS, "/episodefile": [], "/series": SERIES}[path]
cfg = M.show_cfg(1)
cfg["episodes"] = {f"S{s:02d}E{n:02d}": {"still": {"path": pic, "ref": pic, "src": "tmdb"}} for s in (1, 2, 3) for n in (1, 2)}
M.save_show_cfg(1, cfg)

drawn = []
fail_on = set()
real_render = M.render_ep


def fake_render(sid, ep, preview=False, fit=None):
    if ep["code"] in fail_on:
        raise RuntimeError("draw failed")
    drawn.append(ep["code"])
    return Image.new("RGB", (1280, 720), "blue"), []


M.render_ep = fake_render
SH._WARM_POLL = 0.02
SH._WARM_DRAWS, SH._WARM_DRAW = 1, threading.Semaphore(1)  # the checks below are about order and stopping, so they draw one at a time; (g) at the end draws two at a time


def cache_files():
    d = M.imgcache("cards")
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


def start(first, wait=False):
    with SH._WARM_LOCK:
        SH._WARM["gen"] += 1
        return SH._WARM["gen"]


# (a) every episode with a still, none without, first season first, then nearest (higher number first on a tie)
gen = start(2)
SH._warm_run(1, 2, gen)
want = ["S02E01", "S02E02", "S03E01", "S03E02", "S01E01", "S01E02"]
check("order", drawn, want)
files = cache_files()
check("file count", len(files), 6)
check("no file for episodes without a still", [f for f in files if "E03" in f], [])
check("file names", all(f.startswith("1-S") and f.endswith("-640.jpg") for f in files), True)

# (b) a second run draws nothing
drawn.clear()
SH._warm_run(1, 1, start(1))
check("second run renders nothing", drawn, [])

# (c) a newer generation stops it early
for f in cache_files():
    os.remove(os.path.join(M.imgcache("cards"), f))
drawn.clear()
gen = start(1)
orig_make = SH._make_preview


def make_then_bump(*a, **k):
    r = orig_make(*a, **k)
    with SH._WARM_LOCK:
        SH._WARM["gen"] += 1  # a newer warm-up starts after the first draw
    return r


SH._make_preview = make_then_bump
SH._warm_run(1, 1, gen)
SH._make_preview = orig_make
check("stopped after the first draw", drawn, ["S01E01"])

# (d) it waits while a card.jpg is drawing
for f in cache_files():
    os.remove(os.path.join(M.imgcache("cards"), f))
drawn.clear()
SH._FG_RENDERS = 1
t = threading.Thread(target=SH._warm_run, args=(1, 1, start(1)))
t.start()
time.sleep(0.4)
check("waits while foreground draws", drawn, [])
SH._FG_RENDERS = 0
t.join(10)
check("carries on afterwards", len(drawn), 6)
# and gives up waiting after the limit
for f in cache_files():
    os.remove(os.path.join(M.imgcache("cards"), f))
drawn.clear()
SH._FG_RENDERS, SH._WARM_WAIT = 1, 0.1
SH._warm_run(1, 1, start(1))
SH._FG_RENDERS, SH._WARM_WAIT = 0, 60.0
check("gives up waiting", len(drawn), 6)

# (e) a draw that raises doesn't stop the others
for f in cache_files():
    os.remove(os.path.join(M.imgcache("cards"), f))
drawn.clear()
fail_on.add("S01E02")
SH._warm_run(1, 1, start(1))
fail_on.clear()
check("failed draw skipped, rest drawn", sorted(drawn), sorted(["S01E01", "S02E01", "S02E02", "S03E01", "S03E02"]))
check("no file for the failed one", len(cache_files()), 5)

# (f) card.jpg for an uncached episode makes the very file the warm-up would have made
for f in cache_files():
    os.remove(os.path.join(M.imgcache("cards"), f))
drawn.clear()
r = SH.api_card_jpg(1, 2, "S02E01")
ep = SH.ep_for_render(1, 2, "S02E01")
want_path = M.imgcache("cards", f"1-S02E01-{SH.card_key(1, ep, M.show_cfg(1))}-640.jpg")
check("card.jpg file", r.path, want_path)
check("card.jpg drawn once and cached", (drawn, os.path.exists(want_path)), (["S02E01"], True))
check("foreground counter back to zero", SH._FG_RENDERS, 0)
SH._warm_run(1, 2, start(2))
check("warm-up skips what card.jpg made", "S02E01" not in drawn[1:], True)
# the endpoint
started = []
real_thread = M.threading.Thread
M.threading.Thread = lambda **k: type("T", (), {"start": lambda self: started.append(k["args"])})()  # not a real thread
check("endpoint", SH.api_warm(1, 2), {"ok": True})
M.threading.Thread = real_thread
check("endpoint starts the warm-up for the season", [a[:2] for a in started], [(1, 2)])

# (g) saved atomically: the final file appears only through os.replace, and a failed save leaves nothing behind
for f in cache_files():
    os.remove(os.path.join(M.imgcache("cards"), f))
seen = []
real_replace = M.os.replace


def spy_replace(a, b):
    seen.append((os.path.exists(b), os.path.exists(a), a != b))
    return real_replace(a, b)


M.os.replace = spy_replace
ep = SH.ep_for_render(1, 1, "S01E01")
k1 = SH.card_key(1, ep, M.show_cfg(1))
out1 = M.imgcache("cards", f"1-S01E01-{k1}-640.jpg")
check("make_preview returns None", SH._make_preview(1, ep, k1, 640, out1), None)
M.os.replace = real_replace
check("final path only appears through replace", seen, [(False, True, True)])
check("no temp files left", [f for f in cache_files() if ".tmp-" in f], [])
os.remove(out1)
real_save = Image.Image.save


def bad_save(self, fp, *a, **k):
    real_save(self, fp, *a, **k)
    raise OSError("disk full")


Image.Image.save = bad_save
try:
    SH._make_preview(1, ep, k1, 640, out1)
    check("failed save raises", "no error", "OSError")
except OSError:
    pass
Image.Image.save = real_save
check("failed save leaves nothing", cache_files(), [])

# (h) settings changing mid-run: the drawing is filed under the new key
drawn.clear()
gen = start(1)


def change_then_make(*a, **k):
    r = orig_make(*a, **k)
    c = M.show_cfg(1)
    c["episodes"]["S01E02"]["title"] = "Changed mid-run"
    M.save_show_cfg(1, c)
    SH._make_preview = orig_make
    return r


SH._make_preview = change_then_make
SH._warm_run(1, 1, gen)
SH._make_preview = orig_make
ep2 = SH.ep_for_render(1, 1, "S01E02")
newkey = SH.card_key(1, ep2, M.show_cfg(1))
check("S01E02 filed under the new key", os.path.exists(M.imgcache("cards", f"1-S01E02-{newkey}-640.jpg")), True)
check("one file per episode, none under a stale key", len([f for f in cache_files() if "S01E02" in f]), 1)

# (i) a stand-in font: nothing cached, and the rest of that season is skipped
for f in cache_files():
    os.remove(os.path.join(M.imgcache("cards"), f))
drawn.clear()


def font_missing_render(sid, ep, preview=False, fit=None):
    drawn.append(ep["code"])
    return Image.new("RGB", (1280, 720), "blue"), ["Font not found: X"]


M.render_ep = font_missing_render
SH._warm_run(1, 1, start(1))
M.render_ep = fake_render
check("one draw per season, nothing cached", (drawn, cache_files()), (["S01E01", "S02E01", "S03E01"], []))

# season_light matches ep_for_render
cfg = M.show_cfg(1)
check("season_light", M.season_light(1, 2, cfg), [SH.ep_for_render(1, 2, f"S02E0{n}") for n in (1, 2, 3)])

# (g) card previews are drawn one at a time even when two are asked for together, in the order asked for
for f in cache_files():
    os.remove(os.path.join(M.imgcache("cards"), f))
drawn.clear()
live, peak, glock = [0], [0], threading.Lock()


def slow_render(sid, ep, preview=False, fit=None):
    with glock:
        live[0] += 1
        peak[0] = max(peak[0], live[0])
    time.sleep(0.1)
    with glock:
        live[0] -= 1
    return fake_render(sid, ep, preview, fit)


M.render_ep = slow_render
SH._WARM_DRAWS, SH._WARM_DRAW = 2, threading.Semaphore(2)  # even if the warm-up were allowed two, the turn lock keeps it to one
SH._warm_run(1, 1, start(1))
check("all drawn once", sorted(drawn), sorted(["S01E01", "S01E02", "S02E01", "S02E02", "S03E01", "S03E02"]))
check("never two at a time", peak[0], 1)
SH._WARM_DRAWS, SH._WARM_DRAW = 1, threading.Semaphore(1)
M.render_ep = fake_render

order = []
turns = SH._Turns()
hold = threading.Event()


def waiter(n):
    with turns:
        if n == 0:
            hold.wait(5)
        order.append(n)


ths = []
for n in range(6):
    t = threading.Thread(target=waiter, args=(n,))
    t.start()
    ths.append(t)
    time.sleep(0.05)  # asked for in this order
hold.set()
for t in ths:
    t.join(5)
check("turns go in the order asked for", order, [0, 1, 2, 3, 4, 5])

# the template warm-up waits for card previews
check("idle with nothing running", SH._cards_idle(), True)
SH._FG_RENDERS = 1
check("not idle while card.jpg draws", SH._cards_idle(), False)
SH._FG_RENDERS = 0
SH._WARM_ACTIVE[0] = 1
check("not idle while the background pass runs", SH._cards_idle(), False)
SH._WARM_ACTIVE[0] = 0

# thumbnail widths: the smallest of 640 / 960 / 1280 that covers what the page asks for
check("thumb width: nothing asked is 640", SH.thumb_width(0), 640)
check("thumb width: 641 rounds up to 960", SH.thumb_width(641), 960)
check("thumb width: 1000 rounds up to 1280", SH.thumb_width(1000), 1280)
check("thumb width: huge is capped at 1280", SH.thumb_width(99999), 1280)
check("thumb width: junk is 640", SH.thumb_width("x"), 640)

if fails:
    print("warm: FAILED", fails)
    sys.exit(1)
print("warm: all passed")
