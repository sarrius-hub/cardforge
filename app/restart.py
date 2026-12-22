"""Settings → Plugins (and the Restart CardForge button): CardForge ends its own process so Docker's restart policy starts it again.

How it works, because it has to match how the container is started: the Dockerfile runs `uvicorn` as the container's main
process (PID 1, one process, no --reload, no --workers). When that process exits, the container stops, and a restart policy
of `always` or `unless-stopped` (a compose file with `restart: unless-stopped`) starts it again with the same settings
and data. A plain `docker run` without `--restart` would just stay stopped: CardForge cannot see the policy from inside the
container, so the button's help text says so.

The process is only ended when the Dockerfile says it runs in Docker (ENV CARDFORGE_IN_DOCKER=1). Anywhere else (a run on a
PC, a test) the button answers with a plain message instead of leaving a dead app. Nothing here can be switched off or on by
a request: only the person who starts CardForge sets that variable.
"""
from __future__ import annotations

import os
import secrets
import threading

from fastapi import APIRouter, Body, HTTPException

from . import activitylog

router = APIRouter()

BOOT = secrets.token_hex(6)  # changes every time the process starts: the page uses it to know the new copy has come back
DELAY = 1.0                  # seconds between the answer and the exit, so the answer reaches the page first
_exit = os._exit             # the only way the process ends; tests replace it
_pending = {"on": False}

NOT_DOCKER = "CardForge can only restart itself when it runs in Docker with a restart policy. Restart it yourself."


def in_docker() -> bool:
    return os.environ.get("CARDFORGE_IN_DOCKER", "").strip() == "1"


def busy() -> list[str]:
    """What is running now that a restart would cut off, in plain words (empty = nothing the server knows of).
    A save that only the browser is waiting on is not known here."""
    from . import autocards, main as M, posters
    from . import pulljob
    out = []
    if pulljob.running():
        out.append("an image download or card save")
    if M._SAVING["n"]:
        out.append("a card save")
    if M._SAVING["tidy"]:
        out.append("clearing saved images from storage")
    if M._SCAN.get("running"):
        out.append("a Sonarr scan")
    if posters._BULK.get("running"):
        out.append("building poster thumbnails")
    if autocards._AUTO_LOCK.locked():
        out.append("an Automatic cards pass")
    return out


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def schedule(delay: float | None = None) -> None:
    """Ends the process in a moment (a short timer thread). Once asked, asking again changes nothing."""
    if _pending["on"]:
        return
    _pending["on"] = True

    def go():
        try:
            print("CardForge: restarting because Restart CardForge was pressed in Settings.", flush=True)
        except Exception:
            pass
        _exit(0)
    t = threading.Timer(DELAY if delay is None else delay, go)
    t.daemon = True
    t.start()


@router.get("/api/restart")
def api_restart_status():
    """Can the button work here, and is anything running that it would cut off. `boot` names this run of the process."""
    return {"available": in_docker(), "why": "" if in_docker() else NOT_DOCKER, "busy": busy(), "boot": BOOT}


@router.post("/api/restart")
def api_restart(body: dict = Body(default={})):
    """Answers {ok: true, boot} and ends the process about a second later. body {force: true} restarts although a save, scan or
    similar is running (refused with 409 otherwise). The X-CardForge header and the login are checked by main.py's middleware,
    as for every other change under /api."""
    if not in_docker():
        raise HTTPException(400, NOT_DOCKER)
    now = busy()
    if now and body.get("force") is not True:
        raise HTTPException(409, f"CardForge is busy with {_join(now)}. Restarting now would cut it off. Wait for it to finish, or restart anyway.")
    activitylog.add("activity", "CardForge was restarted from Settings." + (f" ({_join(now)} was running.)" if now else ""))
    schedule()
    return {"ok": True, "boot": BOOT}
