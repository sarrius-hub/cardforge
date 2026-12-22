"""Reading from Mediux's public API (https://docs-preview.mediux.io/api/, read Nov 2026).

Reading needs no account, key or token: public routes are GET-only at https://api.mediux.io. The same docs say apps
can't upload or change artwork, Sets or Boxsets, so nothing here writes. Routes used (checked against Mediux's
openapi.json):
  /shows/tmdb/{tmdb id}    a show by its TMDB id (answers 302 to /shows/{Mediux id}, then the show)
  /shows/{id}/sets         the sets a show has (id, title, creator.username, updatedAt, downloadCount)
  /show-set/{id}           one set: the show's poster/backdrop, seasons[].poster, seasons[].episodes[].titlecard
Pictures are downloaded from https://img.mediux.io/assets/original/{id}.{extension}.
Rules kept (Mediux's agent skill, docs-preview.mediux.io/skills/mediux/SKILL.md): calls come from the server, answers are
re-checked with ETag / If-None-Match, a 429 waits Retry-After (10 minutes when missing) and a 503 waits Retry-After, nothing
polls, small sizes for grids and the original only for the file itself. Wherever a creator's artwork is shown, show
`creator` (their username); the docs write the name "Mediux". Apps can't publish or change artwork there."""
from __future__ import annotations

import os
import time

import httpx
from fastapi import HTTPException


API = "https://api.mediux.io"
IMG = "https://img.mediux.io"
UPSTREAM = 424  # a service failed (see main.py: not 502, which Cloudflare hides)
WAIT_DEFAULT = 600  # seconds to back off after a 429 without Retry-After (Mediux's docs)

_ETAGS: dict[str, tuple[str, dict]] = {}   # path -> (ETag, the answer it was for)
_PAUSE = {"until": 0.0}                    # after a 429, nothing is sent until this time


def user_agent() -> str:
    """Mediux asks every app to name itself in its User-Agent (their launch notes, Dec 2026): CardForge/<version>."""
    return "CardForge/" + os.environ.get("APP_VERSION", "dev")


def _client() -> httpx.Client:  # a function so tests can swap in a stand-in
    return httpx.Client(headers={"User-Agent": user_agent(), "Accept": "application/json"}, timeout=30, follow_redirects=True)


def get(path: str) -> dict | None:
    """The JSON a Mediux public route answers (whole body), None when Mediux has no such thing (404)."""
    wait = _PAUSE["until"] - time.time()
    if wait > 0:
        raise HTTPException(UPSTREAM, f"Mediux asked us to slow down. Try again in {-(-int(wait) // 60)} min.")
    headers = {}
    cached = _ETAGS.get(path)
    if cached:
        headers["If-None-Match"] = cached[0]
    try:
        with _client() as c:
            r = c.get(API + path, headers=headers)
    except httpx.HTTPError:
        raise HTTPException(UPSTREAM, "Mediux didn't answer. Try again in a moment.")
    if r.status_code == 304 and cached:
        return cached[1]
    if r.status_code == 404:
        return None
    if r.status_code in (429, 503):  # 429: wait Retry-After, else 10 minutes; 503: wait Retry-After (a minute if absent)
        try:
            secs = int(r.headers.get("Retry-After", ""))
        except ValueError:
            secs = WAIT_DEFAULT if r.status_code == 429 else 60
        secs = max(secs, 1)
        _PAUSE["until"] = time.time() + secs
        raise HTTPException(UPSTREAM, ("Mediux asked us to slow down" if r.status_code == 429 else "Mediux is busy")
                            + f". Try again in {-(-secs // 60)} min.")
    if r.status_code != 200:
        print(f"CardForge: Mediux answered {r.status_code} for {path}", flush=True)
        raise HTTPException(UPSTREAM, f"Mediux couldn't answer ({r.status_code}).")
    try:
        j = r.json()
    except ValueError:
        raise HTTPException(UPSTREAM, "Mediux sent something CardForge can't read.")
    if r.headers.get("ETag"):
        _ETAGS[path] = (r.headers["ETag"], j)
    return j


def image_url(pic: dict | None) -> str:
    """Where a picture (an asset: id, extension) downloads from, at full size."""
    return f"{IMG}/assets/original/{pic['id']}.{pic['extension']}" if pic and pic.get("id") and pic.get("extension") else ""


def thumb_url(pic: dict | None, size: str = "w300") -> str:
    """A small resized copy for grids (the docs: use the smallest size that fits; download the original only for the file
    itself). A size can answer 404: the caller then falls back to the next smaller size, then image_url()."""
    return f"{IMG}/assets/{size}/{pic['id']}.avif" if pic and pic.get("id") else ""


def _pic(a: dict | None) -> dict | None:
    if not a or not a.get("id"):
        return None
    return {"id": a["id"], "url": image_url(a), "width": a.get("width"), "height": a.get("height"),
            "language": a.get("language"), "modified": a.get("updatedAt")}


def show(tmdb_id: int) -> dict | None:
    """A show on Mediux by its TMDB id: {id (Mediux's), title, year}; None when Mediux doesn't have it."""
    j = get(f"/shows/tmdb/{int(tmdb_id)}")
    d = (j or {}).get("data")
    if not d:
        return None
    return {"id": d["id"], "title": d.get("title") or "", "year": d.get("year")}


def sets(mediux_show_id: int, user: str | None = None) -> list[dict]:
    """The sets a show has, newest change first: {id, title, creator, updated, downloads}. user keeps one creator's."""
    j = get(f"/shows/{int(mediux_show_id)}/sets") or {}
    out = [{"id": s["id"], "title": s.get("title") or "", "creator": (s.get("creator") or {}).get("username") or "",
            "updated": s.get("updatedAt"), "downloads": s.get("downloadCount") or 0} for s in j.get("data") or []]
    if user:
        out = [s for s in out if s["creator"].lower() == user.lower()]
    return sorted(out, key=lambda s: s["updated"] or "", reverse=True)


def set_detail(set_id: int) -> dict | None:
    """One set: {id, title, creator, updated, poster, backdrop, seasons: {n: poster}, cards: {(season, episode): card}};
    a picture is {id, url, width, height, language, modified}. None when the set doesn't exist."""
    j = get(f"/show-set/{int(set_id)}")
    d = (j or {}).get("data")
    if not d:
        return None
    sh = d.get("show") or {}
    seasons, cards = {}, {}
    for se in sh.get("seasons") or []:
        n = se.get("seasonNumber")
        if n is None:
            continue
        if _pic(se.get("poster")):
            seasons[int(n)] = _pic(se["poster"])
        for ep in se.get("episodes") or []:
            c = _pic(ep.get("titlecard"))
            if c and ep.get("episodeNumber") is not None:
                cards[(int(n), int(ep["episodeNumber"]))] = {**c, "title": ep.get("title") or ""}
    return {"id": d["id"], "title": d.get("title") or "", "creator": (d.get("creator") or {}).get("username") or "",
            "updated": d.get("updatedAt"), "poster": _pic(sh.get("poster")), "backdrop": _pic(sh.get("backdrop")),
            "seasons": seasons, "cards": cards}
