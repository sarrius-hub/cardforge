"""Paramount+ (paramountplus.com) episode pictures, read from the site's own episode list. A show's Paramount+ address name (the part
after /shows/) comes from a pasted Paramount+ link (the `pplus_url` setting), else from the show's title as a slug. Comedy Central
shows (South Park, Beavis and Butt-Head) are on Paramount+, so they are looked up there by title too. A season's list is kept for a day
in the image cache (lookups)."""
import json
import os
import re
import time

import httpx

_api = None  # the plugin api (set by register): UA, cand, norm, slugify, lookup_dir


def _pplus_items(slug: str, season: int) -> list[dict]:
    url = f"https://www.paramountplus.com/shows/{slug}/xhr/episodes/page/0/size/100/xs/0/season/{season}/"
    r = httpx.get(url, headers={**_api.UA, "Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
                  timeout=30, follow_redirects=True)
    if r.status_code == 404:
        return []
    r.raise_for_status()
    try:
        return (r.json().get("result") or {}).get("data") or []
    except ValueError:
        return []


def pplus_slug(title: str, page_url: str = "") -> str | None:
    """From a pasted paramountplus.com/shows/<slug>/ link, else the show's title as a slug."""
    m = re.search(r"paramountplus\.com/(?:[a-z]{2}/)?shows/([a-z0-9-]+)", page_url or "")
    return m.group(1) if m else (_api.slugify(title) or None)


def pplus_stills(slug: str | None, season: int, episode: int, title: str) -> list[dict]:
    if not slug:
        return []
    key = f"pplus/{slug}/{season}.json"
    p = os.path.join(_api.lookup_dir, key)
    if os.path.exists(p) and time.time() - os.path.getmtime(p) < 86400:
        items = json.load(open(p, encoding="utf-8"))
    else:
        items = _pplus_items(slug, season)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        json.dump(items, open(p, "w", encoding="utf-8"))
    want, out = _api.norm(title), []
    for it in items:
        thumb = (it.get("thumb") or {}).get("large") if isinstance(it.get("thumb"), dict) else None
        t = it.get("episode_title") or it.get("label") or ""
        num = str(it.get("episode_number") or "")
        if thumb and ((want and _api.norm(t) == want) or num == str(episode)):
            out.append(_api.cand("paramount", thumb, f"Paramount+: {t}", 1920, 1080))
    return out


def register(api):
    global _api
    _api = api

    def find_id(ctx):
        return pplus_slug(ctx.title, ctx.cfg.get("pplus_url", ""))

    def stills(ctx, season, episode, title):
        return pplus_stills(find_id(ctx), season, episode, title)

    api.image_source(
        "paramount", "Paramount+", stills, order=40,
        networks=({"match": "Paramount", "rank": 10},
                  {"match": "Comedy Central", "rank": 11, "tip": "Comedy Central shows are looked up on Paramount+ by title; paste the show's Paramount+ page in the show settings if that fails."}),
        fields={"pplus_url": ""},
        url_field={"key": "pplus_url", "label": "Paramount+", "host": r"(^|\.)paramountplus\.com$", "ok": r"\/shows\/[a-z0-9-]+",
                   "example": "paramountplus.com/shows/…", "nets": ["paramount", "comedy central"], "row": 30, "list": 30},
        find_id=find_id,
        # South Park and Beavis and Butt-Head are on Comedy Central and on Paramount+
        uses=lambda ctx: bool(ctx.cfg.get("pplus_url")) or "paramount" in ctx.network or "comedy central" in ctx.network)
