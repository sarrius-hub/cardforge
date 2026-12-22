"""The show list, the folder lists and the progress counts: /api/series, /api/progress..., Sonarr and TV Shows folders (moved out of main.py)."""
from __future__ import annotations

import os
import re

from fastapi import APIRouter, HTTPException

from . import settings, sources

router = APIRouter()


def _plain(name: str) -> str:
    """A show or folder name boiled down for comparing: no year, no leading 'the', letters and digits only."""
    name = re.sub(r"\(\d{4}\)|\[[^\]]*\]|\{[^}]*\}", "", name or "").strip().lstrip("-").strip()
    return re.sub(r"[^a-z0-9]", "", re.sub(r"^the\s+", "", name.lower()).replace("&", "and"))


@router.get("/api/sonarr-folders")
def api_sonarr_folders():
    """Sonarr's root folders (its TV library), each with free space, where CardForge reaches it and whether it's connected."""
    from . import main as M
    s = settings.load()
    if not s["SONARR_URL"] or not s["SONARR_API_KEY"]:
        return {"sonarr": False, "folders": []}
    norm = lambda p: (p or "").replace("\\", "/").rstrip("/").lower()
    shows = M._sonarr_get("/series")
    out = []
    for f in M._sonarr_get("/rootfolder"):
        win = f.get("path") or ""
        # connected when CardForge finds this folder's shows (checks up to 20 of them, as for Radarr's movies)
        under = [x["path"] for x in shows if x.get("path") and norm(x["path"]).startswith(norm(win) + "/")][:20]
        found = any(os.path.isdir(os.path.join(settings.TV, re.split(r"[\\/]", p.rstrip("\\/"))[-1])) for p in under)
        local = settings.TV if found else None
        if not under:  # no shows in it yet: only the Sonarr path in Settings → Folders can say where it is
            mapped = settings.map_path(win)
            local = mapped if mapped != win.replace("\\", "/") and os.path.isdir(mapped) else None
        out.append({"path": win, "free": f.get("freeSpace"), "local": local, "ok": bool(local), "shows": len(under)})
    return {"sonarr": True, "folders": out}


@router.get("/api/tv-folders/unmatched")
def tv_unmatched():
    """Sonarr shows (with files) whose folder isn't in TV Shows, each with the closest unclaimed folder as a
    suggestion. Nothing is matched here: each one is confirmed by hand."""
    from . import main as M
    import difflib
    if not os.path.isdir(settings.TV):
        raise HTTPException(400, "TV Shows folder isn't connected")
    dirs = sorted(d for d in os.listdir(settings.TV) if os.path.isdir(os.path.join(settings.TV, d)) and not d.startswith((".", "@", "#")))
    have, shows = set(dirs), [s for s in M.all_series() if any(s["season_files"].values())]
    current = {s["id"]: M.tv_folder(s["id"]) for s in shows}
    free = [d for d in dirs if d not in set(current.values())]
    out = []
    for s in shows:
        if current[s["id"]] in have:
            continue
        want = {_plain(s["title"]), _plain(M.sonarr_dir(s["id"]))} - {""}
        scored = sorted(((max(difflib.SequenceMatcher(None, w, _plain(d)).ratio() for w in want), d) for d in free), reverse=True) if want else []
        best = scored[0] if scored and scored[0][0] >= 0.6 else None
        out.append({"sid": s["id"], "title": s["title"], "year": s["year"], "sonarr_folder": M.sonarr_dir(s["id"]),
                    "suggestion": best[1] if best else None, "exact": bool(best and best[0] == 1.0)})
    return {"shows": out, "folders": free, "matched": len(shows) - len(out), "total": len(shows)}


@router.get("/api/series")
def api_series(q: str = "", refresh: bool = False):
    from . import main as M
    from . import posters
    s = M.all_series(refresh)
    if q:
        n = sources.norm(q)
        s = [x for x in s if n in sources.norm(x["title"])]
    marks = posters._marks()
    return [dict(x, thumb=posters.tv_thumb_url(x["id"], x.get("poster")),  # thumb: its kept poster thumbnail
                 poster_set=posters.set_state(f"tv-{x['id']}", x.get("seasons") or [], marks)) for x in s]  # poster set: parts ticked


_ARR_STATUS: dict = {"at": 0.0, "value": None}


def _arr_ping(name: str, url: str, key: str) -> dict:
    """One short look at Sonarr or Radarr: {configured, ok, message}. Never raises; 5 seconds at most."""
    if not url or not key:
        return {"configured": False, "ok": True, "message": ""}
    from . import webclient
    try:
        r = webclient.client(name.lower()).get(url.rstrip("/") + "/api/v3/system/status", headers={"X-Api-Key": key}, timeout=5)
        if r.status_code in (401, 403):
            return {"configured": True, "ok": False, "message": f"{name} refused the API key. Check it in Settings → Connections."}
        r.raise_for_status()
        return {"configured": True, "ok": True, "message": ""}
    except Exception:
        return {"configured": True, "ok": False, "message": f"CardForge can't reach {name}. Check that {name} is running and its address in Settings → Connections is right."}


@router.get("/api/arr-status")
def api_arr_status():
    """Whether Sonarr and Radarr answer right now (only the ones set up), for the message on the Shows and Posters pages.
    Remembered 15 seconds; never fails, so a page can ask it without waiting on the very service that is down."""
    import time
    from concurrent.futures import ThreadPoolExecutor
    now = time.time()
    if _ARR_STATUS["value"] is not None and now - _ARR_STATUS["at"] < 15:
        return _ARR_STATUS["value"]
    s = settings.load()
    with ThreadPoolExecutor(2) as ex:
        a = ex.submit(_arr_ping, "Sonarr", s.get("SONARR_URL"), s.get("SONARR_API_KEY"))
        b = ex.submit(_arr_ping, "Radarr", s.get("RADARR_URL"), s.get("RADARR_API_KEY"))
        out = {"sonarr": a.result(), "radarr": b.result()}
    _ARR_STATUS.update(at=now, value=out)
    return out


@router.get("/api/zfolders")
def api_zfolders():
    from . import main as M
    return M.z_folders()


@router.get("/api/tvfolders")
def api_tvfolders():
    """Every show folder in TV Shows, for picking a show's folder by hand."""
    if not os.path.isdir(settings.TV):
        return []
    return sorted((d for d in os.listdir(settings.TV)
                   if os.path.isdir(os.path.join(settings.TV, d)) and not d.startswith((".", "@", "#"))), key=str.lower)


@router.get("/api/progress")
def api_progress(id: int | None = None):
    """Every show's counts; with ?id=, only that show (the show page needs one entry, not the whole list)."""
    from . import main as M
    from . import posters
    rows = M.read_json(M.dpath("progress.json"), {}).values()
    if id is not None:
        rows = [p for p in rows if p.get("id") == id]
    def thumb(p):  # its kept poster thumbnail; finding the show's Backup folder can ask Sonarr, which must not stop the list
        try:
            return posters.tv_thumb_url(p["id"], p.get("poster"))
        except HTTPException:
            return p.get("poster") if (p.get("poster") or "").startswith("https://") else f"/api/poster-thumb/tv-{p['id']}?v=0"
    return [dict(p, thumb=thumb(p)) for p in rows]


@router.post("/api/progress/refresh")
def api_progress_refresh():
    from . import main as M
    return M.scan_all("manual")


@router.get("/api/progress/scan")
def api_progress_scan():
    """The scan running now, if any: {running, by, done, total, show}."""
    from . import main as M
    return dict(M._SCAN)
