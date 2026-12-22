"""Automatic posters: a poster template that is a complete design (a plugin's kind) draws the whole poster by itself, so there is no picture to
choose, and it can make the posters a show needs without being asked: the show's own poster and one for each season Sonarr lists.

  create(name)       the designs the template's shows are missing (one per poster that has no saved design yet), nothing else
  run(only=None)     the same for every template with "auto_posters" on, a pass at a time: called for one show when Sonarr's webhook says
                     something came in (no timed check), so a new season's poster appears straight away; turning the switch on also runs one

A show "uses" the template when one of its posters (show or season) is set to it. Only a design is made (it shows on the Posters page, ready
for Save poster); nothing is written to the Posters folders, nothing goes to the media server, and a poster that already has a design is never
touched (Update posters using this template is the button that re-applies a template). A template that needs a picture on each poster (an
ordinary style) can't do this: it would make posters with no art.
"""
from __future__ import annotations

import os
import threading
import time

from fastapi import HTTPException

from . import activitylog, plugins

_LOCK = threading.Lock()


def can_create(tpl: dict) -> bool:
    """Only a complete design: the plugin draws the whole poster, so a new poster needs no picture."""
    return plugins.is_plugin_kind(tpl.get("kind"))


def _keys(sid: int, seasons: list) -> list[str]:
    ns = sorted({int(n) for n in seasons if int(n) > 0})
    return [f"tv-{sid}"] + [f"tv-{sid}-s{n}" for n in ns] + ([f"tv-{sid}-s0"] if 0 in [int(n) for n in seasons] else [])


def shows_using(name: str) -> list[int]:
    """The Sonarr ids of the shows with a poster (the show's or a season's) set to the template, in order."""
    from . import posters as P, postertemplates as PT
    out: list[int] = []
    for key, _saved in PT._posters_using(name):
        try:
            k = P.parse_key(key)
        except HTTPException:
            continue
        if k["kind"] in ("show", "season") and k["sid"] not in out:
            out.append(k["sid"])
    return out


def create(name: str, only: int | None = None) -> dict:
    """Makes the missing posters' designs for the shows that use the template (just `only` when given). Answers
    {created: number of posters, shows: [{"sid", "title", "created"}], skipped: [plain lines]}. A show Sonarr can't answer for is skipped and named."""
    from . import main as M, posters as P, postertemplates as PT
    tpl = PT.load_template(name)
    if not can_create(tpl):
        raise HTTPException(400, "This poster template needs a picture on each poster, so it can't make posters by itself. Only a complete design (a plugin's) can.")
    if not plugins.poster_kind_on(tpl.get("kind")):
        raise HTTPException(409, PT.needs_kind(tpl.get("kind")))
    if not _LOCK.acquire(timeout=120):
        raise HTTPException(409, "Posters are already being made. Try again in a moment.")
    out = {"created": 0, "shows": [], "skipped": []}
    try:
        stamp = time.strftime("%Y-%m-%d %H:%M")
        for sid in shows_using(name):
            if only is not None and sid != only:
                continue
            made, title = [], ""
            try:
                s = M.series(sid)
                title = s.get("title") or f"show {sid}"
                for key in _keys(sid, s.get("seasons") or []):
                    if os.path.isfile(P.design_path(key)):
                        continue
                    sub = P.subject(key)
                    if os.path.isfile(P.design_path(key)):  # one made meanwhile (by him) is never replaced
                        continue
                    P.store(key, design=P._with_template(P.load(key, sub)["design"], name, sub), edited_at=stamp)
                    made.append(key)
            except HTTPException as ex:
                out["skipped"].append(f"{title or 'show ' + str(sid)}: {ex.detail}")
            except Exception as ex:  # one show's trouble never stops the rest
                out["skipped"].append(f"{title or 'show ' + str(sid)}: {ex.__class__.__name__}: {ex}")
            if made:
                out["created"] += len(made)
                out["shows"].append({"sid": sid, "title": title, "created": len(made)})
                activitylog.add("activity", f"Made {len(made)} poster{'s' if len(made) != 1 else ''} with the poster template “{name}” (not saved yet: open Posters to save).", "info", title)
    finally:
        _LOCK.release()
    return out


def run(only: int | None = None) -> None:
    """One pass over the templates with automatic posters on. Never raises."""
    from . import postertemplates as PT
    try:
        for name, _stem in PT._template_names():
            try:
                tpl = PT.load_template(name)
            except HTTPException:
                continue
            if tpl.get("auto_posters") and can_create(tpl) and plugins.poster_kind_on(tpl.get("kind")):
                try:
                    create(name, only)
                except Exception as ex:  # one template's trouble never stops the others
                    print("CardForge: automatic posters for", name, "failed:", ex, flush=True)
    except Exception as ex:
        print("CardForge: automatic posters pass failed:", ex, flush=True)
