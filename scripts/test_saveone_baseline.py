"""A characterisation test of what saving a card does TODAY (save_one, reached through the season save and the way Auto Create
calls it): which files are written, replaced or removed in TV Shows, Backup (cards and Stills) and Mediux Upload, what is recorded on
the episode, and what comes back. It pins today's behaviour before the save is refactored (for the "what will happen" preview); it is
not a statement that every one of these behaviours is wanted. If a case changes, look at why before touching the expected text.
python3 scripts/test_saveone_baseline.py        (with --print it prints the records instead of comparing)
Temporary DATA_DIR, TV, Backup and Mediux folders only; Sonarr, the drawing, Plex and progress are stand-ins (two cases draw for real,
through the Default template, and only their paths and relations are pinned, never picture bytes)."""
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import zlib

root = tempfile.mkdtemp()
data = os.path.join(root, "data")
os.makedirs(data)
os.environ.update(DATA_DIR=data, TV_DIR=os.path.join(root, "tv0"), BACKUP_DIR=os.path.join(root, "bk0"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fastapi import HTTPException  # noqa: E402
from PIL import Image  # noqa: E402

from app import main as M  # noqa: E402
from app import showroutes as SH  # noqa: E402
from app import render, settings  # noqa: E402

PRINT = "--print" in sys.argv
PLAN = "--plan" in sys.argv  # also ask the save preview about each case and hold it to what the save then did (scripts/test_saveplan.py)
PLAN_RESULTS: list = []  # (case, [what differs])
TMDB_CALLS = [0]
real_load = settings.load
OVR: dict = {}
settings.load = lambda: {**real_load(), **OVR}

SHOW = {"id": 1, "title": "Test Show", "year": 2020, "tmdbId": 1, "tvdbId": 2, "path": "/tv/Test Show", "network": "", "status": "continuing",
        "seasons": [{"seasonNumber": 1}], "images": []}
STATE: dict = {"eps": [], "files": []}
M.sonarr = lambda path, **p: {"/series": [SHOW], "/episode": STATE["eps"], "/episodefile": STATE["files"]}[path]
def _tmdb(sid, cfg=None):
    TMDB_CALLS[0] += 1
    return 1


M.tmdb_id = _tmdb
M.plex_refresh = lambda *a, **k: ""
M.progress_one = SH.auto_kick = lambda *a, **k: None

LABELS: dict = {}  # sha1 -> what the content is, so the expected text never holds a picture checksum
WARN: list = []
REAL_RENDER = M.render_ep
USE_REAL_RENDER = [False]


def sha(b: bytes) -> str:
    return hashlib.sha1(b).hexdigest()


def label_bytes(b: bytes, name: str):
    LABELS[sha(b)] = name


def fake_render(sid, ep, recipe=None, boxes=None, preview=False):
    if USE_REAL_RENDER[0]:
        return REAL_RENDER(sid, ep, recipe, boxes, preview)
    key = f"{ep['title']}|{json.dumps(ep.get('crop') or {}, sort_keys=True)}|{ep.get('no_text')}"
    c = zlib.crc32(key.encode())
    img = Image.new("RGB", (64, 36), (c & 255, (c >> 8) & 255, (c >> 16) & 255))
    label_bytes(render.jpg_bytes(img), "card[" + ep["title"] + ("|crop" if ep.get("crop") else "") + "]")
    return img, list(WARN)


M.render_ep = fake_render


class Env:
    def __init__(s):
        s.root = tempfile.mkdtemp(dir=root)
        s.tv, s.bk, s.mx = (os.path.join(s.root, n) for n in ("tv", "bk", "mx"))
        for d in (s.tv, s.bk, s.mx):
            os.makedirs(d)
        shutil.rmtree(os.path.join(data, "shows"), ignore_errors=True)
        shutil.rmtree(os.path.join(data, "stills"), ignore_errors=True)
        os.makedirs(os.path.join(data, "stills"))
        M._cache.clear()
        M._SONARR.clear()
        OVR.clear()
        OVR.update(TV_DIR=s.tv, BACKUP_DIR=s.bk, MEDIUX_DIR=s.mx, SONARR_URL="http://sonarr", SONARR_API_KEY="k", SONARR_PATH_MAP="")
        STATE["eps"], STATE["files"] = [], []
        WARN.clear()
        USE_REAL_RENDER[0] = False
        s.n = 0

    # ---- Sonarr and the folders
    def add_ep(s, num, title, video=True, file_id=None, season=1, video_ok=True):
        """An episode in Sonarr; with video, its file (created on disk unless video_ok is False); file_id shares one file (a double episode)."""
        fid = (file_id or 100 + num) if video else None
        STATE["eps"].append({"id": num, "seasonNumber": season, "episodeNumber": num, "title": title, "episodeFileId": fid or 0, "airDate": "2020-01-01"})
        if video and not any(f["id"] == fid for f in STATE["files"]):
            nums = [e["episodeNumber"] for e in STATE["eps"] if e["episodeFileId"] == fid]
            code = f"S{season:02d}E{nums[0]:02d}" + (f"-E{nums[-1]:02d}" if len(nums) > 1 else "")
            rel = f"Season {season:02d}/Test Show - {code} - {title}.mkv"
            STATE["files"].append({"id": fid, "relativePath": rel, "path": f"/tv/Test Show/{rel}"})
            if video_ok:
                s.put(os.path.join(s.tv, "Test Show", rel), b"video")
        if video and file_id:  # the second part of a double episode: the file's name was made from the first
            pass

    def put(s, path, payload=b"x", name=None):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(payload)
        if name:
            label_bytes(payload, name)
        return path

    def z(s, make=True):
        """The show's folder in Backup, with the usual sub-folders, and the show knows it."""
        for sub in M.Z_SUBFOLDERS:
            os.makedirs(os.path.join(s.bk, "Test Show", sub), exist_ok=True)
        s.cfg(z_folder="Test Show")
        return os.path.join(s.bk, "Test Show")

    def cfg(s, **vals):
        c = M.show_cfg(1)
        c.update(vals)
        M.save_show_cfg(1, c)

    def still(s, name, color=(10, 20, 30)):
        """A downloaded picture in the kept stills (what an episode's still points at)."""
        path = os.path.join(data, "stills", name)
        img = Image.new("RGB", (32, 18), color)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        img.save(path, "JPEG")
        label_bytes(open(path, "rb").read(), "still:" + name)
        return path

    def give_still(s, code, path, **extra):
        M.set_ep(1, code, still={"path": path, "ref": path, "source": "tmdb", **extra})

    def presave(s, code, places=None):
        M.save_one(1, SH.find_ep(1, 1, code), places)

    def snapshot(s):
        out = {}
        for tag, top in (("TV", s.tv), ("BK", s.bk), ("MX", s.mx), ("STILLS", os.path.join(data, "stills"))):
            for r, ds, fs in os.walk(top):
                for d in ds:
                    out[os.path.relpath(os.path.join(r, d), top).join([tag + "/", "/"])] = "dir"
                for f in fs:
                    p = os.path.join(r, f)
                    out[tag + "/" + os.path.relpath(p, top)] = LABELS.get(sha(open(p, "rb").read()), "?" + sha(open(p, "rb").read())[:6])
        return out

    def rel(s, text):
        """A path or message with this case's folders shown as TV/, BK/, MX/, STILLS/."""
        text = str(text)
        for tag, top in (("TV", s.tv), ("BK", s.bk), ("MX", s.mx), ("STILLS", os.path.join(data, "stills")), ("DATA", data)):
            text = text.replace(top, tag)
        return text


def diff(before: dict, after: dict) -> dict:
    return {"created": sorted(k for k in after if k not in before), "changed": sorted(f"{k} -> {after[k]}" for k in after if k in before and before[k] != after[k]),
            "removed": sorted(k for k in before if k not in after)}


def record(E: Env, code: str, before: dict, result, exc=None) -> dict:
    after = E.snapshot()
    d = diff(before, after)
    d["created"] = [f"{k} = {after[k]}" if after[k] != "dir" else k for k in d["created"]]
    ep = (M.show_cfg(1).get("episodes") or {}).get(code, {})
    sf = ep.get("saved_file")
    rec = {"diff": d, "saved": bool(ep.get("saved_at")), "saved_name": ep.get("saved_name"), "has_saved_key": bool(ep.get("saved_key")),
           "saved_file": None if not sf else {"path": E.rel(sf["path"]), "size_is_the_file": sf["size"] == os.path.getsize(sf["path"]), "sha_is_the_file": sf["sha1"] == sha(open(sf["path"], "rb").read())},
           "z_folder": M.show_cfg(1).get("z_folder"), "still_original": E.rel((ep.get("still") or {}).get("original") or "") or None}
    if exc is not None:
        rec["error"] = E.rel(exc)
    else:
        rec["result"] = result
    return rec


def plan_for(E: Env, places, season, before: dict):
    """The preview of this case, asked before the save; it must change nothing and ask nobody."""
    cfg0 = json.dumps(M.show_cfg(1), sort_keys=True)
    calls = TMDB_CALLS[0]
    plan = SH.save_plan(1, season, set(places) if places is not None else set(M.SAVE_PLACES), detail=True)
    problems = []
    if E.snapshot() != before:
        problems.append("the preview changed files or folders")
    if json.dumps(M.show_cfg(1), sort_keys=True) != cfg0:
        problems.append("the preview changed the show's settings")
    if TMDB_CALLS[0] != calls:
        problems.append("the preview asked TMDB")
    return plan, problems


def plan_check(E: Env, code: str, plan: dict, problems: list, before: dict, rec: dict) -> list:
    """What the preview said against what the save did (files written per place, the Stills kept / replaced / removed)."""
    row = next((r for r in plan["episodes"] if r["code"] == code), None)
    if row is None:
        return problems + ["the preview doesn't list the episode"]
    res = (rec.get("result") or {}).get("saved") or []
    errors = (rec.get("result") or {}).get("errors") or []
    after = E.snapshot()
    if row["state"] in ("bad", "noimage"):
        if res or not errors:
            problems.append(f"preview said {row['state']} but the save {'wrote' if res else 'did not complain'}")
        if rec["diff"]["created"] or rec["diff"]["changed"]:
            problems.append("preview said it can't be saved but files were written")
        return problems
    if not res:
        return problems + [f"preview said {row['state']} but the save wrote nothing: {errors}"]
    written = res[0]["written"]
    mx_done = res[0]["places"] - len(written)
    got = {k for k, v in (("backup", [w for w in written if w.startswith("BK/")]), ("tv", [w for w in written if w.startswith("TV/")]), ("mediux", [1] * mx_done)) if v}
    said = {k for k, v in row["places"].items() if v["action"] != "off"}
    if got != said:
        problems.append(f"places: preview {sorted(said)}, save {sorted(got)}")
    for w in written:
        k = "backup" if w.startswith("BK/") else "tv"
        pa = row["places"].get(k, {}).get("action")
        if pa != ("replace" if w in before else "new"):
            problems.append(f"{k}: preview said {pa}, the file was {'there' if w in before else 'not there'} before")
    if "mediux" in said:
        mxs = [k for k in after if k.startswith("MX/") and k not in before and after[k] != "dir"]
        if row["places"]["mediux"]["action"] == "new" and not mxs:
            problems.append("mediux: preview said new but no new file")
        if row["places"]["mediux"]["action"] == "replace" and mxs:
            problems.append("mediux: preview said replace but a new file appeared")
    note_said = [v["note"] for v in row["places"].values() if v["note"].startswith("Backup folder will be created")]
    if bool(note_said) != bool(res[0].get("z_created")):
        problems.append(f"Backup folder creation: preview {note_said}, save {res[0].get('z_created')!r}")
    if set(plan["notes"]) - {n for r in res for n in r["notes"]} - set(rec["result"]["errors"]):
        problems.append(f"preview notes {plan['notes']} not in the save's {res[0]['notes']}")
    still = row["still"]
    stills_now = {k: v for k, v in after.items() if k.startswith("BK/") and "/Stills/" in k and v != "dir"}
    stills_was = {k: v for k, v in before.items() if k.startswith("BK/") and "/Stills/" in k and v != "dir"}
    created = sorted(os.path.basename(k) for k in stills_now if k not in stills_was)
    removed = sorted(os.path.basename(k) for k in stills_was if k not in stills_now)
    changed = sorted(os.path.basename(k) for k in stills_now if k in stills_was and stills_now[k] != stills_was[k])
    if still is None:
        if created or removed or changed:
            problems.append("preview said Backup is not used but its Stills changed")
    elif still["action"] == "same":
        if created or removed or changed:
            problems.append(f"preview said the still stays, Stills changed: +{created} -{removed} ~{changed}")
    else:
        if still["action"] == "new" and not created:
            problems.append("preview said the still is kept new but nothing was created")
        if still["action"] == "replace" and not (created or changed) and any(k.startswith("BK/") and "/Stills/" in k for k in before):
            pass  # a replaced still with the same bytes shows no difference
        if sorted(still["remove"]) != removed:
            problems.append(f"Stills removed: preview {sorted(still['remove'])}, save {removed}")
    return problems


def run_season(E: Env, code: str, places, season=1) -> dict:
    before = E.snapshot()
    plan = plan_for(E, places, season, before) if PLAN else None
    rec = _run_season(E, code, places, season, before)
    if plan:
        PLAN_RESULTS.append((CURRENT[0], plan_check(E, code, plan[0], plan[1], before, rec), plan[0]["episodes"]))
    return rec


CURRENT = [""]


def _run_season(E: Env, code: str, places, season, before: dict) -> dict:
    try:
        r = SH._api_save_season(1, season, {"codes": [code], "places": places} if places is not None else {"codes": [code]})
    except Exception as ex:  # (pinned too: what a save does when it can't even list the season)
        return record(E, code, before, None, f"{type(ex).__name__}: {getattr(ex, 'detail', ex)}")
    out = {"saved": [{"code": x["code"], "written": [E.rel(w) for w in x["written"]], "places": x["places"], "notes": [E.rel(n) for n in x["notes"]],
                      "warnings": x["warnings"], "z_created": E.rel(x.get("z_created", ""))} for x in r["saved"]], "errors": [E.rel(e) for e in r["errors"]]}
    return record(E, code, before, out)


def run_auto(E: Env, code: str) -> dict:
    """What Automatic cards do: save_one for every place, and never replacing a Backup still."""
    before = E.snapshot()
    try:
        x = M.save_one(1, SH.find_ep(1, 1, code), None, replace_still=False)
    except HTTPException as ex:
        return record(E, code, before, None, f"HTTP {ex.status_code}: {ex.detail}")
    except Exception as ex:
        return record(E, code, before, None, f"{type(ex).__name__}: {ex}")
    out = {"saved": [{"code": x["code"], "written": [E.rel(w) for w in x["written"]], "places": x["places"], "notes": [E.rel(n) for n in x["notes"]],
                      "warnings": x["warnings"], "z_created": E.rel(x.get("z_created", ""))}], "errors": []}
    return record(E, code, before, out)


CASES: dict = {}


def case(name, places=None, code="S01E01"):
    def deco(fn):
        CASES[name] = (fn, places, code)
        return fn
    return deco


def std(E: Env, title="Pilot", still=True, z=True, **kw):
    """The usual episode: a video in TV Shows, a Backup folder, Mediux Upload there, and a still."""
    E.add_ep(1, title, **kw)
    if z:
        E.z()
    if still:
        E.give_still("S01E01", E.still("a.jpg"))


# ---------------------------------------------------------------- the cases
@case("new card: every place")
def _(E):
    std(E)


@case("new card: only TV Shows", places=["tv"])
def _(E):
    std(E)


@case("new card: only Backup", places=["backup"])
def _(E):
    std(E)


@case("new card: only Mediux Upload", places=["mediux"])
def _(E):
    std(E)


@case("changed design: the saved card is written over (same places)")
def _(E):
    std(E)
    E.presave("S01E01")
    M.set_ep(1, "S01E01", crop={"zoom": 1.5})  # a new framing: another picture


@case("file changed outside CardForge: written over, no questions")
def _(E):
    std(E)
    E.presave("S01E01")
    E.put(os.path.join(E.tv, "Test Show", "Season 01", "Test Show - S01E01 - Pilot.jpg"), b"someone's own card", "OUTSIDE")


@case("picked and already saved: saved again, identical bytes")
def _(E):
    std(E)
    E.presave("S01E01")


@case("no still: refused")
def _(E):
    std(E, still=False)


@case("still file missing on disk: refused")
def _(E):
    std(E, still=False)
    E.give_still("S01E01", os.path.join(data, "stills", "gone.jpg"))


@case("no TV Shows folder set: refused even for Backup only", places=["backup"])
def _(E):
    std(E)
    OVR["TV_DIR"] = ""


@case("no video yet (placeholder), the show's folder exists in TV Shows")
def _(E):
    std(E, video=False)
    os.makedirs(os.path.join(E.tv, "Test Show"))


@case("no video yet (placeholder), the show has no folder in TV Shows: TV skipped")
def _(E):
    std(E, video=False)


@case("Sonarr has a file but the video is missing on disk: TV skipped")
def _(E):
    std(E, video_ok=False)


@case("Sonarr's file is outside TV Shows: TV skipped")
def _(E):
    std(E)
    STATE["files"][0]["relativePath"] = ""
    STATE["files"][0]["path"] = os.path.join(E.root, "elsewhere", "Test Show - S01E01 - Pilot.mkv")
    E.put(STATE["files"][0]["path"], b"video")


@case("two season folders: the card in the older one is written over")
def _(E):
    std(E)
    OVR["FOLDER_SEASON"] = "Series {{SeasonNumber}}"
    old = E.put(os.path.join(E.z(), "Cards", "Season 01", "Test Show - S01E01 - Pilot-thumb.jpg"), b"an old card", "OLD-CARD")
    assert os.path.exists(old)


@case("two season folders, the card in the new one")
def _(E):
    std(E)
    OVR["FOLDER_SEASON"] = "Series {{SeasonNumber}}"
    E.put(os.path.join(E.z(), "Cards", "Series 01", "Test Show - S01E01 - Pilot-thumb.jpg"), b"an old card", "OLD-CARD")


@case("two season folders, no card yet: the new folder is used")
def _(E):
    std(E)
    OVR["FOLDER_SEASON"] = "Series {{SeasonNumber}}"


@case("card name starts with / (top of Backup and Mediux)")
def _(E):
    std(E)
    OVR["NAME_TITLECARD"] = "/{{Title}} S{{SeasonNumber}}E{{EpisodeNumber}}"


@case("card name with a sub-folder")
def _(E):
    std(E)
    OVR["NAME_TITLECARD"] = "Cards/{{Title}} S{{SeasonNumber}}E{{EpisodeNumber}}"


@case("show was reset after the card was made: the card file is still written over")
def _(E):
    std(E)
    E.put(os.path.join(E.z(), "Cards", "Season 01", "Test Show - S01E01 - Pilot-thumb.jpg"), b"made before the reset", "OLD-CARD")
    E.cfg(reset_at=4102444800)  # the year 2100: newer than the file


@case("an older <video>-thumb.jpg beside the video: the new <video>.jpg is written, the old stays")
def _(E):
    std(E)
    E.put(os.path.join(E.tv, "Test Show", "Season 01", "Test Show - S01E01 - Pilot-thumb.jpg"), b"the earlier name", "OLD-THUMB")


@case("Backup set but not reachable: a note, other places still written")
def _(E):
    std(E)
    OVR["BACKUP_DIR"] = os.path.join(E.root, "not-mounted")


@case("Mediux Upload set but not reachable: a note, other places still written")
def _(E):
    std(E)
    OVR["MEDIUX_DIR"] = os.path.join(E.root, "not-mounted-mx")


@case("Mediux Upload not set: nothing, no note")
def _(E):
    std(E)
    OVR["MEDIUX_DIR"] = ""


@case("Backup not set: nothing, no note")
def _(E):
    std(E)
    OVR["BACKUP_DIR"] = ""


@case("places asked for, none of them reachable: nothing written, not marked saved", places=["backup", "mediux"])
def _(E):
    std(E)
    OVR["BACKUP_DIR"] = os.path.join(E.root, "not-mounted")
    OVR["MEDIUX_DIR"] = os.path.join(E.root, "not-mounted-mx")


@case("no places given (every place) and none reachable: still marked saved")
def _(E):
    std(E, video=False)  # no video and no show folder: TV can't be written either
    OVR["BACKUP_DIR"] = os.path.join(E.root, "not-mounted")
    OVR["MEDIUX_DIR"] = os.path.join(E.root, "not-mounted-mx")


@case("show set to No titles: the card is the picture itself (drawn for real)")
def _(E):
    std(E)
    E.cfg(no_titles=True)
    USE_REAL_RENDER[0] = True


@case("this card has No text (drawn for real)")
def _(E):
    std(E)
    M.set_ep(1, "S01E01", no_text=True)
    USE_REAL_RENDER[0] = True


@case("a deleted episode template falls back to the show's (drawn for real)")
def _(E):
    std(E)
    M.set_ep(1, "S01E01", recipe="A template that was deleted")
    USE_REAL_RENDER[0] = True


@case("control for the case above: no episode template (drawn for real)")
def _(E):
    std(E)
    USE_REAL_RENDER[0] = True


@case("logo-removed still: replaces the one in Backup's Stills")
def _(E):
    std(E, still=False)
    E.put(os.path.join(E.z(), "Stills", "Season 01", "S01E01.jpg"), b"the picture as downloaded", "STILL-BEFORE")
    E.give_still("S01E01", E.still("nologo.jpg", (200, 10, 10)), logo_removed=True)


@case("the picture it was made from is the very file about to be replaced in Backup Stills")
def _(E):
    std(E, still=False)
    kept = E.put(os.path.join(E.z(), "Stills", "Season 01", "S01E01.jpg"), b"the original download", "ORIGINAL")
    E.give_still("S01E01", E.still("nologo.jpg", (200, 10, 10)), logo_removed=True, original=kept)


@case("Backup folder doesn't exist yet: it is made, with its sub-folders, and the show remembers it")
def _(E):
    std(E, z=False)


@case("Backup Stills: the same picture is already there, left alone")
def _(E):
    std(E, still=False)
    p = E.still("a.jpg")
    E.give_still("S01E01", p)
    shutil.copy2(p, E.put(os.path.join(E.z(), "Stills", "Season 01", "S01E01.jpg"), b"")  )


@case("Backup Stills: another picture there: replaced, older differently-named files removed, alternates and neighbours kept")
def _(E):
    std(E)
    z = E.z()
    for name, label in (("S01E01.png", "OLD-PNG"), ("S01E01.jpg", "OLD-JPG"), ("S01E01-alt.jpg", "ALT"), ("S01E01a.jpg", "LETTER"), ("S01E10.jpg", "TEN"), ("S01E100.jpg", "HUNDRED")):
        E.put(os.path.join(z, "Stills", "Season 01", name), label.encode(), label)


@case("Backup Stills: none there yet: the picture is kept")
def _(E):
    std(E)


@case("double episode: one card, named for both, its still kept as S01E01-02")
def _(E):
    E.add_ep(1, "Part One", file_id=7)
    E.add_ep(2, "Part Two", file_id=7)
    E.z()
    E.give_still("S01E01-E02", E.still("a.jpg"))


@case("double episode: a single-episode still S01E01 is already in Backup Stills")
def _(E):
    E.add_ep(1, "Part One", file_id=7)
    E.add_ep(2, "Part Two", file_id=7)
    z = E.z()
    E.put(os.path.join(z, "Stills", "Season 01", "S01E01.jpg"), b"single", "SINGLE")
    E.give_still("S01E01-E02", E.still("a.jpg"))


def run_all() -> dict:
    out = {}
    for name, (fn, places, code) in CASES.items():
        if name.startswith("double episode"):
            code = "S01E01-E02"
        for how in ("season", "auto"):
            if how == "auto" and places is not None:
                continue  # Automatic cards never choose places
            E = Env()
            fn(E)
            CURRENT[0] = name
            out[f"{name} [{how}]"] = run_season(E, code, places) if how == "season" else run_auto(E, code)
    return out


records = run_all()

# the two cases drawn for real: only that the fall-back card is the show-template card (same bytes as the control), never a checksum
a = records["a deleted episode template falls back to the show's (drawn for real) [season]"]["diff"]["created"]
b = records["control for the case above: no episode template (drawn for real) [season]"]["diff"]["created"]
for k in list(records):
    if "(drawn for real)" in k:
        for part in ("created", "changed"):
            records[k]["diff"][part] = [re.sub(r"= \?[0-9a-f]{6}", "= <the drawn card>", x) for x in records[k]["diff"][part]]
same_card = a == b or [re.sub(r"= \?[0-9a-f]{6}", "", x) for x in a] == [re.sub(r"= \?[0-9a-f]{6}", "", x) for x in b]
records["fall-back card matches the control (same files)"] = {"same": same_card}

LATE_RESULTS: list = []  # (what was checked, True/False)


def late_checks():
    """The late-change guard: a card file that is not what the preview saw is not replaced; absent `expect` is as before."""
    def late(name, cond):
        LATE_RESULTS.append((name, bool(cond)))

    def prepared(places=None):
        E = Env()
        std(E)
        E.presave("S01E01")  # saved once (every place), so the files are there to be replaced
        M.set_ep(1, "S01E01", saved_key="old")  # the design has changed since: the card needs saving again
        want = set(places or M.SAVE_PLACES)
        plan = SH.save_plan(1, 1, want)
        row = plan["episodes"][0]
        return E, row["expect"], want

    tvp = lambda E: os.path.join(E.tv, "Test Show", "Season 01", "Test Show - S01E01 - Pilot.jpg")
    E, ex, want = prepared()
    r = SH._api_save_season(1, 1, {"codes": ["S01E01"], "places": sorted(want), "expect": {"S01E01": ex}, "refresh_plex": False})
    late("nothing changed since the preview: every place is written", r["saved"][0]["places"] == 3 and not r["saved"][0]["notes"])
    E, ex, want = prepared()
    other = b"made by someone else"
    open(tvp(E), "wb").write(other)
    r = SH._api_save_season(1, 1, {"codes": ["S01E01"], "places": sorted(want), "expect": {"S01E01": ex}, "refresh_plex": False})
    late("a TV file changed since the preview is left as it is, with a note", open(tvp(E), "rb").read() == other
         and r["saved"][0]["places"] == 2 and r["saved"][0]["notes"] == ["TV Shows: Changed since the preview. Not replaced."])
    late("the card file record is not moved off the untouched TV file", M.show_cfg(1)["episodes"]["S01E01"]["saved_file"]["path"] == tvp(E))
    late("that TV file still reads as changed, not ok", SH.find_ep(1, 1, "S01E01") and SH.card_file_state(M.show_cfg(1)["episodes"]["S01E01"]["saved_file"]) == "changed")
    E, ex, want = prepared()
    for path in (tvp(E), os.path.join(E.bk, "Test Show", "Cards", "Season 01", "Test Show - S01E01 - Pilot.jpg"),
                 os.path.join(E.mx, "Test Show", "Season 01", "Test Show - S01E01 - Pilot.jpg")):
        open(path, "wb").write(b"changed by hand")
    M.set_ep(1, "S01E01", saved_at=None)
    stills_before = E.snapshot()
    r = SH._api_save_season(1, 1, {"codes": ["S01E01"], "places": sorted(want), "expect": {"S01E01": ex}, "refresh_plex": False})
    late("every place changed: nothing written, Backup Stills untouched, not marked saved",
         r["saved"][0]["places"] == 0 and len(r["saved"][0]["notes"]) == 3 and E.snapshot() == stills_before and not M.show_cfg(1)["episodes"]["S01E01"].get("saved_at"))
    # a card's FIRST save: a file turns up beside the video after the preview. It is left alone, and the episode doesn't look saved and clean with it
    E = Env()
    std(E)
    plan = SH.save_plan(1, 1, set(M.SAVE_PLACES))
    ex = plan["episodes"][0]["expect"]
    open(tvp(E), "wb").write(b"a file someone put there")
    r = SH._api_save_season(1, 1, {"codes": ["S01E01"], "places": sorted(M.SAVE_PLACES), "expect": {"S01E01": ex}, "refresh_plex": False})
    rec = M.show_cfg(1)["episodes"]["S01E01"].get("saved_file") or {}
    late("first save, TV file appeared since the preview: left alone, the other places saved", open(tvp(E), "rb").read() == b"a file someone put there" and r["saved"][0]["places"] == 2)
    late("and the saved file is recorded against it, so it reads as changed", rec.get("path") == tvp(E) and SH.card_file_state(rec) == "changed")
    again = SH.save_plan(1, 1, set(M.SAVE_PLACES))["episodes"][0]
    late("and the next list offers it again, unticked", again["state"] == "replace" and again["ticked"] is False and "outside CardForge" in again["reason"])
    E, ex, want = prepared(["backup"])
    r = SH._api_save_season(1, 1, {"codes": ["S01E01"], "places": ["backup"], "expect": {"S01E01": ex}, "refresh_plex": False})
    late("TV left out by choice: the record of the TV card is kept", r["saved"][0]["places"] == 1 and M.show_cfg(1)["episodes"]["S01E01"]["saved_file"]["path"] == tvp(E))
    E, ex, want = prepared(["backup"])
    r = SH._api_save_season(1, 1, {"codes": ["S01E01"], "places": ["backup"]})
    late("without expect, as before: the Backup copy becomes the record", M.show_cfg(1)["episodes"]["S01E01"]["saved_file"]["path"].startswith(E.bk))


EXTRA_PLAN: dict = {}  # cases that only the preview test runs (they are not in the pinned records)


def extra(name):
    def deco(fn):
        EXTRA_PLAN[name] = fn
        return fn
    return deco


@extra("Backup folder exists but the show doesn't remember it: its older Stills are listed")
def _(E):
    """A show whose Backup folder has a name the show doesn't know (and isn't the title): the save makes no new folder but adopts it,
    and replaces the still in it, so the preview must list that folder's real Stills."""
    std(E, z=False)
    E.cfg(tv_folder="Test Show (2020)")
    folder = os.path.join(E.bk, "Test Show (2020)")
    for sub in M.Z_SUBFOLDERS:
        os.makedirs(os.path.join(folder, sub), exist_ok=True)
    E.put(os.path.join(folder, "Stills", "Season 01", "S01E01.png"), b"older", "OLDER")


@extra("marked Complete: saved like any other episode")
def _(E):
    std(E)
    M.set_ep(1, "S01E01", skip=True)


@extra("saved, but its card file is gone: offered again, not ticked")
def _(E):
    std(E)
    E.presave("S01E01")
    for r, ds, fs in os.walk(E.tv):
        for f in fs:
            if f.endswith(".jpg"):
                os.remove(os.path.join(r, f))


if PLAN:
    for name, fn in EXTRA_PLAN.items():
        E = Env()
        fn(E)
        CURRENT[0] = name
        run_season(E, "S01E01", None)
    late_checks()
    for n, c in LATE_RESULTS:
        print(("ok    " if c else "FAIL  ") + "late change: " + n)
    if not all(c for _, c in LATE_RESULTS):
        sys.exit(1)
    bad = [(n, p) for n, p, _ in PLAN_RESULTS if p]
    for n, p in bad:
        print("PLAN DIFFERS:", n, p)
    print("PLAN RESULTS", json.dumps({n: [(r["code"], r["state"], r["ticked"], r["reason"], r["places"], r["still"], r["expect"]) for r in rows] for n, _, rows in PLAN_RESULTS}, default=str))
    print(f"save plan matrix: {len(PLAN_RESULTS) - len(bad)} of {len(PLAN_RESULTS)} cases as the save did")
    sys.exit(1 if bad else 0)

if PRINT:
    print(json.dumps(records, indent=1, sort_keys=True, ensure_ascii=False))
    sys.exit(0)

GOLDEN = json.loads(open(os.path.join(os.path.dirname(__file__), "saveone_baseline.json"), encoding="utf-8").read())
fails = []
for k in sorted(set(records) | set(GOLDEN)):
    if records.get(k) != GOLDEN.get(k):
        fails.append(k)
        print("DIFFERS:", k)
        print("   now :", json.dumps(records.get(k), sort_keys=True, ensure_ascii=False)[:1500])
        print("   was :", json.dumps(GOLDEN.get(k), sort_keys=True, ensure_ascii=False)[:1500])
if fails:
    print(len(fails), "of", len(GOLDEN), "records differ")
    sys.exit(1)
print(f"save_one baseline: all {len(GOLDEN)} records as pinned")
