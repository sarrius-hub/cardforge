"""Test: the light episode lookup used by card previews and tiles gives the same answers as the full one, without touching
the file system: python3 scripts/test_previewlookup.py
Uses temporary folders and a made-up Sonarr answer; no server, Sonarr or NAS."""
import copy
import os
import sys
import tempfile
import time

root = tempfile.mkdtemp()
tv, bk, data = (os.path.join(root, n) for n in ("tv", "backup", "data"))
for d in (tv, bk, data):
    os.makedirs(d)
os.environ.update(DATA_DIR=data, TV_DIR=tv, BACKUP_DIR=bk)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fastapi import HTTPException  # noqa: E402
from PIL import Image  # noqa: E402

from app import main as M  # noqa: E402
from app import showroutes as SH  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", str(got)[:300], "\n   want", str(want)[:300])


os.makedirs(os.path.join(tv, "Show", "Season 01"))
pic = os.path.join(root, "pic.jpg")
Image.new("RGB", (64, 36), "red").save(pic)
for n in range(1, 25):
    open(os.path.join(tv, "Show", "Season 01", f"Show - S01E{n:02d} - T{n}.mkv"), "wb").close()

# 24 episodes; 3 and 4 share one file (a double episode); 6 has no file; 7 has every override
EPS, FILES = [], []
for n in range(1, 25):
    fid = 100 + (3 if n == 4 else n)
    e = {"seasonNumber": 1, "episodeNumber": n, "title": f"T{n}", "airDate": "2020-01-01"}
    if n != 6:
        e["episodeFileId"] = fid
        if not any(f["id"] == fid for f in FILES):
            FILES.append({"id": fid, "relativePath": f"Season 01/Show - S01E{n:02d} - T{n}.mkv"})
    EPS.append(e)
EPS.append({"seasonNumber": 2, "episodeNumber": 1, "title": "Other season", "airDate": "2020-01-01"})
SERIES = [{"id": 1, "title": "Show", "tmdbId": 5, "network": "Other", "path": "/tv/Show", "seasons": [
    {"seasonNumber": 1, "statistics": {"episodeFileCount": 23, "totalEpisodeCount": 24}}]}]
M.sonarr = lambda path, **p: {"/episode": EPS, "/episodefile": FILES, "/series": SERIES}[path]
M.video_path = lambda sid, f, cfg=None: os.path.join(tv, "Show", f["relativePath"])

cfg = M.show_cfg(1)
cfg["episodes"] = {
    "S01E07": {"title": "Changed", "crop": {"x": 0.1, "zoom": 1.2}, "still": {"path": pic, "ref": pic, "src": "tmdb"},
               "recipe": "Default", "episode_label": "7A", "season_label": "Part 2", "no_text": True, "side": "right"},
    "S01E06": {"title": "No file title", "still": {"path": pic}},
    "S01E03-E04": {"title": "Both"},
}
M.save_show_cfg(1, cfg)

FIELDS = ("code", "season", "episodes", "title", "sonarr_title", "still", "crop", "episode_label", "recipe", "season_label",
          "no_text", "side", "gradient", "title_font", "subline")
full = {e["code"]: e for e in M.season_episodes(1, 1)}
check("code list", sorted(full), sorted(full))
for code in full:
    light = SH.ep_for_render(1, 1, code)
    check(f"fields {code}", {k: light[k] for k in FIELDS}, {k: full[code][k] for k in FIELDS})
    check(f"no extra fields {code}", sorted(light), sorted(FIELDS))
for code in ("S01E03-E04", "S01E06", "S01E07"):
    check(f"{code} is there", code in full, True)
check("double episode", SH.ep_for_render(1, 1, "S01E03-E04")["episodes"], [3, 4])
check("double episode title", SH.ep_for_render(1, 1, "S01E03-E04")["title"], "Both")
check("no file episode", SH.ep_for_render(1, 1, "S01E06")["title"], "No file title")
check("overrides", (lambda e: (e["title"], e["crop"], e["recipe"], e["episode_label"], e["season_label"], e["no_text"], e["side"]))(
    SH.ep_for_render(1, 1, "S01E07")), ("Changed", {"x": 0.1, "zoom": 1.2}, "Default", "7A", "Part 2", True, "right"))

# season_episodes(only={code}) is exactly that code's entry of the full call
for code in full:
    check(f"only={{{code}}}", M.season_episodes(1, 1, only={code}), [full[code]])
check("only=set() gives nothing", M.season_episodes(1, 1, only=set()), [])
check("only=two codes", [e["code"] for e in M.season_episodes(1, 1, only={"S01E01", "S01E07"})], ["S01E01", "S01E07"])

# the same card key (so cached tile previews and ?k= keys still match)
cfg = M.show_cfg(1)
for code in full:
    check(f"card_key {code}", SH.card_key(1, SH.ep_for_render(1, 1, code), cfg), SH.card_key(1, full[code], cfg))
# a preview with the editor's changes applied gives the same picture from both
for code in ("S01E07", "S01E01"):
    a, b = copy.deepcopy(full[code]), SH.ep_for_render(1, 1, code)
    for e in (a, b):
        e["title"], e["crop"], e["no_text"] = "Edited title", {"x": 0.3}, False
    ia, wa = M.render_ep(1, a, preview=True)
    ib, wb = M.render_ep(1, b, preview=True)
    check(f"render {code}", (ia.tobytes(), wa), (ib.tobytes(), wb))

# an unknown code is a 404, as with find_ep
for fn in (lambda: SH.ep_for_render(1, 1, "S01E99"), lambda: SH.find_ep(1, 1, "S01E99"), lambda: SH.ep_for_render(1, 5, "S05E01")):
    try:
        fn()
        check("404", "no error", "404")
    except HTTPException as ex:
        check("404 status", ex.status_code, 404)
        check("404 text", "not found" in ex.detail, True)

# no file-system calls from the light lookup; the full one makes many
calls = {"n": 0}
names = [("path", n) for n in ("exists", "isfile", "isdir", "getmtime", "getsize", "islink", "lexists")] + [("", "listdir"), ("", "scandir")]
saved = []
for mod, n in names:
    obj = os.path if mod else os
    saved.append((obj, n, getattr(obj, n)))


def counted(orig):
    def f(*a, **k):
        calls["n"] += 1
        return orig(*a, **k)
    return f


def count(fn):
    for obj, n, orig in saved:
        setattr(obj, n, counted(orig))
    calls["n"] = 0
    t = time.perf_counter()
    try:
        fn()
    finally:
        dt = time.perf_counter() - t
        for obj, n, orig in saved:
            setattr(obj, n, orig)
    return calls["n"], dt


n_cfg, _ = count(lambda: M.show_cfg(1))  # reading the show's own settings file is allowed (it is small, in DATA_DIR)
n_light, t_light = count(lambda: SH.ep_for_render(1, 1, "S01E24"))
n_full, t_full = count(lambda: SH.find_ep(1, 1, "S01E24"))
check("light lookup: no file-system calls beyond show_cfg", n_light, n_cfg)
check("full lookup: does file-system calls", n_full > 0, True)
print(f"light: {n_light} file-system calls (show_cfg alone: {n_cfg}), {t_light * 1000:.2f} ms; full: {n_full} calls, {t_full * 1000:.2f} ms (24-episode season, local disk)")

if fails:
    print("previewlookup: FAILED", fails)
    sys.exit(1)
print("previewlookup: all passed")
