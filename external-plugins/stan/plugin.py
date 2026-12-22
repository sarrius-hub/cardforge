"""Stan (stan.com.au) episode pictures, read from a show's public season page. A show's Stan address name (the part after /watch/) comes
from a pasted Stan link (the `stan_url` setting), else from the show's title as a slug. A season's list is kept for a day in the image
cache (lookups). Used for a show on the network Stan, or one with a Stan link saved."""
import html
import json
import os
import re
import time

import httpx

_api = None  # the plugin api (set by register): UA, cand, norm, slugify, lookup_dir


def stan_slug(title: str, page_url: str = "") -> str | None:
    """From a pasted stan.com.au/watch/<slug> link, else the show's title as a slug."""
    m = re.search(r"stan\.com\.au/watch/([a-z0-9-]+)", page_url or "")
    return m.group(1) if m else (_api.slugify(title) or None)


def stan_episodes(slug: str, season: int) -> list[dict]:
    p = os.path.join(_api.lookup_dir, f"stan/{slug}/{season}.json")
    if os.path.exists(p) and time.time() - os.path.getmtime(p) < 86400:
        return json.load(open(p, encoding="utf-8"))
    r = httpx.get(f"https://www.stan.com.au/watch/{slug}/season-{season}", headers=_api.UA, timeout=30, follow_redirects=True)
    if r.status_code == 404:
        return []
    r.raise_for_status()
    eps = []
    if f"/watch/{slug}/season-{season}" in r.text or season == 1:  # Stan shows season 1 for a season it doesn't have
        for m in re.finditer(r'entry__title">([^<]*)</h3>.*?entry__subtitle">EPISODE (\d+).*?data-url="([^"?]+)', r.text, re.S):
            eps.append({"episode": int(m.group(2)), "title": html.unescape(m.group(1)), "img": m.group(3)})
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(eps, open(p, "w", encoding="utf-8"))
    return eps


def stan_stills(slug: str | None, season: int, episode: int, title: str) -> list[dict]:
    if not slug:
        return []
    want = _api.norm(title)
    eps = stan_episodes(slug, season)
    hit = [e for e in eps if want and _api.norm(e["title"]) == want] or [e for e in eps if e["episode"] == episode]
    return [_api.cand("stan", e["img"], f"Stan: {e['title']}", 1920, 1080) for e in hit]


def register(api):
    global _api
    _api = api

    def find_id(ctx):
        return stan_slug(ctx.title, ctx.cfg.get("stan_url", ""))

    def stills(ctx, season, episode, title):
        return stan_stills(find_id(ctx), season, episode, title)

    api.image_source(
        "stan", "Stan", stills, order=50,
        networks=({"match": "Stan", "create": False},),  # the network named Stan counts for the "needs the plugin" note; Stan has no row of its own in the network table
        fields={"stan_url": ""},
        url_field={"key": "stan_url", "label": "Stan", "host": r"(^|\.)stan\.com\.au$", "ok": r"\/watch\/[a-z0-9-]+",
                   "example": "stan.com.au/watch/…", "nets": ["=stan"], "row": 70, "list": 70},
        find_id=find_id,
        uses=lambda ctx: bool(ctx.cfg.get("stan_url")) or ctx.network == "stan")
