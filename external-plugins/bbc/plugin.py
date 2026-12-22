"""BBC (bbc.co.uk) episode pictures, read from the programme pages (1920x1080). A show's BBC id comes from a pasted bbc.co.uk link (the
`bbc_url` setting), else from the show's exact title in the BBC's A to Z of programmes (only when exactly one show has it); the found id is
kept in the show's file (`bbc_resolved`) for 30 days. Series, guides and the A to Z pages are kept for a day or a week in the image cache
(lookups)."""
import html
import json
import os
import re
import time

import httpx

_api = None  # the plugin api (set by register): UA, cand, norm, lookup_dir


BBC_PID = r"([a-z0-9]{8})"


def bbc_pid(page_url: str = "") -> str | None:
    """Only from a pasted bbc.co.uk/programmes/<id> link: a show's BBC id can't be worked out from its title."""
    m = re.search(r"bbc\.co\.uk/(?:programmes|iplayer/episodes?(?:/[a-z0-9-]+)?)/" + BBC_PID, page_url or "")
    return m.group(1) if m else None


def _bbc_name(s: str) -> str:
    """A title as the A to Z page files it: no leading "The", no year, no punctuation."""
    s = re.sub(r"\s*\(\d{4}\)\s*$", "", html.unescape(s or "").replace("&", " and ").strip())
    return _api.norm(re.sub(r"^the\s+", "", s, flags=re.I))


def bbc_find(title: str) -> str | None:
    """The show's BBC id from bbc.co.uk/programmes/a-z (programmes available now), only when exactly one show has this exact title."""
    want = _bbc_name(title)
    first = re.sub(r"^the\s+", "", title.strip(), flags=re.I)[:1].lower()
    if not (want and first.isalnum()):
        return None
    first = first if first.isalpha() else "0-9"
    found: dict[str, str] = {}
    pages = 1
    page = 1
    while page <= pages and page <= 30:
        p = os.path.join(_api.lookup_dir, f"bbc/az_{first}_{page}.html")
        if os.path.exists(p) and time.time() - os.path.getmtime(p) < 7 * 86400:
            text = open(p, encoding="utf-8").read()
        else:
            r = httpx.get(f"https://www.bbc.co.uk/programmes/a-z/by/{first}/player", params={"page": page} if page > 1 else None,
                          headers=_api.UA, timeout=30, follow_redirects=True)
            r.raise_for_status()
            text = r.text
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "w", encoding="utf-8").write(text)
        m = re.search(r"Page \d+ of (\d+)", text)
        pages = int(m.group(1)) if m else 1
        for pid, name in re.findall(r'programme__titles"><a href="https://www.bbc.co.uk/programmes/([a-z0-9]{8})"[^>]*><span class="programme__title[^"]*"><span>([^<]*)', text):
            if _bbc_name(name) == want:
                found[pid] = name
        page += 1
    return next(iter(found)) if len(found) == 1 else None


def _bbc_json(path: str) -> dict:
    p = os.path.join(_api.lookup_dir, f"bbc/{path.strip('/').replace('/', '_')}")
    if os.path.exists(p) and time.time() - os.path.getmtime(p) < 86400:
        return json.load(open(p, encoding="utf-8"))
    r = httpx.get(f"https://www.bbc.co.uk/programmes/{path}", headers=_api.UA, timeout=30, follow_redirects=True)
    if r.status_code == 404:
        return {}
    r.raise_for_status()
    j = r.json()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(j, open(p, "w", encoding="utf-8"))
    return j


def bbc_series(pid: str) -> list[dict]:
    """The show's series, from a pasted link to the show (brand) or to one of its series."""
    prog = (_bbc_json(f"{pid}.json") or {}).get("programme") or {}
    brand = pid if prog.get("type") == "brand" else ((prog.get("parent") or {}).get("programme") or {}).get("pid")
    return (_bbc_json(f"{brand}/series.json") or {}).get("programmes", []) if brand else []


def bbc_episodes(series_pid: str) -> list[dict]:
    """A series' episodes in the order they aired, each with the BBC picture id (the guide lists the newest first)."""
    p = os.path.join(_api.lookup_dir, f"bbc/guide_{series_pid}.json")
    if os.path.exists(p) and time.time() - os.path.getmtime(p) < 86400:
        return json.load(open(p, encoding="utf-8"))
    out, seen = [], set()
    for page in range(1, 11):
        r = httpx.get(f"https://www.bbc.co.uk/programmes/{series_pid}/episodes/guide", params={"page": page} if page > 1 else None,
                      headers=_api.UA, timeout=30, follow_redirects=True)
        if r.status_code == 404:
            break
        r.raise_for_status()
        new = 0
        for blk in r.text.split('<div class="programme programme--')[1:]:
            pid = re.search(r'data-pid="([a-z0-9]+)"', blk)
            img = re.search(r"images/ic/\d+x\d+/([a-z0-9]+)\.jpg", blk)
            ti = re.search(r'programme__titles.*?</h2>', blk, re.S)
            if not (pid and ti) or pid.group(1) in seen:
                continue
            seen.add(pid.group(1))
            new += 1
            title = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", ti.group(0).split(">", 1)[1]))).strip()
            out.append({"pid": pid.group(1), "title": title, "img": img.group(1) if img else ""})
        if not new:
            break
    out.reverse()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(out, open(p, "w", encoding="utf-8"))
    return out


def bbc_stills(pid: str | None, season: int, episode: int, title: str) -> list[dict]:
    if not pid:
        return []
    series = bbc_series(pid)
    # BBC series numbers can repeat or be split ("Series 5 - Manchester"), so the title "Series N" comes first
    # QI's series are lettered (Series X is Sonarr's season 24), so "Series <letter>" counts as the season's number too
    names = {f"series {season}"} | ({f"series {chr(64 + season)}".lower()} if 1 <= season <= 26 else set())
    hit = [x for x in series if x.get("title", "").lower() in names] or [x for x in series if x.get("position") == season]
    want, out = _api.norm(title), []
    for sr in hit[:1]:
        eps = bbc_episodes(sr["pid"])
        pick = [e for e in eps if want and _api.norm(e["title"]) == want]
        if not pick:
            pick = [e for e in eps if re.fullmatch(rf"(?:Episode )?{episode}", e["title"], re.I)] or eps[episode - 1:episode]
        for e in pick:
            if e["img"]:
                out.append(_api.cand("bbc", f"https://ichef.bbci.co.uk/images/ic/1920x1080/{e['img']}.jpg",
                                f"BBC: {sr['title']}, {e['title']}", 1920, 1080,
                                thumb=f"https://ichef.bbci.co.uk/images/ic/480x270/{e['img']}.jpg"))
    return out


def register(api):
    global _api
    _api = api

    def find_id(ctx):
        """The show's BBC id: from a pasted bbc.co.uk link, else found by exact title on the BBC's A to Z (kept)."""
        pasted = bbc_pid(ctx.cfg.get("bbc_url") or "")
        if pasted:
            return pasted
        c = ctx.kept("bbc_resolved") or {}
        if c.get("title") == ctx.title and time.time() - c.get("at", 0) < 30 * 86400:
            return c.get("id")
        found = bbc_find(ctx.title)
        ctx.keep("bbc_resolved", {"title": ctx.title, "id": found, "at": time.time()})
        return found

    def stills(ctx, season, episode, title):
        # find_id is called here, not through ctx.id: a failed look-up must reach the page as "BBC: <error>"
        return bbc_stills(find_id(ctx), season, episode, title)

    api.image_source(
        "bbc", "BBC", stills, order=80,
        networks=({"match": "BBC", "rank": 50},),
        tip="BBC images: found by the show's exact title on the BBC A to Z; paste its bbc.co.uk/programmes page in the show settings if that fails.",
        fields={"bbc_url": ""},
        url_field={"key": "bbc_url", "label": "BBC", "host": r"(^|\.)bbc\.co\.uk$",
                   "ok": r"\/(?:programmes|iplayer\/episodes?)\/(?:[a-z0-9-]+\/)?[a-z0-9]{8}",
                   "example": "bbc.co.uk/programmes/…", "nets": ["bbc"], "row": 50, "list": 50},
        find_id=find_id,
        uses=lambda ctx: bool(bbc_pid(ctx.cfg.get("bbc_url", ""))) or "bbc" in ctx.network)
