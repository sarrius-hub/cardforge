"""Find font (template editor): a picture of a show's title is sent to WhatFontIs, which
answers with the fonts that look most like it. WhatFontIs is the only font matcher with an API (version 2.2,
https://www.whatfontis.com/API-identify-fonts-from-image.html): a key from his WhatFontIs account, 200 requests a
day. The other places (Fonts In Use, DaFont, 1001 Fonts) are only linked to from the page: their terms or robots
rules don't allow fetching them automatically, so font files are downloaded by him and added with Upload fonts."""
from __future__ import annotations

import base64
import binascii
import glob
import os
import re

import httpx
from fastapi import APIRouter, Body, HTTPException

from . import settings, sources

router = APIRouter()
UPSTREAM = 424  # a service failed: not 502 (Cloudflare hides those behind its own page); see main.py
API = "https://www.whatfontis.com/api2/"
_ERRORS = {  # WhatFontIs's own error codes (its API page), in plain words
    409: "WhatFontIs didn't accept the API key. Check it in Settings → Connections.",
    429: "WhatFontIs's daily limit (200 searches) is used up. Try again tomorrow.",
    420: "WhatFontIs's API is down at the moment. Try again later.",
}


@router.post("/api/font-find")
def api_font_find(body: dict = Body(...)):
    """body: image (a PNG or JPEG as a data: URL or Base64), free (only free fonts), pro (WhatFontIs's slower,
    more thorough search). Answers the matches: title, url (its WhatFontIs page), image (a sample), type, site."""
    key = (settings.load().get("WHATFONTIS_API_KEY") or "").strip()
    if not key:
        raise HTTPException(400, "Add your WhatFontIs API key in Settings → Connections first.")
    data = re.sub(r"^data:image/[a-z+]+;base64,", "", body.get("image") or "")
    try:
        size = len(base64.b64decode(data, validate=True))
    except (binascii.Error, ValueError):
        raise HTTPException(400, "That picture couldn't be read.")
    if not size:
        raise HTTPException(400, "No picture to search with.")
    if size > 5 * 1024 * 1024:  # WhatFontIs's limit
        raise HTTPException(400, "That picture is too big (over 5 MB). Draw a smaller box around the title.")
    form = {"API_KEY": key, "IMAGEBASE64": "1", "urlimagebase64": data, "NOTTEXTBOXSDETECTION": "0",
            "FREEFONTS": "1" if body.get("free") else "0", "limit": "20", "mode": "pro" if body.get("pro") else "fast"}
    try:
        r = httpx.post(API, data=form, headers=sources.UA, timeout=60)
    except httpx.HTTPError:
        raise HTTPException(UPSTREAM, "WhatFontIs didn't answer. Try again in a moment.")
    if r.status_code != 200:  # in the container's log (never the key): what WhatFontIs said
        print(f"CardForge: Find font: WhatFontIs answered {r.status_code}: {r.text[:200]!r}", flush=True)
        raise HTTPException(UPSTREAM, _ERRORS.get(r.status_code) or f"WhatFontIs couldn't search that picture ({r.status_code}): {r.text[:200]}")
    try:
        found = r.json()
    except ValueError:
        raise HTTPException(UPSTREAM, "WhatFontIs answered with something that isn't a list of fonts.")
    https = lambda u: u if isinstance(u, str) and u.startswith("https://") else None  # noqa: E731
    # image: the font's uppercase sample, image1 its lowercase, image2 its digits (WhatFontIs API 2.2)
    return [{"title": str(f.get("title") or ""), "url": https(f.get("url")), "image": https(f.get("image")),
             "image1": https(f.get("image1")), "image2": https(f.get("image2")),
             "type": f.get("type") if f.get("type") in ("Free", "Commercial") else "", "site": str(f.get("site") or "")}
            for f in (found if isinstance(found, list) else []) if isinstance(f, dict) and f.get("title")]


FANART = "https://webservice.fanart.tv/v3/tv/"


def fanart_logo(tvdb: int | None, png_only: bool = False, who: str = "Find font") -> str | None:
    """A show's clear logo from fanart.tv (by its TVDB id, which Sonarr gives): HD clear logos first, then the older
    clear logos; English, then no language, then any; most liked first. Needs his fanart.tv key (Settings →
    Connections). It's sent as client_key (a personal key), then, if fanart.tv refuses that, as api_key (a project
    key): fanart.tv asks for one or the other. Since Nov 2025 a logo's "url" can be just its file name; the full
    address is then assets.fanart.tv/fanart/tv/<tvdb>/<type>/<file> (as the API's own image addresses are).
    png_only: skips any that isn't a PNG and takes the best PNG instead (the poster editor needs a see-through picture).
    who: what asked ("Find font", "Poster editor"), named in the log line when fanart.tv refuses."""
    key = (settings.load().get("FANART_API_KEY") or "").strip()
    if not key or not tvdb:
        return None
    j = None
    for param in ("client_key", "api_key"):
        try:
            r = httpx.get(f"{FANART}{int(tvdb)}", params={param: key}, headers=sources.UA, timeout=20)
        except httpx.HTTPError:
            return None
        if r.status_code == 200:
            j = r.json() if "json" in r.headers.get("content-type", "") else None
            break
        if r.status_code == 404:  # fanart.tv has nothing for this show
            return None
        print(f"CardForge: {who}: fanart.tv answered {r.status_code} ({param}): {r.text[:200]!r}", flush=True)
    if not isinstance(j, dict):
        return None
    for kind in ("hdtvlogo", "clearlogo"):
        items = [i for i in (j.get(kind) or []) if isinstance(i, dict) and i.get("url")]
        likes = lambda i: int(i["likes"]) if str(i.get("likes") or "").isdigit() else 0  # noqa: E731 (a string in the answer)
        items.sort(key=lambda i: ({"en": 0, "": 1, "00": 1}.get(i.get("lang") or "", 2), -likes(i)))
        for i in items:
            u = str(i["url"])
            if not u.startswith("http"):
                name = u.rsplit("/", 1)[-1]
                if not re.fullmatch(r"[\w.-]+\.(png|jpg|jpeg|webp)", name, re.I):
                    continue
                u = f"https://assets.fanart.tv/fanart/tv/{int(tvdb)}/{kind}/{name}"
            if png_only and not u.lower().split("?")[0].endswith(".png"):
                continue
            if u.startswith("https://"):
                return u
    return None


@router.get("/api/font-find/logo")
def api_font_find_logo(template: str):
    """Find font's first picture: the clear logo of the show that uses this template, from TMDB (its title logo, PNG),
    else from fanart.tv; nothing when no show uses the template or neither has a logo. Answers url, show (its title)
    and source ("TMDB" / "fanart.tv")."""
    from . import main as M, posters
    sids = []
    for f in sorted(glob.glob(os.path.join(settings.DATA, "shows", "*.json"))):
        cfg = M.read_json(f, {})
        if cfg.get("recipe") == template or template in (cfg.get("templates") or []):
            try:
                sids.append(int(os.path.splitext(os.path.basename(f))[0]))
            except ValueError:
                pass
    for sid in sids:
        try:
            s = M.series(sid)
        except HTTPException:
            s = {}
        try:
            logos = posters.api_poster_logos(f"tv-{sid}")
        except (HTTPException, LookupError, ValueError, httpx.HTTPError):
            logos = []
        if logos:
            return {"url": logos[0]["url"], "show": s.get("title") or "", "source": "TMDB"}
        u = fanart_logo(s.get("tvdbId"))
        if u:
            return {"url": u, "show": s.get("title") or "", "source": "fanart.tv"}
    return {"url": None, "show": "", "source": None}
