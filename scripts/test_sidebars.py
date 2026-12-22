"""Black side bars on a chosen picture (sources.side_bars) and the crop that trims them on the card (render.cover)."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
from PIL import Image
from app import render, sources

d = tempfile.mkdtemp()
fails = 0
def check(name, ok):
    global fails
    print(("ok   " if ok else "FAIL ") + name)
    fails += 0 if ok else 1

def pic(w, h, left=0, right=0, name="p.png", dark=0):
    a = np.full((h, w, 3), 90, np.uint8)
    a[..., 0] = np.linspace(40, 230, w)[None, :]
    a[:, :left] = dark
    if right:
        a[:, w - right:] = dark
    p = os.path.join(d, name)
    Image.fromarray(a).save(p)
    return p

check("4:3 padded to 16:9 is found", abs(sources.side_bars(pic(1920, 1080, 240, 240)) - 0.25) < 0.01)
check("plain 16:9 is left alone", sources.side_bars(pic(1920, 1080)) == 0.0)
check("uneven bars are left alone", sources.side_bars(pic(1920, 1080, 100, 300)) == 0.0)
check("bars under 3% are left alone", sources.side_bars(pic(1920, 1080, 20, 20)) == 0.0)
check("grey bars are left alone", sources.side_bars(pic(1920, 1080, 240, 240, dark=80)) == 0.0)
check("a 4:3 picture is left alone", sources.side_bars(pic(1440, 1080, 100, 100)) == 0.0)
check("too little picture is left alone", sources.side_bars(pic(1920, 1080, 600, 600)) == 0.0)
check("not a picture", sources.side_bars(os.path.join(d, "nope.png")) == 0.0)
p = pic(1920, 1080, 240, 240)
bars = sources.side_bars(p)
out = np.asarray(render.cover(Image.open(p), 1280, 720, {"zoom": 1 / (1 - bars), "x": 0, "y": 0}).convert("L"))
check("the card is filled, no black columns", out[:, :4].min() > 20 and out[:, -4:].min() > 20)
sys.exit(1 if fails else 0)
