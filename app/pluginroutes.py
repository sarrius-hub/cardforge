"""The plugin endpoints: the list, the on/off switch and each plugin's front-end files (see plugins.py)."""
from __future__ import annotations

import mimetypes

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from . import auth, csrf, plugininstall, plugins, pluginsafety, setup

router = APIRouter()


@router.get("/api/plugins")
def api_plugins():
    return plugins.info()


@router.get("/api/plugins/sources")
def api_plugin_sources():
    """The image sources of the plugins that are on: what the show page needs for its picture list, tags and paste-a-link panel."""
    return plugins.panel()


def _own_page_only(request: Request) -> None:
    """Refuses a request that a web page on another site could have sent (the shared check, csrf.py). The middleware in main.py
    already does this for every change under /api; this stays on the plugin routes so they are safe when called without it."""
    why = csrf.problem(request.headers)
    if why:
        raise HTTPException(403, why)


NO_PASSWORD = "Adding or switching on a plugin needs a password. Set one in Settings → Access, then log in."
LOG_IN_FIRST = "Log in first."


def _real_login(request: Request, wizard_ok: bool = False) -> None:
    """For what can bring plugin code to life (add, switch on, trust, safe mode off): a plugin is Python code with CardForge's own
    access, so it needs a real login session. "No password set" and the "No password on my home network" switch do not count;
    the X-CardForge header does not either (any script can send it). wizard_ok: while first-run setup is open the setup code (already
    checked by main.py's setup_guard) stands in, because no password may exist yet."""
    if wizard_ok and not setup.is_complete():
        return
    if not auth.enabled():
        raise HTTPException(403, NO_PASSWORD)
    if not auth.has_session(request):
        raise HTTPException(403, LOG_IN_FIRST)


def _too_big() -> str:
    return f"That file is over {plugininstall._mb(plugininstall.MAX_ZIP)}; a plugin zip may be at most that."


def _declared_size(request: Request) -> int:
    """The upload's Content-Length, checked before any of the body is read (HTTPException when it is missing, not a number or over the limit)."""
    raw = request.headers.get("content-length")
    if raw is None:
        raise HTTPException(411, "The upload did not say how big it is, so it was refused.")
    try:
        sent = int(raw)
        if sent < 0 or not raw.strip().isdigit():
            raise ValueError
    except ValueError:
        raise HTTPException(400, "The upload's size could not be read, so it was refused.")
    if sent > plugininstall.MAX_ZIP:
        raise HTTPException(413, _too_big())
    return sent


async def _save_upload(request: Request, sent: int, stage: str) -> str:
    """Streams the raw body into `stage` as upload.zip, stopping at the limit or at more than it said. Raises plugininstall.Refused."""
    path, size = f"{stage}/upload.zip", 0
    with open(path, "wb") as out:
        async for chunk in request.stream():
            size += len(chunk)
            if size > plugininstall.MAX_ZIP:
                raise plugininstall.Refused(_too_big(), 413)
            if size > sent:  # more than it said: stop reading at once
                raise plugininstall.Refused("The upload was bigger than it said, so it was refused.", 400)
            out.write(chunk)
    return path


@router.post("/api/plugins/install")
async def api_plugin_install(request: Request):
    """Adds a plugin from a .zip sent as the raw request body (Content-Type application/zip). The size is checked from
    Content-Length before any of it is read, and again while it is read; it is written to a temporary folder inside DATA_DIR.
    Everything is checked before anything is written to the plugins folder. It arrives switched off, with its fingerprint recorded, and is
    only read at start-up, so the answer says to restart CardForge once it is switched on."""
    _own_page_only(request)
    _real_login(request, wizard_ok=True)
    sent = _declared_size(request)
    stage = plugininstall.new_stage()
    try:
        path = await _save_upload(request, sent, stage)
        got = await run_in_threadpool(plugininstall.install, path, stage)
    except plugininstall.Refused as ex:
        raise HTTPException(ex.status, str(ex))
    finally:
        plugininstall.drop(stage)
    return {"ok": True, **got, "restart": True, "message": "Added, and switched off. Look it over, switch it on, then restart CardForge."}


@router.post("/api/plugins/{pid}/replace")
async def api_plugin_replace(pid: str, request: Request):
    """Settings -> Plugins -> Replace: a new .zip (raw body, as for install) in place of an ADDED plugin of the same id. Deletes nothing: the old folder is
    moved into DATA_DIR/backups/. `?check=1` only checks and says what would happen (changes nothing); the real call needs `?confirm=1` when the version
    is not newer, and `expect=<old_fingerprint from the check>`. The new copy is switched off and starts only after he switches it on and restarts. Needs a
    real login, and (unlike install) the setup code does not stand in for one."""
    _own_page_only(request)
    _real_login(request)
    q = request.query_params
    dry = q.get("check") == "1"
    sent = _declared_size(request)
    stage = plugininstall.new_stage()
    try:
        path = await _save_upload(request, sent, stage)
        got = await run_in_threadpool(lambda: plugininstall.replace(path, stage, pid, confirm=q.get("confirm") == "1", expect=q.get("expect"), dry=dry))
    except plugininstall.Refused as ex:
        raise HTTPException(ex.status, str(ex))
    finally:
        plugininstall.drop(stage)
    return {"ok": True, **got} if dry else got


@router.delete("/api/plugins/{pid}")
def api_plugin_remove(pid: str, request: Request):
    """Removes a plugin that was added (never one that comes with CardForge). The only place a plugin's files are deleted."""
    _own_page_only(request)
    try:
        got = plugininstall.remove(pid)
    except plugininstall.Refused as ex:
        raise HTTPException(ex.status, str(ex))
    return {"ok": True, **got, "restart": True}


@router.post("/api/plugins/{pid}/enabled")
def api_plugin_enabled(pid: str, request: Request, body: dict = Body(...)):
    _own_page_only(request)
    r = plugins.find(pid)
    if r is None:
        raise HTTPException(404, "No such plugin")
    if not isinstance(body.get("enabled"), bool):
        raise HTTPException(400, "enabled must be true or false")
    if r["where"] == "added" and body["enabled"]:  # code that has not been reviewed, or changed since, is not switched on
        _real_login(request)
        if r["error"]:
            raise HTTPException(409, "That plugin has a problem and can't be switched on: " + r["error"])
        rec = plugins.trusted_record(pid)
        if not rec or rec["sha256"] != pluginsafety.fingerprint(r["dir"], fresh=True):
            raise HTTPException(409, "That plugin has not been reviewed, or its files changed since it was. Choose Review and trust first.")
    plugins.set_enabled(pid, body["enabled"])
    if r["where"] == "added":
        return {"id": pid, "enabled": body["enabled"], "status": plugins.row(pid)["status"]}
    return {"id": pid, "enabled": body["enabled"]}


@router.get("/api/plugins/{pid}/mark-templates")
def api_plugin_mark_list(pid: str):
    """The card templates the plugin's layout draws that don't say so yet (what the Mark templates button would change). Changes nothing."""
    if plugins.find(pid) is None:
        raise HTTPException(404, "No such plugin")
    try:
        return {"names": [f[:-5] for f, _ in plugins.templates_to_mark(pid)]}
    except ValueError as ex:
        raise HTTPException(409, str(ex))


@router.post("/api/plugins/{pid}/mark-templates")
def api_plugin_mark(pid: str, request: Request, body: dict = Body(...)):
    """Settings -> Plugins -> Mark templates this plugin draws: writes "profile" into the card templates named in the body ({"names": [...]},
    the ones the dialog showed) that the plugin still draws and that have no mark, after a backup copy of each. Needs a real login, like the
    other plugin changes (a marked template blocks while its plugin is off)."""
    _own_page_only(request)
    if plugins.find(pid) is None:
        raise HTTPException(404, "No such plugin")
    _real_login(request)
    try:
        return plugins.mark_templates(pid, body.get("names"))
    except ValueError as ex:
        raise HTTPException(409, str(ex))


@router.get("/api/plugins/{pid}/review")
def api_plugin_review(pid: str):
    """One added plugin's row for the review dialog: fingerprint, declared permissions, code hints (see plugins._safety_fields)."""
    r = plugins.row(pid)
    if r is None:
        raise HTTPException(404, "No such plugin")
    return r


@router.post("/api/plugins/{pid}/trust")
def api_plugin_trust(pid: str, request: Request, body: dict = Body(...)):
    """Review and trust: records the fingerprint the page showed (sha256) as the one this plugin is trusted at. It does not switch the plugin on.
    Refused when the files are no longer the ones that were shown."""
    _own_page_only(request)
    r = plugins.find(pid)
    if r is None:
        raise HTTPException(404, "No such plugin")
    _real_login(request)
    if r["where"] != "added":
        raise HTTPException(400, "That plugin comes with CardForge, so there is nothing to review.")
    seen = body.get("sha256")
    if not isinstance(seen, str) or seen != pluginsafety.fingerprint(r["dir"], fresh=True):
        raise HTTPException(409, "The plugin's files are not the ones you were shown (they changed). Open the review again.")
    plugins.trust(pid, seen)
    return plugins.row(pid)


@router.get("/api/plugins/safe-mode")
def api_plugin_safe_mode_get():
    return plugins.safe_mode()


@router.post("/api/plugins/safe-mode")
def api_plugin_safe_mode_set(request: Request, body: dict = Body(...)):
    """The Settings -> Plugins switch "Don't load added plugins". Takes effect for hooks and routes at once, and for what gets imported at the next start."""
    _own_page_only(request)
    if not isinstance(body.get("on"), bool):
        raise HTTPException(400, "on must be true or false")
    if not body["on"]:
        _real_login(request)  # turning it on only makes things safer
    plugins.set_safe_switch(body["on"])
    return plugins.safe_mode()


@router.get("/api/plugins/{pid}/static/{path:path}")
def api_plugin_static(pid: str, path: str):
    if plugins.get(pid) is None:
        raise HTTPException(404, "No such plugin")
    p = plugins.static_file(pid, path)
    if p is None:
        raise HTTPException(404, "Not found")
    ctype = mimetypes.guess_type(p)[0] or "application/octet-stream"
    if p.endswith(".js"):
        ctype = "text/javascript"
    return FileResponse(p, media_type=ctype, headers={"Cache-Control": "no-store"})
