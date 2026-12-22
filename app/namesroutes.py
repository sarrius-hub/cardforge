"""The /api/names endpoints (Settings → File names): the templates, saving them and the preview (moved out of main.py)."""
from __future__ import annotations

import os

from fastapi import APIRouter, Body, HTTPException

from . import naming, settings

router = APIRouter()


@router.get("/api/names")
def api_names():
    from . import main as M
    t = M.name_templates()
    return {"values": t, "standard": naming.STANDARD, "labels": naming.LABELS, "tokens": naming.TOKENS,
            "allowed": {k: list(v) for k, v in naming.ALLOWED.items()},
            "problems": {k: naming.problem(t[k], k) for k in t}}


@router.put("/api/names")
def api_names_put(body: dict = Body(...)):
    """body: the templates by kind (poster, season_poster, specials_poster, titlecard, folder_backup, folder_mediux,
    folder_season); "" = the standard name. A template with a problem is refused here (the page shows the reason first)."""
    new = {}
    for kind, key in naming.SETTING_KEYS.items():
        if kind not in body:
            continue
        t = str(body[kind] or "").strip()[:200]
        why = naming.problem(t, kind)
        if why:
            raise HTTPException(400, f"{naming.LABELS[kind]}: {why}.")
        new[key] = t
    settings.save(new)
    return api_names()


@router.post("/api/names/preview")
def api_names_preview(body: dict = Body(...)):
    """body: show (id), season and episode (numbers, optional), templates (by kind; the ones being typed, saved or not).
    -> for each kind the name it gives with this show's values ("" and custom false: the standard name is used)."""
    from . import main as M
    sid = int(body.get("show") or 0)
    if not sid:  # no show to try them on: just what's wrong with each
        return {"names": {k: {"problem": naming.problem(str(v or "").strip(), k)} for k, v in (body.get("templates") or {}).items() if k in naming.ALLOWED},
                "places": {}, "folders": {}}
    season = int(body["season"]) if body.get("season") not in (None, "") else None
    ep = None
    if season is not None and body.get("episode") not in (None, ""):
        want = int(body["episode"])
        ep = next((e for e in M.season_episodes(sid, season) if want in e["episodes"]), None)
    if season is None:  # the first real season (not Specials)
        season = next((sn for sn in sorted(M.series(sid).get("seasons") or []) if sn), 1)
    if ep is None:
        eps = M.season_episodes(sid, season)
        ep = next((e for e in eps if e.get("video")), eps[0] if eps else None)
    values = M.name_values(sid, season, ep)
    tp = {k: str((body.get("templates") or {}).get(k) or "").strip() for k in naming.ALLOWED}
    out = {}
    for kind, t in tp.items():
        name, top, custom = naming.render(t, values, kind)
        out[kind] = {"name": name, "from_top": top, "custom": custom, "problem": naming.problem(t, kind)}

    def pick(kind, std):  # (name, from the top) the template gives, else the standard name
        o = out[kind]
        return (o["name"], o["from_top"]) if o["custom"] else (std, False)
    stem = os.path.splitext(os.path.basename(ep["video"]))[0] if ep and ep.get("video") else (values.get("EpisodeFileName") or "Episode")
    title = values["Title"]
    z_show = pick("folder_backup", M.winsafe(M.tv_folder(sid) or title))[0]
    mx_show = pick("folder_mediux", M.show_cfg(sid).get("mediux_folder") or title)[0]
    sd_name = pick("folder_season", f"Season {season:02d}")[0]
    tv_show = M.tv_folder(sid) or title
    tv_season = (os.path.relpath(os.path.dirname(ep["video"]), settings.TV).replace("/", "\\")
                 if ep and ep.get("video") and settings.tv_dir() else f"{tv_show}\\Season {season:02d}")
    bs = lambda *p: "\\".join(x.replace("/", "\\") for x in p if x)  # noqa: E731
    # where each kind lives in TV Shows (beside the videos / the show / its Specials folder)
    tv_dir_of = {"titlecard": tv_season, "season_poster": tv_show, "poster": tv_show, "specials_poster": tv_show}
    places: dict = {}
    for kind in ("titlecard", "poster", "season_poster", "specials_poster"):
        std_backup, std_tv = {"titlecard": (stem, stem), "poster": ("poster",) * 2, "season_poster": (f"Season{season:02d}",) * 2,
                              "specials_poster": ("season-specials-poster",) * 2}[kind]
        name, top = pick(kind, std_backup)
        tv_name = out[kind]["name"] if out[kind]["custom"] else std_tv
        card = kind == "titlecard"
        row = {"tv": bs(tv_dir_of[kind], tv_name + ".jpg")}
        if settings.backup_on():
            row["backup"] = bs("Backup", *([] if top else [z_show, "Cards" if card else "Posters"] + ([sd_name] if card else [])), name + ".jpg")
        if settings.mediux_on():
            row["mediux"] = bs("Mediux Upload", *([] if top else [mx_show] + ([sd_name] if card else [])), name + ".jpg")
        places[kind] = row
    return {"values": values, "names": out, "places": places, "folders": {"backup": z_show, "mediux": mx_show, "season": sd_name}}
