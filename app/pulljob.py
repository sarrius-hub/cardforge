"""Download images and Save cards as a job on the server (not in the page), so it keeps going when the page is hidden or closed
(a phone's browser stops a page's code as soon as another app is in front).

One job at a time (kind "pull" or "save"). It works through its episodes one after another, each with the same call the page
used to make itself (`api_autofill`, or the season save with one code), so what is picked or written for an episode is unchanged.
A save job also asks the media server to refresh at its end, as the page did. The page starts it, shows its progress by asking
`state()` and, when it is opened again, picks it up where it is. A finished job stays until the page has shown its
result and dismissed it (`dismiss`). Nothing here writes anything but what `api_autofill` already writes."""
from __future__ import annotations

import threading
import time
import uuid

_LOCK = threading.Lock()
_JOB: dict | None = None  # the current or last job


def running() -> bool:
    with _LOCK:
        return bool(_JOB and _JOB["running"])


def start(kind: str, items: list[dict], label: str, local_first: bool = True, refresh: bool = True) -> dict:
    """Start a job. items = [{"sid", "sn", "code"}] (a save also takes "places" and "expect"). Raises RuntimeError with a plain
    message if one is already going."""
    global _JOB
    with _LOCK:
        if _JOB and _JOB["running"]:
            raise RuntimeError("Another download or save is already running. Wait for that to finish, or stop it first.")
        _JOB = {"id": uuid.uuid4().hex[:8], "kind": kind, "label": label, "local_first": bool(local_first), "refresh": bool(refresh),
                "items": list(items), "total": len(items), "done": [], "results": [], "plex": [], "current": None,
                "running": True, "stop": False, "stopped": False, "started": time.time()}
        job = _JOB
    threading.Thread(target=_run, args=(job,), daemon=True, name="pull-images" if kind == "pull" else "save-cards").start()
    return state()


def _one(job: dict, it: dict):
    from . import showroutes
    if job["kind"] == "pull":
        r = showroutes.api_autofill(it["sid"], it["sn"], {"codes": [it["code"]], "local_first": job["local_first"]})
        return (r.get("report") or [""])[0]
    body = {"codes": [it["code"]], "refresh_plex": False}
    if it.get("places"):
        body["places"] = it["places"]
    if "expect" in it:  # what the card file looked like when it was previewed ({} = nothing known, as the page sent it)
        body["expect"] = {it["code"]: it["expect"]}
    with showroutes.saving():
        return showroutes._api_save_season(it["sid"], it["sn"], body)


def _run(job: dict) -> None:
    saved = {}  # (show, season) -> the codes whose card was written to TV Shows (the media server only reads that)
    for it in job["items"]:
        with _LOCK:
            if job["stop"]:
                job["stopped"] = True
                break
            job["current"] = it["code"]
        try:
            res = _one(job, it)
        except Exception as e:  # one episode failing never stops the rest
            msg = str(getattr(e, "detail", None) or e)
            res = f"{it['code']}: {msg}" if job["kind"] == "pull" else {"error": f"{it['code']}: {msg}"}
        if job["kind"] == "save" and any(x.get("places", 0) > 0 for x in res.get("saved", [])) and (not it.get("places") or "tv" in it["places"]):
            saved.setdefault((it["sid"], it["sn"]), []).append(it["code"])
        with _LOCK:
            job["results"].append(res)
            job["done"].append([it["sid"], it["sn"], it["code"]])
    with _LOCK:
        job["current"] = None  # every episode is done: the media server refresh below is not an episode (the page would say "21 of 20")
    if job["kind"] == "save" and job["refresh"] and saved:
        from . import main as M
        for (sid, sn), codes in saved.items():
            try:
                job["plex"].append(M.plex_refresh(sid, sn, codes))  # one refresh per season; the codes only name the episodes in the log and for the "Use new cards in Plex" switch
            except Exception:
                pass
    with _LOCK:
        job["current"] = None
        job["running"] = False


def stop() -> dict:
    with _LOCK:
        if _JOB and _JOB["running"]:
            _JOB["stop"] = True
    return state()


def dismiss(job_id: str) -> None:
    """The page has shown a finished job's result: forget it."""
    global _JOB
    with _LOCK:
        if _JOB and _JOB["id"] == job_id and not _JOB["running"]:
            _JOB = None


def state(since: int = 0) -> dict:
    """What the page needs: progress, the episodes finished from `since` on (so it can refresh their tiles), and, once the
    job has ended, every result line."""
    with _LOCK:
        j = _JOB
        if not j:
            return {"job": None}
        out = {"id": j["id"], "kind": j["kind"], "sids": sorted({i["sid"] for i in j["items"]}), "label": j["label"], "total": j["total"], "count": len(j["done"]),
               "current": j["current"], "running": j["running"], "stopping": j["stop"] and j["running"],
               "stopped": j["stopped"], "done": j["done"][since:], "seasons": sorted({i["sn"] for i in j["items"]})}
        if not j["running"]:
            out["results"] = list(j["results"])
            out["plex"] = list(j["plex"])
        return {"job": out}
