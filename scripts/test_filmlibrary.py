"""The Movies / Collections library tab remembers the backup folder's walk and each movie's "saved poster" answer for 30 seconds, and
forgets them when CardForge saves a poster, when Radarr is scanned again, and (kept under the folder's path) when the folder setting
changes: python3 scripts/test_filmlibrary.py. Temporary folders and a stand-in for Radarr; no server, Radarr or NAS."""
import os
import sys
import tempfile
import time

root = tempfile.mkdtemp()
tv, bk, data, mb, cb, mv = (os.path.join(root, n) for n in ("tv", "backup", "data", "moviesbk", "collbk", "movies"))
for d in (tv, bk, data, mb, cb, mv):
    os.makedirs(d)
os.environ.update(DATA_DIR=data, TV_DIR=tv, BACKUP_DIR=bk)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from app import main as M  # noqa: E402
from app import posters, settings  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", str(got)[:300], "\n   want", str(want)[:300])


settings.MOVIES_BACKUP, settings.COLLECTIONS_BACKUP, settings.MOVIES = mb, cb, mv
MOVIES = [{"id": i, "tmdbId": 100 + i, "title": t, "year": 2020, "path": f"/movies/{t} (2020)", "images": [], "hasFile": True}
          for i, t in enumerate(("Alpha", "Beta", "Gamma"), 1)]
posters.radarr_on = lambda: True
posters.radarr = lambda path: MOVIES if path == "/movie" else []
posters._marks = lambda: {}
posters._thumb_url = lambda *a, **k: "/x"
for t, let in (("Alpha", "A"), ("Beta", "B")):
    os.makedirs(os.path.join(mb, let, f"{t} (2020)"))
open(os.path.join(mb, "A", "Alpha (2020)", "poster.jpg"), "wb").write(b"p")

walks, stats = [], []
real_index, real_saved = posters.film_index, posters._saved_poster
posters.film_index = lambda r: (walks.append(r), real_index(r))[1]
posters._saved_poster = lambda *a: (stats.append(a[0]["tmdbId"]), real_saved(*a))[1]


def lib():
    return {i["title"]: i["saved"] for i in posters.api_poster_library("movie")["items"]}


posters._film_forget()
check("first open", lib(), {"Alpha": True, "Beta": False, "Gamma": False})
check("one folder walk, one check per movie", (len(walks), sorted(stats)), (1, [101, 102, 103]))
walks.clear(); stats.clear()
check("second open: same answer", lib(), {"Alpha": True, "Beta": False, "Gamma": False})
check("second open within 30 s: no folder walk and no file checks", (walks, stats), ([], []))

# a poster put in by hand is not seen until the 30 s are over
open(os.path.join(mb, "B", "Beta (2020)", "poster.jpg"), "wb").write(b"p")
check("by hand: not seen yet", lib()["Beta"], False)
posters._FILM_IDX[mb] = (time.time() - posters.FILM_TTL - 1, posters._FILM_IDX[mb][1])
for k, (t0, v) in list(posters._FILM_SAVED.items()):
    posters._FILM_SAVED[k] = (t0 - posters.FILM_TTL - 1, v)
check("by hand: seen after 30 s", lib()["Beta"], True)

# saving a poster forgets
walks.clear(); stats.clear()
lib()
check("remembered again", (walks, stats), ([], []))
os.makedirs(os.path.join(mb, "G", "Gamma (2020)"))
posters._render_full = lambda key: (b"JPEGDATA", [])
posters.target = lambda key, folder=None: {"reachable": True, "exists": False, "off": False, "shown": "Movies backup\\G\\Gamma (2020)\\poster.jpg",
                                          "path": os.path.join(mb, "G", "Gamma (2020)", "poster.jpg"), "beside": None, "editable": True}
posters.subject = lambda key: {"kind": "movie", "title": "Gamma"}
posters.store = lambda *a, **k: None
posters.tick_saved = lambda key: None
posters.mediux_target = lambda *a: ("", None)
M.mediux_folder_ok = lambda: False
posters.thumb_path = lambda key: os.path.join(data, "t.jpg")
posters.make_thumb = lambda data: data
M.write_whole = lambda p, d: None
posters.api_poster_save("movie-103", {})
check("Save poster wrote the file", os.path.exists(os.path.join(mb, "G", "Gamma (2020)", "poster.jpg")), True)
check("after a save the library is looked at again, and sees it", (lib()["Gamma"], len(walks), sorted(stats)), (True, 1, [101, 102, 103]))

# Scan Radarr now forgets too
walks.clear()
lib()
check("remembered", walks, [])
walks.clear()
posters.api_radarr_scan()
check("Scan Radarr now: walks again (movies and collections)", sorted(walks), sorted([mb, cb]))

# a changed folder setting is a different key: no stale answer, nothing to forget
walks.clear()
other = os.path.join(root, "other")
os.makedirs(os.path.join(other, "A", "Alpha (2020)"))
settings.MOVIES_BACKUP = other
check("another Movies backup folder: its own answers", lib(), {"Alpha": False, "Beta": False, "Gamma": False})
check("...and it was walked", walks, [other])
settings.MOVIES_BACKUP = mb
check("back to the first folder: remembered answer, still right", lib()["Alpha"], True)

# a list that began before a save does not store what it read before it
import threading  # noqa: E402
posters._film_forget()
gate, started = threading.Event(), threading.Event()
slow_index = posters.film_index


def slow_walk(r):
    out = slow_index(r)  # read the folder now ...
    started.set()
    gate.wait(10)  # ... and answer late
    return out


posters.film_index = slow_walk
th = threading.Thread(target=lib)
th.start()
started.wait(10)
posters._film_forget()  # a save happened while the walk was on
gate.set()
th.join()
posters.film_index = lambda r: (walks.append(r), slow_index(r))[1]
check("a walk that began before a save is not stored", posters._FILM_IDX, {})
check("nor are its per-movie answers (the checks that began before the save)", len(posters._FILM_SAVED) <= 3, True)
posters._film_forget()
real_saved2 = posters._saved_poster
def slow_saved(*a):
    out = real_saved2(*a)
    posters._film_forget()  # a save lands during the checks
    return out
posters._saved_poster = slow_saved
lib()
posters._saved_poster = real_saved2
check("answers read before a save are not stored", posters._FILM_SAVED, {})
posters._film_forget()

# the Radarr path map is part of the answer's key: a change is seen at once
bydir = os.path.join(root, "mapped", "Gamma (2020)")
os.makedirs(bydir)
MOVIES[2]["path"] = "D:\\Films\\Gamma (2020)"
open(os.path.join(bydir, "poster.jpg"), "wb").write(b"p")
real_load = settings.load
state = {"map": ""}
settings.load = lambda: {**real_load(), "RADARR_PATH_MAP": state["map"]}
os.remove(os.path.join(mb, "G", "Gamma (2020)", "poster.jpg"))
posters._film_forget()
check("path map empty: Gamma not found beside the movie", lib()["Gamma"], False)
state["map"] = "D:\\Films=" + os.path.join(root, "mapped")
check("path map changed: seen at once, nothing forgotten by hand", lib()["Gamma"], True)
state["map"] = ""
check("path map cleared again: seen at once", lib()["Gamma"], False)
settings.load = real_load
MOVIES[2]["path"] = "/movies/Gamma (2020)"
posters._film_forget()

# movies and collections are kept apart
posters.radarr = lambda path: MOVIES if path == "/movie" else [{"id": 9, "tmdbId": 101, "title": "Alpha", "images": []}]
check("collection tab is its own answer", {i["title"]: i["saved"] for i in posters.api_poster_library("collection")["items"]}, {"Alpha": False})

# the put-back of a file beside the movie forgets too
posters._FILM_IDX[mb] = (time.time(), {})
posters._film_forget()
check("forget empties both", (posters._FILM_IDX, posters._FILM_SAVED), ({}, {}))

if fails:
    print(len(fails), "FAILED")
    sys.exit(1)
print("film library memory tests passed")
