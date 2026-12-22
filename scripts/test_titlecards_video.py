"""Test: the typed-title method of the Title card frames plugin (external-plugins/titlecards/, the former Taskmaster plugin) and the small core pieces it uses (SourceContext.video, api.frames,
frame candidates from a plugin): python3 scripts/test_titlecards_video.py   (from the repo, or from /tmp with PYTHONPATH=/srv inside the image)
Needs ffmpeg (a stand-in clip is made with it: a shot whose bottom strip grows a white bar, holds, then cuts); without ffmpeg the clip
parts are skipped and said so. The two real clips Tristan sent are used when they are on this machine (never committed); no network, no Sonarr."""
import json
import os
import subprocess
import sys
import tempfile

tmp = tempfile.mkdtemp(prefix="cftaskmaster_")
os.environ.update(DATA_DIR=os.path.join(tmp, "data"), TV_DIR=os.path.join(tmp, "tv"))
os.makedirs(os.environ["TV_DIR"])
here = os.path.dirname(os.path.abspath(__file__))
if os.path.isdir(os.path.join(here, "..", "app")):
    sys.path.insert(0, os.path.join(here, ".."))

from PIL import Image  # noqa: E402

from app import ffmpegtool, plugins, sources  # noqa: E402
from app import main as M  # noqa: E402
from app import showroutes as SH  # noqa: E402
import extplugins  # noqa: E402  (the plugin lives in external-plugins/, not in the image)

extplugins.load(M.app)

fails = []


def check(label, got, want=True):
    ok = got == want
    print(("ok    " if ok else "FAIL  ") + label)
    if not ok:
        fails.append(label)
        print("   got ", json.dumps(got, default=str)[:1200], "\n   want", json.dumps(want, default=str)[:1200])


decl = next((d for d in plugins.declared() if d["id"] == "titlecards"), None)
check("the plugin is built in and on", decl is not None)
rec = plugins.get("titlecards")
check("its manifest: name, provides, permissions", (rec["name"], rec["provides"], rec["permissions"], rec["error"]),
      ("Title card frames", ["Finds title cards in an episode’s video, as a still picture or as the typed episode title. You choose the method for each show."], ["media-files", "commands", "data-files", "page"], ""))
check("declared: order 106, not in Download images, no size probing", (decl["order"], decl["auto_add"], decl["probe"]), (106, False, False))

ctx = plugins.make_context(decl, 7, {"series": {"title": "Taskmaster (UK)"}})
check("uses a show whose title says taskmaster, any case", (plugins.uses(decl, ctx), plugins.uses(decl, plugins.make_context(decl, 8, {"series": {"title": "TASKMASTER NZ"}})),
                                                          plugins.uses(decl, plugins.make_context(decl, 9, {"series": {"title": "Hot Ones"}}))), (True, True, False))

# ---- SourceContext.video: the season's listing, the file that exists, a shared file for a double episode
vid_a = os.path.join(tmp, "a.mkv")
open(vid_a, "wb").write(b"x")
M.season_episodes = lambda sid, season, *a, **k: [
    {"code": "S01E01", "episodes": [1], "video": vid_a},
    {"code": "S01E02-E03", "episodes": [2, 3], "video": vid_a},
    {"code": "S01E04", "episodes": [4], "video": os.path.join(tmp, "missing.mkv")},
    {"code": "S01E05", "episodes": [5], "video": None}]
check("ctx.video: first number, second number of a double file, a missing file, no file, an unknown episode",
      [ctx.video(1, n) for n in (1, 3, 4, 5, 9)], [vid_a, vid_a, None, None, None])

# ---- api.frames and api.cand with frame=True
api = plugins.PluginAPI(rec)
check("api.frames offers available, duration, grab, gray", [hasattr(api.frames, n) for n in ("available", "duration", "grab", "gray")], [True] * 4)
check("api.frames.grab is the core's own grab", api.frames.grab is sources.grab and api.frames.gray is sources.gray_frames)
c = api.cand("titlecards", "1.500", "1.50 s", thumb_path="/x.jpg", frame=True, t=1.5)
check("a plugin frame candidate keeps frame and t", (c["frame"], c["t"], c["ref"]), (True, 1.5, "1.500"))

if not ffmpegtool.available():
    print("skip  no ffmpeg here: the clip tests are not run")
    print("taskmaster: skipped the clip tests" if not fails else f"{len(fails)} failed")
    sys.exit(1 if fails else 0)


def make_clip(path, title_shot=True):
    """A 640x360 25 fps clip: 3 s of noise, 6 s of black (with a white bar sliding in along the bottom, holding, then a small step: the
    typed title and its full stop) and 3 s of other noise: the cut is at 9.0 s. title_shot=False: the middle shot is plain noise as well."""
    mid = ("[1][3]overlay=x='-500+min(500,max(0,t*160-64))':y=300,drawbox=x=520:y=300:w=14:h=24:color=white:t=fill:enable='gte(t,4.5)'[v1]"
           if title_shot else "[1]noise=alls=15:allf=t[v1]")
    fc = "[0]noise=alls=15:allf=t[v0];" + mid + ";[2]noise=alls=15:allf=t[v2];[v0][v1][v2]concat=n=3:v=1:a=0"
    cmd = [ffmpegtool.require(), "-v", "error", "-y",
           "-f", "lavfi", "-i", "color=c=0x303060:s=640x360:r=25:d=3",
           "-f", "lavfi", "-i", f"color=c={'black' if title_shot else '0x606000'}:s=640x360:r=25:d=6",
           "-f", "lavfi", "-i", "color=c=0x808040:s=640x360:r=25:d=3",
           "-f", "lavfi", "-i", "color=c=white:s=500x24:r=25:d=6", "-filter_complex", fc, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "14", path]
    subprocess.run(cmd, check=True, timeout=180)


clip = os.path.join(tmp, "title.mp4")
make_clip(clip)
plain = os.path.join(tmp, "plain.mp4")
make_clip(plain, title_shot=False)  # shots and cuts, no title

scans = []
real_gray = sources.gray_frames


def counting_gray(*a, **k):
    scans.append(a[1:3])
    return real_gray(*a, **k)


sources.gray_frames = counting_gray
ctx.video = lambda season, episode: clip
# the plugin was registered with its own api object: register it again, with api.frames.gray counting the scans
import types  # noqa: E402

plugins.PluginAPI.frames = property(lambda self: types.SimpleNamespace(available=ffmpegtool.available, duration=sources.duration, grab=sources.grab, gray=counting_gray))
import importlib.util  # noqa: E402

spec = importlib.util.spec_from_file_location("tm_under_test", os.path.join(extplugins.folder(), "titlecards", "plugin.py"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
real_version = mod.TYPED_VERSION
fake_rec = dict(rec, image_sources=[], routers=[], card_profiles=[], poster_kinds=[])
got_decl = {}
orig_image_source = plugins.PluginAPI.image_source
plugins.PluginAPI.image_source = lambda self, id, name, stills, **kw: got_decl.update(stills=stills, kw=kw)
mod.register(plugins.PluginAPI(fake_rec))
plugins.PluginAPI.image_source = orig_image_source
stills = got_decl["stills"]

out = stills(ctx, 1, 1, "Title")
ts = [c["t"] for c in out]
check("six candidates, in time order", (len(out), ts == sorted(ts)), (6, True))
check("each is a video frame of the taskmaster source with a small picture", [(c["source"], c["frame"] is True, os.path.isfile(c["thumb_path"]), c["ref"] == f"{c['t']:.3f}") for c in out],
      [("titlecards", True, True, True)] * 6)
best = [c for c in out if c["best"]]
check("exactly one is best, the last, a few frames before the cut at 9.0 s", (len(best), best and best[0] is out[-1], best and 8.8 <= best[0]["t"] <= 8.96), (1, True, True))
check("labels say the seconds with two decimals, and best", [c["label"] for c in out], [f"{c['t']:.2f} s" + (" best" if c["best"] else "") for c in out])
check("the small step 7.5 s in the hold is among the frames", any(7.4 <= t <= 7.62 for t in ts), True)
check("no frame is from the next shot", max(ts) < 9.0, True)
n = len(scans)
again = stills(ctx, 1, 1, "Title")
check("a second look reads the cache, not the video", (len(scans) == n, [c["t"] for c in again]), (True, ts))
cache_files = os.listdir(os.path.join(sources.lookup_dir(), "titlecards"))
check("the result is kept in the lookup folder", len(cache_files), 1)
ctx.video = lambda season, episode: plain
check("a video with no typed title gives nothing", stills(ctx, 1, 1, "T"), [])
ctx.video = lambda season, episode: None
check("no video file gives nothing", stills(ctx, 1, 1, "T"), [])
ctx.video = lambda season, episode: clip
real_find = ffmpegtool.find
ffmpegtool.find = lambda: None
check("no ffmpeg gives nothing and does not raise", stills(ctx, 2, 1, "T"), [])
ffmpegtool.find = real_find

# ---- where the title shot is: before 15 s, in the usual place, after 70 s, running past a window's end, a clip shorter than 15 s
def make_long(path, lead, title, tail=3):
    """A 320x180 clip: `lead` s of noise, `title` s of black with the sliding bar (and the small step 4.5 s in), `tail` s of noise: the cut is at lead + title."""
    mid = ("[1][3]overlay=x='-250+min(250,max(0,(t-0.4)*80))':y=150,drawbox=x=260:y=150:w=7:h=12:color=white:t=fill:enable='gte(t,4.5)'[v1]")
    fc = "[0]noise=alls=15:allf=t[v0];" + mid + ";[2]noise=alls=15:allf=t[v2];[v0][v1][v2]concat=n=3:v=1:a=0"
    cmd = [ffmpegtool.require(), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=0x303060:s=320x180:r=25:d={lead}",
           "-f", "lavfi", "-i", f"color=c=black:s=320x180:r=25:d={title}", "-f", "lavfi", "-i", f"color=c=0x808040:s=320x180:r=25:d={tail}",
           "-f", "lavfi", "-i", f"color=c=white:s=250x12:r=25:d={title}", "-filter_complex", fc,
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "24", path]
    subprocess.run(cmd, check=True, timeout=300)


seen = []  # every scan the plugin asks for: (start, end); a pass starts at a window's start
real_gray2 = sources.gray_frames
sources.gray_frames = lambda v, a, b, *r, **k: (seen.append((round(a, 1), round(b, 1))), real_gray2(v, a, b, *r, **k))[1]
plugins.PluginAPI.frames = property(lambda self: types.SimpleNamespace(available=ffmpegtool.available, duration=sources.duration, grab=sources.grab, gray=sources.gray_frames))
passes = lambda: [w for w in seen if w[0] in (27.0, 0.0, 60.0)]  # the scans of a window start there; the looks at a cut's end do not
FIRST = mod.WINDOWS[0]
check("the first pass is 27 to 45 s (the title is looked for at 30 to 45 s, with 3 s before it)", FIRST, (27.0, 45.0))

# (name, seconds of noise before the title shot, seconds of title shot, found in the first pass only)
for name, lead, title, first_only in (  # (the clip ends 3 s after the title shot, 20 s for the one that begins early)("inside 30-45 s (32 to 38 s)", 32, 6, True), ("before the first window, at about 20 s (cut at 26)", 20, 6, False),
                                      ("at about 50 s", 50, 6, False), ("beginning before the first window (10 to 22 s, clip 42 s long)", 10, 12, False),
                                      ("still running at 70 s (cut at 75)", 65, 10, False)):
    pth = os.path.join(tmp, f"long_{lead}.mp4")
    make_long(pth, lead, title, 20 if lead == 10 else 3)
    ctx.video = lambda season, episode, p=pth: p
    seen.clear()
    mod.TYPED_VERSION = f"w{lead}"  # a new cache key: every case really scans
    got = stills(ctx, 1, 1, "T")
    cut = lead + title
    b = [c for c in got if c["best"]]
    check(f"title shot {name}: six frames, best just before the cut at {cut} s", (len(got), len(b) == 1 and cut - 0.25 <= b[0]["t"] <= cut - 0.04, max(c["t"] for c in got) < cut), (6, True, True))
    ps = passes()
    if first_only:
        check(f"title shot {name}: found by the first pass alone", (len(ps), ps[0][0]), (1, 27.0))
    else:
        check(f"title shot {name}: not in the first pass, found by a wider one", (ps[0][0], len(ps) >= 2 and ps[-1][0] in (0.0, 60.0)), (27.0, True))
ctx.video = lambda season, episode: clip
seen.clear()
mod.TYPED_VERSION = "wshort"
short = stills(ctx, 3, 1, "T")
check("a clip shorter than 15 s (12 s, cut at 9.0 s) is read in a wider window, not given up on", len(short), 6)
check("a 12 s clip: no pass over a span of nothing, the whole clip read", (passes(), [w for w in seen if w[1] - w[0] <= 0]), ([(0.0, 12.0)], []))

# ---- core: choosing a plugin frame cuts it from the video; Download images and Automatic cards never pick one
SH.find_ep = lambda sid, season, code: {"code": code, "video": clip, "episodes": [1]}
SH.ep_for_render = lambda *a: (_ for _ in ()).throw(AssertionError("a frame must look up the video"))
M.set_ep = lambda sid, code, **kw: None
body = dict(out[-1])
r = SH.api_choose(7, 1, "S01E01", body)
with Image.open(r["path"]) as im:
    size = im.size
check("choosing a taskmaster frame saves a full-size picture from the video", (r["source"], r["ref"], size, os.path.dirname(r["path"]) == sources.stills_dir()),
      ("titlecards", body["ref"], (640, 360), True))
check("sources.resolve treats frame=True as a video frame", os.path.isfile(sources.resolve(body, clip)), True)
try:
    sources.resolve(body, None)
    check("resolve without a video refuses", False)
except ValueError:
    check("resolve without a video refuses", True)
SH.find_ep = lambda *a: (_ for _ in ()).throw(AssertionError("a plain choice must not look up the video"))
SH.ep_for_render = lambda sid, season, code: {"code": code, "episodes": [1]}
png = os.path.join(tmp, "p.png")
Image.new("RGB", (8, 8)).save(png)
r2 = SH.api_choose(7, 1, "S01E01", {"source": "upload", "ref": png})
check("any other choice still uses the light lookup", r2["source"], "upload")

chosen = []
SH.api_show = lambda sid: {"sources": ["titlecards"], "z_folder": "", "image_source": None, "series": {"title": "Taskmaster"}}
SH._choose_ep = lambda sid, code, ep, ch: chosen.append(ch) or {}
M.season_episodes = lambda sid, season, *a, **k: [{"code": "S01E01", "episodes": [1], "still": None, "skip": False, "z_card": False, "video": clip}]
SH.online_sources = lambda sid, season, ep, cfg: [("titlecards", "Title card frames", lambda: list(out))]
sources.z_still = lambda *a, **k: []
SH.api_autofill(7, 1, {"order": ["titlecards"], "local_first": False})
check("Download images does not take a plugin frame, even when the order names the source", chosen, [])

# ---- never a pointless scan: Show settings' "try first" list and Download images leave a hand-pick source out
check("image_choices leaves it out", [c["id"] for c in SH._image_choices({}, {"title": "Taskmaster"}, "")], ["tmdb", "tvmaze"])
check("image_choices leaves it out even when it was saved as the choice", [c["id"] for c in SH._image_choices({"image_source": "titlecards"}, {"title": "Taskmaster"}, "")], ["tmdb", "tvmaze"])
asked = []
SH.online_sources = lambda sid, season, ep, cfg: [("titlecards", "Title card frames", lambda: asked.append("tm") or list(out)),
                                                  ("tmdb", "TMDB", lambda: asked.append("tmdb") or [])]
SH.api_show = lambda sid: {"sources": ["titlecards", "tmdb"], "z_folder": "", "image_source": "titlecards", "series": {"title": "Taskmaster"}}
SH.api_autofill(7, 1, {"local_first": False})
check("Download images does not run it, from the order, the show's list or the 'try first' choice", asked, ["tmdb"])

# ---- an ffmpeg failure is an error, never kept as "no title shot"
bad = os.path.join(tmp, "bad.mkv")
open(bad, "wb").write(b"this is not a video" * 100)
try:
    sources.gray_frames(bad, 0, 5, 10, 480, (0.7, 1.0))
    check("gray_frames raises when ffmpeg fails on the file", False)
except RuntimeError as ex:
    check("gray_frames raises when ffmpeg fails on the file", "ffmpeg" in str(ex))
before = sorted(os.listdir(os.path.join(sources.lookup_dir(), "titlecards")))
ctx.video = lambda season, episode: bad
try:
    stills(ctx, 1, 1, "T")
    check("the plugin passes the failure on", False)
except RuntimeError:
    check("the plugin passes the failure on", True)
check("and keeps nothing for it", sorted(os.listdir(os.path.join(sources.lookup_dir(), "titlecards"))), before)
ctx.video = lambda season, episode: clip

# ---- the cache key carries the detector's version
mod.TYPED_VERSION = "other"
n = len(scans)
stills(ctx, 1, 1, "Title")
check("a new detector version looks at the video again", len(scans) > n, True)
mod.TYPED_VERSION = real_version

# ---- the picture list in two parts: ?part=fast (all but the slow sources, with the names of the slow ones this show uses) and ?part=slow
check("the source is declared slow, and the page's source rows say so", (decl["slow"], plugins.slow_ids(), [r["slow"] for r in plugins.panel() if r["id"] == "titlecards"]), (True, ("titlecards",), [True]))
from fastapi import HTTPException  # noqa: E402

asked = []
SH.ep_for_render = lambda sid, season, code: {"code": code, "episodes": [1], "sonarr_title": "Pilot"}
M.season_folders = lambda sid, season: []
SH.api_show = lambda sid: {"z_folder": "", "series": {"title": "Taskmaster" if sid == 7 else "Other"}, "plugin_notes": ["a note"]}
SH.online_sources = lambda sid, season, ep, cfg: [("tmdb", "TMDB", lambda: asked.append("tmdb") or [{"source": "tmdb", "ref": "http://x/1.jpg", "label": "TMDB", "width": 1, "height": 1}]),
                                                  ("titlecards", "Title card frames", lambda: asked.append("tm") or [dict(c) for c in out])]
real_measure = SH.measure_candidates
SH.measure_candidates = lambda c, total=5.0: None
whole = SH.api_candidates(7, 1, "S01E01")
fast = SH.api_candidates(7, 1, "S01E01", part="fast")
slow_part = SH.api_candidates(7, 1, "S01E01", part="slow")
check("no part gives everything, as before (no extra keys)", (sorted(whole), [c["source"] for c in whole["candidates"]]), (["candidates", "errors", "notes"], ["tmdb"] + ["titlecards"] * 6))
check("fast has only the quick sources, the notes, and the slow names this show uses", ([c["source"] for c in fast["candidates"]], fast["notes"], fast["slow"]), (["tmdb"], ["a note"], ["Title card frames"]))
check("slow has only the slow sources and no notes", ([c["source"] for c in slow_part["candidates"]], slow_part["notes"]), (["titlecards"] * 6, []))
check("no part = fast + slow", whole["candidates"], fast["candidates"] + slow_part["candidates"])
asked.clear()
other = SH.api_candidates(8, 1, "S01E01", part="fast")
check("a show that does not use it: nothing slow listed, and fast never asks the slow source", (other["slow"], "tm" in asked), ([], False))
asked.clear()
SH.api_candidates(7, 1, "S01E01", part="fast")
check("fast never runs a slow source", asked, ["tmdb"])
try:
    SH.api_candidates(7, 1, "S01E01", part="bogus")
    check("an unknown part is refused", False)
except HTTPException as ex:
    check("an unknown part is refused", ex.status_code, 400)
SH.measure_candidates = real_measure

# ---- the picture list: frame candidates are not measured
cs = [dict(c) for c in out]
SH.measure_candidates(cs)
check("sizes are not probed for these frames (no address, probe=False)", [(c["width"], c["height"], c["label"]) for c in cs], [(0, 0, c["label"]) for c in out])

# ---- the real clips, when present
REAL = [("S22E01", "/mnt/project-files/Taskmaster - S22E01 - In My Mind There's a River (1)-001.mkv", 33.8, 34.1),
        ("S01E01", "/mnt/user-data/uploads/hearth/80fa7e42-817c-464a-9c56-4bb5165272b7/80fa7e42-817c-464a-9c56-4bb5165272b7.mkv", 32.4, 32.8)]
for name, path, lo, hi in REAL:
    if not os.path.isfile(path):
        print(f"skip  {name}: the real clip is not on this machine")
        continue
    ctx.video = lambda season, episode, p=path: p
    seen.clear()
    mod.TYPED_VERSION = "wreal"
    t_real = __import__("time").time()
    got = stills(ctx, 1, 1, "T")
    b = [c for c in got if c["best"]]
    print("      real", name, [c["label"] for c in got], "passes", passes(), f"{__import__('time').time() - t_real:.1f} s")
    check(f"real clip {name}: found by the first pass alone", len(passes()), 1)
    check(f"real clip {name}: six frames, best between {lo} and {hi} s", (len(got), len(b) == 1 and lo <= b[0]["t"] <= hi), (6, True))

mod.TYPED_VERSION = real_version
sources.gray_frames = real_gray2
print("titlecards video: all passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
