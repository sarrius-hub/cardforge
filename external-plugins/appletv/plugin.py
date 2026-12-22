"""Apple TV (tv.apple.com) episode pictures: Apple's official 3840x2160 stills. A show's Apple TV id comes from a pasted Apple TV link
(the `apple_url` setting), else from a search for its exact title; it is kept in the show's file (`apple_resolved`) for 30 days.
Its pictures are measured by the core like any site's, and the label then says the size that was measured."""
import re
import time

import httpx

APPLE_SFS = ("us", "au")   # Apple TV storefronts (countries) tried in this order for pages and the episode list; the next one is used when one finds nothing
_apple_params: dict = {}
_apple_eps: dict = {}
_api = None  # the plugin api (set by register): UA, cand, norm


def _apple_page(url: str) -> str:
    r = httpx.get(url, headers=_api.UA, timeout=30, follow_redirects=True)
    r.raise_for_status()
    return r.text


def apple_show_id(title: str, page_url: str = "") -> str | None:
    """From a pasted Apple TV show link, or by searching Apple TV for the exact title."""
    m = re.search(r"(umc\.cmc\.[a-z0-9]+)", page_url or "")
    if m:
        return m.group(1)
    want, err = _api.norm(title), None
    for sf in APPLE_SFS:
        try:
            html = _apple_page(f"https://tv.apple.com/{sf}/search?term={httpx.QueryParams({'q': title})['q']}")
        except httpx.HTTPError as e:
            err = e
            continue
        for slug, sid in re.findall(r"/[a-z]{2}/show/([a-z0-9\-]+)/(umc\.cmc\.[a-z0-9]+)", html):
            if _api.norm(slug) == want:
                return sid
    if err:
        raise err
    return None


def _apple_api_params(show_id: str, sf: str) -> dict:
    old = _apple_params.get(sf) or {}
    if old.get("p") and time.time() - old.get("at", 0) < 3000:
        return old["p"]
    html = _apple_page(f"https://tv.apple.com/{sf}/show/x/{show_id}")
    m = re.search(r'"utscf":"([^"]+)","caller":"([^"]+)","sf":"(\d+)","v":"(\d+)","pfm":"([^"]+)","locale":"([^"]+)"', html)
    k = re.search(r'"utsk":"([^"]+)"', html)
    if not (m and k):
        raise ValueError("Apple TV page format changed")
    p = {"utscf": m.group(1), "utsk": k.group(1), "caller": m.group(2), "sf": m.group(3), "v": m.group(4),
         "pfm": m.group(5), "locale": m.group(6)}
    _apple_params[sf] = {"p": p, "at": time.time()}
    return p


def _apple_img_id(url: str) -> str:
    return url.split("/image/thumb/")[-1].split("/{w}")[0]


def apple_episodes(show_id: str) -> list[dict]:
    """Every episode, each with "_arts": its stills, best first. The first storefront in APPLE_SFS that lists any episodes is used."""
    if show_id in _apple_eps:
        return _apple_eps[show_id]
    err = None
    for sf in APPLE_SFS:
        try:
            out = _apple_episodes_in(show_id, sf)
        except (httpx.HTTPError, ValueError) as e:
            err = e
            continue
        if out:
            _apple_eps[show_id] = out
            return out
    if err:
        raise err
    return []


def _apple_episodes_in(show_id: str, sf: str) -> list[dict]:
    p, out, plays, links, start = _apple_api_params(show_id, sf), [], {}, {}, 0
    while True:
        r = httpx.get(f"https://tv.apple.com/api/uts/v3/shows/{show_id}/episodes",
                      params={**p, "nextToken": f"{start}:100"}, headers=_api.UA, timeout=30)
        r.raise_for_status()
        d = r.json().get("data") or {}
        got = d.get("episodes") or []
        out += got
        plays.update(d.get("playables") or {})
        links.update(d.get("episodesPlayables") or {})
        start += 100
        if not got or len(out) >= (d.get("totalEpisodeCount") or 0):
            break
    for e in out:
        signed, arts = set(), []
        for link in links.get(e.get("id"), []):
            pl = plays.get(link.get("playableId")) or {}
            art = (pl.get("images") or {}).get("coverArt") or {}
            if not art.get("url"):
                continue
            # ABC's "CZ" version of an episode is the Auslan (sign language) one: its still carries the signing badge
            if str(pl.get("externalId", "")).startswith("CZ"):
                signed.add(_apple_img_id(art["url"]))
            else:
                arts.append(art)
        poster = (e.get("images") or {}).get("posterArt") or {}  # contentImage is the same still with a blur across the bottom
        keep, seen = [], set()
        for art in ([poster] if poster.get("url") else []) + sorted(arts, key=lambda a: -(a.get("width") or 0)):
            i = _apple_img_id(art["url"])
            if i not in signed and i not in seen:
                seen.add(i)
                keep.append(art)
        e["_arts"] = keep
    return out


def apple_stills(show_id: str | None, season: int, episode: int, title: str = "") -> list[dict]:
    if not show_id:
        return []
    eps = apple_episodes(show_id)
    want = _api.norm(title.split(" + ")[0])
    hit = next((e for e in eps if want and _api.norm(e.get("title")) == want), None) \
        or next((e for e in eps if e.get("seasonNumber") == season and e.get("episodeNumber") == episode), None)
    out = []
    for img in (hit or {}).get("_arts", []):
        w, h = img.get("width") or 3840, img.get("height") or 2160
        url = img["url"].replace("{w}", str(w)).replace("{h}", str(h)).replace("{f}", "jpg")
        thumb = img["url"].replace("{w}", "400").replace("{h}", "225").replace("{f}", "jpg")
        out.append(_api.cand("appletv", url, f"Apple TV {w}x{h}", w, h, thumb=thumb))
    return out


def register(api):
    global _api
    _api = api

    def find_id(ctx):
        """The show's Apple TV id: from a pasted Apple TV link, else found by exact title (kept)."""
        key = ctx.cfg.get("apple_url") or ""
        c = ctx.kept("apple_resolved") or {}
        if c.get("key") == key and c.get("id") and time.time() - c.get("at", 0) < 30 * 86400:
            return c["id"]
        found = apple_show_id(ctx.title, key)
        ctx.keep("apple_resolved", {"key": key, "id": found, "at": time.time()})
        return found

    def stills(ctx, season, episode, title):
        # find_id is called here, not through ctx.id: a failed search must reach the page as "Apple TV: <error>"
        return apple_stills(find_id(ctx), season, episode, title)

    api.image_source(
        "appletv", "Apple TV", stills, order=20,
        networks=({"match": "Apple TV", "rank": 30},),  # its row in the network table: Z, Apple TV, TMDB, TVmaze, frame
        fields={"apple_url": ""},
        url_field={"key": "apple_url", "label": "Apple TV", "host": r"(^|\.)tv\.apple\.com$", "ok": r"umc\.cmc\.[a-z0-9]+",
                   "example": "tv.apple.com/…/show/…/umc.cmc.…", "nets": ["apple"], "row": 10, "list": 10},
        find_id=find_id,
        uses=lambda ctx: bool(ctx.cfg.get("apple_url")) or "apple" in ctx.network,
        relabel=lambda cand, w, h: f"Apple TV {w}x{h}" if w > 0 else "Apple TV")  # the stated size is never shown unmeasured
