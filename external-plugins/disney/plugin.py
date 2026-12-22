"""Disney+ (disneyplus.com) episode pictures (1920x1080) from the show pages he pastes (the `disney_url` setting, one address per line:
a page lists the newest seasons plus the one its ?season= address picks, so paste the page of each season needed). Disney+'s robots.txt asks
bots to stay out, so nothing is searched or crawled: only the pages pasted are read, plus one more for a season a pasted page doesn't list,
whose address comes from the season ids that page carries. Each result is kept for a day in the image cache (lookups). The page lists each
episode's thumbnail as alt="thumbnail - S2:E7 <title>". Used only for a show with a Disney+ page saved."""
import html
import json
import os
import re
import time

import httpx

_api = None  # the plugin api (set by register): UA, cand, norm, lookup_dir


def disney_page(page_url: str = "") -> str | None:
    m = re.search(r"disneyplus\.com/(?:[a-z]{2}-[a-z]{2}/)?browse/(entity-[0-9a-f-]+)", page_url or "")
    return m.group(1) if m else None


def _disney_path(page_url: str) -> str:
    """The pasted page's own path with its region (en-au), since each region's page lists different seasons."""
    m = re.search(r"disneyplus\.com/((?:[a-z]{2}-[a-z]{2}/)?browse/entity-[0-9a-f-]+)", page_url or "")
    return m.group(1) if m else ""


def disney_episodes(page_urls: str) -> list[dict]:
    """One page, or several (one per line): a Disney+ page lists the newest seasons plus the one its ?season= address picks."""
    out, seen = [], set()
    for url in (page_urls or "").split():
        for e in _disney_one(url):
            if (e["season"], e["episode"]) not in seen:
                seen.add((e["season"], e["episode"]))
                out.append(e)
    return out


def _disney_one(page_url: str) -> list[dict]:
    ent = disney_page(page_url)
    if not ent:
        return []
    path = _disney_path(page_url)
    q = re.search(r"[?&]season=([0-9a-f-]{36})", page_url)
    if q:
        path += "?season=" + q.group(1)
    p = os.path.join(_api.lookup_dir, f"disney/{re.sub(r'[/?=]', '_', path)}.json")
    if os.path.exists(p) and time.time() - os.path.getmtime(p) < 86400:
        return json.load(open(p, encoding="utf-8"))
    r = httpx.get(f"https://www.disneyplus.com/{path}", headers=_api.UA, timeout=30, follow_redirects=True)
    r.raise_for_status()
    # the page also lists its seasons' ids ("seasons":[{"id":"…","name":"Season 1"}]): kept so a season's own page can be read
    seasons = {int(n): i for i, n in re.findall(r'\{"id":"([0-9a-f-]{36})","name":"Season (\d+)"\}', r.text)}
    if seasons:
        sp = os.path.join(_api.lookup_dir, f"disney/seasons_{ent}.json")
        os.makedirs(os.path.dirname(sp), exist_ok=True)
        json.dump(seasons, open(sp, "w", encoding="utf-8"))
    eps, seen = [], set()
    for m in re.finditer(r'<img src="[^"]*?/variant/disney/([0-9a-f-]+)/compose[^"]*" alt="thumbnail - S(\d+):E(\d+) ([^"]*)"', r.text):
        key = (int(m.group(2)), int(m.group(3)))
        if key in seen:
            continue
        seen.add(key)
        eps.append({"season": key[0], "episode": key[1], "title": html.unescape(m.group(4)), "img": m.group(1)})
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(eps, open(p, "w", encoding="utf-8"))
    return eps


def _disney_season_page(page_url: str, season: int) -> list[dict]:
    """A season the pasted page doesn't list: its address comes from the season ids the page itself carries (one extra page, kept a day)."""
    for url in (page_url or "").split():
        ent = disney_page(url)
        if not ent or "season=" in url:
            continue
        sp = os.path.join(_api.lookup_dir, f"disney/seasons_{ent}.json")
        if not os.path.exists(sp):
            _disney_one(url)
        if os.path.exists(sp):
            sid = json.load(open(sp, encoding="utf-8")).get(str(season))
            if sid:
                return _disney_one(url.split("?")[0] + "?season=" + sid)
    return []


def disney_stills(page_url: str, season: int, episode: int, title: str) -> list[dict]:
    eps = [e for e in disney_episodes(page_url) if e["season"] == season]
    if not eps:
        eps = [e for e in _disney_season_page(page_url, season) if e["season"] == season]
    want = _api.norm(title)
    hit = [e for e in eps if want and _api.norm(e["title"]) == want] or [e for e in eps if e["episode"] == episode]
    base = "https://disney.images.edge.bamgrid.com/ripcut-delivery/v2/variant/disney/"
    # the pictures are 1920x1080 at the source: a bigger width returns the same size
    return [_api.cand("disney", f"{base}{e['img']}/compose?format=jpeg&width=1920&quality=100", f"Disney+: {e['title']}", 1920, 1080,
                 thumb=f"{base}{e['img']}/compose?format=webp&width=480") for e in hit]


def register(api):
    global _api
    _api = api

    def stills(ctx, season, episode, title):
        return disney_stills(ctx.cfg.get("disney_url", ""), season, episode, title)

    api.image_source(
        "disney", "Disney+", stills, order=70, auto_order=85,  # Download images tries it after BBC
        # the "Disney" row of the network table holds only the hint: Disney+ is never listed there, and a Disney network alone does not use it
        networks=({"match": "Disney", "rank": 60, "listed": False,
                   "tip": "Disney+: paste the show's Disney+ page in the show settings (only that page is read)."},),
        fields={"disney_url": ""},
        url_field={"key": "disney_url", "label": "Disney+", "host": r"(^|\.)disneyplus\.com$", "ok": r"\/browse\/entity-[0-9a-f-]+",
                   "example": "disneyplus.com/…/browse/entity-…", "many": True, "nets": ["disney"], "row": 40, "list": 60},
        uses=lambda ctx: bool(disney_page(ctx.cfg.get("disney_url", ""))))
