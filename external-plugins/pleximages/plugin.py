"""Plex Images (watch.plex.tv) episode pictures, read from a show's public season pages. The show comes from a pasted watch.plex.tv/show/<name>
link (the `plex_url` setting); nothing is looked up by title, so a show with no link is never tried. Only /show/<name>/season/<n> is read (one
page for the season being looked at, kept for a day in the image cache); robots.txt allows /show/ and these pages are the ones Plex shows to
anyone. The pictures are whatever Plex holds for the episode (often 400x300, 4:3; some shows have 1920x1080): the core measures each one, and
a 4:3 picture is zoomed to fill a 16:9 card by the normal card drawing."""
import json
import os
import re
import time
import urllib.parse

import httpx

_api = None  # the plugin api (set by register): UA, cand, norm, slugify, lookup_dir


def plex_slug(page_url: str = "") -> str | None:
    """The show's name from a pasted watch.plex.tv/show/<name> link (also /show/<name>/season/...), else None."""
    m = re.search(r"watch\.plex\.tv/(?:[a-z]{2}(?:-[a-z]{2})?/)?show/([a-z0-9-]+)", page_url or "", re.I)
    return m.group(1).lower() if m else None


def plex_episodes(slug: str, season: int) -> list[dict]:
    """Every episode on one season page: season, episode, title and the address of the picture Plex holds for it."""
    p = os.path.join(_api.lookup_dir, f"pleximages/{slug}-{season}.json")
    if os.path.exists(p) and time.time() - os.path.getmtime(p) < 86400:
        return json.load(open(p, encoding="utf-8"))
    r = httpx.get(f"https://watch.plex.tv/show/{slug}/season/{season}", headers=_api.UA, timeout=30, follow_redirects=True)
    if r.status_code == 404:
        return []
    r.raise_for_status()
    import html
    text = r.text  # split on the page as written: a title with a quote is &quot; there, so it cannot end the attribute early
    parts = re.split(r'aria-label="[^"]*? - Season (\d+) (?:\u2022|&#x2022;|&bull;) Episode (\d+) - ', text)
    # parts: [before, season, episode, rest, season, episode, rest, ...]; rest starts with the title, then the markup holding the picture
    eps, seen = [], set()
    for i in range(1, len(parts) - 2, 3):
        s, e, rest = int(parts[i]), int(parts[i + 1]), parts[i + 2]
        title = html.unescape(rest.split('"', 1)[0])
        m = re.search(r"photo\?[^\"']*?url=(https%3A%2F%2Fmetadata-static\.plex\.tv[^\"'&\s]+)", rest[:6000])
        if not m or (s, e) in seen:
            continue
        seen.add((s, e))
        eps.append({"season": s, "episode": e, "title": title, "img": urllib.parse.unquote(m.group(1))})
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(eps, open(p, "w", encoding="utf-8"))
    return eps


def plex_stills(slug: str | None, season: int, episode: int, title: str) -> list[dict]:
    if not slug:
        return []
    want = _api.norm(title)
    eps = [e for e in plex_episodes(slug, season) if e["season"] == season]
    hit = [e for e in eps if want and _api.norm(e["title"]) == want] or [e for e in eps if e["episode"] == episode]
    return [_api.cand("pleximages", e["img"], f"Plex Images: {e['title']}") for e in hit]


def register(api):
    global _api
    _api = api

    def find_id(ctx):
        return plex_slug(ctx.cfg.get("plex_url", ""))

    def stills(ctx, season, episode, title):
        return plex_stills(find_id(ctx), season, episode, title)

    api.image_source(
        "pleximages", "Plex Images", stills, order=95,
        fields={"plex_url": ""},
        tip="Plex images: paste the show's watch.plex.tv/show page in the show settings.",
        url_field={"key": "plex_url", "label": "Plex Images", "host": r"^watch\.plex\.tv$", "ok": r"\/show\/[a-z0-9-]+",
                   "example": "watch.plex.tv/show/…", "site": "watch.plex.tv", "nets": [], "row": 95, "list": 95},
        find_id=find_id,
        uses=lambda ctx: bool(ctx.cfg.get("plex_url")),
        relabel=lambda cand, w, h: f"Plex Images {w}x{h}" if w > 0 else "Plex Images")  # the stated size is never shown unmeasured
