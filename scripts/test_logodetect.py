"""Tests for removing a network logo from a video frame he picks: python3 scripts/test_logodetect.py
Part 1: the detection core on made-up grey frames (no ffmpeg, no video). Part 2: the hook in the manual choose, with stand-ins for the
model, the video and Sonarr (no NAS, no internet). Part 3: the seek helper and learn() on a made-up clip, only when ffmpeg is on the machine."""
import os
import shutil
import subprocess
import sys
import tempfile

root = tempfile.mkdtemp()
tv = os.path.join(root, "tv")
os.makedirs(tv)
os.environ.update(DATA_DIR=os.path.join(root, "data"), TV_DIR=tv)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from app import activitylog, ffmpegtool, logodetect as L, logoremove, settings, sources  # noqa: E402
from app import main as M  # noqa: E402
from app import showroutes as SH  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


# ------------------------------------------------------------------ part 1: detection on made-up frames
H, W = 360, 640
rng = np.random.default_rng(7)


def scene():
    """Moving picture: a new set of random blocks each time."""
    g = np.full((H, W), int(rng.integers(30, 200)), np.uint8)
    for _ in range(25):
        x0, y0 = int(rng.integers(0, W - 20)), int(rng.integers(0, H - 20))
        g[y0:y0 + int(rng.integers(20, 150)), x0:x0 + int(rng.integers(20, 200))] = int(rng.integers(0, 256))
    return g


def logo_pat():
    p = np.full((30, 70), 235, np.uint8)
    p[4:8, 6:60] = 40
    p[12:16, 6:30] = 40
    p[12:16, 38:64] = 40
    p[20:24, 6:44] = 40
    return p


def with_logo(g, logo, pos, alpha=1.0):
    x, y = pos
    h, w = logo.shape
    g[y:y + h, x:x + w] = (alpha * logo + (1 - alpha) * g[y:y + h, x:x + w]).astype(np.uint8)
    return g


def stack(n=60, logo=None, pos=(560, 20), alpha=1.0, make=scene, show_every=1):
    out = []
    for i in range(n):
        g = make()
        if logo is not None and i % show_every == 0:
            with_logo(g, logo, pos, alpha)
        out.append(g)
    return np.stack(out)


def comp_of(c):
    return dict(c, w=W, h=H)


def inside(box, pos, shape, slack=8):
    x0, y0, x1, y1 = box
    return x0 >= pos[0] - slack and y0 >= pos[1] - slack and x1 <= pos[0] + shape[1] + slack and y1 <= pos[1] + shape[0] + slack


LOGO = logo_pat()
found = L.detect(stack(logo=LOGO))
check("static logo over moving content: one logo found", len(found), 1)
check("... at the right place", inside(found[0]["box"], (560, 20), LOGO.shape), True)
c = comp_of(found[0])
shown = with_logo(scene(), LOGO, (560, 20))
check("... present in a frame that shows it", L.present(shown, c), True)
check("... absent in a frame where it is hidden", L.present(scene(), c), False)
check("... absent in a flat frame", L.present(np.full((H, W), 90, np.uint8), c), False)
noise = rng.integers(0, 256, (H, W)).astype(np.uint8)  # as busy as a picture gets: edges everywhere
check("... absent in a busy random frame (edges everywhere, but no clear margin)", L.present(noise, c), False)
check("... absent in a frame where the logo is almost faded out (8% strength)", L.present(with_logo(scene(), LOGO, (560, 20), 0.08), c), False)
gone = [i % 4 != 3 for i in range(60)]  # the logo is off for a quarter of the episode (ads, credits)
partial = np.stack([with_logo(scene(), LOGO, (560, 20)) if on else scene() for on in gone])
check("... still found when it is missing from a quarter of the frames", len(L.detect(partial)), 1)
check("... not found when it is there in only half of the frames", L.detect(stack(logo=LOGO, show_every=2)), [])
for name, pos in (("top left", (20, 20)), ("bottom left", (20, 310)), ("bottom right", (550, 305))):
    f = L.detect(stack(logo=LOGO, pos=pos))
    check(f"logo found in the {name} corner", (len(f), len(f) == 1 and inside(f[0]["box"], pos, LOGO.shape)), (1, True))

check("no logo: nothing found", L.detect(stack()), [])


def letterbox():
    g = scene()
    g[:30] = 0
    g[-30:] = 0
    return g


def pillarbox():
    g = scene()
    g[:, :60] = 0
    g[:, -60:] = 0
    return g


check("letterbox bars: nothing found", L.detect(stack(make=letterbox)), [])
check("pillarbox bars: nothing found", L.detect(stack(make=pillarbox)), [])
check("letterbox bars and a logo in the picture: only the logo", [inside(x["box"], (560, 45), LOGO.shape) for x in L.detect(stack(make=letterbox, logo=LOGO, pos=(560, 45)))], [True])

# a fixed-camera set: the whole picture hardly changes, and a block in the corner looks like a logo
set_bg = scene()
set_bg = with_logo(set_bg, logo_pat(), (560, 20))


def static_set():
    return np.clip(set_bg.astype(np.int16) + rng.integers(-3, 4, (H, W)), 0, 255).astype(np.uint8)


check("a static set (corner block, static surroundings): nothing found", L.detect(stack(make=static_set)), [])


def static_corner():
    g = scene()
    g[0:90, 480:640] = set_bg[0:90, 480:640]  # the corner holds still, a patch of it, but so does everything around the block
    return g


check("a static corner patch (block and its surroundings both still): nothing found", L.detect(stack(make=static_corner)), [])

faint = L.detect(stack(logo=LOGO, alpha=0.25))
check("a faint logo: found or nothing, never outside the logo", all(inside(x["box"], (560, 20), LOGO.shape) for x in faint), True)
semi = L.detect(stack(logo=LOGO, alpha=0.6))
check("a semi-transparent logo (60%): found, inside the logo", (len(semi), all(inside(x["box"], (560, 20), LOGO.shape) for x in semi)), (1, True))
check("too few frames: nothing", L.detect(stack(n=5, logo=LOGO)), [])
check("blob finder: two separate blobs", sorted(len(b) for b in L._blobs(np.array([[1, 1, 0, 0, 1], [1, 0, 0, 0, 1]], bool))), [2, 3])

# ------------------------------------------------------------------ part 2: the hook, with stand-ins
video = os.path.join(tv, "Show", "Season 01", "v.mkv")
os.makedirs(os.path.dirname(video))
open(video, "wb").close()
framepic = os.path.join(root, "frame.png")  # a "full-size" frame twice the learned size, with the logo in it
big = np.asarray(Image.fromarray(shown).resize((W * 2, H * 2), Image.Resampling.NEAREST).convert("RGB"))
Image.fromarray(big).save(framepic)
hidden = os.path.join(root, "hidden.png")
Image.fromarray(scene()).resize((W * 2, H * 2)).convert("RGB").save(hidden)
CURRENT = {"pic": framepic}

EPS = [{"seasonNumber": 1, "episodeNumber": i, "title": f"E{i}", "airDate": "2020-01-01", "episodeFileId": 10 + i} for i in range(1, 4)]
FILES = [{"id": 10 + i, "relativePath": f"Season 01/v{i}.mkv", "path": f"/tv/Show/Season 01/v{i}.mkv"} for i in range(1, 4)]
SERIES = [{"id": 1, "title": "Show", "tmdbId": 5, "network": "Other", "path": "/tv/Show", "seasons": []}]
M.sonarr = lambda path, **p: {"/episode": EPS, "/episodefile": FILES, "/series": SERIES}[path]
M.video_path = lambda sid, f, cfg=None: video
M.series = lambda sid: SERIES[0]
SH.api_show = lambda sid: {"z_folder": "Show", "tmdb_id": 5, "sources": ["frame"], "series": SERIES[0], "image_source": None}
M.season_folders = lambda sid, season: [f"Season {season:02d}"]
M.sources.z_still = lambda *a, **k: []
sources.resolve = lambda c, v: CURRENT["pic"]
sources.best_frame_time = lambda v: 12.0
SH.online_sources = lambda sid, season, ep, cfg: []
REAL_FFMPEG_AVAILABLE = ffmpegtool.available  # kept for part 3: the stand-in below always says yes
ffmpegtool.available = lambda: True

state = {"on": True, "ready": True}
settings.load = lambda: {"LOGO_AUTO": "on" if state["on"] else ""}
logoremove.status = lambda: {"ready": state["ready"]}
LEARNED = {"v": [comp_of(found[0])]}
L.cached = lambda v: LEARNED["v"]
fills = []


def fake_fill(img, rects):
    fills.append((img.size, [tuple(round(x) for x in r) for r in rects]))
    return Image.new("RGB", img.size, (1, 2, 3))


logoremove.fill = fake_fill
warms = []
L.warm = lambda v: warms.append(v)
logoremove.warm = lambda: None


def stored(code):
    return M.show_cfg(1)["episodes"][code]


FRAME = {"source": "frame", "ref": "12.000"}
r = SH.api_choose(1, 1, "S01E01", dict(FRAME))
check("manual frame pick, logo there, learned: filled", (len(fills), r.get("logo_note")), (1, "Network logo removed"))
x0, y0, x1, y1 = fills[0][1][0]
check("... only the logo's box, in the frame's own pixels", (x0 >= 2 * 552, y0 >= 2 * 12, x1 <= 2 * 640, y1 <= 2 * 62, x1 - x0 < 300), (True, True, True, True, True))
st = stored("S01E01")["still"]
check("... stored as an automatic removal, the frame kept as original",
      (st["logo_removed"], st["logo_auto"], st["original"], st["source"], st["ref"], "logo_note" in st), (True, True, framepic, "frame", "12.000", False))
check("... the new picture is the filled one, same size", (Image.open(st["path"]).size, Image.open(st["path"]).getpixel((5, 5))), ((W * 2, H * 2), (1, 2, 3)))
check("... the answer carries the same still", {k: v for k, v in r.items() if k != "logo_note"}, st)

# put back
M.set_ep(1, "S01E01", crop={"zoom": 1.4})
u = SH.api_logo_undo(1, 1, "S01E01")
st = stored("S01E01")
check("put back: the frame itself, marked as kept, no longer an auto removal", (st["still"]["path"], st["still"].get("logo_kept"), "logo_auto" in st["still"], "logo_removed" in st["still"]), (framepic, True, False, False))
check("put back: the framing stays", st["crop"], {"zoom": 1.4})
check("put back: source and ref are the frame's", (u["source"], u["ref"]), ("frame", "12.000"))
try:
    SH.api_logo_undo(1, 1, "S01E01")
    check("put back twice is refused", False, True)
except SH.HTTPException as ex:
    check("put back twice is refused", ex.status_code, 400)
n = len(fills)
check("nothing refills it by itself", len(fills), n)

fills.clear()
CURRENT["pic"] = hidden
r = SH.api_choose(1, 1, "S01E01", dict(FRAME))
check("frame with the logo hidden: untouched, no note", (fills, "logo_note" in r, r["path"]), ([], False, hidden))
CURRENT["pic"] = framepic

LEARNED["v"] = []
r = SH.api_choose(1, 1, "S01E01", dict(FRAME))
check("video with no logo: untouched", (fills, "logo_note" in r), ([], False))

LEARNED["v"] = None
warms.clear()
r = SH.api_choose(1, 1, "S01E01", dict(FRAME))
check("not learned yet: untouched, told so, and the learn started (never waited for)", (fills, r.get("logo_note"), r["path"], warms), ([], "Still checking for a logo", framepic, [video]))
LEARNED["v"] = [comp_of(found[0])]

r = SH.api_choose(1, 1, "S01E01", {"source": "tmdb", "ref": "http://x"})
check("a picture that is not a video frame: never checked", (fills, "logo_note" in r), ([], False))
r = SH.api_choose(1, 1, "S01E01", {"source": "upload", "ref": framepic})
check("an upload: never checked", (fills, "logo_note" in r), ([], False))

state["on"] = False
r = SH.api_choose(1, 1, "S01E01", dict(FRAME))
check("setting off: untouched", (fills, "logo_note" in r), ([], False))
_real = settings.load
for _v in ({}, {"LOGO_AUTO": ""}, {"LOGO_AUTO": "off"}, {"LOGO_AUTO": "yes"}):
    settings.load = lambda v=_v: v
    check("default / not 'on': no fill, no warm-up (%r)" % (_v,), (L.enabled(),), (False,))
settings.load = _real
state["on"] = True
state["ready"] = False
r = SH.api_choose(1, 1, "S01E01", dict(FRAME))
check("model not downloaded: untouched", (fills, "logo_note" in r), ([], False))
state["ready"] = True

# a plugin's video frame (frame: True) counts as a video frame
r = SH.api_choose(1, 1, "S01E01", {"source": "taskmaster", "ref": "12.0", "frame": True})
check("a plugin's video frame he picks: filled too", (len(fills), r.get("logo_note")), (1, "Network logo removed"))
fills.clear()

# any error in the detector or the model: the frame is saved untouched and the Errors log says so
real_fill = logoremove.fill
logoremove.fill = lambda img, rects: (_ for _ in ()).throw(RuntimeError("model blew up"))
r = SH.api_choose(1, 1, "S01E01", dict(FRAME))
st = stored("S01E01")["still"]
check("model error: still saved untouched", (st["path"], "logo_removed" in st, "logo_note" in r), (framepic, False, False))
logoremove.fill = real_fill
rows = activitylog.read("errors") if hasattr(activitylog, "read") else None
if rows is not None:
    check("model error: written to Logs → Errors", any("network logo could not be removed" in (x.get("text") or "") for x in (rows.get("rows") if isinstance(rows, dict) else rows)), True)
real_check = L.check
L.check = lambda v, f: (_ for _ in ()).throw(ValueError("bad frame"))
r = SH.api_choose(1, 1, "S01E01", dict(FRAME))
check("detector error: still saved untouched", (stored("S01E01")["still"]["path"], "logo_note" in r), (framepic, False))
L.check = real_check

# Download images (api_autofill) and Automatic cards (which call it) never check or fill
L.check = lambda v, f: (_ for _ in ()).throw(AssertionError("Download images must not look for a logo"))
logoremove.fill = lambda img, rects: (_ for _ in ()).throw(AssertionError("Download images must not fill"))
rep = SH.api_autofill(1, 1, {"order": ["frame"], "codes": ["S01E02"], "local_first": False})["report"]
check("Download images with video frames: chosen, nothing checked or filled", (rep, stored("S01E02")["still"]["path"], "logo_removed" in stored("S01E02")["still"]), (["S01E02: frame"], framepic, False))
L.check = real_check
logoremove.fill = real_fill

# listing frames starts the learn (only then); listing nothing, or with the setting off, doesn't
warms.clear()
SH.find_ep = lambda sid, season, code: {"code": code, "video": video, "episodes": [1]}
sources.best_frames = lambda v, count=24: []
SH.api_frames(1, 1, "S01E01")
check("listing video frames: learn started", warms, [video])

if shutil.which("ffmpeg") is None and not REAL_FFMPEG_AVAILABLE():
    print("part 3 skipped: no ffmpeg on this machine")
else:
    # ------------------------------------------------------------------ part 3: the seek helper and learn() on a made-up clip
    import importlib
    importlib.reload(L)
    L.cached.__globals__["settings"] = settings
    clip = os.path.join(root, "clip.mp4")
    ff = ffmpegtool.require()
    # a moving picture (a zooming Mandelbrot set) with a static white box (with dark bars) overlaid top right
    subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", "mandelbrot=size=960x540:rate=4", "-t", "60", "-f", "lavfi", "-i", "color=c=white:s=120x52:r=4:d=60",
                    "-filter_complex", "[1]drawbox=x=8:y=8:w=104:h=9:color=black:t=fill,drawbox=x=8:y=26:w=52:h=9:color=black:t=fill[l];[0][l]overlay=W-w-40:30",
                    "-t", "60", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", clip], check=True, timeout=300)
    g = sources.grab_gray(clip, 10.0, 640)
    check("seek helper: one grey frame, 640 wide", (g is not None and g.shape, g is not None and g.dtype), ((360, 640), np.uint8))
    check("seek helper: past the end gives none", sources.grab_gray(clip, 999.0, 640), None)
    comps = L.learn(clip)
    check("learn on a clip with a logo: found, near the top right", (len(comps), len(comps) == 1 and comps[0]["box"][0] > 400 and comps[0]["box"][1] < 60), (1, True))
    check("learn is remembered", L.cached(clip) is not None, True)
    frame = sources.grab(clip, 30.0)
    check("the logo is present in a full-size frame of the clip", len(L.rects_in(frame, comps)), 1)
    plain = os.path.join(root, "plain.mp4")
    subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", "mandelbrot=size=960x540:rate=4", "-t", "60", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", plain], check=True, timeout=300)
    check("learn on a clip with no logo: nothing, remembered as nothing", (L.learn(plain), L.cached(plain)), ([], []))
    shutil.rmtree(os.path.join(settings.DATA, "imgcache"), ignore_errors=True)
    check("after Clear image cache: not remembered, no error", L.cached(clip), None)
    L._store(L.key(clip), 640, 360, [])
    check("a store after the folder vanished works (the folder is made again)", L.cached(clip), [])

if fails:
    print(len(fails), "failed")
    sys.exit(1)
print("logodetect: all passed")
