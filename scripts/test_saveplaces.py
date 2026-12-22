"""Tests for the Save pop-up's switches (the server's `places`): python3 scripts/test_saveplaces.py
Uses temporary Backup, TV Shows and Mediux Upload folders and a made-up episode; no server, Sonarr or NAS."""
import os
import shutil
import sys
import tempfile

root = tempfile.mkdtemp()
tv, bk, mx = (os.path.join(root, n) for n in ("tv", "backup", "mediux"))
for d in (tv, bk, mx):
    os.makedirs(d)
os.environ.update(DATA_DIR=os.path.join(root, "data"), TV_DIR=tv, BACKUP_DIR=bk, MEDIUX_DIR=mx)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fastapi import HTTPException  # noqa: E402
from PIL import Image  # noqa: E402

from app import main as M  # noqa: E402
from app import showroutes as SH  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


# a made-up episode: a video in TV Shows, a still on disk, and the paths a save would use
os.makedirs(os.path.join(tv, "Show", "Season 01"))
video = os.path.join(tv, "Show", "Season 01", "Show - S01E01.mkv")
open(video, "wb").close()
still = os.path.join(root, "still.jpg")
Image.new("RGB", (64, 36), "red").save(still)
ep = {"code": "S01E01", "season": 1, "episodes": [1], "still": {"path": still}, "video": video,
      "y_path": os.path.join(tv, "Show", "Season 01", "Show - S01E01-thumb.jpg"), "z_card_path": None,
      "card_name": "Show - S01E01.jpg", "card_top": False}
M.save_info = lambda sid: {"z_folder": "Show", "mediux_folder": "Show", "tmdb_id": 1}
M.render_ep = lambda sid, e: (Image.new("RGB", (64, 36), "blue"), [])
M.season_folders = lambda sid, season: ["Season 01"]
M.set_ep = lambda sid, code, **v: SAVED.append(code)
M.design_key = lambda *a: "k"
M.card_id = lambda e: "id"
SAVED = []


def files(base):
    return sorted(os.path.relpath(os.path.join(d, f), base) for d, _, fs in os.walk(base) for f in fs if not f.endswith(".mkv"))


def clear():
    import shutil
    for base in (bk, mx):
        shutil.rmtree(base)
        os.makedirs(base)
    if os.path.exists(ep["y_path"]):
        os.remove(ep["y_path"])
    SAVED.clear()


def state():
    return {"backup": files(bk), "tv": files(os.path.join(tv, "Show")), "mediux": files(mx)}


# no flags (older pages, Auto Create): every place, including the still copied to Backup
M.save_one(1, ep)
s = state()
check("no flags: backup has card and still", len(s["backup"]), 2)
check("no flags: tv has the card", len(s["tv"]), 1)
check("no flags: mediux has the card", len(s["mediux"]), 1)
check("no flags: marked saved", SAVED, ["S01E01"])

# all three named is the same as none named
clear()
r_all = M.save_one(1, ep, SH.save_places_arg(["backup", "tv", "mediux"]))
from app import activitylog  # noqa: E402
check("count is places, not files (the kept still isn't one)", r_all["places"], 3)
check("log says 3 places", activitylog.read("activity")[0]["text"].startswith("Saved card S01E01 (3 places"), True)
s2 = state()
check("all named = no flags", [len(s2[k]) for k in s2], [len(s[k]) for k in s])

# one at a time: only that place gets anything, and no folder is made for the others
for only, others in (("backup", ("tv", "mediux")), ("tv", ("backup", "mediux")), ("mediux", ("backup", "tv"))):
    clear()
    M.save_one(1, ep, SH.save_places_arg([only]))
    s = state()
    check(f"{only} only: has files", bool(s[only]), True)
    for o in others:
        check(f"{only} only: nothing in {o}", s[o], [])
    check(f"{only} only: no stray folders", (os.listdir(bk) == [], os.listdir(mx) == []),
          (only != "backup", only != "mediux"))

clear()
M.save_one(1, ep, SH.save_places_arg(["backup"]))
check("backup only: card and still", len(files(bk)), 2)
clear()
M.save_one(1, ep, SH.save_places_arg(["tv", "mediux"]))
check("tv and mediux: no Backup folder made", os.listdir(bk), [])

# refused: an empty list, nothing recognised, not a list
for bad in ([], ["nowhere"], "tv", {}):
    try:
        SH.save_places_arg(bad)
        check(f"refused {bad!r}", "no error", 400)
    except HTTPException as ex:
        check(f"refused {bad!r}", ex.status_code, 400)
check("missing means every place", SH.save_places_arg(None), None)

# an episode whose image file is gone is refused: nothing written anywhere, not marked saved
clear()
gone = dict(ep, still={"path": os.path.join(root, "gone.jpg")})
try:
    M.save_one(1, gone)
    check("missing image refused", "no error", 400)
except HTTPException as ex:
    check("missing image refused", ex.status_code, 400)
check("missing image: nothing written", (files(bk), files(mx), files(os.path.join(tv, "Show")), SAVED), ([], [], [], []))

# a logo-removed save replaces the Backup still, but never the file the picture was made from (its `original`)
clear()
sd = os.path.join(bk, "Show", "Stills", "Season 01")
os.makedirs(sd)
orig, other = os.path.join(sd, "S01E01.png"), os.path.join(sd, "S01E01-old.webp")
for f in (orig, other):
    Image.new("RGB", (8, 8), "green").save(f)
M.save_one(1, dict(ep, still={"path": still, "logo_removed": True, "original": orig}))
check("original kept, other replaced", (os.path.exists(orig), os.path.exists(other)), (True, False))
# the picture a logo was removed from is the Backup file this save would replace (same name): it is kept in data/stills first
clear()
os.makedirs(sd)
orig = os.path.join(sd, "S01E01.png")
Image.new("RGB", (8, 8), "green").save(orig)
before = open(orig, "rb").read()
edited = os.path.join(root, "edited.png")
Image.new("RGB", (8, 8), "red").save(edited)
M.save_show_cfg(1, {"episodes": {"S01E01": {"still": {"path": edited, "logo_removed": True, "original": orig}}}})
M.save_one(1, dict(ep, still={"path": edited, "logo_removed": True, "original": orig}))
now = M.show_cfg(1)["episodes"]["S01E01"]["still"]["original"]
check("original moved to data/stills", now.startswith(os.path.realpath(os.path.join(root, "data", "stills"))) or now.startswith(os.path.join(root, "data", "stills")), True)
check("original bytes kept", os.path.exists(now) and open(now, "rb").read() == before, True)
check("Backup still replaced by the edit", open(orig, "rb").read() == open(edited, "rb").read(), True)

# a different image chosen than the still already in Backup: the new one replaces it (plain SxxEyy name, no second file)
clear()
os.makedirs(sd)
old_bk = os.path.join(sd, "S01E01.jpg")
Image.new("RGB", (64, 36), "green").save(old_bk)
chosen = os.path.join(root, "chosen.jpg")
Image.new("RGB", (64, 36), "yellow").save(chosen)
M.save_one(1, dict(ep, still={"path": chosen, "source": "tmdb"}))
check("different image: Backup still replaced", open(old_bk, "rb").read() == open(chosen, "rb").read(), True)
check("different image: still one file in Stills", os.listdir(sd), ["S01E01.jpg"])
# the same picture again (a copy of the Backup still chosen from another source) leaves the file alone
before = os.stat(old_bk).st_mtime_ns
same_copy = os.path.join(root, "same.jpg")
shutil.copyfile(old_bk, same_copy)
M.save_one(1, dict(ep, still={"path": same_copy, "source": "tmdb"}))
check("same picture: Backup still untouched", os.stat(old_bk).st_mtime_ns, before)
# the saved still chosen itself (source "z"): untouched
M.save_one(1, dict(ep, still={"path": old_bk, "source": "z"}))
check("saved still chosen: untouched", os.stat(old_bk).st_mtime_ns, before)
# Automatic cards never overwrite: a different image there leaves the Backup still as it is
other = os.path.join(root, "other.jpg")
Image.new("RGB", (64, 36), "purple").save(other)
M.save_one(1, dict(ep, still={"path": other, "source": "tmdb"}), replace_still=False)
check("automatic: Backup still untouched", os.stat(old_bk).st_mtime_ns, before)
# another episode's still with the same start (S01E100 next to S01E10, S01E01-02 next to E01) is never touched
clear()
os.makedirs(sd)
for n in ("S01E01.jpg", "S01E010.jpg", "S01E01-02.jpg"):
    Image.new("RGB", (64, 36), "green").save(os.path.join(sd, n))
M.save_one(1, dict(ep, still={"path": chosen, "source": "tmdb"}))
check("neighbours kept", sorted(os.listdir(sd)), ["S01E01-02.jpg", "S01E01.jpg", "S01E010.jpg"])
check("own still replaced", open(os.path.join(sd, "S01E01.jpg"), "rb").read() == open(chosen, "rb").read(), True)
if fails:
    print(len(fails), "failed")
    sys.exit(1)
print("save places: all passed")
