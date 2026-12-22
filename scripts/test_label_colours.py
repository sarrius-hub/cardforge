"""Tests for poster label colour suggestions and season numbers in words: python3 scripts/test_label_colours.py
No server, Sonarr or NAS."""
import os
import sys
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PIL import Image, ImageDraw  # noqa: E402

from app import posters as P  # noqa: E402

fails = []


def check(label, ok, info=""):
    if not ok:
        fails.append(label)
        print("FAIL", label, info)


# a new season poster's label reads in words; a show poster has none; Series wording and Specials are kept
sub = {"kind": "season", "season": 4, "label": "Season 4", "title": "X"}
check("label four", P.default_design(sub)["label"]["text"] == "SEASON FOUR", P.default_design(sub)["label"]["text"])
check("label series", P.default_design({**sub, "series": True})["label"]["text"] == "SERIES FOUR")
check("label 21", P.default_design({**sub, "season": 21})["label"]["text"] == "SEASON TWENTY-ONE")
check("label specials", P.default_design({**sub, "season": 0, "label": "Specials"})["label"]["text"] == "SPECIALS")
check("label show", P.default_design({"kind": "show", "season": None, "label": "", "title": "X"})["label"]["text"] == "")

# art: mostly deep teal with a gold band and a bit of red; the bottom dark, where the label sits
art = Image.new("RGB", (1000, 1500), (20, 70, 80))
dr = ImageDraw.Draw(art)
dr.rectangle((0, 300, 1000, 700), fill=(210, 160, 40))
dr.rectangle((0, 700, 300, 900), fill=(190, 30, 30))
dr.rectangle((0, 1300, 1000, 1500), fill=(10, 10, 20))
path = os.path.join(tempfile.mkdtemp(), "art.png")
art.save(path)
d = P.default_design(sub)
d["art"] = {"path": path, "source": "upload"}
d["label"]["y"] = 94
orig_open = P._open
P._open = lambda p: Image.open(p).convert("RGBA") if p and os.path.isfile(p) else None
try:
    cols = P.label_colours(d)
    light, worst = P._label_backdrop(d)
finally:
    P._open = orig_open
check("some colours", 2 <= len(cols) <= 6, cols)
check("no duplicates", len({c["hex"] for c in cols}) == len(cols))
check("dark band wants light text", light is True)
lum = worst  # the worst spot behind the label
for c in cols:
    rgb = tuple(int(c["hex"][i:i + 2], 16) for i in (1, 3, 5))
    check("readable " + c["hex"], P._contrast(P._lum(rgb), lum) >= 4.5, c)
print("colours:", cols)
check("no art, no colours", P.label_colours({"art": None}) == [])

print("FAILED: " + ", ".join(fails) if fails else "label colours: all passed")
sys.exit(1 if fails else 0)
