"""Test: the Title card frames plugin (external-plugins/titlecards/): python3 scripts/test_titlecards.py
A stand-in clip is made with ffmpeg (moving noise, a still detailed picture, black, a flat colour, more noise); no real show video is used,
so what this shows is the finder's rules, not how it does on any real show. Without ffmpeg the clip parts are skipped and said so."""
import json
import os
import subprocess
import sys
import tempfile

tmp = tempfile.mkdtemp(prefix="cftitlecards_")
os.environ.update(DATA_DIR=os.path.join(tmp, "data"), TV_DIR=os.path.join(tmp, "tv"))
os.makedirs(os.environ["TV_DIR"])
here = os.path.dirname(os.path.abspath(__file__))
if os.path.isdir(os.path.join(here, "..", "app")):
    sys.path.insert(0, os.path.join(here, ".."))

import numpy as np  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from app import ffmpegtool, plugins, sources  # noqa: E402
from app import main as M  # noqa: E402
import extplugins  # noqa: E402

fails = []


def check(label, got, want=True):
    ok = got == want
    print(("ok    " if ok else "FAIL  ") + label)
    if not ok:
        fails.append(label)
        print("   got ", json.dumps(got, default=str)[:800], "\n   want", json.dumps(want, default=str)[:800])


import importlib.util  # noqa: E402

spec = importlib.util.spec_from_file_location("tc_under_test", os.path.join(extplugins.folder(), "titlecards", "plugin.py"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

# ---- the rules alone, on made-up arrays (4 frames a second)
rng = np.random.default_rng(1)
noise = lambda n: rng.integers(0, 255, (n, 36, 64), dtype=np.uint8)
card = np.repeat((rng.integers(0, 255, (1, 36, 64), dtype=np.uint8)), 12, axis=0)  # 3 s still, detailed
black = np.zeros((12, 36, 64), np.uint8)
flat = np.full((12, 36, 64), 128, np.uint8)
short = np.repeat(rng.integers(0, 255, (1, 36, 64), dtype=np.uint8), 4, axis=0)  # 1 s: too short
a = np.concatenate([noise(8), card, noise(8), black, noise(8), flat, noise(8), short, noise(8)])
runs = mod.find_runs(a)
check("only the 3 s detailed still is found (not black, flat or 1 s)", [(r[0], r[1]) for r in runs], [(2.0, 4.75)])
p = mod.pick(runs)
check("one frame, 70% in, marked best, still for 2.8 s", p, [(3.925, True, 2.8)])
check("nothing for plain noise", mod.find_runs(noise(60)), [])

if not ffmpegtool.available():
    print("skip  no ffmpeg here: the clip tests are not run")
    sys.exit(1 if fails else 0)

# ---- a real clip through the plugin
card_png = os.path.join(tmp, "card.png")
im = Image.new("RGB", (640, 360), (200, 60, 90))
d = ImageDraw.Draw(im)
for i in range(0, 640, 40):
    d.rectangle([i, 0, i + 20, 360], fill=(40, 90 + i % 150, 200))
d.ellipse([200, 100, 440, 260], fill=(250, 220, 40))
im.save(card_png)
clip = os.path.join(tmp, "ep.mp4")
fc = ("[0]noise=alls=40:allf=t[a];[1]format=yuv420p[b];[2]noise=alls=40:allf=t[c];[a][b][c]concat=n=3:v=1:a=0")
subprocess.run([ffmpegtool.require(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x303060:s=640x360:r=25:d=5", "-loop", "1", "-framerate", "25",
                "-t", "3", "-i", card_png, "-f", "lavfi", "-i", "color=c=0x808040:s=640x360:r=25:d=5", "-filter_complex", fc,
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "14", clip], check=True, timeout=180)

got = {}
orig = plugins.PluginAPI.image_source
plugins.PluginAPI.image_source = lambda self, id, name, stills, **kw: got.update(stills=stills, kw=kw, id=id, name=name)
rec = {"id": "titlecards", "name": "Title card frames", "where": "built in", "dir": os.path.join(extplugins.folder(), "titlecards"),
       "image_sources": [], "routers": [], "card_profiles": [], "poster_kinds": []}
mod.register(plugins.PluginAPI(rec))
plugins.PluginAPI.image_source = orig
check("declared: slow, not in Download images, order 106", (got["id"], got["kw"]["slow"], got["kw"]["auto_add"], got["kw"]["order"]), ("titlecards", True, False, 106))

app = FastAPI()
app.include_router(rec["routers"][0])
c = TestClient(app)
U = got["kw"]["uses"]
C = lambda sid, title="Some Show": type("C", (), {"sid": sid, "title": title})()
check("no choice is saved at first", c.get("/shows").json(), {"modes": {}})
check("a taskmaster-titled show uses the typed title by default, others nothing", (U(C(1, "Taskmaster (UK)")), U(C(2))), (True, False))
check("set show 7 to still", c.put("/shows/7", json={"mode": "still"}).json(), {"modes": {"7": "still"}})
check("set show 3 to typed", c.put("/shows/3", json={"mode": "typed"}).json(), {"modes": {"3": "typed", "7": "still"}})
check("a made-up method is refused", c.put("/shows/3", json={"mode": "x"}).status_code, 400)
check("uses: set shows yes", (U(C(3)), U(C(7))), (True, True))
c.put("/shows/7", json={"mode": "off"})
c.put("/shows/1", json={"mode": "off"})
check("off, also for a taskmaster title", (U(C(7)), U(C(1, "Taskmaster"))), (False, False))
open(os.path.join(plugins.user_dir(), "titlecards", "shows.json"), "w").write("[4, 5]")
check("an older file of ticked ids reads as still", c.get("/shows").json(), {"modes": {"4": "still", "5": "still"}})
c.put("/shows/9", json={"mode": "still"})

ctx = type("C", (), {"sid": 9, "title": "X", "video": lambda self, s, e: clip})()
out = got["stills"](ctx, 1, 1, "T")
check("one frame, from the still picture (5 s to 8 s), a video frame, marked best", [(c["source"], c["frame"], c["best"], 5.0 <= c["t"] <= 8.0, os.path.isfile(c["thumb_path"])) for c in out],
      [("titlecards", True, True, True, True)])
ctx = type("C", (), {"sid": 9, "title": "X", "video": lambda self, s, e: None})()
check("no video file gives nothing", got["stills"](ctx, 1, 1, "T"), [])

# ---- typed title: the Taskmaster finder, on the Taskmaster test's stand-in clip (a white bar grows along the bottom, holds, cut at 9.0 s)
typed = os.path.join(tmp, "typed.mp4")
fc = ("[0]noise=alls=15:allf=t[v0];[1][3]overlay=x='-500+min(500,max(0,t*160-64))':y=300,drawbox=x=520:y=300:w=14:h=24:color=white:t=fill:enable='gte(t,4.5)'[v1];"
      "[2]noise=alls=15:allf=t[v2];[v0][v1][v2]concat=n=3:v=1:a=0")
subprocess.run([ffmpegtool.require(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x303060:s=640x360:r=25:d=3", "-f", "lavfi", "-i", "color=c=black:s=640x360:r=25:d=6",
                "-f", "lavfi", "-i", "color=c=0x808040:s=640x360:r=25:d=3", "-f", "lavfi", "-i", "color=c=white:s=500x24:r=25:d=6", "-filter_complex", fc,
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "14", typed], check=True, timeout=180)
ctx = type("C", (), {"sid": 1, "title": "Taskmaster (UK)", "video": lambda self, s, e: typed})()
out = got["stills"](ctx, 1, 1, "T")
ts = [c["t"] for c in out]
check("typed title: six frames in time order, the last is best, a few frames before the cut at 9.0 s, none after it",
      (len(out), ts == sorted(ts), [c["best"] for c in out] == [False] * 5 + [True], 8.8 <= ts[-1] <= 8.96, max(ts) < 9.0), (6, True, True, True, True))
check("typed title labels are the seconds, best marked", [c["label"] for c in out], [f"{c['t']:.2f} s" + (" best" if c["best"] else "") for c in out])
print(f"{len(fails)} failed" if fails else "titlecards: all passed")
sys.exit(1 if fails else 0)
