"""'File changed outside CardForge': a saved card's file is compared with what CardForge wrote (size, modified time, SHA-1),
cheaply: python3 scripts/test_cardfilecheck.py. Temporary folders only; no server, Sonarr or NAS."""
import hashlib
import os
import sys
import tempfile

root = tempfile.mkdtemp()
tv, bk, data = (os.path.join(root, n) for n in ("tv", "backup", "data"))
for d in (tv, bk, data):
    os.makedirs(d)
os.environ.update(DATA_DIR=data, TV_DIR=tv, BACKUP_DIR=bk)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app import main as M  # noqa: E402
from app import showroutes as SH  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", str(got)[:300], "\n   want", str(want)[:300])


reads = []
real_sha = M._sha1_file
M._sha1_file = lambda p: (reads.append(p), real_sha(p))[1]

card = os.path.join(tv, "Show", "Season 1", "Show - S01E01.jpg")
body = b"\xff\xd8 the card as CardForge drew it " * 50
M.render.save_bytes(body, card)
rec = M.card_file_record(card, body)
check("the record holds path, size, whole-second mtime and sha1", (rec["path"], rec["size"], rec["mtime"] == int(os.path.getmtime(card)), rec["sha1"]),
      (card, len(body), True, hashlib.sha1(body).hexdigest()))
check("nothing written anywhere: no record", (M.card_file_record(None, body), M.card_file_record(os.path.join(tv, "gone.jpg"), body)), (None, None))

check("unchanged: ok", SH.card_file_state(rec), "ok")
check("unchanged is decided from the size and time alone: nothing read", reads, [])

# touched (same bytes, new time): read once, ok, and remembered
os.utime(card, (rec["mtime"] + 3600, rec["mtime"] + 3600))
check("same bytes, later time: ok", SH.card_file_state(rec), "ok")
check("it was read once", len(reads), 1)
check("and again: remembered, not read again", (SH.card_file_state(rec), len(reads)), ("ok", 1))

# replaced by another picture of the same size
other = bytes(reversed(body))
M.render.save_bytes(other, card)
os.utime(card, (rec["mtime"] + 7200, rec["mtime"] + 7200))
check("replaced (same size, other bytes): changed", SH.card_file_state(rec), "changed")
# replaced by one of another size: no reading needed
reads.clear()
M.render.save_bytes(body + b"x", card)
check("replaced (other size): changed, without reading it", (SH.card_file_state(rec), reads), ("changed", []))

# missing
os.remove(card)
check("the folder is there, the file isn't: missing", SH.card_file_state(rec), "missing")
import shutil  # noqa: E402
shutil.rmtree(os.path.dirname(card))
check("the folder isn't there either (an unmounted share): unknown, not missing", SH.card_file_state(rec), "unknown")

# nothing recorded (a card saved before this), or a record that isn't usable
for label, r in (("none", None), ("empty", {}), ("no hash", {"path": card, "size": 1}), ("not a dict", "x"), ("no path", {"sha1": "a", "size": 1}), ("bad size", {"path": card, "sha1": "a", "size": "1"})):
    check(f"an old or odd record ({label}): unknown", SH.card_file_state(r), "unknown")

# in the episode list: only a saved card is checked, and the answer sits apart from "changed"
M.render.save_bytes(body, card)
rec = M.card_file_record(card, body)
eps = SH.with_keys(999, [{"code": "S01E01", "done": "2026-01-01 10:00", "saved_file": rec, "y_path": card}, {"code": "S01E02", "done": None, "saved_file": rec, "y_path": card},
                        {"code": "S01E03", "done": "2026-01-01 10:00", "y_path": card}])
check("saved, file as written: ok", eps[0]["file_check"], "ok")
check("not saved: unknown", eps[1]["file_check"], "unknown")
check("saved before this existed: unknown (nothing said)", eps[2]["file_check"], "unknown")
M.render.save_bytes(other, card)
os.utime(card, (rec["mtime"] + 60, rec["mtime"] + 60))  # (a replacement of the very same size within the very same second isn't noticed: that is the price of not reading the file)
check("saved, file replaced: changed, and the design flag is separate", [(e["file_check"], e.get("changed")) for e in SH.with_keys(999, [{"code": "S01E01", "done": "x", "saved_file": rec, "y_path": card}])], [("changed", False)])

# a record of a path that isn't a card path now (File names changed, the card moved) says nothing
check("a record of another path: unknown", SH.card_file_state(rec, (os.path.join(tv, "elsewhere.jpg"), None)), "unknown")
check("a record of the path in use: as usual", SH.card_file_state(rec, (None, card)), "changed")
eps = SH.with_keys(999, [{"code": "S01E01", "done": "x", "saved_file": rec, "y_path": card, "z_card_path": None},
                        {"code": "S01E02", "done": "x", "saved_file": rec, "y_path": os.path.join(tv, "renamed.jpg"), "z_card_path": None}])
check("in the list: the record's path is the card's path now: checked; otherwise unknown", [e["file_check"] for e in eps], ["changed", "unknown"])

# a save that wrote no checkable copy (Mediux Upload only) leaves an earlier record alone; one that did replaces it
check("no copy written: nothing to store", M.saved_file_update(None, b"x"), {})
check("a copy written: the new record", M.saved_file_update(card, other)["saved_file"]["sha1"], hashlib.sha1(other).hexdigest())

# a season save no longer copies an old Backup-only card over the one beside the video (the repair step was dropped)
os.makedirs(os.path.join(root, "bk2"), exist_ok=True)
vid = os.path.join(tv, "Show", "Season 1", "Show - S01E01.mkv")
open(vid, "wb").write(b"v")
yc = os.path.join(tv, "Show", "Season 1", "Show - S01E01.jpg")
zc = os.path.join(root, "bk2", "Show - S01E01-thumb.jpg")
saved = b"the card as saved " * 40
M.render.save_bytes(saved, yc)
M.render.save_bytes(b"a Backup card of another size", zc)
rec_y = M.card_file_record(yc, saved)
ep = {"code": "S01E01", "done": "2026-01-01 10:00", "z_card": True, "video": vid, "y_path": yc, "y_old_path": None, "z_card_path": zc, "saved_file": rec_y}
M.season_episodes = lambda sid, season, only=None: [dict(ep)] if only is None or ep["code"] in only else []
M.progress_one = SH.auto_kick = lambda *a, **k: None
M.plex_refresh = lambda *a, **k: ""
SH._api_save_season(999, 1, {"codes": ["S01E01"]})
check("a season save did not copy over a card CardForge saved there", open(yc, "rb").read(), saved)
check("so it isn't 'changed'", SH.card_file_state(rec_y, (yc, zc)), "ok")
# a card with no record there (saved before this existed) is left alone too
ep["saved_file"] = None
SH._api_save_season(999, 1, {"codes": ["S01E01"]})
check("an old card without a record is not copied over from Backup", open(yc, "rb").read(), saved)

if fails:
    print(len(fails), "FAILED")
    sys.exit(1)
print("card file check: all passed")
