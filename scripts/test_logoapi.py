"""Tests for Remove logo's endpoints and what Save backs up: python3 scripts/test_logoapi.py
A made-up episode and a stand-in for the LaMa model; no server, Sonarr, NAS or download."""
import os
import sys
import tempfile

root = tempfile.mkdtemp()
tv, bk = (os.path.join(root, n) for n in ("tv", "backup"))
for d in (tv, bk):
    os.makedirs(d)
os.environ.update(DATA_DIR=os.path.join(root, "data"), TV_DIR=tv, BACKUP_DIR=bk, MEDIUX_DIR="")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from PIL import Image  # noqa: E402

from app import logoremove as L, main as M, showroutes as SH  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


def raises(label, fn, status):
    try:
        fn()
        check(label, "no error", status)
    except HTTPException as ex:
        check(label, ex.status_code, status)


# a made-up episode with a random-noise still, so any change shows
os.makedirs(os.path.join(tv, "Show", "Season 01"))
video = os.path.join(tv, "Show", "Season 01", "Show - S01E01.mkv")
open(video, "wb").close()
rng = np.random.default_rng(2)
orig = os.path.join(M.settings.DATA, "stills", "orig.jpg")
os.makedirs(os.path.dirname(orig), exist_ok=True)
Image.fromarray(rng.integers(0, 255, (180, 320, 3), dtype=np.uint8)).save(orig, quality=100)
STORE = {"still": {"path": orig, "source": "tmdb", "ref": "http://x", "width": 320, "height": 180}}


def ep():
    return {"code": "S01E01", "season": 1, "episodes": [1], "still": STORE.get("still"), "video": video,
            "y_path": os.path.join(tv, "Show", "Season 01", "Show - S01E01-thumb.jpg"), "z_card_path": None,
            "card_name": "Show - S01E01.jpg", "card_top": False}


SH.find_ep = SH.ep_for_render = lambda sid, season, code: ep()
M.set_ep = lambda sid, code, **v: STORE.update(v)
M.show_cfg = lambda sid: SHOW
SHOW = {"episodes": {}}
M.save_show_cfg = lambda sid, cfg: SHOW.update(cfg) if cfg else None

L._model = lambda rgb, mask: np.where((mask > 127)[..., None], 128, rgb).astype(np.uint8)  # the stand-in fills grey

# not installed yet: told to download it, nothing runs
raises("model missing is a 409", lambda: SH.api_logo_preview(1, 1, "S01E01", {"rects": [[.7, .1, .95, .3]]}), 409)
os.makedirs(os.path.dirname(L.model_path()), exist_ok=True)
open(L.model_path(), "wb").write(b"stand-in")  # installed, as far as the page can tell
raises("no box is a 400", lambda: SH.api_logo_preview(1, 1, "S01E01", {"rects": []}), 400)
raises("a bad box is a 400", lambda: SH.api_logo_preview(1, 1, "S01E01", {"rects": [["a", 0, 1, 1]]}), 400)

r = SH.api_logo_preview(1, 1, "S01E01", {"rects": [[.7, .1, .95, .3]]})
token = r.headers["X-Token"]
check("preview is a jpeg", r.media_type, "image/jpeg")
check("preview didn't touch the episode", STORE["still"]["path"], orig)
check("the original file is unchanged", Image.open(orig).size, (320, 180))

raises("a made-up token is a 404", lambda: SH.api_logo_apply(1, 1, "S01E01", {"token": "0" * 16}), 404)
raises("a path-like token is a 404", lambda: SH.api_logo_apply(1, 1, "S01E01", {"token": "../../x"}), 404)
st = SH.api_logo_apply(1, 1, "S01E01", {"token": token})
check("applied: a new image beside the others", (st["path"] != orig, st["path"].endswith(".png"), os.path.dirname(st["path"]) == os.path.dirname(orig)), (True, True, True))
check("applied: remembers where it came from", st["original"], orig)
check("applied: stored on the episode", STORE["still"]["path"], st["path"])
new = np.asarray(Image.open(st["path"]).convert("RGB")).astype(int)
old = np.asarray(Image.open(orig).convert("RGB")).astype(int)
check("filled area is the stand-in's grey", bool((np.abs(new[40:50, 235:290] - 128) < 4).all()), True)
check("the rest of the picture is the same", bool((new[100:, :200] == old[100:, :200]).all()), True)
check("the original file is still unchanged", bool((np.asarray(Image.open(orig).convert("RGB")).astype(int) == old).all()), True)
check("the preview copy is used up", os.path.exists(os.path.join(M.settings.DATA, "imgcache", "logo", token + ".png")), False)

# a second fill on the filled picture keeps the FIRST original
r2 = SH.api_logo_preview(1, 1, "S01E01", {"rects": [[.05, .8, .2, .95]]})
st2 = SH.api_logo_apply(1, 1, "S01E01", {"token": r2.headers["X-Token"]})
check("second fill keeps the first original", st2["original"], orig)

# remembered spot
check("no spot yet", SH.api_logo_spots(1), {"spots": []})
check("saved", SH.api_logo_spots_put(1, {"spots": [[.7, .1, .95, .3], [.5, .5, .5, .9], ["x"]]}), {"spots": [[0.7, 0.1, 0.95, 0.3]]})
check("read back", SH.api_logo_spots(1), {"spots": [[0.7, 0.1, 0.95, 0.3]]})
SH.api_logo_spots_put(1, {"spots": []})
check("cleared", SH.api_logo_spots(1), {"spots": []})

# Save backs up the picture the card is drawn from (the filled one), not the download
M.save_info = lambda sid: {"z_folder": "Show", "mediux_folder": "", "tmdb_id": 1}
M.render_ep = lambda sid, e: (Image.new("RGB", (64, 36), "blue"), [])
M.season_folders = lambda sid, season: ["Season 01"]
M.design_key = lambda *a: "k"
M.card_id = lambda e: "id"
M.save_one(1, ep())
stills = [os.path.join(d, f) for d, _, fs in os.walk(os.path.join(bk, "Show")) for f in fs if "Stills" in d or "03 " in d]
check("one still backed up", len(stills), 1)
check("it is the filled picture (a png named for the episode), not the download", (os.path.basename(stills[0]), open(stills[0], "rb").read() == open(STORE["still"]["path"], "rb").read(), open(stills[0], "rb").read() == open(orig, "rb").read()), ("S01E01.png", True, False))

# a still already in Stills (the first download) is replaced by the filled one
os.remove(stills[0])
old_still = os.path.join(os.path.dirname(stills[0]), "S01E01.jpg")
open(old_still, "wb").write(open(orig, "rb").read())
M.save_one(1, ep())
now = sorted(f for d, _, fs in os.walk(os.path.join(bk, "Show")) for f in fs if "Stills" in d or "03 " in d)
check("existing still replaced, not duplicated", now, ["S01E01.png"])
p2 = [os.path.join(d, f) for d, _, fs in os.walk(os.path.join(bk, "Show")) for f in fs if f == "S01E01.png"][0]
open(p2, "wb").write(b"old")
M.save_one(1, ep())
check("same-name still overwritten", open(p2, "rb").read() == open(STORE["still"]["path"], "rb").read(), True)

print("FAILED: " + ", ".join(fails) if fails else "all passed")
sys.exit(1 if fails else 0)
