"""Image cache endpoints (Settings → Image cache) and the picture proxy /api/img (moved out of main.py)."""
from __future__ import annotations

import asyncio
import os
import re
import shutil
import threading
import time
import uuid

from fastapi.responses import FileResponse
import httpx
from fastapi import APIRouter, HTTPException

from . import settings, sources

router = APIRouter()


# Pictures for the Shows and Posters lists, fetched from the internet the first time. The downloads run in the
# background, IMG_DOWNLOADS at a time; the rest wait without taking one of the server's request slots, so a long list
# of new pictures never holds up the page itself (opening a poster, the Shows page).
IMG_DOWNLOADS = 8


_IMG_SEM: asyncio.Semaphore | None = None


_IMG_CLIENT: httpx.AsyncClient | None = None


_IMG_LOOP = None  # the event loop they belong to: made again if that changes


IMG_MAX_BYTES = 40 * 1024 * 1024  # a picture from the internet bigger than this is refused
IMG_MAX_REDIRECTS = 5


def public_address(u: str) -> bool:
    """True only when the address is http(s) and its host resolves to public internet addresses (nothing private, loopback,
    link-local or reserved: that would let the picture proxy reach Sonarr, the media server or the router)."""
    import ipaddress
    import socket
    from urllib.parse import urlsplit
    try:
        parts = urlsplit(u)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            return False
        infos = socket.getaddrinfo(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80), type=socket.SOCK_STREAM)
        if not infos:
            return False
        for info in infos:
            ip = ipaddress.ip_address(info[4][0].split("%")[0])
            if ip.version == 6 and ip.ipv4_mapped:
                ip = ip.ipv4_mapped
            if not ip.is_global:
                return False
        return True
    except (ValueError, OSError):
        return False


async def _fetch_public(u: str) -> bytes:
    """Gets a picture, checking every address (the first and each redirect) with public_address, at most IMG_MAX_BYTES, and
    only an image content type."""
    from . import main as M
    from urllib.parse import urljoin
    try:
        for _ in range(IMG_MAX_REDIRECTS + 1):
            if not await asyncio.to_thread(public_address, u):
                raise HTTPException(400, "That address isn't a public picture address.")
            async with _IMG_CLIENT.stream("GET", u) as r:
                if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                    u = urljoin(u, r.headers["location"])
                    continue
                r.raise_for_status()
                if not r.headers.get("content-type", "").lower().startswith("image/"):
                    raise HTTPException(400, "That address isn't a picture.")
                if int(r.headers.get("content-length") or 0) > IMG_MAX_BYTES:
                    raise HTTPException(400, "That picture is too big.")
                out = bytearray()
                async for chunk in r.aiter_bytes():
                    out += chunk
                    if len(out) > IMG_MAX_BYTES:
                        raise HTTPException(400, "That picture is too big.")
                return bytes(out)
        raise HTTPException(400, "Too many redirects.")
    except (httpx.HTTPError, ValueError):
        raise HTTPException(M.UPSTREAM, "image unavailable")


async def fetch_remote(u: str, done=None) -> bytes | None:
    """A picture from the internet, IMG_DOWNLOADS at a time (the rest wait without a request slot). done(): checked
    again once it's this one's turn (another request may have fetched it meanwhile): if true, None is returned."""
    from . import main as M
    global _IMG_SEM, _IMG_CLIENT, _IMG_LOOP
    if _IMG_LOOP is not asyncio.get_running_loop():
        _IMG_LOOP = asyncio.get_running_loop()
        _IMG_SEM, _IMG_CLIENT = asyncio.Semaphore(IMG_DOWNLOADS), httpx.AsyncClient(headers=sources.UA, timeout=30, follow_redirects=False)
    async with _IMG_SEM:
        if done and done():
            return None
        return await _fetch_public(u)


@router.get("/api/img")
async def api_remote_img(u: str):
    """Posters and backgrounds from Sonarr's and Radarr's image links, kept on the NAS after the first load."""
    from . import main as M
    if not re.match(r"^https?://", u):
        raise HTTPException(400)
    out = M.imgcache("remote", sources.hashlib.sha1(u.encode()).hexdigest()[:24] + ".img")
    if not os.path.exists(out):
        data = await fetch_remote(u, done=lambda: os.path.exists(out))
        if data is not None:
            await asyncio.to_thread(M.write_whole, out, data)
    return FileResponse(out, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=31536000, immutable"})


# What each folder inside imgcache holds, in the words Settings → Image cache uses
CACHE_PARTS = (("cards", "Card previews"), ("tplthumbs", "Template pictures"), ("fontprev", "Font previews"), ("thumbs", "Small copies of pictures"),
               ("remote", "Show and movie artwork"), ("lookups", "Episode lists"), ("frames", "Video frame previews"),
               ("logo", "Remove-logo previews"), ("plex", "Posters on their way to Plex"))


_IMGCACHE_SIZE: dict = {}  # {"bytes": ..., "at": time}: the last walk of the image cache (a walk is slow on the NAS)


_IMGCACHE_SIZE_TTL = 30


@router.get("/api/imgcache")
def api_imgcache():
    from . import main as M
    now = time.time()
    last = _IMGCACHE_SIZE
    if last.get("bytes") is not None and now - last["at"] < _IMGCACHE_SIZE_TTL:  # a walk is slow on the NAS: remembered for 30 s, dropped by a Clear
        parts, cache_bytes_, cache_files = last["parts"], last["bytes"], last["files"]
    else:
        root = os.path.join(settings.DATA, "imgcache")
        parts, known = [], set()
        for name, label in CACHE_PARTS:
            known.add(name)
            b, n = M.dir_stats(os.path.join(root, name))
            if n:
                parts.append({"label": label, "bytes": b, "files": n})
        other = [0, 0]
        try:
            for e in os.listdir(root):  # whatever else sits in imgcache (loose files, folders from other versions) is counted too
                p = os.path.join(root, e)
                if e in known and os.path.isdir(p):
                    continue
                b, n = M.dir_stats(p) if os.path.isdir(p) else ((os.path.getsize(p), 1) if os.path.isfile(p) and not os.path.islink(p) else (0, 0))
                other[0] += b
                other[1] += n
        except OSError:
            pass
        if other[1]:
            parts.append({"label": "Other", "bytes": other[0], "files": other[1]})
        parts.sort(key=lambda x: -x["bytes"])
        cache_bytes_, cache_files = sum(x["bytes"] for x in parts), sum(x["files"] for x in parts)
        _IMGCACHE_SIZE.update(bytes=cache_bytes_, files=cache_files, parts=parts, at=now)
    st = M._CLEARABLE["v"]  # saved images with an identical Backup copy, as last checked (the check is slow, so it is not run here)
    return {"bytes": cache_bytes_, "files": cache_files, "parts": parts, "stills": st,
            "stale": st is None or time.time() - M._CLEARABLE["at"] > M._CLEARABLE_AGE,
            "total": cache_bytes_ + (st["bytes"] if st else 0)}


def _forget_clearable() -> None:
    """What can be cleared is worked out again next time (saved images may just have been removed)."""
    from . import main as M
    with M._CLEARABLE_LOCK:
        M._CLEARABLE["v"] = None


@router.get("/api/imgcache/clearable")
def api_imgcache_clearable():
    from . import main as M
    M.clearable_stills()
    return api_imgcache()


@router.get("/api/imgcache/stills")
def api_imgcache_stills():
    """What "Clear image cache" would also remove from kept images (nothing is changed)."""
    from . import stillstidy as TIDY
    from . import main as M
    return TIDY.stills_tidy(False)


def _clear_cache_folder() -> int:
    """Empty the image cache: the folder is renamed out of the way (one quick step, the cache is empty at once) and deleted in
    the background. Returns the bytes it held (one walk of the renamed folder)."""
    from . import main as M
    cache = os.path.join(settings.DATA, "imgcache")
    if not os.path.isdir(cache):
        return 0
    gone = os.path.join(settings.DATA, M._CLEARING_PREFIX + uuid.uuid4().hex)
    try:
        os.rename(cache, gone)
    except OSError:  # can't be renamed: delete it where it is, as before
        freed = M.dir_size(cache)
        shutil.rmtree(cache, ignore_errors=True)
        return freed
    freed = M.dir_size(gone)
    threading.Thread(target=shutil.rmtree, args=(gone,), kwargs={"ignore_errors": True}, daemon=True).start()
    return freed


@router.delete("/api/imgcache")
def api_imgcache_clear(stills: int = 0):
    from . import stillstidy as TIDY
    from . import main as M
    freed = _clear_cache_folder()
    _IMGCACHE_SIZE.update(bytes=None, at=0)  # dropped: the next read walks fresh
    if not stills:
        _forget_clearable()
        return {"freed": freed}
    t = TIDY.stills_tidy(True)
    _forget_clearable()  # after the removal, and under the lock a running check holds, so a check can't store a pre-clear answer
    return {"freed": freed, "stills_freed": t["bytes"], "stills_files": t["files"], "stills_switched": t["switched"], "kept": t["kept"], "note": t["note"]}
