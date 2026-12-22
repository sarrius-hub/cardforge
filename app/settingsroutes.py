"""Settings endpoints: version, settings, connection status, backup and restore, folders, logs, automatic cards' lists and the network image sources (moved out of main.py)."""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime

from fastapi.responses import JSONResponse
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool
from fastapi import APIRouter, Body, HTTPException, Request

from . import activitylog, mediaserver, posters, settings, settingsio

router = APIRouter()


@router.get("/api/version")
def get_version():
    """The build running now: the page compares it with its own stamp and reloads if the browser gave it an old copy."""
    return JSONResponse({"version": os.environ.get("APP_VERSION", "dev")}, headers={"Cache-Control": "no-store"})


@router.get("/api/settings")
def get_settings():
    from . import main as M
    s = settings.load()
    masked = {k: ("••••" + v[-4:] if v and ("KEY" in k or "TOKEN" in k) else v) for k, v in s.items()}
    return {"values": masked, "covers": settings.COVERS, "tv": settings.TV, "locations": locations(),
            "covers_ok": os.path.isdir(settings.COVERS), "tv_ok": os.path.isdir(settings.TV), "movies_backup_ok": os.path.isdir(settings.MOVIES_BACKUP),
            "collections_backup_ok": os.path.isdir(settings.COLLECTIONS_BACKUP), "movies_ok": os.path.isdir(settings.MOVIES),
            "version": os.environ.get("APP_VERSION", "dev"),  # the build running now (for rolling back)
            "scan": M.read_json(M.dpath("scan.json"), None), "scan_hour": M.SCAN_HOUR,  # the last full Sonarr scan
            "scanning": M._SCAN.get("running", False),
            "media_server": mediaserver.server_name(),
            "radarr_on": bool(settings.load()["RADARR_URL"] and settings.load()["RADARR_API_KEY"]),
            "sonarr_on": bool(settings.load()["SONARR_URL"] and settings.load()["SONARR_API_KEY"]),
            "radarr_scan": M.read_json(M.dpath("radarr-scan.json"), None),  # the last Scan Radarr now
            "thumbs_built": M.read_json(M.dpath("posterthumbs-built.json"), None)}  # Build thumbnails, once it has run


async def _json_body(request: Request) -> dict:
    """The request's JSON (at most 1 MB). application/json is required: a page on another site can't send that without
    permission, so it can't trigger an import. The body is never logged."""
    if not (request.headers.get("content-type") or "").lower().startswith("application/json"):
        raise HTTPException(415, "Send the file as JSON.")
    if int(request.headers.get("content-length") or 0) > settingsio.MAX_BYTES:
        raise HTTPException(413, "That file is too big (over 1 MB).")
    raw = await request.body()
    if len(raw) > settingsio.MAX_BYTES:
        raise HTTPException(413, "That file is too big (over 1 MB).")
    try:
        data = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "That isn't a JSON file.")
    return data


@router.post("/api/settings/export")
async def api_settings_export(request: Request):
    body = await _json_body(request)
    kind = body.get("kind") if isinstance(body, dict) else None
    if kind not in ("full", "redacted"):
        raise HTTPException(400, "kind must be full or redacted.")
    day = datetime.now().strftime("%Y-%m-%d")
    exported = await run_in_threadpool(settingsio.export, kind)
    return Response(json.dumps(exported, indent=2, ensure_ascii=False).encode("utf-8"), media_type="application/json",
                    headers={"Cache-Control": "no-store", "Content-Disposition": f'attachment; filename="cardforge-settings-{kind}-{day}.json"'})


@router.post("/api/settings/import/check")
async def api_settings_import_check(request: Request):
    p = await run_in_threadpool(settingsio.plan, await _json_body(request))
    return JSONResponse({k: p[k] for k in ("errors", "warnings", "changes")}, headers={"Cache-Control": "no-store"})


@router.post("/api/settings/import")
async def api_settings_import(request: Request):
    from . import main as M
    p = await run_in_threadpool(settingsio.plan, await _json_body(request))
    if p["errors"]:
        return JSONResponse({"ok": False, "error": p["errors"][0], **{k: p[k] for k in ("errors", "warnings", "changes")}}, status_code=400, headers={"Cache-Control": "no-store"})
    await run_in_threadpool(settingsio.apply, p)  # saving never starts automatic cards
    M._cache.clear()
    M._SONARR.clear()
    M._ZF["at"] = 0  # the Backup's show folders are read again
    posters._RADARR.clear()
    posters._TV_URL.clear()
    posters._film_forget()
    return JSONResponse({"ok": True, "changes": p["changes"]}, headers={"Cache-Control": "no-store"})


def _location_info(path: str) -> dict:
    exists = bool(path) and os.path.isdir(path)
    return {"path": path, "set": bool(path), "exists": exists, "writable": exists and os.access(path, os.W_OK)}


def locations() -> dict:
    """The folders (Settings → Folders): TV Shows and Movies (beside the videos; required while Sonarr / Radarr is
    connected), TV Shows backup, Movies backup, Collections backup and Mediux Upload (optional).
    `writable` is only a permissions check (no file is created)."""
    sonarr_on = bool(settings.load()["SONARR_URL"] and settings.load()["SONARR_API_KEY"])
    radarr_on = bool(settings.load()["RADARR_URL"] and settings.load()["RADARR_API_KEY"])
    return {"tv": {**_location_info(settings.tv_dir()), "required": sonarr_on},
            "backup": {**_location_info(settings.backup_dir()), "required": False},
            "mediux": {**_location_info(settings.mediux_dir()), "required": False},
            "movies_backup": {**_location_info(settings.movies_backup_dir()), "required": False},
            "collections_backup": {**_location_info(settings.collections_backup_dir()), "required": False},
            "movies": {**_location_info(settings.movies_dir()), "required": radarr_on}}


@router.get("/api/locations")
def api_locations():
    return locations()


@router.put("/api/locations")
def api_locations_put(body: dict = Body(...)):
    """body: tv, backup, mediux, movies_backup, collections_backup, movies (folders as CardForge sees them; every one but
    tv and movies may be "" for not set), and sonarr / radarr (optional: Sonarr's and Radarr's own paths to the TV Shows and
    Movies folders). Only what is in the body is changed. TV Shows and Movies can't be emptied while Sonarr / Radarr is
    connected. They are also the container side of Sonarr's and Radarr's path maps, so they can't disagree."""
    from . import main as M
    keys = settingsio.FOLDER_KEYS
    given = {f: body[f] for f in keys if f in body}
    cur = settings.load()
    errs, new = settingsio.check_folders(
        given, {"tv": settings.tv_dir(), "backup": settings.backup_dir(), "mediux": settings.mediux_dir(),
                "movies_backup": settings.movies_backup_dir(), "collections_backup": settings.collections_backup_dir(),
                "movies": settings.movies_dir()},
        {"tv": bool(cur["SONARR_URL"] and cur["SONARR_API_KEY"]), "movies": bool(cur["RADARR_URL"] and cur["RADARR_API_KEY"])})
    if errs:
        raise HTTPException(400, errs[0])

    def path_map(key, container, windows):  # the first pair's container side follows the folder; the Windows side only if it was sent
        pairs = [p for p in settings.load()[key].split(";") if p.strip()]
        first = pairs[0] if pairs else ""
        src = str(windows).strip() if windows else (first.split("=", 1)[0] if "=" in first else "")
        return ";".join([f"{src}={container}", *pairs[1:]]) if src and container else None

    for field, key, given in (("tv", "SONARR_PATH_MAP", body.get("sonarr")), ("movies", "RADARR_PATH_MAP", body.get("radarr"))):
        container = new.get(keys[field]) if keys[field] in new else getattr(settings, field + "_dir")()
        if container == "none":
            container = ""
        if keys[field] in new or given:
            m = path_map(key, container, given)
            if m:
                new[key] = m
    settings.save(new)
    M._cache.clear()
    M._ZF["at"] = 0  # the Backup's show folders are read again
    return locations()


# folders the container really has mounted (docker-compose), for Choose… in Settings → Folders
_SYSTEM_PATHS = ("/proc", "/sys", "/dev", "/etc", "/app", "/data", "/run", "/var", "/tmp", "/usr", "/lib", "/bin", "/sbin", "/root")


def _under(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip("/") + "/")


def _browse_roots() -> list[str]:
    mounts = []
    try:
        with open("/proc/mounts", encoding="utf-8") as f:
            for line in f:
                parts = line.split()
                if len(parts) > 1:
                    mounts.append(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), parts[1]))  # \040 is a space
    except OSError:
        pass
    # mounted folders, minus the container's own; plus whatever is chosen now (always, so it can be seen and changed)
    roots = [m for m in mounts if not any(_under(os.path.normpath(m), s) for s in _SYSTEM_PATHS + (settings.DATA,))]
    roots += [p for p in (settings.tv_dir(), settings.backup_dir(), settings.mediux_dir(), settings.movies_backup_dir(), settings.collections_backup_dir(), settings.movies_dir()) if p]
    out = []
    for r in roots:
        r = os.path.normpath(r)
        if r != "/" and os.path.isdir(r) and r not in out:
            out.append(r)
    return sorted(out, key=str.lower)


@router.get("/api/locations/browse")
def api_locations_browse(path: str = ""):
    """Folders only (never files). No path: the mounted folders. A path: its subfolders, but only inside a mounted
    folder, so the page can't list the rest of the container."""
    roots = _browse_roots()
    if not path:
        return {"path": "", "parent": None, "folders": [{"name": r, "path": r} for r in roots]}
    path = os.path.normpath(path)
    real = os.path.realpath(path)
    top = next((r for r in roots if _under(real, os.path.realpath(r))), None)
    if top is None or not os.path.isdir(path):
        raise HTTPException(404, "That folder isn't one CardForge can see.")
    names = sorted((d for d in os.listdir(path) if os.path.isdir(os.path.join(path, d)) and not d.startswith((".", "@", "#"))), key=str.lower)
    parent = "" if path == top else os.path.dirname(path)
    return {"path": path, "parent": parent, "folders": [{"name": d, "path": os.path.join(path, d)} for d in names]}


def log_cats() -> list:
    """The Logs tabs; the "plex" one is named for the media server in use (Plex, Jellyfin or Emby) and keeps its key."""
    return [("all", "All", "Everything below together, newest first"), ("activity", "Activity", "Cards saved, and what Sonarr sent"),
            ("errors", "Errors", "What failed, and where"), ("plex", mediaserver.server_name(), "Refresh requests and why one didn't work"),
            ("auto", "Automatic cards", "What Auto Create made or is waiting on")]


_SAVED_CARD = re.compile(r"^Saved card (S(\d+)E(\d+)) \(\d+ places?(?:, and the image kept in Backup)?\)$")
RUN_GAP = 120  # seconds: a "Saved card" line more than this after the one before it starts a new group


def _secs(at: str) -> float:
    try:
        return datetime.strptime(at[:19], "%Y-%m-%d %H:%M:%S").timestamp()
    except ValueError:
        return 0.0


def condense(rows: list[dict]) -> list[dict]:
    """Shows one Save cards run as one line. The log file keeps no run id, so a run is read from the entries themselves: rows that
    sit next to each other in one category (newest first), are the same show and level "info", each read "Saved card S01E02 (N places...)"
    and each come within RUN_GAP seconds of the one before. Two or more such rows become one: "Saved 10 cards (S02E01-S02E10)", at the
    time of the newest one, with every card's own line (and its verbose details) under it. Nothing else is touched and the file is
    never rewritten."""
    out: list[dict] = []
    run: list[dict] = []

    def flush():
        if len(run) < 2:
            out.extend(run)
        else:
            old = run[::-1]  # oldest first
            codes = [_SAVED_CARD.match(r["text"]).groups() for r in old]
            names = [c[0] for c in codes]
            same_season = len({c[1] for c in codes}) == 1
            nums = [int(c[2]) for c in codes]
            if same_season and nums == list(range(nums[0], nums[0] + len(nums))):
                what = f"{names[0]}\u2013{names[-1]}"
            elif len(names) <= 4:
                what = ", ".join(names)
            else:
                what = f"{names[0]}, {names[1]} and {len(names) - 2} more"
            detail = []
            for r in old:
                detail.append(f"{r['at']}  {r['text']}")
                detail.extend("    " + d for d in r.get("detail") or [])
            out.append({**run[0], "text": f"Saved {len(run)} cards ({what})", "detail": detail})
        run.clear()

    for r in rows:
        ok = r.get("level") == "info" and _SAVED_CARD.match(r.get("text", ""))
        if run and not (ok and r.get("show") == run[-1].get("show") and r.get("catkey") == run[-1].get("catkey")
                        and 0 <= _secs(run[-1]["at"]) - _secs(r["at"]) <= RUN_GAP):
            flush()
        if ok:
            run.append(r)
        else:
            out.append(r)
    flush()
    return out


def _log_rows(c: str, query: str, n: int, group: bool = True) -> list[dict]:
    """Up to n entries of one log category (or "all": every category together), newest first, each with its category's name.
    group=False (Export) keeps every entry on its own line; otherwise a Save cards run is condensed (see condense)."""
    from . import main as M
    names = {k: nm for k, nm, _a in log_cats()}
    if c == "all":
        # the newest n overall are within each category's newest n, so ask each for n and keep the newest n of them
        merged = [x for k in names if k != "all" for x in _log_rows(k, query, n, group)]
        merged.sort(key=lambda e: ((e["at"] + ":00")[:19] if len(e["at"]) == 16 else e["at"]), reverse=True)
        return merged[:n]
    if c == "auto":
        r = [{"at": e.get("at", ""), "level": "info", "text": activitylog.clean(e.get("text", "")), "show": f"{e.get('show', '')} {e.get('code', '')}".strip()}
             for e in M.read_json(M.dpath("auto", "log.json"), [])]
    else:
        rows = [{**{k: e.get(k, "") for k in ("at", "level", "text", "show")}, "detail": e.get("detail") or [], "cat": names[c], "catkey": c} for e in activitylog.read(c, query, n)]
        return condense(rows) if group else rows
    ql = query.strip().lower()
    return [{**e, "cat": names[c], "catkey": c} for e in r if not ql or ql in (e["text"] + " " + e["show"]).lower()][:n]


@router.get("/api/logs")
def api_logs(cat: str = "all", q: str = "", limit: int = 200):
    """Settings → Logs: {cats: [{key, name, about, count}], rows: [{at, level, text, show, cat}]} for one category, newest first.
    "all" is every other category together (each row says which one it came from); its count is the others' counts added up."""
    limit = max(1, min(limit, 500))
    keys = [k for k, _n, _a in log_cats()]
    if cat not in keys:
        raise HTTPException(404, "No such log.")
    ev = activitylog.counts(500)
    counts = {k: (ev[k] if k in ev else len(_log_rows(k, "", 500))) for k in keys if k != "all"}
    counts["all"] = sum(counts.values())
    return {"cats": [{"key": k, "name": n, "about": a, "count": counts[k]} for k, n, a in log_cats()], "rows": _log_rows(cat, q, limit), "verbose": activitylog.verbose()}


@router.get("/api/logs/export")
def api_logs_export(cat: str = "all"):
    """Settings → Logs → Export: everything kept for one tab (not just the 200 shown, and ignoring the search box) as a plain-text
    file, one entry per line, newest first. Secrets such as api_key= or token= are blanked in every category's text, here and in the list."""
    names = {k: n for k, n, _a in log_cats()}
    if cat not in names:
        raise HTTPException(404, "No such log.")
    rows = _log_rows(cat, "", 100000, group=False)
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    out = [f"CardForge log: {names[cat]}", f"Exported {now}. {len(rows)} {"entry" if len(rows) == 1 else "entries"}, newest first.", ""]
    for e in rows:
        parts = [e["at"].ljust(19) if e["at"] else "", (e["level"] or "info").upper().ljust(5)]
        if cat == "all":
            parts.append(f"[{e['cat']}]")
        if e.get("show"):
            parts.append(f"{e['show']}:")
        parts.append(" ".join(str(e["text"]).split()))  # one line each, however the text was written
        out.append(" ".join(p for p in parts if p))
        out.extend("    " + " ".join(str(d).split()) for d in e.get("detail") or [])  # Verbose logging's lines, under their entry
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")  # the page names the download itself, in the browser's local time
    fname = f"cardforge-log-{cat}-{stamp}.txt"
    return Response("\n".join(out) + "\n", media_type="text/plain; charset=utf-8",
                    headers={"Cache-Control": "no-store", "Content-Disposition": f'attachment; filename="{fname}"'})


@router.delete("/api/logs/{cat}")
def api_logs_clear(cat: str):
    from . import main as M
    if cat == "all":  # every category: the ones in the log file, Automatic cards' and Mediux's own histories
        return {"removed": sum(api_logs_clear(k)["removed"] for k, _n, _a in log_cats() if k != "all")}
    if cat in activitylog.CATS:
        return {"removed": activitylog.clear(cat)}
    if cat == "auto":
        n = len(M.read_json(M.dpath("auto", "log.json"), []))
        M.write_json(M.dpath("auto", "log.json"), [])
        return {"removed": n}
    raise HTTPException(404, "No such log.")


def _automated_shows():
    """[{sid, title}] of every show whose config has Auto Create on, A-Z. Titles come from the cached Sonarr list; if Sonarr
    doesn't answer, from the show's own file when it has one, else "Show <sid>". Never raises."""
    from . import main as M
    try:
        sdir = os.path.join(settings.DATA, "shows")
        sids = sorted(int(p[:-5]) for p in (os.listdir(sdir) if os.path.isdir(sdir) else []) if p.endswith(".json") and p[:-5].isdigit())
    except Exception:
        return []
    try:
        names = {s["id"]: s.get("title") or "" for s in M.all_series()}
    except Exception:
        names = {}
    out = []
    for sid in sids:
        try:
            cfg = M.show_cfg(sid)
        except Exception:
            continue
        if not isinstance(cfg, dict) or not cfg.get("auto"):
            continue
        t = names.get(sid) or (cfg.get("title") if isinstance(cfg.get("title"), str) else "") or f"Show {sid}"
        out.append({"sid": sid, "title": t})
    return sorted(out, key=lambda r: (r["title"].lower(), r["sid"]))


@router.get("/api/auto")
def api_auto():
    """Automatic cards: what's waiting (by show and episode), the recent log, the mode, the scope (continuing / manual / off) and the shows
    automated under it. `held` (continuing only) are the shows left out because their template needs a plugin that isn't running;
    `shows_error` says Sonarr's list couldn't be read (the answer is still 200: this runs on every Shows list load)."""
    from . import autocards as AC
    from . import main as M
    s = settings.load()
    sc = AC.scope()
    shows, held, err = [], [], False
    if sc == "continuing":
        try:
            shows, held = AC.continuing_shows()
        except Exception:
            err = True
    elif sc == "manual":
        shows = _automated_shows()
    return {"jobs": sorted(AC._auto_jobs().values(), key=lambda j: (j["show"], j["code"])),
            "log": M.read_json(M.dpath("auto", "log.json"), [])[:60],
            "mode": s.get("AUTO_MODE") or "ask", "scope": sc, "paused": sc == "off",
            "shows": [{"sid": r["sid"], "title": r["title"]} for r in shows],
            "held": [{"sid": r["sid"], "title": r["title"]} for r in held], "shows_error": err}


@router.put("/api/auto")
def api_auto_set(body: dict = Body(...)):
    from . import autocards as AC
    new = {}
    if body.get("mode") in ("ask", "save"):
        new["AUTO_MODE"] = body["mode"]
    before = AC.scope()
    if "scope" in body:
        if body["scope"] not in settings.AUTO_SCOPES:
            raise HTTPException(400, "Automation must be continuing, manual or off.")
        new["AUTO_SCOPE"] = body["scope"]
        new["AUTO_PAUSED"] = "1" if body["scope"] == "off" else ""  # an older image rolled back to still sees Off as paused
    if new:
        settings.save(new)
    after = AC.scope()
    if after != before and after != "off":
        threading.Thread(target=AC.auto_run, daemon=True).start()
    return api_auto()


@router.post("/api/auto/retry")
def api_auto_retry(body: dict = Body(...)):
    """Try a stopped episode again now (after a font is added, a title is fixed, an image is chosen…)."""
    from . import autocards as AC
    from . import main as M
    if AC.scope() == "off":
        raise HTTPException(409, "Automation is off")
    jobs = AC._auto_jobs()
    j = jobs.get(f"{body.get('sid')}:{body.get('code')}")
    if not j:
        raise HTTPException(404, "Not waiting")
    j.update(step="", note="", next=0, first=time.time())
    M.write_json(M.dpath("auto", "jobs.json"), jobs)
    threading.Thread(target=AC.auto_run, args=(j["sid"],), daemon=True).start()
    return {"ok": True}


@router.post("/api/auto/clear")
def api_auto_clear(body: dict = Body(...)):
    """Clear a show's automatic-card list. In "continuing" the show's own Auto Create flag is left alone and its start stamp
    (auto_scope_since) moves to now, so the list doesn't refill with episodes that aired before; otherwise it also switches Auto
    Create off for the show. Only the list entries go: no card or image file is touched (built-but-unsaved cards were never saved anywhere)."""
    from . import autocards as AC
    from . import main as M
    sid = int(body.get("sid") or 0)
    cfg = M.show_cfg(sid)
    continuing = AC.scope() == "continuing"
    if continuing:
        cfg["auto_scope_since"] = M._utc_now()
    else:
        cfg["auto"] = False
        cfg.pop("auto_since", None)
    M.save_show_cfg(sid, cfg)
    # wait for a pass that's running to finish, so it can't write the cleared entries back
    if not AC._AUTO_LOCK.acquire(timeout=300):
        raise HTTPException(503, "Automatic cards are busy; try again in a few minutes")
    try:
        jobs = AC._auto_jobs()
        gone = [jobs.pop(k) for k in [k for k, j in jobs.items() if j["sid"] == sid and j.get("step") != "saved"]]
        M.write_json(M.dpath("auto", "jobs.json"), jobs)
        if gone:
            AC._auto_log(gone[0], f"and {len(gone) - 1} more: cleared from Awaiting action" + ("" if continuing else "; Auto Create turned off") if len(gone) > 1
                        else "Cleared from Awaiting action" + ("" if continuing else "; Auto Create turned off"))
    finally:
        AC._AUTO_LOCK.release()
    if AC._AUTO_AGAIN:  # a pass asked for while this waited
        threading.Thread(target=AC.auto_run, args=(AC._AUTO_AGAIN.pop() or None,), daemon=True).start()
    return {"cleared": len(gone)}


@router.post("/api/auto/log/clear")
def api_auto_log_clear():
    """Empty the Recent activity list (log.json) only: Awaiting action, Auto Create and all files are left alone."""
    from . import autocards as AC
    from . import main as M
    if not AC._AUTO_LOCK.acquire(timeout=300):  # a running pass could write its log line back over the cleared list
        raise HTTPException(503, "Automatic cards are busy; try again in a few minutes")
    try:
        n = len(M.read_json(M.dpath("auto", "log.json"), []))
        M.write_json(M.dpath("auto", "log.json"), [])
    finally:
        AC._AUTO_LOCK.release()
    return {"cleared": n}


@router.put("/api/settings")
def put_settings(body: dict = Body(...)):
    # SETUP_DONE is the setup flag: only finishing setup sets it, never a settings save
    from . import main as M
    settings.save({k: v for k, v in body.items() if k != "SETUP_DONE" and not str(v).startswith("••••")})
    M._cache.clear()
    from . import posters
    posters._RADARR.clear()  # a new Radarr address or key is used straight away
    return {"ok": True}


@router.get("/api/networks")
def api_networks():
    from . import main as M
    return M.networks()


@router.put("/api/networks")
def api_networks_put(body: list = Body(...)):
    from . import main as M
    M.write_json(M.dpath("networks.json"), body)
    return {"ok": True}
