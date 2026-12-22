"""CardForge: title cards for your Plex library, served from your NAS or server."""
from __future__ import annotations

import asyncio
import contextlib
import copy
import glob
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import threading
import time
import zipfile
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
from fastapi import FastAPI, File, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers, MutableHeaders
from PIL import Image

from . import activitylog, auth, csrf, databackup, ffmpegtool, logoremove, mediaserver, naming, previewgate, push, render, settings, setup, sources, templatestore, webclient

HERE = os.path.dirname(__file__)
app = FastAPI(title="CardForge")
# When Sonarr, Radarr, Plex, WhatFontIs or a picture's site fails, CardForge answers with this status and says why.
# Not 502 or 504: Cloudflare (in front of the NAS) replaces those with its own "Bad gateway" page, hiding the reason.
UPSTREAM = 424


@app.middleware("http")
async def setup_guard(request, call_next):
    """While first-run setup is open, API calls need the setup code (see setup.py)."""
    if setup.blocked(request.url.path, request.headers):
        await asyncio.sleep(0.3)  # slows guessing
        return JSONResponse({"error": "Setup isn't finished: enter the setup code from CardForge's log.", "setup_code_required": True}, status_code=403)
    if setup.is_complete() and auth.blocked(request.url.path, request.cookies, request):  # a password is set (Settings → Access): log in first
        return JSONResponse({"error": "Log in to use CardForge.", "login_required": True}, status_code=401)
    return await call_next(request)


@app.middleware("http")
async def own_page_only(request, call_next):
    """Every change under /api must come from CardForge's own page (X-CardForge: 1, see csrf.py). Added after setup_guard, so it
    runs first (Starlette puts the last middleware added outermost): a request from another site is refused before the setup
    code or login is looked at, and without the pause setup_guard adds."""
    if csrf.needs_check(request.method, request.url.path):
        why = csrf.problem(request.headers)
        if why:
            return JSONResponse({"error": why}, status_code=403)
    return await call_next(request)


@app.middleware("http")
async def no_stale_pages(request, call_next):
    """The page itself must never come from the browser cache: it carries the version stamp
    (?v=<commit>) that makes browsers fetch new css/js after an update. Versioned files can be
    cached for good; everything else is re-checked with the server on each load."""
    resp = await call_next(request)
    path = request.url.path
    if not path.startswith("/api/"):
        if ("v=" in request.url.query and path.endswith((".js", ".css"))) or path.endswith(".woff2"):  # font files carry their version in the name
            resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        elif path in ("/logo.svg", "/manifest.json") or path.startswith("/icon-"):  # rarely change: a day, not a check on every visit
            resp.headers["Cache-Control"] = "public, max-age=86400"
        else:
            resp.headers["Cache-Control"] = "no-cache"
    return resp


# text replies (the page, app.js, style.css, JSON) are gzipped for the browser; pictures, fonts and zips are already
# compressed, so they go out as they are and the NAS doesn't spend time on them
_GZIP_TYPES = ("text/", "application/json", "application/javascript", "image/svg+xml", "application/manifest+json")


_GZ_KEPT: dict = {}


class TextGzip:
    def __init__(self, app, minimum_size: int = 1024):
        self.app, self.minimum_size = app, minimum_size

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") == "HEAD" or "gzip" not in Headers(scope=scope).get("accept-encoding", ""):
            return await self.app(scope, receive, send)
        start, chunks, passthrough = None, [], False

        async def send_maybe_gzipped(msg):
            nonlocal start, passthrough
            if msg["type"] == "http.response.start":
                h = Headers(raw=msg["headers"])
                if (msg.get("status", 200) in (204, 304) or "content-encoding" in h
                        or not h.get("content-type", "").startswith(_GZIP_TYPES)):
                    passthrough = True
                    return await send(msg)
                start = msg
                return
            if passthrough or msg["type"] != "http.response.body":
                return await send(msg)
            chunks.append(msg.get("body", b""))
            if msg.get("more_body"):
                return
            body = b"".join(chunks)
            headers = MutableHeaders(raw=start["headers"])
            if len(body) >= self.minimum_size:
                if len(body) >= 32768:  # a big page or script: compressed once, then reused (the NAS is slow at it)
                    key = hashlib.md5(body).digest()
                    if key not in _GZ_KEPT:
                        if len(_GZ_KEPT) >= 24:
                            _GZ_KEPT.clear()
                        _GZ_KEPT[key] = gzip.compress(body, compresslevel=6)
                    body = _GZ_KEPT[key]
                else:
                    body = gzip.compress(body, compresslevel=6)
                headers["Content-Encoding"] = "gzip"
            headers["Content-Length"] = str(len(body))
            headers.add_vary_header("Accept-Encoding")
            await send(start)
            await send({"type": "http.response.body", "body": body})

        await self.app(scope, receive, send_maybe_gzipped)


app.add_middleware(TextGzip)


# ================================================================ storage helpers
def dpath(*p) -> str:
    path = os.path.join(settings.DATA, *p)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return path


def mediux_folder_ok() -> bool:
    """Mediux Upload is set and its folder is there (it's optional: not set, or not mounted, means no copies)."""
    return settings.mediux_on() and os.path.isdir(settings.MEDIUX)


def save_places() -> str:
    """The places a card is saved, as they're named in Settings → Folders ("Backup, TV Shows and Mediux Upload"):
    only the ones that are set (TV Shows always)."""
    names = (["Backup"] if settings.backup_on() else []) + ["TV Shows"] + (["Mediux Upload"] if settings.mediux_on() else [])
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def card_id(ep: dict) -> str:
    """The name a card was saved under, as recorded (saved_name): a "/" in front when it went to the top of a folder."""
    return ("/" if ep.get("card_top") else "") + ep["card_name"]


def season_folders(sid: int, season: int) -> list[str]:
    """The season's folder names in Backup and Mediux Upload, the one to save in first: Settings → File names → Season
    folder (when set), then the standard "Season 03" (cards and stills saved there before still count)."""
    std = f"Season {season:02d}"
    tpl = name_templates()["folder_season"]
    if tpl:
        try:
            name, _, custom = naming.render(tpl, name_values(sid, season), "folder_season")
        except HTTPException:
            return [std]
        if custom and winsafe(name) != std:
            return [winsafe(name), std]
    return [std]


def mediux_default_folder(sid: int, title: str) -> str:
    """A show's folder in Mediux Upload when its settings don't name one: the title, or File names → Show folder in
    Mediux Upload. A folder already there under the title is kept, so setting a name never splits a show in two."""
    if settings.mediux_on() and os.path.isdir(os.path.join(settings.MEDIUX, winsafe(title))):
        return title
    return show_folder_name(sid, "folder_mediux", title)


def show_folder_name(sid: int, kind: str, std: str) -> str:
    """A show's folder name in Backup (kind folder_backup) or Mediux Upload (folder_mediux) from Settings → File names,
    else `std`. Only for a show that has no folder yet: the callers keep one it already has."""
    tpl = name_templates()[kind]
    if tpl:
        try:
            name, _, custom = naming.render(tpl, name_values(sid), kind)
        except HTTPException:
            return std
        if custom:
            return winsafe(name)
    return std


def card_backup_path(z: str, season_dir: str, card_name: str, top: bool = False) -> str:
    """A card's file in Backup: in the show's Cards folder (over the one already there, wherever it is), or, when its name
    starts with "/" (File names), at the top of the Backup folder."""
    if top and settings.backup_on():
        return naming.place_file("backup", os.path.join(settings.COVERS, z), settings.COVERS, card_name[:-4], True, ".jpg")
    return sources.zfile(z, "cards", season_dir, *card_name.split("/"))


def card_mx_path(folder: str, season_dir: str, card_name: str, top: bool = False, make: bool = True) -> str:
    """A card's file in Mediux Upload (show folder / Season xx / card), or at the top of that folder for a "/" name."""
    base = os.path.join(settings.MEDIUX, winsafe(folder), season_dir)
    path = naming.place_file("mediux", base, settings.MEDIUX, card_name[:-4], top, ".jpg")
    if make:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    return path


def psd_copy(kind: str, name: str) -> str:
    """Where CardForge keeps a copy of the PSD a template was imported from (kind: "cards" or "posters"), so Download
    template can give it back."""
    return os.path.join(settings.DATA, "psd", kind, name + ".psd")


def keep_psd(kind: str, name: str, src: str, notes: list | None = None) -> None:
    """Keeps a copy of the PSD just imported (replacing the one from an earlier import under that name). A failure only
    means no copy: the import itself has worked."""
    dst = psd_copy(kind, name)
    try:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst + ".part")
        os.replace(dst + ".part", dst)
        templatestore.backup_soon(CARDS if kind == "cards" else postertemplates.POSTER, name)  # the Backup copy holds the PSD too
    except OSError as ex:
        try:
            os.remove(dst + ".part")
        except OSError:
            pass
        if notes is not None:
            notes.append(f"The template is imported, but a copy of the PSD couldn't be kept ({ex.strerror or ex}).")


def read_json(path: str, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path: str, obj):
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def show_cfg(sid: int) -> dict:
    return read_json(dpath("shows", f"{sid}.json"), {"episodes": {}})


def save_show_cfg(sid: int, cfg: dict):
    write_json(dpath("shows", f"{sid}.json"), cfg)


_DEFAULT_CHECKED: set = set()  # data folders whose saved Default template was compared with the built-in one in this run


def refresh_default_template(d: str, src: str) -> None:
    """Makes the saved Default template the built-in one. Default can't be changed in the editor (PUT /api/recipes/Default
    answers 409), so a saved copy that differs is an older built-in (or a hand edit): it is copied first to
    `backups/default-template-<UTC date time>[-n]/Default.json` (a folder is never reused) and then replaced. Nothing is
    replaced when the backup could not be written. Other templates are never touched."""
    dst = os.path.join(d, "Default.json")
    try:
        with open(src, "rb") as a, open(dst, "rb") as b:
            if a.read() == b.read():
                return
        base = os.path.join(settings.DATA, "backups", "default-template-" + time.strftime("%Y%m%d-%H%M%S", time.gmtime()))
        for n in range(0, 100):
            folder = base if n == 0 else f"{base}-{n}"
            try:
                os.makedirs(folder)
                break
            except FileExistsError:
                continue
        else:
            return
        shutil.copy2(dst, os.path.join(folder, "Default.json"))
        tmp = dst + ".part"
        shutil.copyfile(src, tmp)
        os.replace(tmp, dst)
    except OSError:
        pass  # never stops anything: the saved Default stays as it was


def recipe_dir() -> str:
    d = os.path.join(settings.DATA, "recipes")
    os.makedirs(d, exist_ok=True)
    for f in glob.glob(os.path.join(HERE, "builtin", "recipes", "*.json")):
        dst = os.path.join(d, os.path.basename(f))
        if not os.path.exists(dst):
            shutil.copy(f, dst)
        elif os.path.basename(f) == "Default.json" and d not in _DEFAULT_CHECKED:
            refresh_default_template(d, f)
        if os.path.basename(f) == "Default.json":
            _DEFAULT_CHECKED.add(d)
    return d


def load_recipe(name: str) -> dict:
    p = os.path.join(recipe_dir(), safe(name) + ".json")
    r = read_json(p, None)
    if r is None:
        raise HTTPException(404, f"Style '{name}' not found")
    return r


# characters a file name can't hold -> look-alikes, so a template called "Star Trek: Picard" still reads right
_LOOKALIKE = str.maketrans({":": "\u2236", "?": "\uff1f", "*": "\uff0a", '"': "\u201d", "<": "\u2039", ">": "\u203a",
                            "|": "\u2223", "/": "\u2215", "\\": "\u29f5"})


def safe(name: str) -> str:
    """A template (or other app) name that can be used as a file name."""
    return (name or "").translate(_LOOKALIKE).strip() or "untitled"


def winsafe(name: str) -> str:
    """For names that end up as Windows folders (Mediux zip)."""
    return re.sub(r'[\\/:*?"<>|]', "_", name).strip() or "untitled"


# ================================================================ Sonarr
_cache: dict = {}


_SONARR: dict = {}
_SONARR_LOCK = threading.Lock()
SONARR_TTL = 60  # seconds: a season page asks for the same episode lists once per card


def sonarr(path: str, **params):
    key = (path, tuple(sorted(params.items())))
    with _SONARR_LOCK:  # many card previews at once: the first fetches the list, the rest wait for it
        hit = _SONARR.get(key)
        if hit and time.time() - hit[0] < SONARR_TTL:
            return hit[1]
        data = _sonarr_get(path, **params)
        _SONARR[key] = (time.time(), data)
        return data


_SONARR_DOWN = {"until": 0.0, "msg": ""}
SONARR_DOWN_FOR = 20  # seconds: after Sonarr fails to answer, further calls fail at once instead of each waiting out the timeout


def _sonarr_get(path: str, **params):
    s = settings.load()
    if not s["SONARR_URL"] or not s["SONARR_API_KEY"]:
        raise HTTPException(400, "Sonarr URL / API key not set (Settings).")
    if time.time() < _SONARR_DOWN["until"]:  # it just failed: the Shows list asks once per show, and each would wait the full timeout
        raise HTTPException(UPSTREAM, _SONARR_DOWN["msg"])
    try:
        r = webclient.client("sonarr").get(s["SONARR_URL"].rstrip("/") + "/api/v3" + path, params=params,
                                           headers={"X-Api-Key": s["SONARR_API_KEY"]}, timeout=30)
        r.raise_for_status()
    except httpx.HTTPError as e:
        _SONARR_DOWN.update(until=time.time() + SONARR_DOWN_FOR, msg=f"Sonarr didn't answer ({e}). Is the PC on?")
        raise HTTPException(UPSTREAM, _SONARR_DOWN["msg"])
    _SONARR_DOWN["until"] = 0.0
    return r.json()


_SERIES_BG = threading.Lock()


def _series_refresh_later():
    """Reads Sonarr's list again in the background (one at a time), so the page that asked isn't kept waiting for it."""
    if not _SERIES_BG.acquire(blocking=False):
        return

    def run():
        try:
            all_series(refresh=True, quiet=True)
        except Exception as ex:  # keep the older list; the next load tries again
            activitylog.add_once("errors", f"Sonarr's list was not refreshed in the background: {ex.__class__.__name__}", "warn")
        finally:
            _SERIES_BG.release()
    threading.Thread(target=run, daemon=True).start()


def all_series(refresh=False, quiet=False) -> list[dict]:
    c = _cache.get("series")
    age = time.time() - c[0] if c else None
    if c and not refresh and age < 300:
        return c[1]
    if c and not refresh and age < 3600:  # 5 minutes to an hour old: answer now with it, and freshen it for the next load
        _series_refresh_later()
        return c[1]
    if refresh and not quiet:
        _SONARR.clear()  # a manual refresh also re-reads the episode lists
    data = sonarr("/series")
    def img(s, kind):
        return next((i.get("remoteUrl") for i in s.get("images", []) if i.get("coverType") == kind), None)
    out = [{"id": s["id"], "title": s["title"], "year": s.get("year"), "tmdbId": s.get("tmdbId"),
            "tvdbId": s.get("tvdbId"), "imdbId": s.get("imdbId"), "tvMazeId": s.get("tvMazeId"), "path": s.get("path"), "network": s.get("network") or "",
            "status": s.get("status"), "poster": img(s, "poster"), "fanart": img(s, "fanart"),
            "seasons": sorted(x["seasonNumber"] for x in s.get("seasons", [])),
            "season_files": {str(x["seasonNumber"]): (x.get("statistics") or {}).get("episodeFileCount", 0)
                             for x in s.get("seasons", [])},
            # every episode Sonarr lists for the season, with or without a video (aired or not): images can be pulled for all
            "season_total": {str(x["seasonNumber"]): (x.get("statistics") or {}).get("totalEpisodeCount", 0)
                             for x in s.get("seasons", [])}} for s in data]
    out.sort(key=lambda s: s["title"].lower())
    _cache["series"] = (time.time(), out)
    return out


def series(sid: int) -> dict:
    for s in all_series():
        if s["id"] == sid:
            return s
    raise HTTPException(404, "Show not in Sonarr")


# ================================================================ Z folders
_ZF: dict = {"at": 0.0, "list": []}


def z_folders() -> list[str]:
    """The show folders in the Backup folder (and versions nested one level down). Kept 30 seconds: the Shows
    list asks for each show's folder, and reading them all each time is slow on the NAS."""
    if time.time() - _ZF["at"] < 30:
        return list(_ZF["list"])
    out = []
    if not os.path.isdir(settings.COVERS):
        return out
    for top in sorted(os.scandir(settings.COVERS), key=lambda e: e.name.lower()):
        if not top.is_dir():
            continue
        subs = [e.name for e in os.scandir(top.path) if e.is_dir()]
        if any(n[:2].isdigit() or n in Z_NAMES for n in subs):
            out.append(top.name)
        for n in subs:
            if not n[:2].isdigit() and n not in Z_NAMES and any(os.path.isdir(os.path.join(top.path, n, c)) for c in sources.ZSUB["cards"]):
                out.append(f"{top.name}/{n}")
    _ZF.update(at=time.time(), list=out)
    return list(out)


def guess_z(title: str) -> str | None:
    want = sources.norm(title)
    for f in z_folders():
        if sources.norm(f.split("/")[-1].lstrip("-")) == want:
            return f
    return None


def _dash_variant(folder: str) -> str | None:
    """'-Quantum Leap' <-> 'Quantum Leap' (a leading hyphen marked half-finished shows): the other one, if it exists."""
    parts = folder.split("/")
    last = parts[-1]
    alt = "/".join(parts[:-1] + [last[1:] if last.startswith("-") else "-" + last])
    return alt if os.path.isdir(os.path.join(settings.COVERS, alt)) else None


def z_folder(sid: int, cfg: dict | None = None) -> str | None:
    if not settings.backup_on():  # no Backup folder set: shows have none
        return None
    cfg = cfg or show_cfg(sid)
    f = cfg.get("z_folder")
    if f and not os.path.isdir(os.path.join(settings.COVERS, f)):
        alt = _dash_variant(f)
        if alt:  # folder was renamed (hyphen added or removed): follow it
            cfg2 = show_cfg(sid)
            cfg2["z_folder"] = alt
            save_show_cfg(sid, cfg2)
            return alt
    return f or guess_z(series(sid)["title"])


Z_SUBFOLDERS = tuple(names[0] for names in sources.ZSUB.values())  # a new show folder: Template, Posters, Cards, Stills, Art, Fonts
Z_NAMES = {n for names in sources.ZSUB.values() for n in names}


def new_z_name(sid: int) -> str:
    """The name a show's Backup folder gets when it has none (like its TV Shows folder, or File names → Show folder in Backup).
    Reads only: ensure_z_folder makes it, the save preview just says it will be made."""
    return show_folder_name(sid, "folder_backup", winsafe(tv_folder(sid) or series(sid)["title"]))


def ensure_z_folder(sid: int) -> tuple[str | None, bool]:
    """A show with no Backup folder gets one, named like its TV Shows folder (e.g. "Ghosts (2021)"),
    with the usual subfolders, and the show remembers it. A folder of that name that's already there is used
    as it is. Returns (folder, created), or (None, False) when there is no Backup folder or it isn't reachable."""
    if not settings.backup_on() or not os.path.isdir(settings.COVERS):
        return None, False
    name = new_z_name(sid)
    path = os.path.join(settings.COVERS, name)
    created = not os.path.isdir(path)
    if created:
        for sub in Z_SUBFOLDERS:
            os.makedirs(os.path.join(path, sub), exist_ok=True)
        _ZF["at"] = 0  # the folder list is read again
    cfg = show_cfg(sid)
    cfg["z_folder"] = name
    save_show_cfg(sid, cfg)
    return name, created


def moved_path(p: str | None) -> str | None:
    """A file under the Backup folder whose show folder has since gained or lost its leading hyphen."""
    if not p or os.path.exists(p):
        return p
    root = settings.COVERS.rstrip("/") + "/"
    if p.startswith(root):
        rel = p[len(root):]
        top, _, rest = rel.partition("/")
        alt = _dash_variant(top)
        if alt and rest and os.path.exists(os.path.join(settings.COVERS, alt, rest)):
            return os.path.join(settings.COVERS, alt, rest)
    return p


# ================================================================ episodes
NUM_WORDS = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen " \
            "sixteen seventeen eighteen nineteen twenty".split()


def roman(n: int) -> str:
    vals = [(1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"), (40, "XL"),
            (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")]
    out = ""
    for v, s in vals:
        while n >= v:
            out, n = out + s, n - v
    return out or "0"


def season_letter(n: int) -> str:
    """Seasons named by letters (QI: Series X is Sonarr's season 24): 1 is A ... 26 is Z; past 26 stays a number."""
    return chr(64 + n) if 1 <= n <= 26 else str(n)


def cfg_letters(sid: int) -> bool:
    return bool(show_cfg(sid).get("season_letters"))


def fmt_num(n: int, style: str) -> str:
    if style == "padded":
        return f"{n:02d}"
    if style == "roman":
        return roman(n)
    if style == "words":
        return NUM_WORDS[n] if n < len(NUM_WORDS) else str(n)
    return str(n)


VIDEO_EXT = (".mkv", ".mp4", ".avi", ".m4v", ".mov", ".ts", ".wmv", ".mpg", ".mpeg", ".webm")


def sonarr_dir(sid: int) -> str:
    """The show's folder name as Sonarr has it (last part of its path, drive letter or network path alike)."""
    return re.split(r"[\\/]", (series(sid).get("path") or "").rstrip("\\/"))[-1]


def tv_folder(sid: int, cfg: dict | None = None) -> str:
    """The show's folder inside TV Shows: the one confirmed in "Match shows to TV folders", else Sonarr's.
    cfg: the show's settings when the caller has just read them (saves reading the file again)."""
    return (cfg if cfg is not None else show_cfg(sid)).get("tv_folder") or sonarr_dir(sid)


def video_path(sid: int, f: dict, cfg: dict | None = None) -> str:
    """Where Sonarr's file is inside this container. Sonarr may store a drive letter (D:\\TV Shows\\...)
    or a network path (\\\\server\\share\\TV Shows\\...); either way the show folder name plus the file's
    path inside it is the same under /tv, so build it from those and only fall back to the path map."""
    show_dir = tv_folder(sid, cfg)
    rel = (f.get("relativePath") or "").replace("\\", "/")
    if show_dir and rel:
        p = os.path.join(settings.TV, show_dir, rel)
        if os.path.exists(p):
            return p
        if show_dir != sonarr_dir(sid):  # a hand-matched folder may name its files differently: find the episode
            m, d = EP_RANGE.search(os.path.basename(rel)), os.path.dirname(p)
            root = os.path.join(settings.TV, show_dir)
            if m and not os.path.isdir(d) and os.path.isdir(root):  # "Season 1" vs "Season 01"
                d = next((os.path.join(root, x) for x in sorted(os.listdir(root))
                          if re.fullmatch(r"(?i)(season|series)\s*0*%d" % int(m.group(1)), x)), d)
            if m and os.path.isdir(d):
                for name in sorted(os.listdir(d)):
                    n = EP_RANGE.search(name)
                    if n and name.lower().endswith(VIDEO_EXT) and (int(n.group(1)), int(n.group(2))) == (int(m.group(1)), int(m.group(2))):
                        return os.path.join(d, name)
    return settings.map_path(f["path"])


def y_season_dir(sid: int, season: int) -> str | None:
    """The show's season folder in TV Shows (an existing "Season 1" / "Season 01" / "Series 1", else "Season 01"),
    or None when the show's own folder isn't there."""
    root = os.path.join(settings.TV, tv_folder(sid))
    if not os.path.isdir(root):
        return None
    for x in sorted(os.listdir(root)):
        if re.fullmatch(r"(?i)(season|series)\s*0*%d" % season, x) and os.path.isdir(os.path.join(root, x)):
            return os.path.join(root, x)
    return os.path.join(root, f"Season {season:02d}")


def placeholder_stem(sid: int, season: int, nums: list[int], title: str, files: dict) -> str:
    """A card name for an episode with no video yet, named like the show's other files
    ("Show - S30E07 - Title"). In the title a colon becomes a dash in its place, as in his file names
    ("Season 4 Remix: One Degree" -> "Season 4 Remix- One Degree"); the other characters Windows doesn't
    allow are dropped."""
    prefix = None
    for f in files.values():
        base = os.path.basename((f.get("relativePath") or "").replace("\\", "/"))
        m = EP_RANGE.search(base)
        if m and m.start() > 0:
            prefix = base[:m.start()]
            break
    if prefix is None:
        prefix = series(sid)["title"] + " - "
    code = f"S{season:02d}E{nums[0]:02d}" + (f"-E{nums[-1]:02d}" if len(nums) > 1 else "")
    clean = title.replace(":", "-")
    clean = re.sub(r'[\\/*?"<>|]', "", clean).strip().rstrip(".")
    return f"{prefix}{code} - {clean}" if clean else f"{prefix}{code}"


def season_groups(sid: int, season: int, cfg: dict) -> list[tuple]:
    """A season's episodes grouped by video file (a double episode is one group), as (group, numbers, code, overrides,
    Sonarr title). The one place that decides an episode's code and title; no file-system access."""
    eps = [e for e in sonarr("/episode", seriesId=sid) if e["seasonNumber"] == season]
    groups: dict = {}
    for e in sorted(eps, key=lambda e: e["episodeNumber"]):
        key = e.get("episodeFileId") or f"nofile{e['episodeNumber']}"
        groups.setdefault(key, []).append(e)
    out = []
    for grp in groups.values():
        nums = [g["episodeNumber"] for g in grp]
        code = f"S{season:02d}E{nums[0]:02d}" + (f"-E{nums[-1]:02d}" if len(nums) > 1 else "")
        out.append((grp, nums, code, cfg.get("episodes", {}).get(code, {}), join_titles([g.get("title") or "" for g in grp])))
    return out


def _light_ep(season: int, grp: list, nums: list, c: str, ov: dict, title: str) -> dict:
    """The light episode dict (what drawing a card and its cache key need), shared by ep_for_render and season_light."""
    return {
        "code": c, "season": season, "episodes": nums, "title": ov.get("title") or title, "sonarr_title": title,
        "still": (dict(ov["still"], path=moved_path(ov["still"].get("path")), ref=moved_path(ov["still"].get("ref")))
                  if ov.get("still") else None), "crop": ov.get("crop", {}), "episode_label": ov.get("episode_label"),
        "recipe": ov.get("recipe"), "season_label": ov.get("season_label"), "title_font": ov.get("title_font"),
        "subline": ov.get("subline"), "no_text": bool(ov.get("no_text")), "side": ov.get("side"), "gradient": ov.get("gradient"),
    }


def season_light(sid: int, season: int, cfg: dict) -> list[dict]:
    """ep_for_render's answer for every episode of a season in one pass; no file-system access."""
    return [_light_ep(season, grp, nums, c, ov, title) for grp, nums, c, ov, title in season_groups(sid, season, cfg)]


def season_episodes(sid: int, season: int, only: set | None = None, stills: bool = True) -> list[dict]:
    """A season's episodes with their files and card state. only: just these codes (the others are skipped before any
    file is looked at, so one card's save or refresh doesn't check the whole season on the NAS); the answer for each is the same.
    stills=False: leave out the per-episode look in the Stills folder ("z_still" is then False for every episode); the save preview reads that folder once for the season."""
    files = {f["id"]: f for f in sonarr("/episodefile", seriesId=sid)}
    cfg = show_cfg(sid)
    z = z_folder(sid, cfg)
    tpl, sv = name_templates()["titlecard"], name_values(sid)  # Settings → File names
    ydir = False  # the season folder on Y, looked up once if an episode has no video yet
    sdirs = season_folders(sid, season)
    out = []
    for grp, nums, code, ov, title in season_groups(sid, season, cfg):
        if only is not None and code not in only:
            continue
        first = grp[0]
        f = files.get(first.get("episodeFileId"))
        video = video_path(sid, f, cfg) if f else None
        # no video yet: the card still gets a name (like the show's other files) and a place on Y
        stem = os.path.splitext(os.path.basename(video))[0] if video else placeholder_stem(sid, season, nums, ov.get("title") or title, files)
        # the card's name in Backup (Cards) and Mediux Upload: the video's own name, like TV Shows. Cards saved there earlier as
        # <video>-thumb.jpg are still recognised (and written over in place), never renamed or removed
        card_name, z_old_name = stem + ".jpg", stem + "-thumb.jpg"
        # beside the video, where Plex reads it: named exactly like the video (Plex's "Local Media Assets – TV Shows":
        # "an image file named identically to the episode file and placed alongside it"). Cards saved there before
        # this change are named <video>-thumb.jpg; they're still recognised, never renamed or removed
        y_name, y_old = stem + ".jpg", stem + "-thumb.jpg"
        # Settings → File names → Title card: one name for all three places (empty = the standard names above)
        tpl_name, card_top, custom = naming.render(tpl, dict(sv, SeasonNumber=f"{season:02d}", EpisodeNumber=f"{nums[0]:02d}",
                                                              EpisodeFileName=stem), "titlecard")
        if custom:
            card_name = y_name = tpl_name + ".jpg"
        zcs = [card_backup_path(z, d, card_name, card_top) for d in sdirs] if (z and card_name) else []
        zolds = [card_backup_path(z, d, z_old_name, False) for d in sdirs] if (z and not custom) else []
        zc = next((c for c in zcs + zolds if os.path.isfile(c)), zcs[0] if zcs else None)  # a card in either season folder counts
        if video:
            ydir_here = os.path.dirname(video)
        else:
            if ydir is False:
                ydir = y_season_dir(sid, season)
            ydir_here = ydir or None
        yc = naming.place_file("tv", ydir_here, settings.TV, y_name[:-4], False, ".jpg") if ydir_here else None
        yo = os.path.join(ydir_here, y_old) if ydir_here else None
        y_have = yc if yc and os.path.exists(yc) else yo if yo and os.path.exists(yo) else None
        out.append({
            "code": code, "season": season, "episodes": nums, "title": ov.get("title") or title,
            "sonarr_title": title, "aired": first.get("airDate"), "video": video, "card_name": card_name, "card_old_name": None if custom else z_old_name, "card_top": card_top,
            # a card made before the show was reset counts as not made
            "z_card": bool(zc and os.path.exists(zc) and os.path.getmtime(zc) >= cfg.get("reset_at", 0)), "z_card_path": zc,
            "y_thumb_kb": round(os.path.getsize(y_have) / 1024) if y_have else 0, "y_card_name": y_name, "y_old_path": yo,
            "z_still": bool(sources.z_still(z, season, nums[0], sdirs, alts=False)) if stills else False,
            "still": (dict(ov["still"], path=moved_path(ov["still"].get("path")), ref=moved_path(ov["still"].get("ref")))
                      if ov.get("still") else None), "crop": ov.get("crop", {}), "episode_label": ov.get("episode_label"),
            "recipe": ov.get("recipe"), "season_label": ov.get("season_label"), "title_font": ov.get("title_font"), "subline": ov.get("subline"), "skip": bool(ov.get("skip")),
            "no_text": bool(ov.get("no_text")), "side": ov.get("side"), "gradient": ov.get("gradient"),
            "z_card_mtime": int(os.path.getmtime(zc)) if zc and os.path.exists(zc) else 0,
            "done": ov.get("saved_at"), "saved_key": ov.get("saved_key"), "saved_name": ov.get("saved_name"), "saved_file": ov.get("saved_file"),
            "placeholder": not video, "y_path": yc,
        })
    return out


def ep_context(sid: int, ep: dict, recipe: dict) -> dict:
    style = recipe.get("number_style", "plain")
    nums = ep["episodes"]
    if len(nums) > 1 and nums == list(range(nums[0], nums[-1] + 1)):  # double episode: "1-2" (a run: "1-3")
        auto = f"{fmt_num(nums[0], style)}-{fmt_num(nums[-1], style)}"
    else:
        auto = " & ".join(fmt_num(n, style) for n in nums)
    label = ep.get("episode_label") or auto
    ctx = render.context(series(sid)["title"], ep["season"], ep["episodes"][0], ep["title"], label)
    ctx["plural"] = bool(re.search(r"[&,+]|\d\s*-\s*\d|\band\b", str(label)))
    ctx["season"] = season_letter(ep["season"]) if cfg_letters(sid) else fmt_num(ep["season"], style)
    ctx["special"] = ep["season"] == 0
    ctx["season_label"] = ep.get("season_label") or ""
    mode = season_mode(sid, fetch=True)
    if mode:
        ctx["series"] = mode  # Show settings → Seasons are called "Series": the card's "Season 3" reads "Series 3"; "mini": "Miniseries" (no number)
    if ep.get("side"):
        ctx["side"] = ep["side"]  # this card's text on the left, in the middle or on the right, whatever the template's own side
    if ep.get("gradient"):
        ctx["gradient"] = ep["gradient"]  # this card's gradient on the left, on the right or off, apart from where its text is
    if show_cfg(sid).get("three_lines"):
        ctx["max_lines"] = 3  # the show's "Allow 3 lines of title": a title too long for two lines becomes three
    return ctx


def season_fonts_on(cfg: dict) -> bool:
    """Whether the show's `season_title_fonts` are used (Show settings → Title font per season switch, `season_title_fonts_on`). Off when the
    switch was never set, except a show that saved season fonts before the switch existed (list not empty, no switch value): that one stays on."""
    on = cfg.get("season_title_fonts_on")
    if isinstance(on, bool):
        return on
    return bool(cfg.get("season_title_fonts"))


def title_font_for(cfg: dict, ep: dict) -> str:
    """The font file the card's title is drawn in instead of the template's own: the card's own `title_font`, else its season's entry in the
    show's `season_title_fonts` (only while the show's switch is on, `season_fonts_on`). "" = the template's font."""
    own = ep.get("title_font")
    if isinstance(own, str) and own.strip():
        return own.strip()
    table = cfg.get("season_title_fonts") if season_fonts_on(cfg) else None
    f = table.get(str(ep.get("season"))) if isinstance(table, dict) else None
    return f.strip() if isinstance(f, str) else ""


def with_title_font(recipe: dict, font: str) -> dict:
    """A copy of the template whose title is drawn in `font` (only the title; the loaded template is never changed). A template with no title,
    or one a plugin draws with its own layout, is returned as it is."""
    if not font or not isinstance(recipe, dict) or not isinstance(recipe.get("title"), dict):
        return recipe
    if recipe.get("profile") or plugins.card_profile_for(recipe):
        return recipe
    title = {**recipe["title"], "font": font}
    if isinstance(title.get("under"), list):  # stacked layers beneath the title are drawn with their own font, else the title's: every one follows
        title["under"] = [{**u, "font": font} if isinstance(u, dict) else u for u in title["under"]]
    return {**recipe, "title": title}


def subline_text(ep: dict) -> str:
    """The card's own sub-line text (empty = the template's own)."""
    v = ep.get("subline")
    return v.strip() if isinstance(v, str) else ""


def with_subline(recipe: dict, text: str) -> dict:
    """A copy of the template whose sub-line layer (the text layer with "subline": true) says `text` (the card's own sub-line, which replaces the
    template's). Nothing is changed when the text is empty, the template has no such layer or a plugin draws the layout; the loaded template is never changed."""
    if not isinstance(text, str) or not text.strip() or not isinstance(recipe, dict) or not isinstance(recipe.get("texts"), list):
        return recipe
    if not any(isinstance(t, dict) and t.get("subline") for t in recipe["texts"]):
        return recipe
    if recipe.get("profile") or plugins.card_profile_for(recipe):
        return recipe
    return {**recipe, "texts": [{**t, "text": text.strip()} if isinstance(t, dict) and t.get("subline") else t for t in recipe["texts"]]}


def render_ep(sid: int, ep: dict, recipe: dict | None = None, boxes: list | None = None, preview: bool = False, fit: int | None = None, title_font: bool = True):
    """title_font=False: draw the template as it is (the card editor's preview of a template being edited, which must show its own title font).
    fit: a card preview that will only be shown this many pixels wide (the show page's thumbnails): the card is drawn at that size
    straight away, which is much faster than drawing it full size and shrinking it. A template that can't be scaled safely
    (render.scaled_recipe says so; a plugin's own layout) is drawn at full size as before, and the caller shrinks it."""
    cfg = show_cfg(sid)
    if recipe is None:
        name = template_name(cfg, ep)
        try:
            recipe = load_recipe(name)
        except HTTPException:  # episode's template was deleted: fall back to the show's
            recipe = load_recipe(cfg.get("recipe") or "Default")
    if title_font:
        recipe = with_title_font(recipe, title_font_for(cfg, ep))  # Show settings → Title font per season, or this card's own
        recipe = with_subline(recipe, subline_text(ep))  # this card's own sub-line replaces the template's
    from . import templatezip
    too_big = templatezip.size_problem(recipe)  # no template, however it got here, makes a canvas beyond the caps
    if too_big:
        raise HTTPException(400, too_big)
    still = Image.open(ep["still"]["path"]) if ep.get("still") and os.path.exists(ep["still"]["path"]) else None
    ctx = None
    small = None
    if fit and preview and boxes is None and not cfg.get("no_titles") and not ep.get("no_text") and still is not None:
        ctx = ep_context(sid, ep, recipe)
        if not ctx.get("special") and not ctx.get("side") and not ctx.get("gradient"):  # a Special's row and a moved text block use fixed pixel margins: those cards are drawn full size
            small = _small_draw(recipe, fit)
    if still is not None and preview and not cfg.get("no_titles"):
        # previews only: decode a big JPEG at half/quarter size (still at least the picture's size); saved cards use the full image.
        # (Pillow honours only the first draft() of a picture, so this is where the size is chosen.)
        still.draft("RGB", (small[0]["width"], small[0]["height"]) if small else (int(recipe.get("width", 1280)), int(recipe.get("height", 720))))
    # capitals and the title's shadow come from the template alone (the show settings that forced them are gone)
    if cfg.get("no_titles"):  # show set to "No titles": the card is the downloaded image itself, untouched
        if still is None:
            return Image.new("RGB", (1280, 720), (40, 40, 40)), ["No still chosen."]
        return still.convert("RGB"), []
    if small is not None:
        sr, f = small
        crop = ep.get("crop")
        if isinstance(crop, dict) and crop.get("shift"):
            crop = dict(crop, shift=float(crop["shift"] or 0) * f)
        return render.render(sr, still, ctx, crop, boxes)
    if ep.get("no_text") and still is not None:  # this card only: the framed image with nothing drawn on it
        return render.cover(still.convert("RGB"), int(recipe.get("width", 1280)), int(recipe.get("height", 720)), ep.get("crop")), []
    return render.render(recipe, still, ep_context(sid, ep, recipe), ep.get("crop"), boxes)


def _small_draw(recipe: dict, fit: int):
    """(the template scaled to be `fit` pixels wide, the factor) or None when it should be drawn at full size."""
    try:
        w = int(recipe.get("width", 1280))
        if fit >= w:
            return None
        if isinstance(recipe, dict) and (recipe.get("profile") or plugins.card_profile_for(recipe) or plugins.down_plugins()):
            return None
        f = fit / w
        sr = render.scaled_recipe(recipe, f)
        if sr is None:
            return None
        return sr, f
    except Exception:
        return None


def set_ep(sid: int, code: str, **vals):
    cfg = show_cfg(sid)
    cfg.setdefault("episodes", {}).setdefault(code, {}).update(vals)
    save_show_cfg(sid, cfg)


# ================================================================ API: settings / library


# ---------------------------------------------------------------- connection status (the pill in the top bar)


# ---------------------------------------------------------------- export and import (Settings → Backup and restore)


# ---------------------------------------------------------------- folders (Settings → Folders)


# Push notifications and the Sonarr webhook: see app/pushroutes.py


# ================================================================ automatic cards
SOURCE_NAMES = {"z": "Stills", "tmdb": "TMDB",
                "tvmaze": "TVmaze", "frame": "a video frame", "upload": "an upload",
                "url": "an image address"}  # the core's own sources; source_names() adds the plugins' that are on


def source_names() -> dict:
    return plugins.source_names(SOURCE_NAMES)


def _utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())  # the form of Sonarr's airDateUtc


@app.on_event("startup")
def _backup_before_update():
    databackup.start(settings.DATA, os.environ.get("APP_VERSION", "dev"))  # in the background (copying poster designs on the NAS takes a while); the app starts at once


@app.on_event("startup")
def _setup_init():
    auth.reset_if_asked()
    setup.init()


@app.on_event("startup")
def _auto_start():
    threading.Thread(target=autocards._auto_loop, daemon=True).start()


def secrets_equal(a: str, b: str) -> bool:
    import hmac
    return hmac.compare_digest((a or "").encode(), (b or "").encode())


# ================================================================ File names (Settings → File names)
def name_values(sid: int, season: int | None = None, ep: dict | None = None) -> dict:
    """What the {{tokens}} stand for: the show's, and (for a season or an episode) its season and episode."""
    s = series(sid)
    v = {"Title": s.get("title") or "", "Year": s.get("year") or "", "TMDBID": s.get("tmdbId") or ""}
    if season is not None:
        v["SeasonNumber"] = f"{season:02d}"
    if ep:
        v["EpisodeNumber"] = f"{ep['episodes'][0]:02d}"
        v["EpisodeFileName"] = os.path.splitext(os.path.basename(ep["video"]))[0] if ep.get("video") else ""
    return v


def name_templates() -> dict:
    vals = settings.load()
    return {k: str(vals.get(key) or "").strip() for k, key in naming.SETTING_KEYS.items()}


def season_template(cfg: dict, season) -> str | None:
    """The template chosen for a whole season (Show page → Templates → Season templates), or None: the show's
    `season_templates` ({"<season number>": "<template name>"}, Specials = "0")."""
    st = cfg.get("season_templates")
    try:
        name = st.get(str(int(season))) if isinstance(st, dict) else None
    except (TypeError, ValueError):
        return None
    return name if isinstance(name, str) and name else None


def template_name(cfg: dict, ep: dict, season=None) -> str:
    """Which template draws this episode's card: the episode's own, else its season's, else the show's main one, else Default.
    The one answer for drawing, card keys, the editor and the lists. season: for a saved episode record, which has no season number."""
    return ep.get("recipe") or season_template(cfg, ep.get("season") if season is None else season) or cfg.get("recipe") or "Default"


def show_templates(cfg: dict) -> list[str]:
    """The show's templates: its default first, then any others imported for it."""
    out = [cfg.get("recipe") or "Default"]
    for t in cfg.get("templates", []):
        if t not in out and os.path.exists(os.path.join(recipe_dir(), safe(t) + ".json")):
            out.append(t)
    return out


def tmdb_id(sid: int, cfg: dict | None = None) -> int | None:
    """The show's TMDB id. Sonarr's can be stale (TMDB sometimes deletes and re-creates entries,
    common for web shows), so it is checked: if it no longer exists, the show is looked up on TMDB
    by its TVDB id, then IMDb id, then exact title + year. A TMDB id typed into the show settings
    always wins. The result is remembered for a week."""
    cfg = cfg if cfg is not None else show_cfg(sid)
    if cfg.get("tmdb_id"):
        return cfg["tmdb_id"]
    s = series(sid)
    son = s.get("tmdbId") or None
    cached = cfg.get("tmdb_resolved") or {}
    if cached.get("sonarr") == son and time.time() - cached.get("at", 0) < 7 * 86400:
        return cached.get("id")
    found, how = None, ""
    try:
        if son:
            try:
                sources.tmdb_get(f"/tv/{son}")
                found, how = son, "sonarr"
            except LookupError:
                pass
        for ext, val in (("tvdb_id", s.get("tvdbId")), ("imdb_id", s.get("imdbId"))):
            if not found and val:
                r = sources.tmdb_get(f"/find/{val}", external_source=ext).get("tv_results") or []
                if r:
                    found, how = r[0]["id"], ext
        if not found:
            r = sources.tmdb_get("/search/tv", query=s["title"], first_air_date_year=s.get("year") or "").get("results") or []
            exact = [x for x in r if sources.norm(x.get("name")) == sources.norm(s["title"])]
            if exact:
                found, how = exact[0]["id"], "title"
    except Exception:  # TMDB down or no key: keep Sonarr's id for now, don't remember
        return son
    cfg["tmdb_resolved"] = {"sonarr": son, "id": found, "how": how, "at": time.time()}
    save_show_cfg(sid, cfg)
    return found


def tmdb_info(sid: int, cfg: dict) -> dict:
    """Official homepage and networks from TMDB, cached in the show's settings for a week."""
    tid = tmdb_id(sid, cfg)
    cached = cfg.get("tmdb_info") or {}
    if not tid or (cached.get("id") == tid and "origin_country" in cached and time.time() - cached.get("at", 0) < 7 * 86400):
        return cached
    try:
        j = sources.tmdb_get(f"/tv/{tid}")
        cached = {"id": tid, "at": time.time(), "homepage": j.get("homepage") or "",
                  "networks": [n.get("name") for n in j.get("networks", [])],
                  "origin_country": [c for c in j.get("origin_country") or [] if isinstance(c, str)]}  # TMDB's country codes, "GB" for a UK show
        cfg["tmdb_info"] = cached
        save_show_cfg(sid, cfg)
    except Exception as ex:  # TMDB's extra show details are a nicety: carry on with what was cached
        activitylog.add_once("errors", f"TMDB show details not refreshed: {ex.__class__.__name__}", "warn")
    return cached


_SERIES_RETRY: dict = {}  # show id -> when TMDB may be asked again after it failed to answer


def use_series(sid: int, cfg: dict | None = None, fetch: bool = False) -> bool:
    """Whether the show's seasons are called "Series". His choice in Show settings (Season or Series) wins; with none made,
    a UK show (TMDB's origin country GB) says Series and everything else Season. fetch: ask TMDB when its answer isn't kept yet."""
    cfg = show_cfg(sid) if cfg is None else cfg
    if isinstance(cfg.get("series_word"), bool):
        return cfg["series_word"]
    if cfg.get("series_word") == render.MINI:
        return False  # Miniseries is its own choice (season_mode): not Series, and TMDB is never asked
    info = cfg.get("tmdb_info") or {}
    fresh = info.get("id") and "origin_country" in info and time.time() - info.get("at", 0) < 7 * 86400
    if fetch and not fresh and time.time() > _SERIES_RETRY.get(sid, 0):
        try:
            info = tmdb_info(sid, cfg)
        except Exception:  # Sonarr or TMDB not answering: use what is kept, never stop a card from drawing
            info = cfg.get("tmdb_info") or {}
        if not ("origin_country" in info and time.time() - info.get("at", 0) < 7 * 86400):
            _SERIES_RETRY[sid] = time.time() + 600  # no answer: don't ask again for 10 minutes (cards and previews must stay quick)
    return "GB" in (info.get("origin_country") or [])


def season_mode(sid: int, cfg: dict | None = None, fetch: bool = False):
    """How the show's seasons are worded: False (Season), True (Series) or render.MINI ("mini", Miniseries). Show settings → Seasons are
    called; use_series answers the Season / Series part (Automatic included), so a Miniseries show never asks TMDB."""
    cfg = show_cfg(sid) if cfg is None else cfg
    if cfg.get("series_word") == render.MINI:
        return render.MINI
    return use_series(sid, cfg, fetch)


# ================================================================ networks -> image sources
DEFAULT_NETWORKS = [
    {"match": "*", "sources": ["z", "tmdb", "tvmaze", "frame"], "tip": "", "links": []},
]


def default_networks() -> list[dict]:
    """The built-in table: the core's rows, plus the rows and sources plugins that are on add (plugins.merge_networks)."""
    return plugins.merge_networks(DEFAULT_NETWORKS)


def networks() -> list[dict]:
    saved = read_json(dpath("networks.json"), None)  # a table he saved is used as it is
    return default_networks() if saved is None else saved


# ================================================================ progress tracking
# SxxEyy, plus a double episode's end: S08E07-08, S38E06-E07 or S01E01E02. The end must follow straight on,
# so a title that starts with a number ("S03E06 - 99 Ships") isn't read as episodes 6 to 99.
EP_RANGE = re.compile(r"S(\d{1,2})E(\d{1,3})(?:(?:-E?|E)(\d{1,3}))?", re.I)


def name_prefix(filename: str) -> str:
    """The show part of a file name: everything before SxxEyy, normalised
    ("Cosmos (2014) - S01E01 - ..." -> "cosmos2014")."""
    m = EP_RANGE.search(filename)
    return sources.norm(filename[:m.start()]) if m else ""


PART_MARK = re.compile(r"\s*\((?:part\s*)?\d+\)\s*$", re.I)


def join_titles(titles: list[str]) -> str:
    """A double episode's title: "A + B", or just "A" when the parts share a name
    ("All Good Things... (1)" + "All Good Things... (2)" -> "All Good Things...")."""
    titles = list(dict.fromkeys(titles))
    bare = {PART_MARK.sub("", t).strip() for t in titles}
    if len(titles) > 1 and len(bare) == 1:
        return bare.pop()
    return " + ".join(titles)


def count_eps(folder: str, prefixes: set | None = None, since: float = 0) -> set:
    """Episode numbers that have a file in folder. With prefixes, only files named for this
    show count (so a Z folder holding another show's cards, e.g. Cosmos (2014) cards in the
    folder matched to Cosmos (1980), isn't counted)."""
    found = set()
    if not os.path.isdir(folder):
        return found
    for f in os.listdir(folder):
        m = EP_RANGE.search(f)
        if prefixes and m and m.start() > 0 and name_prefix(f) not in prefixes:
            continue
        if m and f.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
            if since and os.path.getmtime(os.path.join(folder, f)) < since:  # made before the show was reset
                continue
            a = int(m.group(2))
            b = int(m.group(3)) if m.group(3) else a
            found.update(range(a, max(a, b) + 1))
    return found


def ready_for_cards(sid: int, efiles: list[dict], cards: dict) -> list[dict]:
    """Episodes downloaded after the show's newest card that have no card yet ("Ready for cards" on the
    Shows page). Older gaps are left out: they're backlog, or episodes deliberately not carded.
    Only for shows with an episode that aired in the last 30 days (the caller also requires a started,
    continuing show)."""
    newest = max(((sn, max(eps)) for sn, eps in cards.items() if eps), default=None)
    if newest is None:
        return []
    due = []
    for f in efiles:
        m = EP_RANGE.search(os.path.basename((f.get("relativePath") or "").replace("\\", "/")))
        if not m:
            continue
        sn, a = int(m.group(1)), int(m.group(2))
        b = int(m.group(3)) if m.group(3) else a
        if sn == 0 or (sn, a) <= newest or set(range(a, b + 1)) <= cards.get(sn, set()):
            continue
        due.append({"season": sn, "episodes": list(range(a, b + 1)), "added": f.get("dateAdded") or "",
                    "code": f"S{sn:02d}E{a:02d}" + (f"-E{b:02d}" if b > a else "")})
    if due:  # titles and air dates from Sonarr (one call, only for shows with something due)
        try:
            eps = sonarr("/episode", seriesId=sid)
        except HTTPException:
            return []  # can't check when it last aired
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        month_ago = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 30 * 86400))
        if not any(month_ago <= (e.get("airDateUtc") or "") <= now for e in eps):
            return []  # nothing aired in the last month
        titles = {(e["seasonNumber"], e["episodeNumber"]): e.get("title") or "" for e in eps}
        aired = {(e["seasonNumber"], e["episodeNumber"]): e.get("airDateUtc") or "" for e in eps}
        for d in due:
            d["aired"] = aired.get((d["season"], d["episodes"][0]), "")
            t = join_titles([titles.get((d["season"], n), "") for n in d["episodes"]])
            d["title"] = t
            d["tba"] = not t.strip(" +") or t.strip().upper() == "TBA"  # Sonarr's placeholder: wait for the real title
    return sorted(due, key=lambda d: (d["season"], d["episodes"][0]))


def aired_not_downloaded(sid: int, due: list[dict]) -> list[dict]:
    """This show's episodes from Sonarr's calendar that aired in the last 2 days but aren't downloaded yet.
    Episodes that haven't aired are left out. One calendar call is shared by every show: the dates are
    whole days, so the request (and Sonarr's 60-second cache) is the same for the whole scan."""
    start = time.strftime("%Y-%m-%d", time.localtime(time.time() - 2 * 86400))
    end = time.strftime("%Y-%m-%d", time.localtime(time.time() + 86400))  # Sonarr's dates are UTC: allow a day
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    try:
        cal = sonarr("/calendar", start=start, end=end)
    except HTTPException:
        return []
    listed = {(d["season"], n) for d in due for n in d["episodes"]}
    # an episode whose card is already saved (before its video arrived) or marked done isn't waiting for anything
    handled = {c for c, v in show_cfg(sid).get("episodes", {}).items() if v.get("saved_at") or v.get("skip")}
    out = []
    for e in cal:
        sn, n = e.get("seasonNumber", 0), e.get("episodeNumber", 0)
        air = e.get("airDateUtc") or ""
        if e.get("seriesId") != sid or e.get("hasFile") or sn == 0 or (sn, n) in listed or not air or air > now:
            continue
        if any(m and int(m.group(1)) == sn and int(m.group(2)) <= n <= int(m.group(3) or m.group(2))
               for m in map(EP_RANGE.search, handled)):
            continue
        t = (e.get("title") or "").strip()
        out.append({"season": sn, "code": f"S{sn:02d}E{n:02d}", "title": t,
                    "tba": not t or t.upper() == "TBA", "air": air})
    return sorted(out, key=lambda d: d["air"])


def progress_one(sid: int, save: bool = False) -> dict:
    s = series(sid)
    cfg = show_cfg(sid)
    z = z_folder(sid, cfg)
    seasons = {}
    skipped: dict = {}
    for code, e in cfg.get("episodes", {}).items():
        m = EP_RANGE.search(code)
        if e.get("skip") and m:
            a = int(m.group(2)); b = int(m.group(3)) if m.group(3) else a
            skipped.setdefault(int(m.group(1)), set()).update(range(a, b + 1))
    try:  # how this show's video files are named, to recognise its own cards
        efiles = sonarr("/episodefile", seriesId=sid)
    except HTTPException:
        efiles = []
    prefixes = {name_prefix(os.path.basename((f.get("relativePath") or "").replace("\\", "/"))) for f in efiles} - {""}
    # Settings option: a show marked finished counts the cards beside its videos in TV Shows as done
    # (their originals are kept zipped in the Backup folder, so they aren't looked for in Cards). With no Backup folder
    # (Settings → Folders) there are no Cards folders to count, so every show does the same, and a card
    # saved before its video arrived counts from the saved mark in the show's settings
    # (a Title card name that starts with "/" (File names) puts cards at the top of Backup, outside the show's Cards
    # folder, so the saved marks count there too)
    tpl = name_templates()["titlecard"]
    no_backup = not settings.backup_on()
    use_marks = no_backup or (tpl.startswith(("/", "\\")) and not naming.problem(tpl, "titlecard"))
    tv_cards: dict = {}
    if use_marks:
        for code, e in cfg.get("episodes", {}).items():
            m = EP_RANGE.search(code)
            if e.get("saved_at") and m:
                a = int(m.group(2)); b = int(m.group(3)) if m.group(3) else a
                tv_cards.setdefault(int(m.group(1)), set()).update(range(a, b + 1))
    if (cfg.get("finished") is True or no_backup):  # finished shows: cards beside the videos count as done
        for f in efiles:
            v = video_path(sid, f)
            m = EP_RANGE.search(os.path.basename(v or ""))
            if v and m and any(os.path.exists(os.path.splitext(v)[0] + x) for x in (".jpg", "-thumb.jpg")):  # Plex's name, or the earlier one
                a = int(m.group(2)); b = int(m.group(3)) if m.group(3) else a
                tv_cards.setdefault(int(m.group(1)), set()).update(range(a, b + 1))
    all_cards: dict = {}  # season -> episode numbers with a card (or marked done)
    for sn, files in s["season_files"].items():
        if int(sn) == 0 or not files:
            continue
        sds = season_folders(sid, int(sn))
        cards = set().union(*(count_eps(d, prefixes, cfg.get("reset_at", 0)) for sd in sds for d in sources.zdirs(z, "cards", sd))) if z else set()
        cards |= skipped.get(int(sn), set())  # episodes marked done without a card
        cards |= tv_cards.get(int(sn), set())
        all_cards[int(sn)] = cards
        stills = set().union(*(count_eps(d) for sd in sds for d in sources.zdirs(z, "stills", sd))) if z else set()
        seasons[sn] = {"episodes": files, "cards": min(len(cards), files), "stills": min(len(stills), files)}
    eps = sum(v["episodes"] for v in seasons.values())
    cards = sum(v["cards"] for v in seasons.values())
    continuing = (s.get("status") or "").lower() == "continuing"
    due = ready_for_cards(sid, efiles, all_cards) if cfg.get("finished") is not True and continuing else []
    stills = sum(v["stills"] for v in seasons.values())
    ended = (s.get("status") or "").lower() == "ended"  # only finished automatically once the show has stopped airing
    state = (
             # finished: True = marked finished, False = marked NOT finished (overrides the automatic
             # check), missing = automatic (every card made and the show has ended)
             "done" if cfg.get("finished") is True or (cfg.get("finished") is None and eps and cards >= eps and ended)
             else "progress" if cards else "todo")
    rec = {"id": sid, "title": s["title"], "poster": s["poster"], "network": s["network"], "status": s.get("status"), "z_folder": z,
           "episodes": eps, "cards": cards, "stills": stills, "state": state, "due": due if state == "progress" else [],
           "aired": aired_not_downloaded(sid, due) if state == "progress" and continuing else [], "airing": not ended, "seasons": seasons,
           "updated": time.strftime("%Y-%m-%d %H:%M")}
    if save:
        allp = read_json(dpath("progress.json"), {})
        allp[str(sid)] = rec
        write_json(dpath("progress.json"), allp)
    return rec


# A full scan of Sonarr: every show's counts, new shows, status changes. Runs every night at SCAN_HOUR (the
# container's TZ) and from Settings → Library → Scan Sonarr now.
SCAN_HOUR = 3


def _local_tz():
    try:
        return ZoneInfo(os.environ.get("TZ") or "UTC")
    except Exception:
        return timezone.utc


# what the scan running now is doing (for the running toast): shows done, of how many, and the one being scanned
_SCAN_LOCK = threading.Lock()
_SCAN: dict = {"running": False}


def scan_all(by: str) -> list:
    """One scan at a time: a second one (the button while the nightly scan runs) is refused."""
    if not _SCAN_LOCK.acquire(blocking=False):
        raise HTTPException(409, "A Sonarr scan is already running.")
    try:
        _SCAN.clear(); _SCAN.update(running=True, by=by, done=0, total=0, show="")
        out = {}
        series = all_series(refresh=True)
        _SCAN["total"] = len(series)
        for i, s in enumerate(series):
            _SCAN.update(done=i, show=s["title"])
            try:
                out[str(s["id"])] = progress_one(s["id"])
            except Exception:
                continue
        write_json(dpath("progress.json"), out)
        write_json(dpath("scan.json"), {"at": datetime.now(_local_tz()).strftime("%Y-%m-%d %H:%M"), "by": by, "shows": len(out)})
        return list(out.values())
    finally:
        _SCAN.clear(); _SCAN["running"] = False
        _SCAN_LOCK.release()


def _nightly_scan_loop():
    while True:
        tz = _local_tz()
        now = datetime.now(tz)
        nxt = now.replace(hour=SCAN_HOUR, minute=0, second=0, microsecond=0)
        if nxt <= now:
            nxt += timedelta(days=1)
        # measured in UTC, so a daylight-saving change that night doesn't move it by an hour
        time.sleep(max(60, (nxt.astimezone(timezone.utc) - now.astimezone(timezone.utc)).total_seconds()))
        try:
            n = len(scan_all("nightly"))
            print(f"CardForge: nightly Sonarr scan: {n} shows", flush=True)
        except Exception as ex:
            print("CardForge: nightly Sonarr scan failed:", ex, flush=True)


@app.on_event("startup")
def _nightly_scan_start():
    threading.Thread(target=_nightly_scan_loop, daemon=True).start()


# What Clear image cache can remove (DATA_DIR/imgcache plus saved images Backup holds copies of) is measured every hour; when it grows past the limit set in Settings →
# Image cache (CACHE_ALERT_MB, 1024 MB unless changed) a notification says so, once. It's sent again only after the cache
# has been under the limit (e.g. cleared) and grown past it again. A limit saved earlier in GB (CACHE_ALERT_GB) still counts,
# as 1024 MB per GB, until a size is saved in MB.
def cache_alert_mb() -> float:
    vals = settings.load()
    try:
        mb = float(vals.get("CACHE_ALERT_MB") or 0) or float(vals.get("CACHE_ALERT_GB") or 1) * 1024
    except ValueError:
        mb = 1024.0
    return mb if mb > 0 else 1024.0


def cache_alert_check() -> dict | None:
    """Sends the notification if the cache has just passed the limit; returns what was sent, or None."""
    mb = cache_alert_mb()
    size, state = clearable_total(), read_json(dpath("imgcache-alert.json"), {})
    if size < mb * 1024 ** 2:  # MB as Settings shows sizes: 1 MB = 1024 × 1024 bytes
        if state.get("sent"):
            write_json(dpath("imgcache-alert.json"), {"sent": False})  # under again: the next time past it is told
        return None
    if state.get("sent"):
        return None
    r = push.send("CardForge", f"Image cache and clearable images have exceeded {mb:,.10g} MB.", "/#/settings/cache", "imgcache")
    if r["sent"]:  # only marked as told once a device got it (with no devices on, it's tried again next hour)
        write_json(dpath("imgcache-alert.json"), {"sent": True, "at": datetime.now(_local_tz()).strftime("%Y-%m-%d %H:%M"), "bytes": size})
    return r


def _cache_alert_loop():
    time.sleep(120)  # first check shortly after start-up, then every hour
    while True:
        try:
            cache_alert_check()
        except Exception as ex:
            print("CardForge: image cache check failed:", ex, flush=True)
        time.sleep(3600)


@app.on_event("startup")
def _cache_alert_start():
    threading.Thread(target=_cache_alert_loop, daemon=True).start()


# ================================================================ API: stills


# ---- Real picture sizes for the image picker: only the start of each picture is read, enough for Pillow to know its size


# ---- Remove logo (logoremove.py): the marked areas are filled on a copy; the downloaded original is never written over


# ================================================================ API: render / save


SAVE_PLACES = ("backup", "tv", "mediux")  # the places a card goes (Settings → Folders): Backup, TV Shows, Mediux Upload


def save_info(sid: int) -> dict:
    """The few things of a show that saving a card reads (what api_show gives for them, worked out the same way), without
    the rest of the show page: no posters, templates or links."""
    cfg = show_cfg(sid)
    title = series(sid)["title"]  # 404 for a show that isn't in Sonarr, as api_show does
    tid = tmdb_id(sid, cfg)
    return {"z_folder": z_folder(sid, cfg), "tmdb_id": tid,
            "mediux_folder": cfg.get("mediux_folder") or mediux_default_folder(sid, title)}


def _still_is_ours(path: str, ep: dict) -> bool:
    """A Backup still file that belongs to this episode: S01E10 is not S01E100, and a single-episode S01E01 is not S01E01-02."""
    m = re.match(r"s(\d+)e(\d+)(?:-(\d+))?", os.path.basename(path).lower())
    return bool(m) and int(m.group(2)) == ep["episodes"][0] and (m.group(3) is None or int(m.group(3)) == ep["episodes"][-1])


def _still_blocker(ep: dict) -> tuple[str, str] | None:
    """Why a card can't be drawn from this episode's image: ("nostill", text) when none is chosen, ("bad", text) when the file is gone."""
    if not ep.get("still"):
        return "nostill", f"{ep['code']}: choose a still first"
    if not os.path.exists(ep["still"].get("path") or ""):  # the card would be drawn as a grey "No still chosen." canvas
        return "bad", f"{ep['code']}: not saved, its image file is missing. Choose the image again."
    return None


def _tv_blocker() -> tuple[str, str] | None:
    """No TV Shows folder set: nothing is saved, whichever places were chosen."""
    if not settings.tv_dir():
        return "bad", "Set the TV Shows folder first (Settings \u2192 Folders)."
    return None


def _save_env() -> dict:
    """The folder checks a save makes (Backup and Mediux Upload set and reachable): the preview asks once per season, not per episode."""
    return {"backup": settings.backup_on() and os.path.isdir(settings.COVERS), "mediux": mediux_folder_ok()}


def _save_targets(sid: int, ep: dict, want: set, cfg: dict, season_dir: str, env: dict | None = None) -> dict:
    """Where a card would be written, decided exactly as save_one writes it (and the save preview reports it), without
    writing, making a folder, or asking TMDB. cfg is save_info's answer (z_folder, mediux_folder).
    backup: {on, z (folder name, planned when the show has none), make (the show has no Backup folder yet: save_one makes
    one), new (that folder isn't on disk yet), path}; tv: the file or None; mediux: the file or None; notes: what can't be reached."""
    notes = []
    env = env or _save_env()
    backup_ok = "backup" in want and env["backup"]
    if "backup" in want and settings.backup_on() and not backup_ok:
        notes.append("Not saved to Backup: the folder isn't reachable.")
    z = cfg["z_folder"] if backup_ok else None
    make = bool(backup_ok and not z)
    if make:
        z = new_z_name(sid)
    bk = {"on": bool(z), "z": z, "make": make, "new": make and not os.path.isdir(os.path.join(settings.COVERS, z)), "path": None}
    if z:
        bk["path"] = ep["z_card_path"] or card_backup_path(z, season_dir, ep["card_name"], ep["card_top"])  # over the card already there
    tv_root = os.path.realpath(settings.TV) + os.sep
    tv = None
    if "tv" not in want:
        pass  # TV Shows switched off for this save: nothing is written beside the video or made in the season folder
    elif ep["video"] and os.path.realpath(ep["video"]).startswith(tv_root) and os.path.exists(ep["video"]):
        tv = ep["y_path"]  # beside the video, named like it (as Plex reads it) unless File names says otherwise
    elif ep.get("placeholder") and ep.get("y_path") and os.path.realpath(ep["y_path"]).startswith(tv_root):
        tv = ep["y_path"]  # no video yet: into the season folder (made if needed)
    # a copy for Mediux Upload, to upload by hand on mediux.io (apps can't publish there); optional: with no folder set,
    # or one that isn't reachable, there's no copy and nothing to fall back to
    mx = card_mx_path(cfg["mediux_folder"], season_dir, ep["card_name"], ep["card_top"], make=False) if "mediux" in want and env["mediux"] else None
    if "mediux" in want and settings.mediux_on() and not mx:
        notes.append("Not saved to Mediux Upload: the folder isn't reachable.")
    return {"backup": bk, "tv": tv, "mediux": mx, "notes": notes}


def _still_removals(ep: dict, have: list, zs: str) -> list[str]:
    """The older still files a new one replaces (another name or format), except the file the picture was made from."""
    keep = os.path.realpath(ep["still"].get("original") or "")  # the picture a logo was removed from may be this file
    return [old["ref"] for old in have if os.path.realpath(old["ref"]) not in (os.path.realpath(zs), keep)]


def _still_plan(ep: dict, have: list, z: str, season_dir: str, replace_still: bool, fresh: bool = True) -> dict:
    """What a save does with the picture in Backup's Stills: {write, zs, remove}. `have` are this episode's own stills there
    (exact, no alternates, _still_is_ours). Untouched when the same picture is already there; a different picture (another
    image chosen, or a logo-removed one) replaces the one there. fresh=False (the preview) may reuse a recent file comparison."""
    edited = bool(ep["still"].get("logo_removed"))
    chosen = ep["still"]["path"]
    # (the pictures are only compared when the answer can change what happens: not for a logo-removed one, which is written anyway)
    write = edited or not have or (replace_still and not any(os.path.realpath(h["ref"]) == os.path.realpath(chosen) or stillstidy._same_file(chosen, h["ref"], fresh=fresh) for h in have))
    ext = os.path.splitext(chosen)[1].lower() or ".jpg"
    tag = f"S{ep['season']:02d}E{ep['episodes'][0]:02d}" + (f"-{ep['episodes'][-1]:02d}" if len(ep["episodes"]) > 1 else "")
    zs = sources.zdir(z, "stills", season_dir, tag + ext)
    return {"write": write, "zs": zs, "remove": _still_removals(ep, have, zs) if write else [], "have": have}


PLACE_LABELS = {"backup": "Backup", "tv": "TV Shows", "mediux": "Mediux Upload"}


def save_one(sid: int, ep: dict, places: set | None = None, replace_still: bool = True, expect: dict | None = None) -> dict:
    """replace_still: a different image than the one already in Backup's Stills replaces it (Automatic cards pass False: they never overwrite).
    expect: what the save preview saw of each card file ({place: {exists, size, mtime}}); a place whose file is different now is
    left alone, with a note (a card that changed after the preview is never replaced). None (Automatic cards, older pages): no check."""
    want = set(SAVE_PLACES) if places is None else set(places)  # the places this save may write to; the others are left alone
    cfg = save_info(sid)
    blocked = _still_blocker(ep)
    if blocked:
        raise HTTPException(400, blocked[1])
    img, warn = render_ep(sid, ep)
    missing = [x for x in warn if x.startswith("Font not found")]
    if missing:
        raise HTTPException(400, f"{ep['code']}: not saved, a font is missing ({missing[0].split(':')[1].split('(')[0].strip()}). Upload it under Design \u2192 Fonts.")
    needs = [x for x in warn if x.startswith(plugins.NEEDS_PREFIX)]
    if needs:  # the template's plugin is off, not loaded or not installed: nothing is saved (the preview drew the normal layout)
        raise HTTPException(409, f"{ep['code']}: not saved. {needs[0]}")
    blocked = _tv_blocker()
    if blocked:
        raise HTTPException(400, blocked[1])
    sdirs = season_folders(sid, ep["season"])
    season_dir = sdirs[0]  # the season folder in Backup and Mediux Upload (File names → Season folder, else "Season 03")
    data = render.jpg_bytes(img)  # encoded once, written to every place below
    written, notes = [], []
    still_kept = False
    main_copy = None  # the copy whose size and checksum are kept, to notice later if it was changed outside CardForge: the one beside the video (where Plex reads it), else the Backup one
    T = _save_targets(sid, ep, want, cfg, season_dir)  # Backup (optional), TV Shows, Mediux Upload: where this card goes
    notes += T["notes"]
    z, z_created = (T["backup"]["z"] if T["backup"]["on"] else None), False
    if T["backup"]["make"]:  # no Backup folder for this show yet: make one rather than leave the card out
        z, z_created = ensure_z_folder(sid)
        if z:  # (None when the share went away just now: Backup is then skipped, not an error)
            T["backup"]["path"] = ep["z_card_path"] or card_backup_path(z, season_dir, ep["card_name"], ep["card_top"])
    late, late_path = [], {}  # places left alone because their file is not what the preview saw (and where it lies)
    if expect is not None:
        for k, path in (("backup", T["backup"]["path"] if z else None), ("tv", T["tv"]), ("mediux", T["mediux"])):
            if path and isinstance(expect.get(k), dict) and _place_stat(path) != {x: expect[k].get(x) for x in ("exists", "size", "mtime")}:
                late.append(k)
                late_path[k] = path
                notes.append(f"{PLACE_LABELS[k]}: Changed since the preview. Not replaced.")
        if "backup" in late:
            z = None  # nothing in Backup is touched, the picture kept in Stills included
        if "tv" in late:
            T["tv"] = None
        if "mediux" in late:
            T["mediux"] = None
    if z:
        zc = T["backup"]["path"]
        render.save_bytes(data, zc)
        written.append(zc)
        main_copy = zc
        # keep the still in Stills: untouched when the same picture is already there; a different picture (another image
        # chosen, or a logo-removed one) replaces the one there. Alternates (-alt, a letter) and a double episode's file
        # are never "the one there" (exact=True, alts=False), so a save can't replace or delete them
        have = [h for h in sources.z_still(z, ep["season"], ep["episodes"][0], sdirs, alts=False, exact=True) if _still_is_ours(h["ref"], ep)]
        plan = _still_plan(ep, have, z, season_dir, replace_still)
        if plan["write"]:
            src = ep["still"]["path"]  # the image the card is drawn from, so a logo-removed picture is backed up as it looks now
            zs = plan["zs"]
            os.makedirs(os.path.dirname(zs), exist_ok=True)
            orig = ep["still"].get("original")
            if orig and os.path.isfile(orig) and os.path.realpath(orig) == os.path.realpath(zs) and os.path.realpath(src) != os.path.realpath(zs):
                # the picture this one was made from is the very file about to be replaced (it lives in Backup after
                # "Clear image cache"): keep it in data/stills first and point the episode at that copy
                with open(orig, "rb") as f:
                    kept_copy = sources.cache_bytes(f.read(), os.path.splitext(orig)[1].lower() or ".jpg")
                cfg_now = show_cfg(sid)
                st_now = ((cfg_now.get("episodes") or {}).get(ep["code"]) or {}).get("still") or {}
                if st_now.get("original") == orig:
                    st_now["original"] = kept_copy
                    save_show_cfg(sid, cfg_now)
                ep["still"]["original"] = kept_copy
            shutil.copy2(src, zs)
            still_kept = True  # the picture is kept in Backup too, but it isn't a place the card goes
            for old in _still_removals(ep, have, zs):  # the still this one replaces (fine to overwrite), when it has another name or format
                try:
                    os.remove(old)
                except OSError:
                    pass
    if T["tv"]:
        render.save_bytes(data, T["tv"])
        written.append(T["tv"])
        main_copy = T["tv"]
    mx = T["mediux"]
    done_mx = False
    if mx:
        render.save_bytes(data, mx)
        done_mx = True
    keep_record = False
    if expect is not None and (ep.get("saved_file") or {}).get("path"):
        # a save that leaves TV Shows out (not ticked, or changed since the preview) must not replace the record of the card
        # beside the video with one of the Backup copy: the untouched TV file would then look fine (or its "changed outside
        # CardForge" flag would vanish) though nobody looked at it
        tv_there = _save_targets(sid, ep, set(want) | {"tv"}, cfg, season_dir)["tv"]
        keep_record = bool(tv_there) and tv_there not in written and ep["saved_file"]["path"] == tv_there
    file_rec = {} if keep_record else saved_file_update(main_copy, data)
    if late and not keep_record:
        # a file that turned up (or changed) after the preview was left alone, and no earlier record vouches for it: the saved
        # file is recorded against that path with the card just drawn, so it is found to differ ("File changed outside CardForge",
        # offered again in the save list, unticked) instead of the episode looking saved and clean with a file nobody checked.
        # Beside the video is the one that matters (Plex reads it); Backup counts only when nothing else was written for the check
        flag = late_path.get("tv") or (late_path.get("backup") if main_copy is None else None)
        if flag:
            file_rec = {"saved_file": {"path": flag, "size": len(data), "mtime": 0, "sha1": hashlib.sha1(data).hexdigest()}}
    # Known gap: when TV Shows is the only place chosen and its file turned up late, nothing was written, so nothing is recorded here
    # (no flag): the next save list offers that card as Replace, ticked (not unticked as a flag would make it). Not changed on purpose.
    if (places is None and not late) or written or done_mx:  # a save that reached nowhere (every place chosen was unreachable) isn't marked saved
        set_ep(sid, ep["code"], saved_at=time.strftime("%Y-%m-%d %H:%M"), saved_key=design_key(sid, ep, show_cfg(sid)),
               saved_name=card_id(ep), **file_rec)
    _log_saved(sid, ep, written, done_mx, notes, still_kept)
    return {"code": ep["code"], "written": written, "places": len(written) + (1 if done_mx else 0), "warnings": warn, "notes": notes, **({"z_created": z} if z_created else {})}


def _log_saved(sid: int, ep: dict, written: list, done_mx: bool, notes: list, still_kept: bool = False) -> None:
    """Settings → Logs → Activity: one line for a saved card (and a warning line for a place it couldn't reach)."""
    try:
        title = (series(sid) or {}).get("title", "") or ""
    except Exception:
        title = ""
    places = len(written) + (1 if done_mx else 0)  # the card's copies: Backup, TV Shows, Mediux Upload (the kept still isn't one)
    extra = ", and the image kept in Backup" if still_kept and places else ""
    def more():  # Verbose logging: where the files went (only worked out while it is on)
        out = [f"Written: {p}" for p in written]
        if done_mx:
            out.append("Written: Mediux Upload copy")
        if ep.get("card_name"):
            out.append(f"Card file name: {ep['card_name']}")
        if still_kept and places:
            out.append("Also kept the episode's image in Backup")
        return out + [f"Note: {n}" for n in notes]
    activitylog.add("activity", f"Saved card {ep['code']} ({places} {'place' if places == 1 else 'places'}{extra})" if places else f"Card {ep['code']}: nothing was written", "info" if places else "warn", title, more)
    for n in notes:
        activitylog.add("activity", f"{ep['code']}: {n}", "warn", title)


def plex_refresh(sid: int, season: int, codes: list[str]) -> str:
    """Asks the media server (Plex, Jellyfin or Emby: Settings → Connections) to refresh one season. The name stays plex_refresh
    and the log category "plex" so nothing that calls it, or earlier log lines, changes."""
    msg = _media_refresh(sid, season, codes)
    ok = msg.startswith(f"{mediaserver.server_name()} refresh requested")
    try:
        title = (series(sid) or {}).get("title", "") or ""
    except Exception:
        title = ""
    activitylog.add("plex", msg, "info" if ok else "warn", title,
                    lambda: [f"Server: {mediaserver.server_name()}", f"Season: {season}", "Episodes: " + (", ".join(codes) if codes else "the whole season"), f"Answer: {msg}"])
    return _short_refresh(msg)  # Logs keep the full line; what the page shows in a popup is the short one


def _short_refresh(msg: str) -> str:
    """"Plex refresh requested for season 1. Choosing the new card: episode 1: chosen; episode 2: already chosen." becomes
    "Plex refreshed season 1. 1 new card selected." (episodes it couldn't choose: ", 1 not found"). Any other line (a failure) is left as it is."""
    m = re.match(r"(.+?) refresh requested for (Specials|season \d+)\.(?: Choosing the new card: (.*)\.)?$", msg)
    if not m:
        return msg
    out = f"{m.group(1)} refreshed {m.group(2)}."
    if m.group(3):
        parts = m.group(3).split("; ")
        chosen = sum(p.endswith(": chosen") for p in parts)
        bad = sum(not p.endswith((": chosen", ": already chosen")) for p in parts)
        if chosen or bad:
            out += f" {chosen} new card{'' if chosen == 1 else 's'} selected" + (f", {bad} not found" if bad else "") + "."
    return out


def media_show_ref(sid: int) -> dict:
    """What the media server needs to find a show: its TMDB and TVDB ids and its name (the show settings' Plex title, if one is set).
    It writes nothing and asks TMDB nothing (unlike api_show), as this may run beside the next save."""
    cfg, ser = show_cfg(sid), series(sid)
    return {"tmdb": cfg.get("tmdb_id") or (cfg.get("tmdb_resolved") or {}).get("id") or ser.get("tmdbId"), "tvdb": ser.get("tvdbId"),
            "title": cfg.get("plex_title") or ser["title"], "title_set": bool(cfg.get("plex_title"))}


def _media_refresh(sid: int, season: int, codes: list[str]) -> str:
    srv = mediaserver.active()
    name = mediaserver.server_name()
    if srv is None:
        return f"{name} not set up (Settings) - refresh skipped."
    try:
        ref = media_show_ref(sid)
    except Exception as ex:  # Sonarr (or TMDB) failed, not the media server
        return f"{name} refresh skipped: Sonarr didn't answer ({type(ex).__name__}), so the show couldn't be looked up."
    try:
        show = srv.find_show(ref)
        if not show:
            return f"{name}: no show called '{ref['title']}' (set the {name} title in the show settings)."
        plex_season = srv.find_season(show, season)
        srv.refresh_season(plex_season)
        msg = f"{name} refresh requested for Specials." if season == 0 else f"{name} refresh requested for season {season}."
        if codes and hasattr(srv, "pick_local_cards") and settings.load().get("PLEX_PICK_CARD") != "off":  # Settings → Connections, Plex only, on unless switched off
            nums = [int(m.group(1)) for m in (re.match(r"[sS]\d+[eE](\d+)", c) for c in codes) if m]
            msg += " Choosing the new card: " + "; ".join(srv.pick_local_cards(plex_season, nums)) + "."
        return msg
    except Exception as ex:
        return srv.explain(ex, "refresh", {"label": "Specials" if season == 0 else f"season {season}"})


# Saves in progress (a season save, one card): "Clear image cache" never moves stills while one runs (stills_tidy)
_SAVING_LOCK = threading.Lock()
_SAVING = {"n": 0, "tidy": False}


def _place_of(path: str | None) -> str | None:
    """Which place a card file belongs to ("tv", "backup" or "mediux"), from where it lies; None when it is in none of them."""
    if not path:
        return None
    real = os.path.realpath(path)
    for key, root, on in (("tv", settings.TV, bool(settings.TV)), ("backup", settings.COVERS, settings.backup_on()), ("mediux", settings.MEDIUX, settings.mediux_on())):
        if on and root and real.startswith(os.path.realpath(root) + os.sep):
            return key
    return None


def _place_stat(path: str | None) -> dict | None:
    """A card file as it is now, for the save preview's `expect` (and the late-change check): {exists, size, mtime}; None for no place."""
    if not path:
        return None
    try:
        st = os.stat(path)
    except OSError:
        return {"exists": False, "size": 0, "mtime": 0}
    return {"exists": True, "size": st.st_size, "mtime": int(st.st_mtime)}


# ================================================================ API: styles, fonts, assets


def _images_in(node, out: set):
    """Every picture a template names (overlays, textures...): the "image" values anywhere in its JSON."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "image" and isinstance(v, str) and v:
                out.add(v)
            else:
                _images_in(v, out)
    elif isinstance(node, list):
        for v in node:
            _images_in(v, out)


def _card_zip(z, name: str, fonts: bool = False) -> None:
    """What Download template puts in a card template's zip (also what its Backup copy holds, without fonts)."""
    r = load_recipe(name)
    pics: set = set()
    _images_in(r, pics)

    def assets(z):
        for pic in sorted(pics):
            f = render.find_file(pic, render.ASSET_DIRS)
            if f and os.path.isfile(f):
                z.write(f, "assets/" + os.path.basename(f))
    templatestore.zip_into(CARDS, z, name, r, list(render.recipe_fonts(r)), assets,
                           (lambda f: templatestore.font_file_in(f, render.resolve_font, render.FONT_DIRS)) if fonts else None)


def _recipe_renamed(old: str, new: str | None) -> None:
    """Shows that used a card template follow it to its new name, or let it go when it's deleted (new is None)."""
    for f in glob.glob(dpath("shows", "*.json")):
        c = read_json(f, {})
        if new is None:
            if c.get("recipe") == old:
                c.pop("recipe")
        else:
            if c.get("recipe") == old:
                c["recipe"] = new
        c["templates"] = [t for t in (new if t == old else t for t in c.get("templates", [])) if t is not None]
        if isinstance(c.get("season_templates"), dict):
            st = {k: (new if v == old else v) for k, v in c["season_templates"].items()}
            st = {k: v for k, v in st.items() if v is not None}
            if st:
                c["season_templates"] = st
            else:
                c.pop("season_templates")
        for e in (c.get("episodes") or {}).values():
            if isinstance(e, dict) and e.get("recipe") == old:
                if new is None:
                    e.pop("recipe")
                else:
                    e["recipe"] = new
        write_json(f, c)
    _first_follow(old, new)


def backup_template_dir(sid: int, cfg: dict | None = None) -> str | None:
    """The Template folder in a show's Backup folder, for a copy of its templates. Only a show whose Backup folder is already
    there gets one (none is made for it); None otherwise, when Backup is off or unreachable, or the show has no folder."""
    if not settings.backup_on() or not os.path.isdir(settings.COVERS):
        return None
    try:
        z = z_folder(sid, cfg)
    except Exception:
        return None
    if not z or not os.path.isdir(os.path.join(settings.COVERS, z)):
        return None
    return sources.zdir(z, "template")


def _backup_template_dirs(name: str, poster: bool) -> list[str]:
    """Template folders of every show that uses the template `name`: a card template in its offer list or default, a poster
    template when one of the show's posters is designed with it. A template no show uses has no Backup copy."""
    sids: list[int] = []
    if poster:
        for key, _saved in postertemplates._posters_using(name):
            m = re.match(r"tv-(\d+)", key)
            if m and int(m.group(1)) not in sids:
                sids.append(int(m.group(1)))
    else:
        for f in sorted(glob.glob(os.path.join(settings.DATA, "shows", "*.json"))):
            cfg = read_json(f, {})
            stem = os.path.basename(f)[:-5]
            if stem.isdigit() and safe(name) in {safe(t) for t in show_templates(cfg)}:
                sids.append(int(stem))
    out = []
    for sid in sids:
        d = backup_template_dir(sid)
        if d and d not in out:
            out.append(d)
    return out


def _backup_flat_dirs(name: str) -> set[str]:
    """The Template folders where a card template's Backup copy goes straight into the folder, with no subfolder named after
    the template: those of the shows whose own (default) template it is. Other templates, and poster templates, get a folder
    of their own so their files (assets/, fonts.txt) never replace each other."""
    out = set()
    for f in sorted(glob.glob(os.path.join(settings.DATA, "shows", "*.json"))):
        cfg = read_json(f, {})
        stem = os.path.basename(f)[:-5]
        if stem.isdigit() and cfg.get("recipe") and safe(cfg["recipe"]) == safe(name) != "Default":
            d = backup_template_dir(int(stem))
            if d:
                out.add(d)
    return out


CARDS = templatestore.Kind("template", recipe_dir, safe, lambda n: psd_copy("cards", n), protected=("Default",),
                           retarget=_recipe_renamed, build_zip=_card_zip, backup_dirs=lambda n: _backup_template_dirs(n, False), backup_flat_dirs=_backup_flat_dirs,
                           backup_fonts=True, builtin_font=lambda f: os.path.exists(os.path.join(render.FONT_DIRS[1], f)))


# Design -> Fonts previews are drawn with the name of the show a font was FIRST added to. CardForge has no record of that, so the
# rule is: the first CARD template known to use the font (fonts.used covers card templates only, not poster templates), remembered in
# DATA_DIR/fonts_first.json {font file name: template name} so it doesn't change when later templates use the font. When several
# use it the first time it is seen, the template file that is OLDEST (modified time; ties by name) is chosen. The template called
# "Default" (exact, as everywhere else) is not a show and never counts. A remembered template that was renamed is followed
# (_recipe_renamed). The choice is sticky: it stays while that template exists, even if it doesn't use the font right now; only a
# deleted template (or a deleted font file) lets it go, and then the oldest remaining user is chosen at the next look. No user: no entry, and the
# preview keeps the sample text. A title he typed in Rename is not used here (it's the row's name only).
_FIRST_LOCK = threading.RLock()  # read-modify-write of the first-template file; also held while a font is renamed and while /api/fonts reads which fonts are used


def _first_path() -> str:
    return dpath("fonts_first.json")


def _fonts_first() -> dict:
    t = read_json(_first_path(), {})
    return {k: v for k, v in t.items() if isinstance(k, str) and isinstance(v, str) and v} if isinstance(t, dict) else {}


def _first_write(want: dict) -> None:
    """Write the first-template file; a full or read-only disk is not an error for the page (the answer still uses `want`)."""
    try:
        write_json(_first_path(), want)
    except OSError as e:
        print(f"couldn't write fonts_first.json: {e!r}", flush=True)
        with contextlib.suppress(OSError):
            os.remove(_first_path() + ".part")


def _first_follow(old: str, new: str | None) -> None:
    """A card template was renamed (new) or deleted (None): the fonts that remembered it follow, or let it go."""
    with _FIRST_LOCK:
        t = _fonts_first()
        want = {f: (new if n == old else n) for f, n in t.items() if not (n == old and new is None)}
        if want != t:
            _first_write(want)


# ---------------------------------------------------------------- no start-up clean-ups
# An update never deletes, renames, moves or rewrites what is in the data folder (templates, shows, pictures, fonts, cards).
# The old start-up clean-ups that did are gone: the old data/cache and data/thumbs folders, look-alike template names
# ("_ " to "∶"), shadow fixes, merging duplicate overlay pictures, the earlier built-in template names, moving stills out of
# data/cache, and moving cards waiting in data/mediux. Start-up only copies: the built-in template is copied in when it is
# missing, and databackup.py copies shows/, recipes/, the poster designs and poster templates into backups/ (in the background) when the version changes. scripts/test_update_keeps_data.py
# checks it.


# ---------------------------------------------------------------- templates already sitting in the Backup folder


# ---------------------------------------------------------------- image cache (Settings can clear it)
def imgcache(*p) -> str:
    return dpath("imgcache", *p)


def _file_mtime(path: str) -> float:
    """A file's modified time, or 0 when it isn't there."""
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0


def _card_inputs(sid: int, ep: dict, cfg: dict, shared: dict | None = None) -> tuple[list, list]:
    """What a card is drawn from: template (and when it was last edited), image, framing, text, show options.
    shared: a dict kept for one season's worth of calls, holding what is the same for every episode (the template file's
    modified time by template name, the show's title and "Series" choice) so it is looked up once; the answer is the same."""
    sh = shared if shared is not None else {}
    name = template_name(cfg, ep)  # the same name as before for every show with no season templates, so those keys never change
    tk = ("tpl", name)
    if tk not in sh:
        sh[tk] = _file_mtime(os.path.join(recipe_dir(), safe(name) + ".json"))
    sp = (ep.get("still") or {}).get("path", "")
    if "title" not in sh:
        sh["title"] = series(sid)["title"]
    main = [name, sh[tk], sp, _file_mtime(sp) if sp else 0,
            json.dumps(ep.get("crop") or {}, sort_keys=True), ep.get("title"), ep.get("episode_label"), ep.get("season_label"),
            ep["season"], ep["episodes"], sh["title"]]
    # the two False places were the show's "Title drop shadow" and "All uppercase" (now set in the template): kept, so
    # cards of shows that never used them keep their keys; cards of shows that did now count as changed
    flags = [bool(cfg.get("no_titles")), False, False, bool(ep.get("no_text"))]
    if ep.get("side"):
        flags.append("side:" + ep["side"])
    if ep.get("gradient"):
        flags.append("gradient:" + ep["gradient"])
    if cfg.get("three_lines"):
        flags.append("lines:3")
    tf = title_font_for(cfg, ep)
    if tf:
        tk2 = ("tfont", name, tf)
        if tk2 not in sh:  # only when the font really changes this template (not a plugin's own layout): then the key stays as it was
            try:
                base = load_recipe(name)
            except HTTPException:
                base = load_recipe(cfg.get("recipe") or "Default")  # same fall-back as render_ep
            sh[tk2] = with_title_font(base, tf) is not base
        if sh[tk2]:
            flags.append("tfont:" + tf)  # added only when set, so every card without one keeps its key
    sub = subline_text(ep)
    if sub:
        sk = ("sub", name, sub)
        if sk not in sh:  # only when it really changes this template (it has a sub-line layer, no plugin layout): then the key stays as it was
            try:
                base = load_recipe(name)
            except HTTPException:
                base = load_recipe(cfg.get("recipe") or "Default")
            sh[sk] = with_subline(base, sub) is not base
        if sh[sk]:
            flags.append("sub:" + sub)
    if cfg.get("season_letters"):
        flags.append("letters")  # added only when on, like "series"
    if "series_word" not in sh:
        sh["series_word"] = season_mode(sid, cfg, fetch=True)
    if sh["series_word"] == render.MINI:
        flags.append("miniseries")  # added only when on, like "series"
    elif sh["series_word"]:
        flags.append("series")  # added only when on, so every earlier show keeps its cards' keys
    return main, flags


def _hash(parts: list) -> str:
    return sources.hashlib.sha1(json.dumps(parts, default=str).encode()).hexdigest()[:16]


def design_key(sid: int, ep: dict, cfg: dict, inputs: tuple | None = None, shared: dict | None = None) -> str:
    """Stored when a card is saved; if it differs later, the card's design has changed since (shown as Changed,
    and Save includes it). Leaves out the renderer version and font uploads, so an app update or an unrelated
    font doesn't mark every saved card as changed."""
    main, flags = inputs or _card_inputs(sid, ep, cfg, shared)
    return _hash([*main, *flags])


_RENDERS = threading.BoundedSemaphore(2)


def write_whole(path: str, data: bytes):
    """Written to a side file, then put in place: a reader never sees half a picture."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def dir_size(d: str) -> int:
    """Bytes of the files under d (their sizes as a file manager's Properties shows them, not the disk blocks they use).
    A file that is removed while we count (the cache is being written all the time) is skipped, not an error."""
    return dir_stats(d)[0]


def dir_stats(d: str) -> tuple[int, int]:
    """(bytes, files) under d; symbolic links and files that vanish while counting are left out."""
    total = files = 0
    for r, _, fs in os.walk(d):
        for f in fs:
            try:
                p = os.path.join(r, f)
                if os.path.islink(p):
                    continue
                total += os.path.getsize(p)
                files += 1
            except OSError:
                pass
    return total, files


# Saved episode images (data/stills) that Backup holds identical copies of can be cleared too, so they count in the
# total. Working that out asks Sonarr and compares files, so the answer is kept for a few minutes (and made fresh by the
# hourly alert check, and when the Image cache page opens).
_CLEARABLE: dict = {"v": None, "at": 0.0}
_CLEARABLE_AGE = 300
_CLEARABLE_LOCK = threading.Lock()


def clearable_stills(max_age: float = _CLEARABLE_AGE) -> dict:
    with _CLEARABLE_LOCK:
        if _CLEARABLE["v"] is None or time.time() - _CLEARABLE["at"] > max_age:
            t = stillstidy.stills_tidy(False)
            _CLEARABLE["v"] = {"files": t["files"], "bytes": t["bytes"], "kept": t["kept"], "note": t["note"], "backup_set": t["backup_set"]}
            _CLEARABLE["at"] = time.time()
        return _CLEARABLE["v"]


def clearable_total() -> int:
    """Everything Clear image cache can remove: the image cache plus saved images with a Backup copy."""
    return dir_size(imgcache()) + clearable_stills(0)["bytes"]


# ---- Kept images (data/stills) that Backup already holds: "Clear image cache" can drop those copies
_EP_CODE = re.compile(r"S(\d+)E(\d+)(?:-E?(\d+))?$")
_CLEARING_PREFIX = ".imgcache-clearing-"  # a cache folder renamed away by Clear image cache, deleted in the background: never read


def _sha1_file(path: str) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def card_file_record(path: str | None, data: bytes) -> dict | None:
    """What a saved card file looked like when CardForge wrote it (the bytes are in hand, so no re-reading): path, size,
    modified time (whole seconds) and SHA-1. None when the card was written nowhere that can be checked later."""
    if not path:
        return None
    try:
        return {"path": path, "size": len(data), "mtime": int(os.path.getmtime(path)), "sha1": hashlib.sha1(data).hexdigest()}
    except OSError:
        return None


def saved_file_update(path: str | None, data: bytes) -> dict:
    """The saved_file to store after a save: the new record, or nothing at all when no checkable copy was written (a save to Mediux
    Upload only), so an earlier record of a copy that is still there isn't thrown away."""
    return {"saved_file": card_file_record(path, data)} if path else {}


def plural_(n: int, w: str) -> str:
    return f"{n} {w}{'' if n == 1 else 's'}"


@app.on_event("startup")
def _remove_clearing_folders():
    """A Clear image cache folder left behind by a stop part-way: only folders with its exact marked name go."""
    def run():
        try:
            for n in os.listdir(settings.DATA):
                p = os.path.join(settings.DATA, n)
                if n.startswith(_CLEARING_PREFIX) and os.path.isdir(p) and not os.path.islink(p):
                    shutil.rmtree(p, ignore_errors=True)
        except OSError:
            pass
    threading.Thread(target=run, daemon=True).start()


@app.exception_handler(previewgate.Stale)
async def _preview_stale(request, exc):
    """A preview that a newer one has replaced: nothing drawn, nothing for the page to show."""
    return Response(status_code=204, headers={"X-Preview": "stale", "Cache-Control": "no-store"})


# ---------------------------------------------------------------- template pictures (Design -> Templates)
THUMB_CACHE = "public, max-age=31536000, immutable"


def _mtime(p: str):
    try:
        return os.stat(p).st_mtime_ns
    except OSError:
        return None


def tree_stamp(d: str) -> list:
    """(path inside, modified time, size) of every file under a folder, going down into folders: a cheap "has anything changed" check."""
    out = []
    for root, _dirs, files in os.walk(d):
        for f in files:
            p = os.path.join(root, f)
            try:
                st = os.stat(p)
                out.append((os.path.relpath(p, d), st.st_mtime_ns, st.st_size))
            except OSError:
                out.append((os.path.relpath(p, d), 0, -1))
    return sorted(out)


# ---------------------------------------------------------------- font previews (Design -> Fonts)


# ================================================================ API: files, Mediux zip


def _mediux_zip(folder: str, name: str):
    """The waiting Mediux files under folder (cards and posters) as a zip (show/Season xx/card), built in a temporary
    file on disk rather than in memory (a big backlog is hundreds of MB) and removed once it has been sent."""
    from urllib.parse import quote
    from starlette.background import BackgroundTask
    files = sorted(glob.glob(os.path.join(glob.escape(folder), "**", "*.jpg"), recursive=True))
    if not files:
        raise HTTPException(404, "No Mediux cards or posters waiting here")
    tmp_dir = os.path.join(settings.DATA, "tmp")
    os.makedirs(tmp_dir, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(prefix="mediux-", suffix=".zip", dir=tmp_dir, delete=False)
    with tmp, zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:  # JPEGs don't shrink: stored as they are
        for p in files:
            z.write(p, os.path.relpath(p, settings.MEDIUX))
    return FileResponse(tmp.name, media_type="application/zip", background=BackgroundTask(os.remove, tmp.name),
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


@app.exception_handler(HTTPException)
def http_err(_req, ex: HTTPException):
    if ex.status_code >= 500 or ex.status_code == UPSTREAM:  # a failure, not a "you left that empty" answer (Settings → Logs → Errors)
        activitylog.add("errors", f"{_req.method} {_req.url.path}: {ex.detail}", "error",
                        detail=lambda: [f"Request: {_req.method} {_req.url.path}", f"Answer: {ex.status_code}", f"Message: {ex.detail}"])
    return JSONResponse({"error": ex.detail}, status_code=ex.status_code)


@app.exception_handler(Exception)
def unexpected_err(_req, ex: Exception):
    def where():  # Verbose logging: the line of code that failed (the last step of the traceback)
        import traceback
        fr = traceback.extract_tb(ex.__traceback__)[-1:]
        return [f"Request: {_req.method} {_req.url.path}", f"Error: {ex.__class__.__name__}: {ex}"] + [f"In: {f.filename.split('/app/')[-1]} line {f.lineno}, {f.name}" for f in fr]
    activitylog.add("errors", f"{_req.method} {_req.url.path}: {ex.__class__.__name__}: {ex}", "error", detail=where)
    return JSONResponse({"error": "Something went wrong inside CardForge. It is in Settings → Logs → Errors."}, status_code=500)


@app.exception_handler(ffmpegtool.FFmpegMissing)
def ffmpeg_missing(_req, ex):  # a video frame was asked for and there is no ffmpeg: say where to get it, not "500"
    return JSONResponse({"error": str(ex), "ffmpeg_missing": True}, status_code=409)


# posters (show, season, movie, collection): their own module, which uses the helpers above
from . import posters  # noqa: E402
app.include_router(posters.router)
app.include_router(setup.router)
app.include_router(auth.router)
from . import fontfind  # noqa: E402
from . import postertemplates  # noqa: E402
from . import pushroutes  # noqa: E402
from . import autocards  # noqa: E402
from . import stillstidy  # noqa: E402
from . import showroutes  # noqa: E402
from . import cacheroutes  # noqa: E402
from . import designroutes  # noqa: E402
from . import libraryroutes  # noqa: E402
from . import assetroutes  # noqa: E402
from . import settingsroutes  # noqa: E402
from . import namesroutes  # noqa: E402
from . import tools  # noqa: E402
from . import plugindev, pluginroutes, plugins, restart  # noqa: E402
app.include_router(fontfind.router)
app.include_router(postertemplates.router)
app.include_router(pushroutes.router)
app.include_router(showroutes.router)
app.include_router(cacheroutes.router)
app.include_router(designroutes.router)
app.include_router(libraryroutes.router)
app.include_router(assetroutes.router)
app.include_router(settingsroutes.router)
app.include_router(namesroutes.router)
app.include_router(tools.router)
app.include_router(mediaserver.router)
app.include_router(pluginroutes.router)
app.include_router(plugindev.router)
app.include_router(restart.router)
# Plugins are read here, while the app is built, not in a start-up job: the files mount below answers every address left over, so a
# route added after it would never be reached. Whatever goes wrong with a plugin is kept with that plugin (plugins.load_all never raises).
plugins.load_all(app)


app.mount("/", StaticFiles(directory=os.path.join(HERE, "static"), html=True), name="static")
