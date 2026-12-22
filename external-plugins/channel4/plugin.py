"""Channel 4 (channel4.com) episode pictures, read from a show's public programme page (1920x1080). A show's programme name (the part
after /programmes/) comes from a pasted Channel 4 link (the `c4_url` setting), else from the show's title as a slug. A programme's list is
kept for a day in the image cache (lookups)."""
import json
import os
import re
import time

import httpx

_api = None  # the plugin api (set by register): UA, cand, norm, slugify, lookup_dir


def c4_slug(title: str, page_url: str = "") -> str | None:
    """From a pasted channel4.com/programmes/<slug> link, else the show's title as a slug."""
    m = re.search(r"channel4\.com/programmes/([a-z0-9-]+)", page_url or "")
    return m.group(1) if m else (_api.slugify(title) or None)


def _c4_text(s: str) -> str:
    """The page writes its data as JavaScript strings (\\u002F for a slash): turn one back into plain text."""
    try:
        return json.loads('"' + s + '"')
    except ValueError:
        return s


def c4_episodes(slug: str) -> list[dict]:
    """Every episode on the show's programme page: series number, episode number, title and the original 1920x1080 picture."""
    p = os.path.join(_api.lookup_dir, f"c4/{slug}.json")
    if os.path.exists(p) and time.time() - os.path.getmtime(p) < 86400:
        return json.load(open(p, encoding="utf-8"))
    r = httpx.get(f"https://www.channel4.com/programmes/{slug}", headers=_api.UA, timeout=30, follow_redirects=True)
    if r.status_code == 404:
        return []
    r.raise_for_status()
    eps, seen = [], set()
    for m in re.finditer(r'"episodeNumber":(\d+),"firstTXChannel":"[^"]*","seriesNumber":(\d+),"image":\{"src":"([^"]+)".{0,900}?"originalTitle":"([^"]*)"', r.text):
        key = (int(m.group(2)), int(m.group(1)))
        if key in seen:
            continue
        seen.add(key)
        # without the ?imformat/resize part the address is the original 1920x1080 JPEG (a resize to 4K only enlarges it)
        eps.append({"season": key[0], "episode": key[1], "title": _c4_text(m.group(4)), "img": _c4_text(m.group(3)).split("?")[0]})
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(eps, open(p, "w", encoding="utf-8"))
    return eps


def c4_stills(slug: str | None, season: int, episode: int, title: str) -> list[dict]:
    if not slug:
        return []
    want = _api.norm(title)
    eps = [e for e in c4_episodes(slug) if e["season"] == season]
    hit = [e for e in eps if want and _api.norm(e["title"]) == want] or [e for e in eps if e["episode"] == episode]
    return [_api.cand("channel4", e["img"], f"Channel 4: {e['title']}", 1920, 1080) for e in hit]


def register(api):
    global _api
    _api = api

    def find_id(ctx):
        return c4_slug(ctx.title, ctx.cfg.get("c4_url", ""))

    def stills(ctx, season, episode, title):
        return c4_stills(find_id(ctx), season, episode, title)

    api.image_source(
        "channel4", "Channel 4", stills, order=60,
        networks=({"match": "Channel 4", "rank": 40},),
        tip="Channel 4 images: paste the show's channel4.com/programmes page in the show settings if its title differs.",
        fields={"c4_url": ""},
        url_field={"key": "c4_url", "label": "Channel 4", "host": r"(^|\.)channel4\.com$", "ok": r"\/programmes\/[a-z0-9-]+",
                   "example": "channel4.com/programmes/…", "nets": ["=channel 4"], "row": 60, "list": 40},
        find_id=find_id,
        uses=lambda ctx: bool(ctx.cfg.get("c4_url")) or ctx.network == "channel 4")
