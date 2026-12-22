"""First-run setup: whether it has been done, and the setup code that guards it until it is.

A new install has no login yet, and its settings page can write to the user's media folders, so while setup is open
every /api call (except the few below) needs the **setup code**: a random code printed in the container's log at every
start (or the SETUP_CODE environment variable, for people who'd rather pick one). The setup page sends it as the
X-Setup-Code header. This is the same idea as Aura's setup code (its setup_guard.go).

**An update never sends anyone back through setup.** Setup is asked for only when nothing has ever been set up: no "done" mark,
no Sonarr, no shows or templates in the data folder, and a readable settings file. The "done" mark lives in settings.json in
the data folder, which updates keep (that folder is a volume), so the next version finds it and carries on. Anything a later
version adds gets a default and appears in Settings; it is never a reason to ask for setup again.
"""
from __future__ import annotations

import hmac
import os
import re
import secrets
import threading
import time

import httpx
from fastapi import APIRouter, Body, HTTPException, Request, Response

from . import auth, settings

router = APIRouter()

HEADER = "x-setup-code"
# reachable without the code while setup is open (the page itself and everything that isn't /api is always served)
PUBLIC = ("/api/health", "/api/setup/status", "/api/setup/verify")

_code = {"value": ""}
_fails: dict = {}  # client -> [times of wrong codes]
_LOCK = threading.Lock()


_skipped = {"why": ""}


def is_complete() -> bool:
    return _skipped["why"] != "" or str(settings.load().get("SETUP_DONE") or "") == "1"


def _already_configured() -> bool:
    v = settings.load()
    return bool(v.get("SONARR_URL") and v.get("SONARR_API_KEY"))


def _has_user_data() -> bool:
    """Shows, templates or poster templates already in the data folder: someone has been using this install."""
    for sub in ("shows", "recipes", "postertemplates"):
        d = os.path.join(settings.DATA, sub)
        try:
            if any(n.endswith(".json") and not (sub == "recipes" and n == "Default.json") for n in os.listdir(d)):
                return True
        except OSError:
            pass
    return False


def data_persisted() -> bool | None:
    """Whether the data folder is a mounted volume (so an update keeps it). None when that can't be told (not Linux)."""
    try:
        with open("/proc/self/mountinfo", encoding="utf-8") as f:
            want = os.path.realpath(settings.DATA)
            for line in f:
                parts = line.split()
                if len(parts) > 4 and parts[4].replace("\\040", " ") == want:
                    return True
        return False
    except OSError:
        return None


def init() -> None:
    """At start: leave setup alone for an install that is already set up or in use, else make the setup code and print it."""
    if str(settings.load().get("SETUP_DONE") or "") == "1":
        return
    if settings.problem():  # a damaged settings file: never start over on top of it (that would overwrite what's left)
        _skipped["why"] = "settings"
        print("CardForge: WARNING: " + settings.problem() + " Setup is not being offered, so nothing is overwritten.", flush=True)
        return
    if _already_configured() or _has_user_data():
        try:
            settings.save({"SETUP_DONE": "1"})
        except Exception as ex:  # start-up must never fail over this; setup stays skipped for this run
            _skipped["why"] = "unsaved"
            print(f"CardForge: couldn't save the setup-done mark ({type(ex).__name__}); setup is skipped for now.", flush=True)
            return
        print("CardForge: this install is already set up, so first-run setup is skipped.", flush=True)
        return
    if data_persisted() is False:
        print("CardForge: WARNING: the data folder isn't a mounted volume, so settings and templates are lost when the container is updated. Mount a folder or volume at " + settings.DATA + ".", flush=True)
    _code["value"] = (os.environ.get("SETUP_CODE") or "").strip() or "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(8))
    print("=" * 60, flush=True)
    print(f"CardForge setup code: {_code['value']}", flush=True)
    print("Open CardForge in your browser and enter this code to set it up.", flush=True)
    print("=" * 60, flush=True)


def code_ok(given: str | None) -> bool:
    return bool(_code["value"]) and hmac.compare_digest((given or "").encode(), _code["value"].encode())


def blocked(path: str, headers) -> bool:
    """True when this request must be refused: setup is open, it's an /api call that isn't public, and it has no valid code."""
    return path.startswith("/api/") and path not in PUBLIC and not is_complete() and not code_ok(headers.get(HEADER))


def _too_many(client: str) -> bool:
    now = time.time()
    with _LOCK:
        recent = [t for t in _fails.get(client, []) if now - t < 60]
        _fails[client] = recent
        return len(recent) >= 10


@router.get("/api/health")
def api_health():
    """For the container's health check: answers whenever the app is up, set up or not."""
    return {"ok": True}


@router.get("/api/setup/status")
def api_setup_status(request: Request):
    complete = is_complete()
    return {"complete": complete, "needs_code": not complete, "code_ok": (not complete) and code_ok(request.headers.get(HEADER)),
            "version": os.environ.get("APP_VERSION", "dev"), "data_persisted": data_persisted(), "settings_problem": settings.problem()}


@router.post("/api/setup/verify")
def api_setup_verify(request: Request, body: dict = Body(...)):
    if is_complete():
        return {"ok": True}
    client = request.client.host if request.client else "?"
    if _too_many(client):
        raise HTTPException(429, "Too many wrong codes. Wait a minute and try again.")
    if not code_ok(str(body.get("code") or "").strip()):
        with _LOCK:
            _fails.setdefault(client, []).append(time.time())
        time.sleep(0.5)  # slows guessing
        raise HTTPException(403, "That isn't the setup code. It's printed in CardForge's log when it starts.")
    return {"ok": True}


@router.post("/api/setup/finalize")
def api_setup_finalize(request: Request, response: Response):
    """Ends setup once what's required is in place: Sonarr, and a TV Shows folder CardForge can see. (The setup page has already
    saved the answers, with the same calls the Settings tabs use.) Starts the first Sonarr scan. Once setup is done it does nothing."""
    if is_complete():
        return {"ok": True}  # already finished: no new scan, nothing changed
    v = settings.load()
    problems = []
    if not (v.get("SONARR_URL") and v.get("SONARR_API_KEY")):
        problems.append("Sonarr's address and API key")
    tv = settings.tv_dir()
    if not (tv and os.path.isdir(tv)):
        problems.append("a TV Shows folder CardForge can see")
    if problems:
        raise HTTPException(400, "Setup still needs " + " and ".join(problems) + ".")
    settings.save({"SETUP_DONE": "1"})
    _code["value"] = ""
    if auth.enabled():  # a password chosen during setup: this browser is already logged in
        auth.attach(response, request)
    from . import main
    threading.Thread(target=lambda: main.scan_all("manual"), daemon=True, name="first-scan").start()
    return {"ok": True}


# ---------------------------------------------------------------- connection tests (the setup page's "Test" buttons)
# Each takes the values typed on the page (nothing is saved) and answers {ok, message, ...}; a problem is a sentence, not a stack trace.
def _base(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    if not re.match(r"^https?://[^\s/]+", url):
        raise ValueError("Enter the address with http:// or https://, for example http://your-server:8989")
    return url


def _real(value, url: str, url_setting: str, secret_setting: str) -> str:
    """A value typed on the setup page; the "••••1234" placeholder for a key that's already saved means the saved key, but only at
    the address it was saved with (ValueError otherwise: see mediaserver.saved_secret)."""
    from . import mediaserver
    return mediaserver.saved_secret(value, url, url_setting, secret_setting)


def _arr_test(name: str, body: dict) -> dict:
    try:
        base = _base(body.get("url"))
    except ValueError as ex:
        return {"ok": False, "message": str(ex)}
    try:
        key = _real(body.get("key"), body.get("url"), f"{name.upper()}_URL", f"{name.upper()}_API_KEY")
    except ValueError as ex:
        return {"ok": False, "message": str(ex)}
    if not key:
        return {"ok": False, "message": f"Enter {name}'s API key (Settings → General in {name})."}
    try:
        r = httpx.get(base + "/api/v3/system/status", headers={"X-Api-Key": key}, timeout=10, follow_redirects=True)
        if r.status_code == 401:
            return {"ok": False, "message": f"{name} refused the API key. Copy it again from {name} → Settings → General."}
        r.raise_for_status()
        info = r.json()
        if not isinstance(info, dict) or "version" not in info:
            return {"ok": False, "message": f"That address answered, but it doesn't look like {name}. Check the address and port."}
        folders = []
        try:  # its media folders, to suggest the folder as it sees it
            rf = httpx.get(base + "/api/v3/rootfolder", headers={"X-Api-Key": key}, timeout=10, follow_redirects=True)
            folders = [x.get("path") for x in rf.json() if x.get("path")] if rf.status_code == 200 else []
        except (httpx.HTTPError, ValueError):
            pass
        return {"ok": True, "message": f"Connected to {name} {info.get('version')}.", "version": info.get("version"), "root_folders": folders}
    except httpx.ConnectError:
        return {"ok": False, "message": f"Couldn't reach {name} at {base}. Check the address and port, and that {name} is running (from inside Docker, localhost is the container: use the machine's address)."}
    except httpx.TimeoutException:
        return {"ok": False, "message": f"{name} didn't answer in time at {base}."}
    except (httpx.HTTPError, ValueError) as ex:
        return {"ok": False, "message": f"{name} answered with a problem: {ex}"}


@router.post("/api/setup/test/sonarr")
def api_test_sonarr(body: dict = Body(...)):
    return _arr_test("Sonarr", body)


@router.post("/api/setup/test/radarr")
def api_test_radarr(body: dict = Body(...)):
    return _arr_test("Radarr", body)


@router.post("/api/setup/test/plex")
def api_test_plex(body: dict = Body(...)):
    try:
        base = _base(body.get("url"))
    except ValueError as ex:
        return {"ok": False, "message": str(ex)}
    try:
        token = _real(body.get("token"), body.get("url"), "PLEX_URL", "PLEX_TOKEN")
    except ValueError as ex:
        return {"ok": False, "message": str(ex)}
    if not token:
        return {"ok": False, "message": "Enter your Plex token."}
    try:
        r = httpx.get(base + "/library/sections", headers={"X-Plex-Token": token, "Accept": "application/json"}, timeout=10, follow_redirects=True)
        if r.status_code in (401, 403):
            return {"ok": False, "message": "Plex refused the token. Copy it again (see Plex's help: “Finding an authentication token”)."}
        r.raise_for_status()
        sections = (r.json().get("MediaContainer") or {}).get("Directory") or []
        shows = [x.get("title") for x in sections if x.get("type") == "show"]
        return {"ok": True, "message": f"Connected to Plex: {len(sections)} libraries" + (f", TV: {', '.join(shows)}." if shows else " (none are TV libraries)."), "tv_libraries": shows}
    except httpx.ConnectError:
        return {"ok": False, "message": f"Couldn't reach Plex at {base}. Check the address (port 32400) and that Plex is running."}
    except httpx.TimeoutException:
        return {"ok": False, "message": f"Plex didn't answer in time at {base}."}
    except (httpx.HTTPError, ValueError) as ex:
        return {"ok": False, "message": f"Plex answered with a problem: {ex}"}


@router.post("/api/setup/test/media")
def api_test_media(body: dict = Body(...)):
    """The media server step (Plex, Jellyfin or Emby): {kind, url, key} as typed; a "••••1234" key means the saved one.
    -> {ok, message, name, version, libraries: {tv, movies}} (see mediaserver.check)."""
    from . import mediaserver
    kind = str(body.get("kind") or "plex").lower()
    url = str(body.get("url") or "")
    try:
        key = mediaserver.real_key(kind, body.get("key"), url)
    except ValueError as ex:
        return {"ok": False, "message": str(ex)}
    return mediaserver.check(kind, url, key)


@router.post("/api/setup/test/tmdb")
def api_test_tmdb(body: dict = Body(...)):
    key = str(body.get("key") or "").strip()  # TMDB has one fixed address, so its saved key can't be sent anywhere else
    if key.startswith("••••"):
        key = str(settings.load().get("TMDB_KEY") or "")
    if not key:
        return {"ok": False, "message": "Enter your TMDB API key or read access token (themoviedb.org → Settings → API)."}
    try:
        if len(key) > 40:  # the v4 read access token
            r = httpx.get("https://api.themoviedb.org/3/configuration", headers={"Authorization": f"Bearer {key}"}, timeout=10)
        else:
            r = httpx.get("https://api.themoviedb.org/3/configuration", params={"api_key": key}, timeout=10)
        if r.status_code == 401:
            return {"ok": False, "message": "TMDB refused that key. Use the API key or the read access token from your TMDB account."}
        r.raise_for_status()
        return {"ok": True, "message": "TMDB accepted the key."}
    except httpx.TimeoutException:
        return {"ok": False, "message": "TMDB didn't answer in time."}
    except httpx.HTTPError as ex:
        return {"ok": False, "message": f"Couldn't reach TMDB: {ex}"}


@router.post("/api/setup/test/folder")
def api_test_folder(body: dict = Body(...)):
    """A folder as CardForge sees it (inside the container): is it there, can CardForge write to it, what's in it."""
    path = str(body.get("path") or "").strip()
    if not path:
        return {"ok": False, "message": "Choose a folder."}
    if not path.startswith("/"):
        return {"ok": False, "message": "Enter the folder as CardForge sees it, starting with / (for example /tv). Choose… lists what is mounted."}
    path = os.path.normpath(path)
    if not os.path.isdir(path):
        return {"ok": False, "message": f"CardForge can't see “{path}”. In Docker, a folder has to be mounted into the container first."}
    try:
        n = len(os.listdir(path))
    except OSError:
        n = 0
    writable = os.access(path, os.W_OK)
    return {"ok": writable or body.get("readonly_ok", False), "writable": writable, "items": n,
            "message": (f"Found it: {n} items." if writable else "Found it, but CardForge can't write to it. Check the folder's permissions.")}
