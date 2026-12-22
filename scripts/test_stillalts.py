"""Tests for saved stills named like S01E03.jpg, S01E03-alt.jpg, S01E01a.jpg, S06E01-02.jpg (sources.z_still):
python3 scripts/test_stillalts.py
Uses a temporary TV Shows backup folder; no server, Sonarr or NAS."""
import os
import shutil
import sys
import tempfile

root = tempfile.mkdtemp()
os.environ.update(DATA_DIR=os.path.join(root, "data"), TV_DIR=os.path.join(root, "tv"), BACKUP_DIR=os.path.join(root, "backup"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app import settings, sources  # noqa: E402

settings.COVERS = os.path.join(root, "backup")
fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


def fill(season_dir, names):
    d = os.path.join(settings.COVERS, "Show", "Stills", season_dir)
    os.makedirs(d, exist_ok=True)
    for n in names:
        open(os.path.join(d, n), "wb").write(b"x")


def names(season, ep, **kw):
    return [os.path.basename(c["ref"]) for c in sources.z_still("Show", season, ep, **kw)]


fill("Season 01", ["S01E03-alt.jpg", "S01E03.jpg", "S01E03b.jpg", "S01E03a.jpg", "S01E03a-alt.jpg", "S01E03.txt", "S01E03.gif",
                   "S01E01 Pilot.jpg", "s01e02.JPG", "S01E04.mp4"])
fill("Season 06", ["S06E01-02.jpg", "S06E01-02-alt.jpg"])
fill("Season 02", ["S02E03 Pilot.jpg", "S02E03.jpg", "S2E3.jpg", "S02E003.jpg"])
fill("Season 00", ["S00E126.jpg", "S00E12.png", "S00E12 Special.jpg"])

check("order", names(1, 3), ["S01E03.jpg", "S01E03a.jpg", "S01E03b.jpg", "S01E03-alt.jpg", "S01E03a-alt.jpg"])
check("alts=False", names(1, 3, alts=False), ["S01E03.jpg"])
check("alt flags", [bool(c.get("alt")) for c in sources.z_still("Show", 1, 3)], [False, True, True, True, True])
check("alt label", [c["label"] for c in sources.z_still("Show", 1, 3)][:2], ["Saved still S01E03.jpg", "Alternate: S01E03a.jpg"])
check("source", {c["source"] for c in sources.z_still("Show", 1, 3)}, {"z"})
check("double ep 1", names(6, 1), ["S06E01-02.jpg", "S06E01-02-alt.jpg"])
check("double ep 2", names(6, 2), ["S06E01-02.jpg", "S06E01-02-alt.jpg"])
check("double ep 3", names(6, 3), [])
check("double alts=False", names(6, 2, alts=False), ["S06E01-02.jpg"])
check("longer number", names(0, 12), ["S00E12.png", "S00E12 Special.jpg"])
check("longer number 126", names(0, 126), ["S00E126.jpg"])
check("old style", names(1, 1), ["S01E01 Pilot.jpg"])
check("old style any case", names(1, 2), ["s01e02.JPG"])
check("other extensions", names(1, 4), [])
check("no show", sources.z_still(None, 1, 3), [])
check("parse", sources.still_name("S01E01a-alt.jpg"), {"season": 1, "first": 1, "last": 1, "letter": "a", "alt": True})
check("parse double", sources.still_name("S06E01-02.jpg")["last"], 2)
check("parse old style", sources.still_name("S01E01 Pilot.jpg"), None)

check("main before old style and loose numbers", names(2, 3), ["S02E03.jpg", "S02E003.jpg", "S02E03 Pilot.jpg", "S2E3.jpg"])
check("exact ignores loose numbers", names(2, 3, exact=True), ["S02E03.jpg", "S02E03 Pilot.jpg"])
check("exact double ep 1", names(6, 1, exact=True), ["S06E01-02.jpg", "S06E01-02-alt.jpg"])
check("exact double ep 2", names(6, 2, exact=True), [])
check("exact mains only", names(6, 1, exact=True, alts=False), ["S06E01-02.jpg"])
check("default double ep 2", names(6, 2), ["S06E01-02.jpg", "S06E01-02-alt.jpg"])
shutil.rmtree(root, ignore_errors=True)

print("FAILED" if fails else "ok", len(fails))
sys.exit(1 if fails else 0)
