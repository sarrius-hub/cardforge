"""HBO Max (hbomax.com) episode pictures, read from a show's public page (US site). A show's HBO Max id comes from a pasted HBO Max /
HBO link (the `hbo_url` setting), else from hbo.com/<title as a slug>, which redirects to the show page; it is kept in the show's file
(`hbo_resolved`) for 30 days. A season's list is kept for a day in the image cache (lookups)."""
import html
import json
import os
import re
import time

import httpx

HBO_ID = r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"
_api = None  # the plugin api (set by register): UA, cand, norm, slugify, lookup_dir


def hbo_show_id(title: str, page_url: str = "") -> str | None:
    """From a pasted hbomax.com show link, else hbo.com/<title-slug>, which redirects to the show page."""
    m = re.search(r"hbomax\.com/(?:[a-z]{2}/[a-z]{2}/)?shows?/(?:[a-z0-9-]+/)?" + HBO_ID, page_url or "")
    if m:
        return m.group(1)
    if page_url:
        r = httpx.get(page_url, headers=_api.UA, timeout=30, follow_redirects=True)
        m = re.search(r"/show/" + HBO_ID, str(r.url))
        return m.group(1) if m else None
    slug = _api.slugify(title)
    if not slug:
        return None
    r = httpx.get(f"https://www.hbo.com/{slug}", headers=_api.UA, timeout=30, follow_redirects=True)
    m = re.search(r"hbomax\.com/show/" + HBO_ID, str(r.url))
    return m.group(1) if m and r.status_code == 200 else None


def hbo_episodes(show_id: str, season: int) -> list[dict]:
    key = f"hbo/{show_id}/{season}.json"
    p = os.path.join(_api.lookup_dir, key)
    if os.path.exists(p) and time.time() - os.path.getmtime(p) < 86400:
        return json.load(open(p, encoding="utf-8"))
    r = httpx.get(f"https://www.hbomax.com/show/{show_id}/s{season}", headers=_api.UA, timeout=30, follow_redirects=True)
    r.raise_for_status()
    eps, seen = [], set()
    for m in re.finditer(r'href="/show/[^"]*/s(\d+)/e(\d+)-[^"]*".{0,600}?alt="([^"]*)".{0,800}?data-src="([^"]+)"', r.text, re.S):
        sn, en = int(m.group(1)), int(m.group(2))
        if sn != season or en in seen:
            continue
        seen.add(en)
        img = html.unescape(m.group(4))
        img = re.sub(r"([?&])w=\d+", r"\1w=3840", img) if "w=" in img else img + ("&" if "?" in img else "?") + "w=3840"
        eps.append({"episode": en, "title": html.unescape(m.group(3)), "img": img})
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(eps, open(p, "w", encoding="utf-8"))
    return eps


def hbo_stills(show_id: str | None, season: int, episode: int, title: str) -> list[dict]:
    if not show_id:
        return []
    want = _api.norm(title)
    eps = hbo_episodes(show_id, season)
    hit = [e for e in eps if want and _api.norm(e["title"]) == want] or [e for e in eps if e["episode"] == episode]
    return [_api.cand("hbomax", e["img"], f"HBO Max: {e['title']}", 3840, 2160) for e in hit]


def register(api):
    global _api
    _api = api

    def find_id(ctx):
        """HBO Max show id: from a pasted HBO Max/HBO link, else found from the title (kept)."""
        key = ctx.cfg.get("hbo_url") or ""
        c = ctx.kept("hbo_resolved") or {}
        if c.get("key") == key and c.get("id") and time.time() - c.get("at", 0) < 30 * 86400:
            return c["id"]
        found = hbo_show_id(ctx.title, key)
        ctx.keep("hbo_resolved", {"key": key, "id": found, "at": time.time()})
        return found

    def stills(ctx, season, episode, title):
        # find_id is called here, not through ctx.id: a failed look-up must reach the page as "HBO Max: <error>"
        return hbo_stills(find_id(ctx), season, episode, title)

    api.image_source(
        "hbomax", "HBO Max", stills, order=30,
        networks=({"match": "HBO", "rank": 20},),  # its row in the network table
        fields={"hbo_url": ""},
        url_field={"key": "hbo_url", "label": "HBO Max", "host": r"(^|\.)hbomax\.com$",
                   "ok": r"\/shows?\/(?:[a-z0-9-]+\/)?[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
                   "example": "hbomax.com/shows/…", "nets": ["hbo", "=max"], "row": 20, "list": 20},
        find_id=find_id,
        uses=lambda ctx: bool(ctx.cfg.get("hbo_url")) or "hbo" in ctx.network or ctx.network in ("max", "hbo max"))
