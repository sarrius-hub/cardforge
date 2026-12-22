"""Saving cards again after a template edit (offerTemplateResave): the list the page gets from /api/recipes/{name}/saved-cards says
what each saved card file looks like now ("file_check"), and the file as it is ("expect"), so the page can leave a card changed
outside CardForge alone and guard the rest; and a save that carries that `expect` leaves a card whose file changed since untouched.
python3 scripts/test_templateresave.py -- temporary folders only."""
import os
import sys
import tempfile

root = tempfile.mkdtemp()
tv, bk, data = (os.path.join(root, n) for n in ("tv", "backup", "data"))
for d in (tv, bk, data):
    os.makedirs(d)
os.environ.update(DATA_DIR=data, TV_DIR=tv, BACKUP_DIR=bk)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app import designroutes, main as M  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", str(got)[:300], "\n   want", str(want)[:300])


M.all_series = lambda: [{"id": 7, "title": "Show"}]
bodies = {"ok": b"card as written " * 20, "changed": b"card as written " * 20, "gone": b"card " * 30, "other": b"x" * 50}
eps = {}
for n, (code, kind) in enumerate([("S01E01", "ok"), ("S01E02", "changed"), ("S01E03", "gone"), ("S01E04", "none")], 1):
    path = os.path.join(tv, "Show", "Season 01", f"Show - {code}.jpg")
    M.render.save_bytes(bodies.get(kind, b"zz"), path)
    rec = M.card_file_record(path, bodies.get(kind, b"zz"))
    eps[code] = {"saved_at": "2026-01-01 10:00", "still": {"path": "/x.jpg"}, "recipe": "Mine", **({"saved_file": rec} if kind != "none" else {})}
    if kind == "changed":
        M.render.save_bytes(b"edited by hand in Photoshop, longer than before", path)
    if kind == "gone":
        os.remove(path)
M.save_show_cfg(7, {"episodes": eps})
# where each card goes NOW (the page asks Sonarr and the folders; here a table): by default where it was saved
NOW = {c: {"y_path": os.path.join(tv, "Show", "Season 01", f"Show - {c}.jpg"), "z_card_path": os.path.join(bk, "Show", "Cards", "Season 01", f"Show - {c}-thumb.jpg")} for c in eps}
M.season_episodes = lambda sid, season, only=None, stills=True: [{"code": c, **v} for c, v in NOW.items() if only is None or c in only]

rows = {r["code"]: r for r in designroutes.api_recipe_saved_cards("Mine")}
check("every saved card with this template is listed", sorted(rows), ["S01E01", "S01E02", "S01E03", "S01E04"])
check("an untouched card file is ok, with the file as it is for the guard", (rows["S01E01"]["file_check"], list(rows["S01E01"]["expect"]), rows["S01E01"]["expect"]["tv"]["exists"]), ("ok", ["tv"], True))
check("a card file edited outside CardForge is changed, with no guard", (rows["S01E02"]["file_check"], "expect" in rows["S01E02"]), ("changed", False))
check("a card file that is gone is missing", (rows["S01E03"]["file_check"], "expect" in rows["S01E03"]), ("missing", False))
check("a card saved before files were checked is unknown (saved again as before)", (rows["S01E04"]["file_check"], "expect" in rows["S01E04"]), ("unknown", False))
check("fields the page already used are unchanged", (rows["S01E01"]["sid"], rows["S01E01"]["title"], rows["S01E01"]["season"]), (7, "Show", 1))

# a Backup copy is guarded under its own place name
bpath = os.path.join(bk, "Show", "Cards", "Season 01", "Show - S01E01-thumb.jpg")
M.render.save_bytes(b"in backup", bpath)
cfg = M.show_cfg(7)
cfg["episodes"]["S01E01"]["saved_file"] = M.card_file_record(bpath, b"in backup")
M.save_show_cfg(7, cfg)
check("a record in Backup is guarded as backup", list({r["code"]: r for r in designroutes.api_recipe_saved_cards("Mine")}["S01E01"]["expect"]), ["backup"])
check("a path in no place has no place", (M._place_of(os.path.join(root, "elsewhere.jpg")), M._place_of(None)), (None, None))

# a video that was renamed: the card now goes beside the new name, so the old file says nothing (no guard, never "changed" or "missing")
cfg = M.show_cfg(7)
cfg["episodes"]["S01E01"]["saved_file"] = M.card_file_record(NOW["S01E01"]["y_path"], open(NOW["S01E01"]["y_path"], "rb").read())
M.save_show_cfg(7, cfg)
old_name = NOW["S01E01"]["y_path"]
NOW["S01E01"]["y_path"] = os.path.join(tv, "Show", "Season 01", "Show - S01E01 - New Name.jpg")
r = {r["code"]: r for r in designroutes.api_recipe_saved_cards("Mine")}["S01E01"]
check("renamed video, old card file still there: unknown, no guard", (r["file_check"], "expect" in r), ("unknown", False))
os.remove(old_name)
r = {r["code"]: r for r in designroutes.api_recipe_saved_cards("Mine")}["S01E01"]
check("renamed video, old card file gone: unknown, not 'missing'", (r["file_check"], "expect" in r), ("unknown", False))
# Sonarr or the folders can't be reached: nothing is known, nothing is left alone
M.season_episodes = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down"))
check("episode list unavailable: every card unknown", {r["file_check"] for r in designroutes.api_recipe_saved_cards("Mine")}, {"unknown"})

# (a save that carries `expect` and leaves a changed file alone is pinned by scripts/test_saveone_baseline.py --plan, the late-change checks)
print(f"{len(fails)} failed" if fails else "template re-save: all passed")
sys.exit(1 if fails else 0)
