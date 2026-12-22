"""Push notifications and the Sonarr webhook: the /api/push... and /api/hooks/sonarr endpoints (moved out of main.py)."""
from __future__ import annotations

import os
import threading

from fastapi import APIRouter, Body, HTTPException, Request

from . import activitylog, push

router = APIRouter()


@router.get("/api/push")
def api_push_info():
    """What the Notifications panel needs: the key a phone subscribes with, the signed-up devices, and the
    webhook path (with its secret) for Sonarr; the page puts the NAS's address in front."""
    return {"key": push.public_key(), "devices": [{k: d[k] for k in ("id", "name", "added")} for d in push.devices()],
            "hook_path": f"/api/hooks/sonarr?key={push.hook_secret()}",
            "radarr_hook_path": f"/api/hooks/radarr?key={push.hook_secret()}"}


@router.post("/api/push/subscribe")
def api_push_subscribe(request: Request, body: dict = Body(...)):
    try:
        d = push.subscribe(body.get("subscription") or {}, body.get("name") or "", request.headers.get("origin") or "")
    except ValueError as ex:
        raise HTTPException(400, str(ex))
    return {"id": d["id"]}


@router.post("/api/push/unsubscribe")
def api_push_unsubscribe(body: dict = Body(...)):
    return {"removed": push.remove(device_id=body.get("id") or "", endpoint=body.get("endpoint") or "")}


@router.post("/api/push/test")
def api_push_test(body: dict = Body(default={})):
    from . import main as M
    r = push.send("CardForge", "Test notification: notifications are enabled on this device.", "/#/settings/notifications", "test", only=body.get("id") or "")
    if not r["sent"] and r["errors"]:
        raise HTTPException(M.UPSTREAM, "; ".join(r["errors"]))
    return r


@router.post("/api/hooks/sonarr")
def api_sonarr_hook(key: str = "", body: dict = Body(default={})):
    """Sonarr → Settings → Connect → Webhook (On Import). Re-checks the show that just got an episode, so
    Ready for cards (and automatic cards) know straight away. Sonarr's Test button sends a test notification."""
    from . import main as M
    if not M.secrets_equal(key, push.hook_secret()):
        raise HTTPException(403, "Wrong key")
    event = body.get("eventType") or ""
    if event == "Test":
        r = push.send("CardForge", "Sonarr is connected. CardForge will be notified of new downloads.", "/#/settings/connections", "test")
        return {"ok": True, "notified": r["sent"]}
    sid = (body.get("series") or {}).get("id")
    if not isinstance(sid, int):
        return {"ok": True, "ignored": event or "no show"}
    M._SONARR.clear()  # Sonarr's answers about this show have just changed
    def more():  # Verbose logging: what Sonarr sent about the show and its episodes
        eps = [e for e in (body.get("episodes") or []) if isinstance(e, dict) and isinstance(e.get("seasonNumber"), int) and isinstance(e.get("episodeNumber"), int)]
        codes = [f"S{e['seasonNumber']:02d}E{e['episodeNumber']:02d}" for e in eps]
        rel = str((body.get("episodeFile") or {}).get("relativePath") or "")
        return [f"Event: {event or 'unknown'}", f"Show id in Sonarr: {sid}"] + ([f"Episodes: {', '.join(codes[:30])}"] if codes else []) + ([f"File: {os.path.basename(rel)}"] if rel else [])
    activitylog.add("activity", f"Sonarr told CardForge: {event or 'an event'}", "info", str((body.get("series") or {}).get("title") or ""), more)
    threading.Thread(target=_hook_recheck, args=(sid,), daemon=True).start()  # don't keep Sonarr waiting
    return {"ok": True, "show": sid, "event": event}


@router.post("/api/hooks/radarr")
def api_radarr_hook(key: str = "", body: dict = Body(default={})):
    """Radarr → Settings → Connect → Webhook (On Import / On Upgrade). Drops CardForge's remembered answers from Radarr so
    the Posters lists show the movie straight away, and writes a line to the activity log. It makes no poster and sends
    nothing anywhere. Radarr's Test button sends a test notification. Uses the same key as the Sonarr webhook."""
    from . import main as M
    from . import posters
    if not M.secrets_equal(key, push.hook_secret()):
        raise HTTPException(403, "Wrong key")
    event = body.get("eventType") or ""
    if event == "Test":
        r = push.send("CardForge", "Radarr is connected. CardForge will be told about new movies.", "/#/settings/connections", "test")
        return {"ok": True, "notified": r["sent"]}
    movie = body.get("movie") if isinstance(body.get("movie"), dict) else {}
    tmdb = movie.get("tmdbId")
    if not isinstance(tmdb, int):
        return {"ok": True, "ignored": event or "no movie"}
    with posters._RADARR_LOCK:
        posters._RADARR.clear()  # Radarr's answers about its movies have just changed
    def more():  # Verbose logging: what Radarr sent
        return [f"Event: {event or 'unknown'}", f"TMDB id: {tmdb}"] + ([f"Year: {movie['year']}"] if movie.get("year") else [])
    activitylog.add("activity", f"Radarr told CardForge: {event or 'an event'}", "info", str(movie.get("title") or ""), more)
    return {"ok": True, "movie": tmdb, "event": event}


def _hook_recheck(sid: int):
    """After a Sonarr import: the show's counts and Ready for cards are brought up to date straight away (automatic
    cards also make its new cards; for other shows only the counts are updated)."""
    from . import autocards as AC
    from . import main as M
    try:
        if AC.automated(sid, M.show_cfg(sid)):
            AC.auto_run(sid)
        else:
            M.progress_one(sid, save=True)
        from . import autoposters
        autoposters.run(sid)
    except Exception as ex:
        print(f"CardForge: re-checking show {sid} after Sonarr's webhook failed: {ex}", flush=True)
