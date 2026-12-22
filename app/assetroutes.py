"""Pictures you add (Adjust → Add picture), the Mediux Upload zips and the file picker's /api/file (moved out of main.py)."""
from __future__ import annotations

import glob
import os
import re
import threading

from PIL import Image
from fastapi.responses import FileResponse
from fastapi import APIRouter, File, HTTPException, UploadFile

from . import render, settings, sources

router = APIRouter()


@router.get("/api/assets")
def api_assets():
    names = set()
    for d in render.ASSET_DIRS:
        if os.path.isdir(d):
            names.update(f for f in os.listdir(d) if f.lower().endswith((".png", ".jpg", ".webp")))
    return sorted(names)


@router.get("/api/asset-size")
def api_asset_size(name: str):
    """Width and height of a template picture, in pixels."""
    p = render.find_file(name, render.ASSET_DIRS)
    if not p:
        raise HTTPException(404, "Picture not found")
    with Image.open(p) as im:
        return {"w": im.width, "h": im.height}


@router.get("/api/asset-thumb")
def api_asset_thumb(name: str, w: int = 96):
    """A small PNG of a template picture, for the Layers list in Adjust. Only a bare file name: it is looked up in the
    template picture folders (the same way the card drawing finds it), never anywhere else. Keeps the picture's shape."""
    from . import main as M
    if not name or name in (".", "..") or "/" in name or "\\" in name or "\x00" in name or os.path.isabs(name) or ".." in name:
        raise HTTPException(400, "Only a picture's file name")
    p = render.find_file(name, render.ASSET_DIRS)
    real = os.path.realpath(p) if p else ""
    if not real or not os.path.isfile(real) or not any(real.startswith(os.path.realpath(d) + os.sep) for d in render.ASSET_DIRS):
        raise HTTPException(404, "Picture not found")
    w = max(16, min(400, w))
    st = os.stat(real)
    key = sources.hashlib.sha1(f"asset|{real}|{st.st_mtime_ns}|{st.st_size}|{w}".encode()).hexdigest()[:20]
    out = M.imgcache("thumbs", key + ".png")
    if not os.path.exists(out):
        try:
            with Image.open(real) as im:
                im = im.convert("RGBA")
                im.thumbnail((w, w))  # fits inside w by w, the shape kept
                tmp = f"{out}.{os.getpid()}.{threading.get_ident()}.part"
                im.save(tmp, "PNG")
                os.replace(tmp, out)
        except Exception:
            raise HTTPException(404, "That file isn't a picture")
    return FileResponse(out, media_type="image/png", headers={"Cache-Control": "public, max-age=60"})


@router.post("/api/assets")
async def api_asset_upload(file: UploadFile = File(...)):
    d = render.ASSET_DIRS[0]
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, os.path.basename(file.filename)), "wb") as f:
        f.write(await file.read())
    return {"ok": True}


FILE_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".gif": "image/gif", ".bmp": "image/bmp"}
FILE_PRIVATE = ("auth", "push", "plugins", "models", "backups", "logs")  # folders in the data folder that never hold a picture the page asks for


def file_allowed(path: str) -> str | None:
    """The real path when /api/file may send this file: a picture (by extension) inside the data, backup or TV Shows folder,
    and never from the data folder's private folders (login secret, push keys, plugin code...). Else None."""
    real = os.path.realpath(path)
    if os.path.splitext(real)[1].lower() not in FILE_TYPES or not os.path.isfile(real):
        return None
    data = os.path.realpath(settings.DATA)
    if real.startswith(data + os.sep) and real[len(data) + 1:].split(os.sep)[0] in FILE_PRIVATE:
        return None
    if not any(real.startswith(os.path.realpath(x) + os.sep) for x in (settings.DATA, settings.COVERS, settings.TV)):
        return None
    return real


@router.get("/api/file")
def api_file(path: str):
    real = file_allowed(path)
    if not real:
        raise HTTPException(404)
    return FileResponse(real, media_type=FILE_TYPES[os.path.splitext(real)[1].lower()])


_MX_POSTER_NAME = re.compile(r"(poster|season-specials-poster|season\d+)\.jpg", re.I)


def _mx_is_poster(rel: str) -> bool:
    """Whether a file in Mediux Upload (rel: its path inside that folder) is a poster rather than a title card: anything
    under a top-level "Movies" folder (movie and collection posters), or show/poster.jpg, show/SeasonNN.jpg and
    show/season-specials-poster.jpg straight in a show's folder. Everything else (show/Season xx/card) is a card.
    Poster names changed in Settings -> File names are not detected, so those count as cards."""
    parts = [x for x in rel.replace("\\", "/").split("/") if x]
    if len(parts) >= 2 and parts[0] == "Movies":
        return True
    return len(parts) == 2 and bool(_MX_POSTER_NAME.fullmatch(parts[1]))


@router.get("/api/mediux")
def api_mediux_list():
    """Files waiting for Mediux (show/Season xx/card, and posters), split into cards and posters, and whether they're in
    the shared NAS folder."""
    root = settings.MEDIUX
    on = settings.mediux_on()
    files = sorted(os.path.relpath(p, root) for p in glob.glob(os.path.join(glob.escape(root), "**", "*.jpg"), recursive=True)) if on else []
    shared = on and os.path.realpath(root) != os.path.realpath(os.path.join(settings.DATA, "mediux"))
    return {"files": files, "cards": [f for f in files if not _mx_is_poster(f)], "posters": [f for f in files if _mx_is_poster(f)],
            "shared": shared, "on": on, "path": settings.mediux_dir()}


@router.get("/api/mediux.zip")
def api_mediux_zip():
    from . import main as M
    return M._mediux_zip(settings.MEDIUX, "Mediux Upload.zip")


@router.get("/api/mediux/show.zip")
def api_mediux_show_zip(show: str):
    """One show's waiting Mediux files (cards and posters), from the Settings list."""
    from . import main as M
    if show in ("", ".", "..") or os.path.basename(show) != show:
        raise HTTPException(400, "Not a Mediux folder")
    return M._mediux_zip(os.path.join(settings.MEDIUX, show), f"{show} (Mediux).zip")


@router.delete("/api/mediux")
def api_mediux_clear(show: str = "", season: str = ""):
    """Uploaded to Mediux: remove the waiting copies (one show's season, or all of them). The cards in Z and
    beside the videos aren't touched."""
    root = settings.MEDIUX
    if show:
        if any(x in ("", ".", "..") or os.path.basename(x) != x for x in (show, season or "x")):
            raise HTTPException(400, "Not a Mediux folder")
        root = os.path.join(root, show, season) if season else os.path.join(root, show)
    removed = 0
    for p in glob.glob(os.path.join(glob.escape(root), "**", "*.jpg"), recursive=True):
        os.remove(p)
        removed += 1
    emptied = [d for d, _, _ in os.walk(root)] + ([os.path.dirname(root)] if show and season else [])
    for d in sorted(emptied, key=len, reverse=True):  # tidy up the emptied folders (a show with no seasons left too)
        if os.path.realpath(d) != os.path.realpath(settings.MEDIUX):
            try:
                os.rmdir(d)
            except OSError:  # not empty
                pass
    return {"ok": True, "removed": removed}
