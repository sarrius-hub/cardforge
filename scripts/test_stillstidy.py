"""Tests for Settings → Maintenance → Clear image cache removing kept stills that Backup already holds
(stillstidy.stills_tidy): python3 scripts/test_stillstidy.py
Uses temporary DATA_DIR, Backup and TV Shows folders and made-up shows; no server, Sonarr or NAS."""
import json
import os
import shutil
import sys
import tempfile

root = tempfile.mkdtemp()
tv, bk, data = (os.path.join(root, n) for n in ("tv", "backup", "data"))
for d in (tv, bk):
    os.makedirs(d)
os.environ.update(DATA_DIR=data, TV_DIR=tv, BACKUP_DIR=bk)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fastapi import HTTPException  # noqa: E402

from app import main as M  # noqa: E402
from app import autocards as AC  # noqa: E402
from app import stillstidy as TIDY  # noqa: E402
from app import showroutes as SH  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


ST = os.path.join(data, "stills")
os.makedirs(ST)
SONARR_DOWN = set()
CUSTOM = {2: ["Staffel 01", "Season 01"]}


def put(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(content)
    return path


def fake_eps(sid, season):
    if sid in SONARR_DOWN:
        raise HTTPException(502, "Sonarr didn't answer")
    out = []
    for code, ov in M.show_cfg(sid).get("episodes", {}).items():
        m = M._EP_CODE.match(code)
        if int(m.group(1)) != season:
            continue
        nums = list(range(int(m.group(2)), int(m.group(3) or m.group(2)) + 1))
        out.append({"code": code, "season": season, "episodes": nums, "title": "T", "recipe": None, "crop": {},
                    "episode_label": None, "season_label": None, "no_text": False, "side": None,
                    "still": dict(ov["still"]) if ov.get("still") else None, "done": ov.get("saved_at"),
                    "saved_key": ov.get("saved_key")})
    return out


M.season_light = lambda sid, season, cfg=None: fake_eps(sid, season)  # the tidy only needs the light episodes
M.series = lambda sid: {"title": "Show"}
M.z_folder = lambda sid, cfg=None: (cfg or M.show_cfg(sid)).get("z_folder")
M.season_folders = lambda sid, season: CUSTOM.get(sid, [f"Season {season:02d}"])


def stills_dir_for(show, name="Stills"):
    return os.path.join(bk, show, name)


def make_ep(sid, code, fname, content, backup=None, source="tmdb", extra=None, saved=True, **still):
    """An episode whose still is data/stills/<fname>; `backup` = (folder, file name, bytes) in Backup."""
    path = put(os.path.join(ST, fname), content) if content is not None else os.path.join(ST, fname)
    cfg = M.show_cfg(sid)
    cfg.setdefault("episodes", {})[code] = {"still": {"path": path, "source": source, "ref": path, "width": 10, "height": 10, **still},
                                           **(extra or {})}
    M.save_show_cfg(sid, cfg)
    if backup:
        put(backup[0] if backup[0].endswith(backup[1]) else os.path.join(backup[0], backup[1]), backup[2])
    if saved:
        cfg = M.show_cfg(sid)
        full = fake_eps(sid, int(M._EP_CODE.match(code).group(1)))
        full = next(e for e in full if e["code"] == code)
        cfg["episodes"][code]["saved_key"] = M.design_key(sid, full, cfg)
        cfg["episodes"][code]["saved_at"] = "2026-01-01 00:00"
        M.save_show_cfg(sid, cfg)
    return path


def sid_cfg(sid):
    return M.show_cfg(sid)


A, B, C = b"A" * 1000, b"B" * 1000, b"C" * 1000

# ---- show 1: the ordinary cases
M.save_show_cfg(1, {"z_folder": "Show", "episodes": {}})
s1 = os.path.join(bk, "Show", "Stills", "Season 01")
p_ok = make_ep(1, "S01E01", "ok.jpg", A, (s1, "S01E01.jpg", A))
p_diff = make_ep(1, "S01E02", "diff.jpg", A, (s1, "S01E02.jpg", B))
orig = put(os.path.join(ST, "orig.jpg"), C)
p_logo = make_ep(1, "S01E03", "logo.png", B, (s1, "S01E03.jpg", B), logo_removed=True, original=orig)
p_shared = make_ep(1, "S01E04", "shared.jpg", C, (s1, "S01E04.jpg", C))
make_ep(1, "S01E05", "shared.jpg", None, (s1, "S01E05.jpg", A))  # same stills file, Backup copy differs
p_dbl = make_ep(1, "S01E06-E07", "dbl.jpg", B, (s1, "S01E06-07.jpg", B))
p_poster = make_ep(1, "S01E08", "poster.jpg", A, (s1, "S01E08.jpg", A))
p_nocopy = make_ep(1, "S01E09", "nocopy.jpg", A)
p_changed = make_ep(1, "S01E10", "chg.jpg", A, (s1, "S01E10.jpg", A), saved=False)  # never saved: no saved_key to carry over
p_art = put(os.path.join(ST, "art.jpg"), B)
p_unref = put(os.path.join(ST, "unreferenced.jpg"), A)
put(os.path.join(data, "posters", "1.json"), json.dumps({"art": {"path": p_poster, "source": "tmdb"}, "logo": p_poster,
                                                          "other": {"path": p_art}}).encode())
os.makedirs(os.path.join(data, "recipes"), exist_ok=True)
put(os.path.join(data, "recipes", "x.json"), json.dumps({"overlays": [{"src": "gone.jpg"}]}).encode())

# ---- show 2: its own season folder name; show 3: an old Stills folder name; show 4: Sonarr down; show 5: copy changes meanwhile
M.save_show_cfg(2, {"z_folder": "Custom", "episodes": {}})
p_cust = make_ep(2, "S01E01", "cust.jpg", C, (os.path.join(bk, "Custom", "Stills", "Staffel 01"), "S01E01.png", C))
M.save_show_cfg(3, {"z_folder": "Old", "episodes": {}})
p_old = make_ep(3, "S02E03", "old.jpg", B, (os.path.join(bk, "Old", "03 Thumbnails", "Season 02"), "S02E03.jpg", B))
M.save_show_cfg(4, {"z_folder": "Down", "episodes": {}})
p_down = make_ep(4, "S01E01", "down.jpg", A, (os.path.join(bk, "Down", "Stills", "Season 01"), "S01E01.jpg", A))
SONARR_DOWN.add(4)
M.save_show_cfg(5, {"z_folder": "Race", "episodes": {}})
b5 = os.path.join(bk, "Race", "Stills", "Season 01", "S01E01.jpg")
p_race = make_ep(5, "S01E01", "race.jpg", A, (os.path.dirname(b5), "S01E01.jpg", A))


def snapshot():
    out = {}
    for base in (ST, os.path.join(data, "shows"), os.path.join(data, "posters"), bk):
        for r, _, fs in os.walk(base):
            for f in fs:
                p = os.path.join(r, f)
                out[p] = open(p, "rb").read()
    return out


def exists(*ps):
    return [os.path.exists(p) for p in ps]


# ---- Backup not set: nothing happens
real_on = M.settings.backup_on
M.settings.backup_on = lambda: False
before = snapshot()
r = TIDY.stills_tidy(True)
check("Backup unset: nothing", (r["files"], r["bytes"], bool(r["note"])), (0, 0, True))
check("Backup unset: nothing changed", snapshot() == before, True)
M.settings.backup_on = real_on

# ---- a save running: refused, nothing changed
with SH.saving():
    r = TIDY.stills_tidy(True)
check("save running: refused", (r["files"], "save" in r["note"].lower()), (0, True))
check("save running: nothing changed", snapshot() == before, True)
# ... and a save can't start while the tidy runs
M._SAVING["tidy"] = True
try:
    with SH.saving():
        check("save during tidy", "allowed", 409)
except HTTPException as ex:
    check("save during tidy", ex.status_code, 409)
M._SAVING["tidy"] = False

# ---- preview: reports, changes nothing
r = TIDY.stills_tidy(False)
want_files = [p_ok, p_dbl, p_cust, p_old, p_race, p_changed]
check("preview files", r["files"], len(want_files))
check("preview bytes", r["bytes"], sum(os.path.getsize(p) for p in want_files))
check("preview kept", r["kept"], {"Backup copy differs": 2, "Logo removed (Save copies this one to Backup)": 1, "No copy in Backup": 1,
                                  "Also used elsewhere": 2, "Sonarr didn't answer": 1})
check("preview changed nothing", snapshot() == before, True)

# ---- the real thing, with show 5's Backup copy changing right after its show is written
real_save = M.save_show_cfg


def save_and_spoil(sid, cfg):
    real_save(sid, cfg)
    if sid == 5:
        put(b5, b"X" * 1000)  # same size, different bytes


M.save_show_cfg = save_and_spoil
r = TIDY.stills_tidy(True)
M.save_show_cfg = real_save
gone = [p_ok, p_dbl, p_cust, p_old, p_changed]
check("applied files", r["files"], len(gone))
check("applied bytes", r["bytes"], sum(len(x) for x in (A, B, C, B, A)))
check("applied kept", r["kept"].get("Backup copy changed"), 1)
check("removed exactly these", exists(*gone), [False] * len(gone))
check("kept: differing, logo, original, shared, poster, nocopy, art, unreferenced, Sonarr down, copy changed",
      exists(p_diff, p_logo, orig, p_shared, p_poster, p_nocopy, p_art, p_unref, p_down, p_race), [True] * 10)
check("Backup untouched", open(os.path.join(s1, "S01E01.jpg"), "rb").read(), A)

c1 = sid_cfg(1)["episodes"]
st = c1["S01E01"]["still"]
check("repointed", (st["path"], st["ref"], st["source"], st["was_source"], st["width"]), (os.path.join(s1, "S01E01.jpg"),) * 2 + ("z", "tmdb", 10))
full = next(e for e in fake_eps(1, 1) if e["code"] == "S01E01")
check("still saved, not Changed", SH.with_keys(1, [dict(full, done="x", saved_name=None, placeholder=True)])[0]["changed"], False)
check("saved_key follows the new path", c1["S01E01"]["saved_key"], M.design_key(1, full, sid_cfg(1)))
check("double episode repointed", c1["S01E06-E07"]["still"]["path"], os.path.join(s1, "S01E06-07.jpg"))
check("never-saved episode has no saved_key", "saved_key" in c1["S01E10"], False)
check("differing: unchanged", c1["S01E02"]["still"]["path"], p_diff)
check("logo removed: unchanged", (c1["S01E03"]["still"]["path"], c1["S01E03"]["still"]["original"]), (p_logo, orig))
check("shared: both unchanged", (c1["S01E04"]["still"]["path"], c1["S01E05"]["still"]["path"]), (p_shared, p_shared))
check("poster file: episode unchanged", c1["S01E08"]["still"]["path"], p_poster)
check("custom season folder", sid_cfg(2)["episodes"]["S01E01"]["still"]["path"], os.path.join(bk, "Custom", "Stills", "Staffel 01", "S01E01.png"))
check("old Stills folder name", sid_cfg(3)["episodes"]["S02E03"]["still"]["path"], os.path.join(bk, "Old", "03 Thumbnails", "Season 02", "S02E03.jpg"))
check("Sonarr down: show left alone", sid_cfg(4)["episodes"]["S01E01"]["still"]["path"], p_down)
c5 = sid_cfg(5)["episodes"]["S01E01"]
check("copy changed: put back", (c5["still"]["path"], c5["still"]["source"], "was_source" in c5["still"]), (p_race, "tmdb", False))
full5 = next(e for e in fake_eps(5, 1) if e["code"] == "S01E01")
check("copy changed: saved_key as before", c5["saved_key"], M.design_key(5, full5, sid_cfg(5)))

# ---- a preview blocks nothing: no tidy flag, no automatic-cards lock while it runs
seen = []
real_run = TIDY._stills_tidy_run
TIDY._stills_tidy_run = lambda apply, out: seen.append((apply, M._SAVING["tidy"], AC._AUTO_LOCK.locked()))
TIDY.stills_tidy(False)
TIDY.stills_tidy(True)
TIDY._stills_tidy_run = real_run
check("preview holds nothing; apply does", seen, [(False, False, False), (True, True, True)])

# ---- a show edited while the slow work runs: that episode is left as it is and the edit is kept
M.save_show_cfg(6, {"z_folder": "Edit", "episodes": {}})
s6 = os.path.join(bk, "Edit", "Stills", "Season 01")
p_edit = make_ep(6, "S01E01", "edit.jpg", A, (s6, "S01E01.jpg", A))
p_edit2 = make_ep(6, "S01E02", "edit2.jpg", B, (s6, "S01E02.jpg", B))
APPLYING = []


def edit_meanwhile(sid, season):
    if sid == 6 and APPLYING:
        APPLYING.append(1)
    if sid == 6 and len(APPLYING) == 3:  # 1 = armed, 2 = the first look at the show, 3 = the apply step's
        cfg = M.show_cfg(6)
        cfg["episodes"]["S01E01"]["crop"] = {"x": 5}
        M.save_show_cfg(6, cfg)
    return fake_eps(sid, season)


M.season_light = lambda sid, season, cfg=None: edit_meanwhile(sid, season)
APPLYING.append(1)
r = TIDY.stills_tidy(True)
APPLYING.clear()
c6 = sid_cfg(6)["episodes"]
check("edited meanwhile: edit kept, still not switched", (c6["S01E01"].get("crop"), c6["S01E01"]["still"]["path"], os.path.exists(p_edit)), ({"x": 5}, p_edit, True))
check("edited meanwhile: counted", r["kept"].get("Changed while clearing"), 1)
check("the other episode of that show was switched", (c6["S02E02" if False else "S01E02"]["still"]["source"], os.path.exists(p_edit2)), ("z", False))
M.season_light = lambda sid, season, cfg=None: fake_eps(sid, season)

# ---- stopping part-way: an honest note, nothing claimed that wasn't done
M.save_show_cfg(7, {"z_folder": "Half", "episodes": {}})
p_half = make_ep(7, "S01E01", "half.jpg", C, (os.path.join(bk, "Half", "Stills", "Season 01"), "S01E01.jpg", C))
calls = []
real_refs = TIDY._stills_refs


def refs_then_fail(*a):
    calls.append(1)
    if len(calls) == 2:
        raise RuntimeError("couldn't read x.json")
    return real_refs(*a)


TIDY._stills_refs = refs_then_fail
r = TIDY.stills_tidy(True)
TIDY._stills_refs = real_refs
check("part-way: note", ("Stopped part-way" in r["note"], "2 episodes now use" in r["note"], r["files"], r["switched"]), (True, True, 0, 2))  # the half-way show, and show 6's edited episode, unchanged on this second try
check("part-way: the file is still there, the episode switched", (os.path.exists(p_half), sid_cfg(7)["episodes"]["S01E01"]["still"]["source"]), (True, "z"))
r = TIDY.stills_tidy(True)  # their old files are not referenced any more but are only ever removed in step 4, so a later run does not remove them
check("after part-way: no further switching", r["switched"], 0)

# ---- again: nothing more to do for what's done
r2 = TIDY.stills_tidy(True)
check("second run", r2["files"], 0)

if fails:
    print(len(fails), "failed")
    sys.exit(1)
shutil.rmtree(root, ignore_errors=True)
print("stills tidy: all passed")
