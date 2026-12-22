"""The show page's endpoints: a show, its seasons and episodes, picking and uploading pictures, Remove logo, previews and card drawing, saving, the background warm-up and the Mediux season zips (moved out of main.py)."""
from __future__ import annotations

import asyncio
import contextlib
import glob
import io
import json
import os
import re
import tempfile
import threading
import time
import uuid

from PIL import Image
from fastapi.responses import FileResponse
from fastapi.responses import JSONResponse
from fastapi.responses import Response
import httpx
from fastapi import APIRouter, Body, File, Form, HTTPException, UploadFile

from . import activitylog, ffmpegtool, logodetect, logoremove, mediaserver, plugins, previewgate, psdimport, render, settings, sources, templatestore

router = APIRouter()


@router.post("/api/show/{sid}/tv-folder")
def set_tv_folder(sid: int, body: dict = Body(...)):
    """Confirm (or clear, with folder null) which TV Shows folder holds this show."""
    from . import main as M
    M.series(sid)
    folder = (body.get("folder") or "").strip()
    cfg = M.show_cfg(sid)
    if not folder:
        cfg.pop("tv_folder", None)
    else:
        if os.path.basename(folder) != folder or not os.path.isdir(os.path.join(settings.TV, folder)):
            raise HTTPException(400, "No such folder in TV Shows")
        cfg["tv_folder"] = folder
    M.save_show_cfg(sid, cfg)
    M._SONARR.clear()
    return {"ok": True, "folder": cfg.get("tv_folder")}


def ep_for_render(sid: int, season: int, code: str) -> dict:
    """Only what drawing a card (and its cache key) needs, for one episode: no video, folder or card-file lookups, so a
    preview doesn't wait on the NAS. Same values as season_episodes gives for these fields."""
    from . import main as M
    cfg = M.show_cfg(sid)
    for grp, nums, c, ov, title in M.season_groups(sid, season, cfg):
        if c == code:
            return M._light_ep(season, grp, nums, c, ov, title)
    raise HTTPException(404, f"{code} not found")


def save_state(ep: dict) -> str:
    """What saving would do for an episode, from its listing ("Complete" episodes count like any other): "noimage" (no image chosen yet), "bad" (its image
    file is gone), "skip" (saved and up to date), "replace" (needs saving, or its card file was changed outside CardForge, and a
    card file is already there) or "new". Saving takes "new" and "replace". Needs file_check; for "replace" or "new" with no Backup card it looks once at the card file beside the video."""
    if not ep.get("still"):
        return "noimage"
    if not os.path.exists(ep["still"].get("path") or ""):
        return "bad"
    if ep.get("done") and not ep.get("changed") and ep.get("file_check") not in ("changed", "missing"):
        return "skip"  # (a card file changed outside CardForge, or gone, is a "replace" the preview offers, unticked)
    if ep.get("z_card_mtime"):
        return "replace"
    return "replace" if ep.get("y_path") and os.path.exists(ep["y_path"]) else "new"


def with_keys(sid: int, eps: list[dict], fetch: bool = True, card_keys: bool = True) -> list[dict]:
    """fetch=False: never ask TMDB for the show's "Series" answer (the save preview uses only what is kept).
    card_keys=False: leave out each card's preview key (card_key), which only the season page's pictures use."""
    from . import main as M
    cfg = M.show_cfg(sid)
    shared: dict = {}  # what is the same for every episode of the season, looked up once (see _card_inputs)
    if not fetch:
        shared["series_word"] = M.season_mode(sid, cfg, fetch=False)
    for e in eps:
        inputs = M._card_inputs(sid, e, cfg, shared) if e.get("still") else None  # one lookup for both keys
        if card_keys:
            e["card_key"] = card_key(sid, e, cfg, inputs, shared) if inputs else ""
        # saved, but the template, image, framing, text or show options have changed since
        # (cards saved before this was recorded have no saved_key, so they can't be checked)
        e["changed"] = bool(e.get("done") and e.get("still") and e.get("saved_key") and e["saved_key"] != M.design_key(sid, e, cfg, inputs, shared))
        if e.get("done") and e.get("still") and e.get("saved_name") and not e.get("placeholder") and e["saved_name"] not in (M.card_id(e), e.get("card_old_name")):
            e["changed"] = True  # saved before the video arrived, or File names changed: save again under the name now wanted (a card saved under the earlier
            # standard name, <video>-thumb.jpg, is still the standard one: card_old_name)
        # the saved card file itself (not the design): "ok", "changed" (replaced or edited outside CardForge), "missing" or "unknown"
        e["file_check"] = card_file_state(e.get("saved_file"), (e.get("y_path"), e.get("z_card_path"))) if e.get("done") else "unknown"
    return eps


def find_ep(sid: int, season: int, code: str) -> dict:
    from . import main as M
    for e in M.season_episodes(sid, season, {code}):
        if e["code"] == code:
            return e
    raise HTTPException(404, f"{code} not found")


def auto_kick(sid: int):
    """After you save cards for a show with automatic cards on: its finished jobs are cleared straight away."""
    from . import autocards as AC
    from . import main as M
    if AC.automated(sid, M.show_cfg(sid)):
        threading.Thread(target=AC.auto_run, args=(sid,), daemon=True).start()


def tmdb_note(s: dict, cfg: dict, tid) -> str:
    if cfg.get("tmdb_id"):
        return ""
    r = cfg.get("tmdb_resolved") or {}
    if not tid:
        return "Not found on TMDB, so no TMDB images. Use video frames, upload or an image address."
    if r.get("how") and r["how"] != "sonarr":
        return f"Sonarr's TMDB id ({r.get('sonarr') or 'none'}) is out of date; using TMDB {tid}."
    return ""


NO_NETWORK = "none"  # what a show's preferred_network holds when "None" is chosen


@router.get("/api/show/{sid}")
def api_show(sid: int):
    from . import main as M
    cfg = M.show_cfg(sid)
    s = M.series(sid)
    info = M.tmdb_info(sid, cfg)
    # Networks: Sonarr's one, then TMDB's, without repeats. The show's preferred network (Show settings) decides the
    # image sources and links; with none chosen it is Sonarr's.
    nets: list = []
    for n in [s.get("network")] + list(info.get("networks") or []):
        if n and n.lower() not in [x.lower() for x in nets]:
            nets.append(n)
    pref = cfg.get("preferred_network") or ""
    no_net = pref == NO_NETWORK  # Show settings → Preferred network → None: no network's image sources or links, only the default ones
    used = next((n for n in nets if n.lower() == pref.lower()), "") if pref and not no_net else ""
    used = used or ("" if no_net else s.get("network", ""))
    from . import autocards as AC
    auto_st = AC.show_state(cfg, s.get("status") or "")
    net = network_rule(used)
    homepage = info.get("homepage") or ""
    known = {"series": dict(s, homepage=homepage), "network_used": used}  # what a plugin may build on while the page data is read
    learned = plugins.learn(sid, cfg, known)  # a plugin may fill in one of its settings from what is already known (the homepage)
    if learned:
        cfg.update(learned)
        M.save_show_cfg(sid, cfg)
    tid = M.tmdb_id(sid, cfg)
    ctx = {"title": s["title"], "tmdb": tid or ""}
    gated = {"tmdb"}  # a link with one of these {parts} is left out while the part is empty: TMDB's id, and each image source's id
    for d in plugins.declared(True):
        gated.add(d["id"])
        ctx[d["id"]] = ""
        if d["enabled"] and any("{" + d["id"] + "}" in l["url"] for l in net.get("links", [])):
            ctx[d["id"]] = plugins.make_context(d, sid, dict(known, tmdb_id=tid), cfg).id or ""
    links = [{"label": l["label"], "url": render.fill_template(l["url"], ctx)} for l in net.get("links", [])
             if all(ctx.get(t) for t in re.findall(r"\{(\w+)\}", l["url"]) if t in gated)]
    if homepage and not any(l["url"].rstrip("/") == homepage.rstrip("/") for l in links):
        links.insert(0, {"label": (used or "Official site"), "url": homepage})
    s = dict(s, networks=info.get("networks", []), homepage=homepage)
    tvf = M.tv_folder(sid)
    from . import posters
    s = dict(s, thumb=posters.tv_thumb_url(sid, s.get("poster")),  # its kept poster thumbnail
             season_thumbs={n: posters.season_thumb_url(sid, int(n)) for n in (s.get("season_total") or {}) if s["season_total"][n] or (s.get("season_files") or {}).get(n)})  # every season the page lists, downloaded or not, Specials (0) too
    return {"series": s, "z_folder": M.z_folder(sid, cfg), "z_guess": M.guess_z(s["title"]),
            "tv_folder": cfg.get("tv_folder") or "", "tv_auto": M.sonarr_dir(sid),
            "tv_found": bool(tvf) and os.path.isdir(os.path.join(settings.TV, tvf)),
            "recipe": cfg.get("recipe") or "Default", "season_title_fonts": cfg.get("season_title_fonts") or {}, "season_title_fonts_on": M.season_fonts_on(cfg), "templates": M.show_templates(cfg), "season_templates": _season_templates_now(cfg), "tmdb_id": tid, "tmdb_note": tmdb_note(s, cfg, tid), "no_titles": bool(cfg.get("no_titles")), "three_lines": bool(cfg.get("three_lines")), "series_word": M.season_mode(sid, cfg), "season_letters": bool(cfg.get("season_letters")), "series_word_choice": "series" if cfg.get("series_word") is True else "season" if cfg.get("series_word") is False else "mini" if cfg.get("series_word") == "mini" else "",
            **plugins.show_fields(cfg), "plugin_notes": plugins.notes_for_off(cfg, s["title"], used),
            "mediux_folder": cfg.get("mediux_folder") or M.mediux_default_folder(sid, s["title"]),
            "plex_title": cfg.get("plex_title") or s["title"],
            "finished": cfg.get("finished", False), "auto": bool(cfg.get("auto")),
            "auto_scope": auto_st["scope"], "auto_by_scope": auto_st["by_scope"], "auto_why": auto_st["why"],
            "network": s.get("network", ""), "network_list": nets, "network_used": used, "network_rule": net.get("match", "default"),
            "sources": cfg.get("sources") or net.get("sources"), "links": links, "tip": net.get("tip", ""),
            "image_source": cfg.get("image_source") or "", "image_choices": _image_choices(cfg, s, used)}


def _image_choices(cfg: dict, s: dict, network: str) -> list[dict]:
    """The sources Download images and Automatic cards may be told to try first for this show: TMDB and TVmaze, and the image
    sources of plugins that are on and fit the show (declared rules only, no plugin code runs), plus the one already chosen."""
    out = [{"id": "tmdb", "name": "TMDB"}, {"id": "tvmaze", "name": "TVmaze"}]
    for d in plugins.declared():
        if not d["auto_add"]:  # a source Download images never runs (pictures for him to pick by hand) is no choice here
            continue
        if plugins.matches(d, cfg, s.get("title", ""), network) or d["id"] == cfg.get("image_source"):
            out.append({"id": d["id"], "name": d["name"]})
    return out


SHOW_PUT_KEYS = ("z_folder", "recipe", "tmdb_id", "mediux_folder", "plex_title", "finished", "sources", "templates", "no_titles",
                 "auto", "three_lines", "series_word", "season_letters", "preferred_network", "image_source", "season_title_fonts", "season_title_fonts_on", "season_templates")  # what PUT /api/show/{sid} accepts (plus plugins' fields)


def installed_font(value, what: str = "title font", keep: str | None = None) -> str | None:
    """A font file name the title may be drawn in: None for none ("" or null); 400 with a plain message when it isn't text, is too long,
    isn't a plain font file name or isn't installed. keep: the value already stored; the same value is passed on even when its font has
    since been removed, so a show with an old choice can still be saved (a NEW choice must be installed)."""
    if value is None or value == "":
        return None
    if not isinstance(value, str) or len(value) > 200:
        raise HTTPException(400, f"The {what} must be a font file name.")
    if keep is not None and value == keep:
        return value
    ok_name = value.lower().endswith((".ttf", ".otf", ".ttc")) and value not in (".", "..") and not any(c in value for c in "/\\\x00") \
        and os.path.basename(value) == value and not os.path.isabs(value)
    path = render.font_index().get(value.lower()) if ok_name else None
    if not path or os.path.basename(path).lower() != value.lower():
        raise HTTPException(400, f"The font “{value}” isn’t installed. Add it in Design → Fonts first.")
    return os.path.basename(path)


def subline_value(value) -> str | None:
    """An episode's own sub-line as it is kept: None for none ("" or null); 400 when it isn't text, is over 200 characters or has a control character."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise HTTPException(400, "The sub-line must be text.")
    v = value.strip()
    if len(v) > 200:
        raise HTTPException(400, "The sub-line can be at most 200 characters.")
    if any(ord(c) < 32 or ord(c) == 127 or 0x80 <= ord(c) < 0xA0 for c in v):
        raise HTTPException(400, "The sub-line can't hold control characters.")
    return v or None


def season_fonts_value(value, keep: dict | None = None) -> dict | None:
    """The show's per-season title fonts as they are kept: {"<season number>": "<font file>"}; empty means none."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise HTTPException(400, "Title font per season must be a list of seasons and fonts.")
    keep = keep if isinstance(keep, dict) else {}
    out = {}
    for k, v in value.items():
        ks = str(k)
        if not (ks.isascii() and ks.isdigit()) or len(ks) > 4:
            raise HTTPException(400, "A season in the title font list must be a number.")
        f = installed_font(v, keep=keep.get(str(int(ks))))
        if f:
            out[str(int(ks))] = f
    return out or None


def _season_templates_now(cfg: dict) -> dict:
    """The show's season templates as the page gets them: only seasons whose template is still one of the show's other templates
    (a season whose template is the main one has no choice of its own: it follows the main template)."""
    from . import main as M
    st, have = cfg.get("season_templates"), M.show_templates(cfg)
    return {k: v for k, v in st.items() if v in have[1:]} if isinstance(st, dict) else {}


def season_templates_value(value, have: list) -> dict | None:
    """The show's season templates as they are kept: {"<season number>": "<template name>"}; empty means none. A template must be
    one of the show's own (`have`: its main template and its other templates); 400 with a plain message otherwise."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise HTTPException(400, "Season templates must be a list of seasons and templates.")
    out = {}
    for k, v in value.items():
        ks = str(k)
        if not (ks.isascii() and ks.isdigit()) or len(ks) > 4:
            raise HTTPException(400, "A season in the season templates list must be a number.")
        if v is None or v == "":
            continue
        if not isinstance(v, str) or v not in have:
            raise HTTPException(400, "A season’s template must be one of this show’s templates. Add it to the show first.")
        if v != have[0]:  # the main template is no choice: the season follows the main one, whatever it becomes
            out[str(int(ks))] = v
    return out or None


@router.put("/api/show/{sid}")
def put_show(sid: int, body: dict = Body(...)):
    from . import main as M
    cfg = M.show_cfg(sid)
    for k in (*SHOW_PUT_KEYS, *plugins.show_field_keys()):
        if k in body:
            if k == "auto" and body[k] and not cfg.get("auto"):
                cfg["auto_since"] = M._utc_now()  # only episodes airing from now on get automatic cards
            if k == "series_word" and not (body[k] is None or isinstance(body[k], bool) or body[k] == "mini"):
                raise HTTPException(400, "Seasons are called: Season, Series, Miniseries or Automatic.")
            if k == "season_title_fonts_on":
                if not isinstance(body[k], bool):
                    raise HTTPException(400, "Title font per season must be on or off.")
                cfg[k] = body[k]  # an explicit false is kept, so a list saved before the switch stays off
                continue
            if k == "season_title_fonts":
                v = season_fonts_value(body[k], cfg.get("season_title_fonts"))
                if v is None:
                    cfg.pop(k, None)
                else:
                    cfg[k] = v
                continue
            if k == "templates":
                if not isinstance(body[k], list) or len(body[k]) > 200 or not all(isinstance(t, str) and t and len(t) <= 200 for t in body[k]):
                    raise HTTPException(400, "The show’s templates must be a list of template names.")
            if k == "season_templates":
                continue  # after the loop: checked against the templates this same request leaves the show with
            cfg[k] = body[k]
    if "season_templates" in body:
        v = season_templates_value(body["season_templates"], M.show_templates(cfg))
        if v is None:
            cfg.pop("season_templates", None)
        else:
            cfg["season_templates"] = v
    elif ("templates" in body or "recipe" in body) and isinstance(cfg.get("season_templates"), dict):
        # a template taken off the show is no season's template any more (the template itself is never deleted here)
        st = _season_templates_now(cfg)
        if st:
            cfg["season_templates"] = st
        else:
            cfg.pop("season_templates")
    M.save_show_cfg(sid, cfg)
    if "recipe" in body or "templates" in body or "z_folder" in body:  # the show's templates (or its folder) changed: their Backup copies follow
        for t in M.show_templates(cfg):
            if t != "Default":
                templatestore.backup_soon(M.CARDS, t)
    M.progress_one(sid, save=True)
    return {"ok": True}


@router.post("/api/show/{sid}/reset")
def reset_show(sid: int, body: dict = Body(...)):
    """Start the show over. Show settings (template, folders, streaming pages, options) are kept.
    Both modes forget every episode's image, crop, edited text, saved/skip marks and the finished mark; with
    keep_images, each episode's downloaded image and its framing are kept (everything else is still forgotten).
    mode "fresh": card files stay on disk but cards made before now count as not made.
    mode "all": the show's card files are deleted too (Cards in Z, the card beside each video under
    Plex's name or the earlier -thumb.jpg one, the Mediux copy); the downloaded images in Stills are kept."""
    from . import main as M
    mode = body.get("mode")
    if mode not in ("fresh", "all"):
        raise HTTPException(400, "mode must be fresh or all")
    deleted, errors = 0, []
    if mode == "all":
        info = api_show(sid)
        for sn in M.series(sid)["seasons"]:  # every season: cards can be saved before any video arrives
            for ep in M.season_episodes(sid, int(sn)):
                if not ep["card_name"]:
                    continue
                # only the places that are set (Backup, Mediux Upload); the card beside the video is always one
                paths = [ep["z_card_path"] if settings.backup_on() else None]
                if M.mediux_folder_ok():  # Mediux Upload: under the season folder name now wanted and the standard one
                    paths += list(dict.fromkeys(M.card_mx_path(info["mediux_folder"], sd, ep["card_name"], ep["card_top"], make=False)
                                                for sd in M.season_folders(sid, ep["season"])))
                if ep.get("card_old_name"):  # the earlier <video>-thumb.jpg name in Mediux Upload
                    paths += list(dict.fromkeys(M.card_mx_path(info["mediux_folder"], sd, ep["card_old_name"], False, make=False)
                                                for sd in M.season_folders(sid, ep["season"]))) if M.mediux_folder_ok() else []
                paths += [ep.get("y_path"), ep.get("y_old_path")]  # beside the video (or in the season folder before it
                # arrived), under Plex's name and the earlier -thumb.jpg one
                for path in paths:
                    if path and os.path.isfile(path):
                        try:
                            os.remove(path)
                            deleted += 1
                        except OSError as ex:
                            errors.append(f"{ep['code']}: {ex.strerror}")
    cfg = M.show_cfg(sid)
    if body.get("keep_images"):  # the downloaded image and its framing stay; text edits and saved marks go
        cfg["episodes"] = {code: {k: e[k] for k in ("still", "crop") if k in e} for code, e in cfg.get("episodes", {}).items() if e.get("still")}
    else:
        cfg["episodes"] = {}
    cfg.pop("finished", None)
    cfg["reset_at"] = time.time()
    M.save_show_cfg(sid, cfg)
    M.progress_one(sid, save=True)
    return {"ok": True, "deleted": deleted, "errors": errors[:20]}


@router.get("/api/show/{sid}/season/{season}")
def api_season(sid: int, season: int, code: str | None = None):
    """A season's episodes; with ?code=, just that episode (one tile refreshing after a save or download)."""
    from . import main as M
    return with_keys(sid, M.season_episodes(sid, season, {code} if code else None))


TMDB_LINK = {"label": "TMDB", "url": "https://www.themoviedb.org/tv/{tmdb}"}


def network_rule(network: str) -> dict:
    from . import main as M
    for rule in M.networks():
        m = rule.get("match", "")
        if m == "*" or (m and m.lower() in (network or "").lower()):
            r = dict(rule)
            r["links"] = list(r.get("links", [])) + [TMDB_LINK]
            return r
    return {"match": "default", "sources": ["z", "tmdb", "tvmaze", "frame"], "links": [TMDB_LINK]}


def online_sources(sid: int, season: int, ep: dict, cfg: dict) -> list[tuple]:
    """(source key, display name, fetch) for each online still source, in display order: the core's own (each with its place in the
    list, see PluginAPI.image_source's order) and the image sources of plugins that are on."""
    e1, ser, t = ep["episodes"][0], cfg["series"], ep["sonarr_title"]
    core = [
        (10, "tmdb", "TMDB", lambda: sources.tmdb_stills(cfg["tmdb_id"], season, e1, t)),
        (90, "tvmaze", "TVmaze", lambda: sources.tvmaze_stills(sources.tvmaze_show_id(ser.get("tvMazeId"), ser.get("tvdbId"), ser.get("imdbId")), season, e1, t)),
    ]
    for d in plugins.declared():
        ctx = plugins.make_context(d, sid, cfg)
        core.append((d["order"], d["id"], d["name"],
                     (lambda d, ctx: lambda: plugins.stills(d, ctx, season, e1, t) if plugins.uses(d, ctx) else [])(d, ctx)))
    return [(k, n, f) for _o, k, n, f in sorted(core, key=lambda x: x[0])]  # a tie keeps the core's source first


def _fetch(name: str, fn, errors: list) -> list:
    try:
        return fn()
    except Exception as ex:  # one source failing shouldn't hide the others
        errors.append(f"{name}: " + re.sub(r"(api_key|token|X-Plex-Token)=[^&\s'\"]+", r"\1=…", str(ex)))
        return []


_SIZE_CACHE: dict[str, tuple[int, int]] = {}  # url -> (width, height); successes only


_SIZE_CACHE_MAX = 2000


_PROBE_MAX = 512 * 1024


_NO_PROBE = ("tmdb", "frame", "z")  # these report their own size (or have none); so do the plugin sources declared with probe=False


def probe_size(client: httpx.Client, url: str, deadline: float) -> tuple[int, int]:
    """The picture's real (width, height) from its first bytes, or (0, 0) if it can't be verified in time."""
    hit = _SIZE_CACHE.get(url)
    if hit:
        return hit
    try:
        for ranged in (True, False):
            hdrs = {"Range": f"bytes=0-{_PROBE_MAX - 1}"} if ranged else {}
            with client.stream("GET", url, headers=hdrs) as r:
                if r.status_code == 416 and ranged:
                    continue
                if r.status_code not in (200, 206) or not r.headers.get("content-type", "").startswith("image/"):
                    return (0, 0)
                buf = bytearray()
                for chunk in r.iter_bytes(16384):
                    buf += chunk
                    got = len(buf)
                    try:  # reads only the header: no pixel buffer is allocated
                        with Image.open(io.BytesIO(bytes(buf))) as im:
                            size = (int(im.size[0]), int(im.size[1]))
                    except (OSError, SyntaxError, ValueError):
                        size = None  # not enough bytes yet
                    if size and size[0] > 0 and size[1] > 0:
                        if len(_SIZE_CACHE) >= _SIZE_CACHE_MAX:
                            _SIZE_CACHE.clear()
                        _SIZE_CACHE[url] = size
                        return size
                    if got >= _PROBE_MAX or time.monotonic() > deadline:
                        return (0, 0)
                return (0, 0)
    except Exception:
        return (0, 0)
    return (0, 0)


def measure_candidates(cands: list[dict], total: float = 5.0) -> None:
    """Replace the sizes a source claims with measured ones (0x0 when they couldn't be measured)."""
    from concurrent.futures import ThreadPoolExecutor, wait
    skip = _NO_PROBE + plugins.no_probe()
    todo = [c for c in cands if c["source"] not in skip and str(c.get("ref", "")).startswith("http")]
    relabel = plugins.relabeler()  # a source may word its label by the size that was measured
    for c in todo:
        c["width"] = c["height"] = 0  # until measured: never show a number that isn't verified
        c["label"] = relabel(c["source"], c, 0, 0) or c["label"]
    if not todo:
        return
    deadline = time.monotonic() + total
    ex = ThreadPoolExecutor(6)
    try:
        with httpx.Client(headers=sources.UA, follow_redirects=True, timeout=httpx.Timeout(3, connect=3)) as client:
            futs = {ex.submit(probe_size, client, c["ref"], deadline): c for c in todo}
            done, _ = wait(futs, timeout=total)
            for f in done:
                try:
                    w, hh = f.result()
                except Exception:
                    continue
                c = futs[f]
                c["width"], c["height"] = w, hh
                if w > 0:
                    c["label"] = relabel(c["source"], c, w, hh) or c["label"]
    finally:
        ex.shutdown(wait=False, cancel_futures=True)


@router.get("/api/show/{sid}/ep/{season}/{code}/candidates")
def api_candidates(sid: int, season: int, code: str, part: str = ""):
    """The episode's picture candidates. part: "" = every source (the whole answer in one go); "fast" = everything except the sources a plugin
    declared slow (Stills, TMDB, TVmaze, the other plugins), with `slow` = the names of the slow sources this show uses, which the page then
    asks for with part=slow (only those, and no `notes`, which only the fast part carries)."""
    from . import main as M
    from concurrent.futures import ThreadPoolExecutor
    if part not in ("", "fast", "slow"):
        raise HTTPException(400, "part must be fast or slow")
    ep = ep_for_render(sid, season, code)  # the light lookup: the sources need only the numbers and title
    cfg = api_show(sid)
    errors: list = []
    slow = set(plugins.slow_ids())
    out = [] if part == "slow" else list(sources.z_still(cfg["z_folder"], season, ep["episodes"][0], M.season_folders(sid, season)))
    srcs = [x for x in online_sources(sid, season, ep, cfg) if part == "" or (x[0] in slow) == (part == "slow")]
    if srcs:
        with ThreadPoolExecutor(len(srcs)) as ex:  # all sites at once rather than one after another
            for got in ex.map(lambda x: _fetch(x[1], x[2], errors), srcs):
                out += got
    try:
        measure_candidates(out)
    except Exception as ex:  # sizes are only a label on each picture: the pictures still show
        activitylog.add_once("errors", f"Picture sizes could not be measured: {ex.__class__.__name__}", "warn")
    if part != "fast" and any(c.get("frame") is True for c in out):
        _warm_logo(sid, season, code)  # his pick of a plugin's video frame may have a network logo to remove: learn it ahead
    ans = {"candidates": out, "errors": errors, "notes": [] if part == "slow" else cfg.get("plugin_notes") or []}
    if part == "fast":
        ans["slow"] = [d["name"] for d in plugins.declared() if d["id"] in slow and plugins.uses(d, plugins.make_context(d, sid, cfg))]
    return ans


def _warm_logo(sid: int, season: int, code: str) -> None:
    """Starts learning where this episode's network logo sits (logodetect), in the background, when removing it is switched on and possible.
    Only listing video frames for him to pick calls this; Download images and Automatic cards never do."""
    if not logodetect.enabled():
        return

    def run():
        try:
            ep = find_ep(sid, season, code)
            if ep.get("video") and os.path.exists(ep["video"]):
                logodetect.warm(ep["video"])
        except Exception:
            pass
    threading.Thread(target=run, daemon=True).start()


@router.get("/api/show/{sid}/ep/{season}/{code}/frames")
def api_frames(sid: int, season: int, code: str, count: int = 24, start: float = 0, end: float = 0):
    ep = find_ep(sid, season, code)
    if not ep["video"] or not os.path.exists(ep["video"]):
        raise HTTPException(404, "Video file not found (check the Sonarr path mapping in Settings).")
    logodetect.warm(ep["video"])  # does nothing unless removing logos is on and possible
    if start or end:
        out = []
        for i in range(count):
            t = start + (end - start) * i / max(1, count - 1)
            out.append(sources.cand("frame", f"{t:.3f}", f"{int(t // 60)}:{t % 60:05.2f}",
                                    thumb_path=sources.grab(ep["video"], t, 320), t=t))
        return out
    return sources.best_frames(ep["video"], count)


@router.post("/api/show/{sid}/ep/{season}/{code}/choose")
def api_choose(sid: int, season: int, code: str, body: dict = Body(...)):
    # only a video frame needs the video's path (the full lookup); every other source is found without it
    is_frame = body.get("source") == "frame" or body.get("frame") is True
    ep = find_ep(sid, season, code) if is_frame else ep_for_render(sid, season, code)
    still = _choose_ep(sid, code, ep, body)
    if not is_frame:
        return still
    # only here: a video frame he picked by hand. Download images and Automatic cards call _choose_ep and never reach this.
    still, note = _remove_logo(sid, code, ep, still)
    return dict(still, logo_note=note) if note else still  # the note is for the page to show; it is not part of the stored still


def _remove_logo(sid: int, code: str, ep: dict, still: dict) -> tuple[dict, str]:
    """A network logo in a chosen video frame is filled in, when it was learned from the video already and is clearly there.
    Answers (the still now stored, a note for the page). Never waits for a learn; any trouble leaves the frame as it was."""
    from . import main as M
    try:
        if not logodetect.enabled() or not ep.get("video"):
            return still, ""
        state, boxes = logodetect.check(ep["video"], still["path"])
        if state == "pending":
            logodetect.warm(ep["video"])
            return still, "Still checking for a logo"
        if state != "removed":
            return still, ""
        with Image.open(still["path"]) as im:
            filled = logoremove.fill(im, boxes)
        buf = io.BytesIO()
        filled.save(buf, "PNG")
        path = sources.cache_bytes(buf.getvalue(), ".png")
        new = dict(still, path=path, width=filled.size[0], height=filled.size[1], original=still["path"], logo_removed=True, logo_auto=True)
        # source and ref stay the frame's own, so the picture is still named as a video frame; the crop stays as _choose_ep left it
        M.set_ep(sid, code, still=new, saved_at=None)
        return new, "Network logo removed"
    except Exception as ex:
        activitylog.add("errors", f"A network logo could not be removed from a chosen video frame ({code}): {ex.__class__.__name__}: {ex}", "warn")
        return still, ""


@router.post("/api/show/{sid}/ep/{season}/{code}/logo/undo")
def api_logo_undo(sid: int, season: int, code: str):
    """Puts back the video frame a network logo was removed from automatically. The framing stays; the frame is not filled again."""
    from . import main as M
    ep = ep_for_render(sid, season, code)
    st = ep.get("still") or {}
    orig = st.get("original")
    if not st.get("logo_auto") or not orig or not os.path.exists(orig):
        raise HTTPException(400, "There is no automatic logo removal to undo on this image.")
    with Image.open(orig) as im:
        size = im.size
    back = {"path": orig, "source": st.get("source") or "frame", "ref": st.get("ref"), "width": size[0], "height": size[1], "logo_kept": True}
    M.set_ep(sid, code, still=back, saved_at=None)
    return back


def _choose_ep(sid: int, code: str, ep: dict, body: dict) -> dict:
    """Download (or cut) the chosen image and make it the episode's still. ep: the full episode when body is a video frame."""
    from . import main as M
    try:
        path = sources.resolve(body, ep.get("video"))
    except ffmpegtool.FFmpegMissing:
        raise  # answered as 409 by its handler, so the page can say what to download
    except Exception as ex:
        raise HTTPException(M.UPSTREAM, f"Couldn't get that image: {ex}")
    with Image.open(path) as im:
        size = im.size
    still = {"path": path, "source": body["source"], "ref": body["ref"], "width": size[0], "height": size[1]}
    bars = sources.side_bars(path)  # black bars at the left and right: the card is zoomed in to fill the frame (he can reset it in the card editor)
    M.set_ep(sid, code, still=still, crop={"zoom": round(1 / (1 - bars), 4), "x": 0, "y": 0} if bars else {}, saved_at=None)
    return still


@router.post("/api/show/{sid}/ep/{season}/{code}/upload")
async def api_upload(sid: int, season: int, code: str, file: UploadFile = File(...)):
    data = await file.read()
    ext = os.path.splitext(file.filename or "")[1].lower() or ".jpg"
    path = sources.cache_bytes(data, ext)
    return api_choose(sid, season, code, {"source": "upload", "ref": path})


def _logo_rects(body: dict, size: tuple[int, int]) -> list[tuple[int, int, int, int]]:
    """The marked areas as pixels in a picture of `size`; the page sends each as fractions of the picture [left, top, right, bottom]."""
    raw = body.get("rects")
    if not isinstance(raw, list) or not raw or len(raw) > 8:
        raise HTTPException(400, "Mark the logo first: drag a box over it.")
    out = []
    for r in raw:
        try:
            x0, y0, x1, y1 = (float(v) for v in r)
        except (TypeError, ValueError):
            raise HTTPException(400, "That box isn't valid.")
        out.append(logoremove.clamp_rect((x0 * size[0], y0 * size[1], x1 * size[0], y1 * size[1]), *size))
    return out


@router.get("/api/show/{sid}/logo-spots")
def api_logo_spots(sid: int):
    """Where this show's logo sits (boxes, as fractions of the picture), remembered from an earlier fill."""
    from . import main as M
    return {"spots": M.show_cfg(sid).get("logo_spots") or []}


@router.put("/api/show/{sid}/logo-spots")
def api_logo_spots_put(sid: int, body: dict = Body(...)):
    from . import main as M
    spots = []
    for r in (body.get("spots") or [])[:8]:
        try:
            x0, y0, x1, y1 = (min(1.0, max(0.0, float(v))) for v in r)
        except (TypeError, ValueError):
            continue
        if x1 > x0 and y1 > y0:
            spots.append([round(x0, 4), round(y0, 4), round(x1, 4), round(y1, 4)])
    cfg = M.show_cfg(sid)
    if spots:
        cfg["logo_spots"] = spots
    else:
        cfg.pop("logo_spots", None)
    M.save_show_cfg(sid, cfg)
    return {"spots": spots}


@router.post("/api/logo/warm")
def api_logo_warm():
    """Loads the logo remover's model in the background while the Remove logo window is open and the logo is being marked."""
    threading.Thread(target=logoremove.warm, daemon=True).start()
    return {"ok": True}


@router.post("/api/show/{sid}/ep/{season}/{code}/logo/preview")
def api_logo_preview(sid: int, season: int, code: str, body: dict = Body(...)):
    """Fills the marked areas on a copy of the episode's current image and answers a preview of it (X-Token names the copy)."""
    from . import main as M
    ep = ep_for_render(sid, season, code)
    if not ep.get("still") or not os.path.exists(ep["still"]["path"]):
        raise HTTPException(400, "This episode has no image yet.")
    if not logoremove.status()["ready"]:
        raise HTTPException(409, "The logo remover isn't downloaded yet (Settings → Optional tools).")
    with Image.open(ep["still"]["path"]) as im:
        im.load()
        rects = _logo_rects(body, im.size)
        try:
            out = logoremove.fill(im, rects)
        except Exception as ex:
            raise HTTPException(500, f"The logo remover failed: {ex}")
    token = uuid.uuid4().hex[:16]
    out.save(M.imgcache("logo", token + ".png"), "PNG")
    prev = out.copy()
    prev.thumbnail((1600, 1600), Image.LANCZOS)
    buf = io.BytesIO()
    prev.save(buf, "JPEG", quality=90)
    return Response(buf.getvalue(), media_type="image/jpeg", headers={"X-Token": token, "Cache-Control": "no-store"})


@router.post("/api/show/{sid}/ep/{season}/{code}/logo/apply")
def api_logo_apply(sid: int, season: int, code: str, body: dict = Body(...)):
    """Makes a previewed fill the episode's image. It is stored as a new image beside the others (like an upload);
    the image it came from is kept as `original` (the download), while Save backs up the edited image the card uses."""
    from . import main as M
    token = str(body.get("token") or "")
    src = M.imgcache("logo", token + ".png")
    if not re.fullmatch(r"[0-9a-f]{16}", token) or not os.path.exists(src):
        raise HTTPException(404, "That preview has expired: fill it again.")
    ep = ep_for_render(sid, season, code)
    if not ep.get("still"):
        raise HTTPException(400, "This episode has no image yet.")
    with open(src, "rb") as f:
        path = sources.cache_bytes(f.read(), ".png")
    with Image.open(path) as im:
        size = im.size
    still = {"path": path, "source": "upload", "ref": path, "width": size[0], "height": size[1],
             "original": ep["still"].get("original") or ep["still"]["path"], "logo_removed": True}
    M.set_ep(sid, code, still=still, saved_at=None)  # the framing (crop) stays: the picture is the same size
    try:
        os.remove(src)
    except OSError:
        pass
    return still


@router.get("/api/show/{sid}/ep/{season}/{code}/raw")
def api_ep_raw(sid: int, season: int, code: str):
    """This episode's stored settings exactly as they are (the card editor keeps a copy, to put back on Cancel)."""
    from . import main as M
    return {"episode": M.show_cfg(sid).get("episodes", {}).get(code)}


@router.put("/api/show/{sid}/ep/{season}/{code}/raw")
def api_ep_raw_put(sid: int, season: int, code: str, body: dict = Body(...)):
    """Put back settings read with GET .../raw (image, framing, text, template and saved mark alike)."""
    from . import main as M
    cfg = M.show_cfg(sid)
    eps = cfg.setdefault("episodes", {})
    if body.get("episode") is None:
        eps.pop(code, None)
    else:
        eps[code] = body["episode"]
    M.save_show_cfg(sid, cfg)
    return {"ok": True}


@router.put("/api/show/{sid}/ep/{season}/{code}")
def api_ep_update(sid: int, season: int, code: str, body: dict = Body(...)):
    from . import main as M
    vals = {k: v for k, v in body.items() if k in ("title", "crop", "episode_label", "recipe", "season_label", "no_text", "side", "gradient", "title_font", "subline")}
    for k, ok in (("side", ("left", "center", "right")), ("gradient", ("left", "right", "none"))):
        if vals.get(k) not in (None, "") and vals[k] not in ok:
            raise HTTPException(400, f"{k} must be one of {', '.join(ok)}")
    if "title_font" in vals:
        vals["title_font"] = installed_font(vals["title_font"], keep=(M.show_cfg(sid).get("episodes", {}).get(code) or {}).get("title_font"))  # 400 before anything is written
    if "subline" in vals:
        vals["subline"] = subline_value(vals["subline"])
    M.set_ep(sid, code, saved_at=None, **vals)
    return {"ok": True}


_EDITOR_RENDERS = threading.BoundedSemaphore(2)  # card editor previews only (not M._RENDERS, which the season thumbnails use)


@router.post("/api/preview")
def api_preview(body: dict = Body(...)):
    """body: {sid, season, code, recipe?(object), title?, crop?, scale?}"""
    from . import main as M
    tm = previewgate.Timing(body, "card")
    sid, season, code = body["sid"], body["season"], body["code"]
    ep = ep_for_render(sid, season, code)
    if body.get("title") is not None:
        ep["title"] = body["title"]
    if body.get("crop") is not None:
        ep["crop"] = body["crop"]
    if "episode_label" in body:
        ep["episode_label"] = body["episode_label"] or None
    if "season_label" in body:
        ep["season_label"] = body["season_label"] or None
    if "no_text" in body:
        ep["no_text"] = bool(body["no_text"])
    if "side" in body:
        ep["side"] = body["side"] or None
    if "gradient" in body:
        ep["gradient"] = body["gradient"] or None
    if "subline" in body:
        ep["subline"] = subline_value(body["subline"])
    boxes: list = []
    with tm.slot(_EDITOR_RENDERS):  # two places of its own: a drag can't pile drawings up, and it never waits behind a season of thumbnails
        img, warn = M.render_ep(sid, ep, body.get("recipe"), boxes, preview=True, title_font=not isinstance(body.get("recipe"), dict))  # big images decoded at a reduced size
    side = grad = ""
    if body.get("want_side"):  # which side the template itself puts the text (asked once, by the card editor)
        try:
            recipe = body.get("recipe") or M.load_recipe(M.template_name(M.show_cfg(sid), ep))
            if not isinstance(body.get("recipe"), dict):  # a template object being edited shows its own font; a named one is drawn as the show draws it
                recipe = M.with_title_font(recipe, M.title_font_for(M.show_cfg(sid), ep))
                recipe = M.with_subline(recipe, M.subline_text(ep))
            nat = M.ep_context(sid, {**ep, "side": None, "gradient": None}, recipe)
            side = render.natural_side(recipe, nat) or ""
            grad = render.natural_gradient(recipe, nat) or ""
        except Exception:
            side = grad = ""
    plugin_layout = False  # a plugin may place the still in a box that isn't the card's shape: the page then lets every pan through (same test as main._small_draw)
    try:
        recipe = body.get("recipe") or M.load_recipe(M.template_name(M.show_cfg(sid), ep))
        plugin_layout = isinstance(recipe, dict) and bool(recipe.get("profile") or plugins.card_profile_for(recipe) or plugins.down_plugins())
    except Exception:
        plugin_layout = True  # can't tell: don't hold a pan back
    if body.get("scale"):
        img = img.resize((round(img.width * body["scale"]), round(img.height * body["scale"])), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return tm.stamp(Response(buf.getvalue(), media_type="image/jpeg",
                             headers={"X-Warnings": json.dumps(warn)[:2000], "X-Boxes": json.dumps(boxes),
                                      "X-Text-Side": side, "X-Gradient-Side": grad, "Cache-Control": "no-store", **({"X-Plugin-Layout": "1"} if plugin_layout else {})}))


def save_places_arg(raw) -> set | None:
    """Which places a save is for, from the request's "places" list (some of "backup", "tv", "mediux"). Missing (older
    pages, Auto Create, a re-save after a template change) means every place, as before; a list with none of them is refused."""
    from . import main as M
    if raw is None:
        return None
    want = {p for p in raw if p in M.SAVE_PLACES} if isinstance(raw, list) else set()
    if not want:
        raise HTTPException(400, "Choose at least one place to save to.")
    return want


@contextlib.contextmanager
def saving():
    from . import main as M
    with M._SAVING_LOCK:
        if M._SAVING["tidy"]:
            raise HTTPException(409, "Saved images are being cleared from storage; try again in a minute.")
        M._SAVING["n"] += 1
    try:
        yield
    finally:
        with M._SAVING_LOCK:
            M._SAVING["n"] -= 1


@router.post("/api/show/{sid}/ep/{season}/{code}/save")
def api_save(sid: int, season: int, code: str, body: dict = Body(default={})):
    with saving():
        return _api_save(sid, season, code, body)


def _api_save(sid: int, season: int, code: str, body: dict):
    from . import main as M
    places = save_places_arg(body.get("places"))
    res = M.save_one(sid, find_ep(sid, season, code), places)
    M.progress_one(sid, save=True)
    auto_kick(sid)
    res["plex"] = ""
    if places is None or "tv" in places:
        if mediaserver.active() is None:
            res["plex"] = M.plex_refresh(sid, season, [code])  # nothing to wait for: says so at once
        else:
            # the media server (Plex, Jellyfin or Emby) can take seconds to answer: the card is saved, so answer now and ask it in
            # the background (plex_refresh writes its result to Settings → Logs → Plex)
            def _bg():
                try:
                    M.plex_refresh(sid, season, [code])
                except Exception as ex:  # the card is already saved; plex_refresh logs its own results, this is for one that raised
                    activitylog.add("plex", f"Refresh after saving {code} failed: {ex.__class__.__name__}", "warn")
            threading.Thread(target=_bg, daemon=True).start()
            res["plex"] = f"{mediaserver.server_name()} refresh started."
    return res


@router.post("/api/show/{sid}/season/{season}/bulk")
def api_bulk(sid: int, season: int, body: dict = Body(...)):
    """Change several episodes at once: {codes: [...], set: {skip, recipe, season_label}}."""
    from . import main as M
    if body.get("clear"):  # back to how the episode started: no chosen image, framing, edited text or marks
        cfg = M.show_cfg(sid)
        for code in body.get("codes", []):
            cfg.get("episodes", {}).pop(code, None)
        M.save_show_cfg(sid, cfg)
        M.progress_one(sid, save=True)
        return {"ok": True, "count": len(body.get("codes", []))}
    vals = {k: v for k, v in (body.get("set") or {}).items() if k in ("skip", "recipe", "season_label", "title_font", "subline")}
    if "subline" in vals:
        vals["subline"] = subline_value(vals["subline"])  # None clears it
    if "title_font" in vals:
        eps = M.show_cfg(sid).get("episodes", {})
        v = vals["title_font"]
        same = [(eps.get(c) or {}).get("title_font") for c in body.get("codes", [])]
        vals["title_font"] = installed_font(v, keep=v if v and all(x == v for x in same) else None)  # None clears it
    if "recipe" in vals and vals["recipe"] == M.template_name(M.show_cfg(sid), {}, season):
        vals["recipe"] = None  # what these cards get anyway (the season's template, else the main one): no choice of their own is kept
    for code in body.get("codes", []):
        extra = {} if set(vals) == {"skip"} else {"saved_at": None}
        M.set_ep(sid, code, **vals, **extra)
    M.progress_one(sid, save=True)
    return {"ok": True, "count": len(body.get("codes", []))}


@router.post("/api/show/{sid}/pull")
def api_pull_start(sid: int, body: dict = Body(...)):
    """Download images for a list of episodes as a job on the server (see pulljob.py): body {items: [{sn, code}], local_first, label}."""
    from . import pulljob
    items = [{"sid": sid, "sn": int(i["sn"]), "code": str(i["code"])} for i in body.get("items") or [] if isinstance(i, dict) and "sn" in i and "code" in i]
    if not items:
        raise HTTPException(400, "Nothing to download.")
    try:
        return pulljob.start("pull", items, str(body.get("label") or "Downloading images")[:120], local_first=body.get("local_first", True))
    except RuntimeError as e:
        raise HTTPException(409, str(e))


@router.post("/api/save-job")
def api_save_job(body: dict = Body(...)):
    """Save cards as a job on the server: body {items: [{sid, sn, code, places?, expect?}], refresh, label}. Each card is saved by the
    same season save the page called itself (one code at a time); the media server is asked once per season at the end if `refresh`."""
    from . import pulljob
    items = []
    for i in body.get("items") or []:
        if isinstance(i, dict) and all(k in i for k in ("sid", "sn", "code")):
            it = {"sid": int(i["sid"]), "sn": int(i["sn"]), "code": str(i["code"])}
            if isinstance(i.get("places"), list):
                it["places"] = i["places"]
            if isinstance(i.get("expect"), dict):
                it["expect"] = i["expect"]
            items.append(it)
    if not items:
        raise HTTPException(400, "Nothing to save.")
    try:
        return pulljob.start("save", items, str(body.get("label") or "Saving cards")[:120], refresh=body.get("refresh", True))
    except RuntimeError as e:
        raise HTTPException(409, str(e))


@router.get("/api/pull")
def api_pull_state(since: int = 0):
    from . import pulljob
    return pulljob.state(max(0, since))


@router.post("/api/pull/stop")
def api_pull_stop():
    from . import pulljob
    return pulljob.stop()


@router.delete("/api/pull/{job_id}")
def api_pull_dismiss(job_id: str):
    from . import pulljob
    pulljob.dismiss(job_id)
    return {"ok": True}


@router.post("/api/show/{sid}/season/{season}/autofill")
def api_autofill(sid: int, season: int, body: dict = Body(default={})):
    """Pick a still for every episode that has none: first available of the given source order."""
    from . import main as M
    info = api_show(sid)
    manual = {d["id"] for d in plugins.declared() if not d["auto_add"]}  # sources for picking by hand: never run here (no pointless scans)
    # a video is only read when the caller names "frame" in its own order: the network's list and the default never do (a frame
    # scan is about 40 ffmpeg runs per episode, very slow on the NAS)
    order = [o for o in (body.get("order") or [o for o in (info["sources"] or ["z", "tmdb"]) if o != "frame"]) if o not in manual]
    # the image sources this show uses and the order doesn't have yet go in after Stills, smallest auto_order first
    add = [(d["auto_order"], d["id"]) for d in plugins.declared() if d["auto_add"] and d["id"] not in order and plugins.uses(d, plugins.make_context(d, sid, info))]
    for i, (_n, src) in enumerate(sorted(add)):
        order.insert(1 + i, src)
    if "tvmaze" not in order:  # saved source lists from before TVmaze was added
        order.insert(order.index("frame") if "frame" in order else len(order), "tvmaze")
    # local images (the show's Stills) first by default; off = go straight to the online sources
    order = [o for o in order if o != "z"]
    pick = info.get("image_source")  # his choice in Show settings: this online source is tried first, whatever the network's list says
    if pick and pick not in ("z", "frame") and pick not in manual:
        order = [pick] + [o for o in order if o != pick]
    if body.get("local_first", True):
        order.insert(0, "z")
    frame_at = float(body.get("frame_at", 0.3))
    only_missing = body.get("only_missing", True)
    codes = set(body.get("codes") or [])
    report = []
    for ep in M.season_episodes(sid, season):
        if codes:
            if ep["code"] not in codes:
                continue
        elif ep["still"] or ep["skip"] or (only_missing and ep["z_card"]):
            continue
        chosen, fns = None, {k: (n, f) for k, n, f in online_sources(sid, season, ep, info)}
        for src in order:
            if src == "z":
                cands = sources.z_still(info["z_folder"], season, ep["episodes"][0], M.season_folders(sid, season))
            elif src in fns:
                cands = _fetch(*fns[src], [])
            else:
                cands = []
            if src == "frame" and ffmpegtool.available() and ep["video"] and os.path.exists(ep["video"]):
                t = sources.best_frame_time(ep["video"])
                chosen = {"source": "frame", "ref": f"{(t if t is not None else sources.duration(ep['video']) * frame_at):.3f}"}
            else:
                # a plugin's video frame (frame=True) is for him to pick on the show page; it is never chosen here or by Automatic cards
                cands = [c for c in cands if c.get("frame") is not True]
                chosen = next((c for c in cands if c["source"] == src and not c.get("alt")), None)
                if not chosen and src == "z":  # only alternates saved: use the first rather than nothing
                    chosen = next((c for c in cands if c["source"] == src), None)
            if chosen:
                break
        if chosen:
            try:
                _choose_ep(sid, ep["code"], ep, chosen)  # the season was built once above, not again for each episode
                report.append(f"{ep['code']}: {chosen['source']}")
            except HTTPException as ex:
                report.append(f"{ep['code']}: failed ({ex.detail})")
        else:
            report.append(f"{ep['code']}: nothing found")
    return {"report": report}


@router.get("/api/show/{sid}/season/{season}/sheet.jpg")
def api_sheet(sid: int, season: int, which: str = "pending"):
    from . import main as M
    items = []
    for ep in M.season_episodes(sid, season):
        if which == "pending" and (ep["z_card"] and not ep["still"]):
            continue
        img, _ = M.render_ep(sid, ep)
        items.append((f"{ep['code']}  {ep['title']}", img))
    if not items:
        raise HTTPException(404, "Nothing to show")
    buf = io.BytesIO()
    render.contact_sheet(items).save(buf, "JPEG", quality=88)
    return Response(buf.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.post("/api/show/{sid}/season/{season}/save")
def api_save_season(sid: int, season: int, body: dict = Body(...)):
    with saving():
        return _api_save_season(sid, season, body)


def _api_save_season(sid: int, season: int, body: dict):
    from . import main as M
    codes = set(body.get("codes", []))
    places = save_places_arg(body.get("places"))  # None: every place, as before
    done, errors = [], []
    expect = body.get("expect") if isinstance(body.get("expect"), dict) else None  # {code: {place: {exists, size, mtime}}} from the save preview
    for ep in M.season_episodes(sid, season, codes):
        try:
            done.append(M.save_one(sid, ep, places, expect=(expect.get(ep["code"]) or {}) if expect is not None else None))
        except HTTPException as ex:
            errors.append(ex.detail)
    wrote = [d for d in done if d["places"] > 0]  # a card left alone (nothing reachable, or changed since the preview) isn't a saved card
    if wrote:
        M.progress_one(sid, save=True)
        auto_kick(sid)
    if done:
        made = [d["z_created"] for d in done if d.get("z_created")]
        if made:
            errors.append(f"Created the Backup folder \u201c{made[0]}\u201d for this show.")
        for n in dict.fromkeys(n for d in done for n in d.get("notes", [])):  # e.g. a Backup folder that isn't reachable
            errors.append(n)
    refresh = body.get("refresh_plex", True) and (places is None or "tv" in places)
    return {"saved": done, "errors": errors, "plex": M.plex_refresh(sid, season, list(codes)) if wrote and refresh else ""}


def _tv_reason(ep: dict) -> str:
    """Why a save to TV Shows would write nothing for this episode (the card then goes to the other places only)."""
    root = os.path.realpath(settings.TV) + os.sep
    if ep["video"] and not os.path.realpath(ep["video"]).startswith(root):
        return "The video isn't in the TV Shows folder."
    if ep["video"]:
        return "The video file isn't there."
    return "No video yet, and no season folder for it in TV Shows."


def save_plan(sid: int, season: int, want: set, detail: bool = False) -> dict:
    """What saving this season's cards would do, per episode and place, without doing any of it: no files written or made, no
    TMDB, no show settings changed, no drawing. The decisions are save_one's own (_still_blocker, _tv_blocker, _save_targets, _still_plan).
    detail: also work out the Backup Stills and the file checks of cards that are up to date (only needed when they may be saved
    again; on the NAS it reads files)."""
    from . import main as M
    ser = M.series(sid)
    cfg = M.show_cfg(sid)
    z = M.z_folder(sid, cfg)
    scfg = {"z_folder": z, "mediux_folder": cfg.get("mediux_folder") or M.mediux_default_folder(sid, ser["title"])}
    sdirs = M.season_folders(sid, season)
    season_dir = sdirs[0]
    env = M._save_env()  # the folders are looked at once for the season
    eps = with_keys(sid, M.season_episodes(sid, season, stills=False), fetch=False, card_keys=False)
    index = sources.z_still_index(z, sdirs) if (z and env["backup"] and "backup" in want) else {}  # the Stills folder, listed once
    tv_blocked = M._tv_blocker()
    rows, counts, notes = [], {"new": 0, "replace": 0, "skip": 0, "bad": 0, "noimage": 0}, []
    new_backup = None
    for ep in eps:
        st = save_state(ep)  # (an episode marked Complete is saved like any other)
        counts[st] = counts.get(st, 0) + 1
        row = {"code": ep["code"], "title": ep["title"], "episodes": ep["episodes"], "state": st, "reason": "", "ticked": False,
               "places": {}, "still": None, "expect": {}}
        if st == "noimage":
            rows.append(row)
            continue
        full = detail or st in ("new", "replace")  # an up-to-date card's Stills and the like are only looked at if it may be saved again
        blocked = (M._still_blocker(ep) if st == "bad" else None) or (tv_blocked if (st in ("new", "replace") or (st == "skip" and detail)) else None)
        if blocked:
            counts[st] -= 1
            counts["bad"] += 1
            row.update(state="bad", reason=blocked[1].split(": ", 1)[-1])
            rows.append(row)
            continue
        T = M._save_targets(sid, ep, want, scfg, season_dir, env)
        for n in T["notes"]:
            if n not in notes:
                notes.append(n)
        bk = T["backup"]
        places = {}
        # each card file is looked at with one stat here: it says "new" or "replace" and is what the save is later held to (`expect`).
        # (save_state above may already have looked beside the video for the same file; that is one more stat, not a different answer.)
        # A card that is up to date and isn't being looked at closely (not `full`) is never shown or saved, so its files aren't looked at
        paths = {"backup": bk["path"] if bk["on"] else None, "tv": T["tv"], "mediux": T["mediux"]}
        stat = {k: M._place_stat(p) for k, p in paths.items() if p} if full else {}
        act = lambda k: "replace" if (stat[k]["exists"] if k in stat else not full) else "new"
        if "backup" in want:
            if not bk["on"]:
                places["backup"] = {"action": "off", "note": "Not set in Settings \u2192 Folders" if not settings.backup_on() else "The folder isn't reachable"}
            else:
                places["backup"] = {"action": act("backup"), "note": ""}
                if bk["make"] and bk["new"]:
                    places["backup"]["note"] = f"Backup folder will be created: {bk['z']}"
                    new_backup = new_backup or bk["z"]
        if "tv" in want:
            places["tv"] = ({"action": act("tv"), "note": ""} if T["tv"]
                            else {"action": "off", "note": _tv_reason(ep)})
        if "mediux" in want:
            places["mediux"] = ({"action": act("mediux"), "note": ""} if T["mediux"]
                                else {"action": "off", "note": "Not set in Settings \u2192 Folders" if not settings.mediux_on() else "The folder isn't reachable"})
        row["places"] = places
        if full:
            row["expect"] = stat
        if bk["on"] and full:  # the picture kept in Backup's Stills (the one place a save also removes files)
            if bk["make"] and bk["new"]:
                have = []  # a folder that isn't there yet has no stills
            else:  # (a Backup folder the show doesn't remember yet is listed as it is now, not from the season's list)
                have = [h for h in sources.z_still(bk["z"], season, ep["episodes"][0], sdirs, alts=False, exact=True, listing=None if bk["make"] else index) if M._still_is_ours(h["ref"], ep)]
            plan = M._still_plan(ep, have, bk["z"], season_dir, True, fresh=False)
            row["still"] = {"action": ("replace" if have else "new") if plan["write"] else "same",
                            "remove": [os.path.basename(x) for x in plan["remove"]]}
        if st == "skip":
            row["reason"] = "Already saved and up to date"
        elif ep.get("file_check") == "changed":
            row["reason"] = "The saved file was changed outside CardForge. Tick to replace it."
        elif ep.get("file_check") == "missing":
            row["reason"] = "Card file not found. Tick to save it again."
        elif ep.get("done"):
            row["reason"] = "Changed since it was saved"
        elif any(v["action"] == "replace" for v in places.values()):
            row["reason"] = "A card file is already there"
        else:
            row["reason"] = "Not saved yet"
        row["ticked"] = st in ("new", "replace") and ep.get("file_check") not in ("changed", "missing") and any(v["action"] != "off" for v in places.values())
        rows.append(row)
    try:
        ms = mediaserver.active()
    except Exception:
        ms = None
    return {"season": season, "episodes": rows, "counts": counts, "notes": notes, "backup_new": new_backup,
            "blocked": tv_blocked[1] if tv_blocked else "", "media": {"name": mediaserver.server_name(), "on": ms is not None, "refresh": "tv" in want}}


@router.post("/api/show/{sid}/save-plan")
def api_save_plan(sid: int, body: dict = Body(...)):
    """The save preview, one season per call: what saving would do, without saving (see save_plan). Not cached, takes no save lock."""
    from . import main as M
    tm = previewgate.Timing(body, "save list")
    try:
        season = int(body.get("season"))
    except (TypeError, ValueError):
        raise HTTPException(400, "Which season?")
    want = save_places_arg(body.get("places")) or set(M.SAVE_PLACES)
    plan = save_plan(sid, season, want, detail=bool(body.get("detail")))
    return tm.stamp(JSONResponse(plan, headers={"Cache-Control": "no-store"}))


@router.post("/api/show/{sid}/season/{season}/plex")
def api_plex_season(sid: int, season: int):
    from . import main as M
    return {"plex": M.plex_refresh(sid, season, [])}


@router.post("/api/show/{sid}/template")
async def api_show_template(sid: int, file: UploadFile = File(...), name: str = Form(""), on: str = Form("")):
    """Import a PSD, or the zip that Download template makes, as one of this show's templates. A PSD is named after its file; a zip keeps
    the template's own name (409 with `exists` when taken: never replaced; the page asks and sends `name`). The show's first
    imported template becomes its default; later ones (e.g. Treehouse of Horror) are extras that
    can be picked per episode."""
    from . import main as M
    from . import designroutes, templatezip
    layers_on = designroutes._layers_on(on)
    tmp = os.path.join(tempfile.gettempdir(), f"cardforge-{os.getpid()}-{time.time_ns()}.psd")
    try:
        is_zip = await templatezip.spool_upload(file, tmp)  # streamed to disk, never all in memory
    except templatezip.Refused as ex:
        raise HTTPException(ex.status, str(ex))
    if is_zip:
        try:
            name, notes = await asyncio.to_thread(templatezip.import_cards, tmp, name)
        except templatezip.Taken as ex:
            return JSONResponse({"error": str(ex), "exists": ex.exists}, status_code=409)
        except templatezip.Refused as ex:
            raise HTTPException(ex.status, str(ex))
        finally:
            os.remove(tmp)
        known = render.font_index(refresh=True)
        missing = sorted(f for f in render.recipe_fonts(M.load_recipe(name)) if f.lower() not in known)
    else:
        name = M.safe(os.path.splitext(os.path.basename(file.filename or ""))[0] or M.series(sid)["title"])
        try:
            recipe, notes = psdimport.import_psd(tmp, render.ASSET_DIRS[0], name, on=layers_on)
            M.keep_psd("cards", name, tmp, notes)
        except Exception as ex:
            raise HTTPException(400, f"Couldn't read that PSD: {ex}")
        finally:
            os.remove(tmp)
        known = render.font_index(refresh=True)
        missing = sorted(f for f in render.recipe_fonts(recipe) if f.lower() not in known)
        M.write_json(os.path.join(M.recipe_dir(), name + ".json"), recipe)
    cfg = M.show_cfg(sid)
    if not cfg.get("templates") and cfg.get("recipe") in (None, "Default"):
        cfg["recipe"] = name
    cfg.setdefault("templates", [])
    if name not in cfg["templates"]:
        cfg["templates"].append(name)
    M.save_show_cfg(sid, cfg)
    templatestore.backup_soon(M.CARDS, name)
    return {"name": name, "notes": notes, "missing_fonts": missing, "default": cfg["recipe"]}


def _font_times(shared: dict | None = None) -> list:
    if shared is not None and "fonts" in shared:
        return shared["fonts"]
    fonts = [os.path.getmtime(d) for d in render.FONT_DIRS if os.path.isdir(d)]
    if shared is not None:
        shared["fonts"] = fonts
    return fonts


def card_key(sid: int, ep: dict, cfg: dict, inputs: tuple | None = None, shared: dict | None = None) -> str:
    """Changes whenever anything that affects the card changes, so previews can be cached for good.
    inputs / shared: from with_keys, which looks the same things up once for a whole season; the key is the same."""
    from . import main as M
    from . import plugins
    main, flags = inputs or M._card_inputs(sid, ep, cfg, shared)
    parts = ["r20", *main, _font_times(shared), *flags]
    stamp = _plugin_stamp(main[0], shared)
    if stamp:  # a card a plugin's own layout draws: its key follows the plugin; every other card's key is exactly as it was
        parts.append("plugin:" + stamp)
    down = plugins.down_stamp()
    if down:  # a plugin that draws card layouts is installed but not running: previews are drawn again, plain, and say so
        parts.append("plugin-" + down)
    return M._hash(parts)


def _plugin_stamp(name: str, shared: dict | None = None) -> str:
    """plugins.card_stamp() of the card template `name`: "" unless an enabled plugin draws it (and always "" with no plugin that has a card
    layout, without reading any file). Kept per template for one season's worth of keys (`shared`)."""
    from . import main as M, plugins
    if not plugins.has_card_profiles():
        return ""
    sh = shared if shared is not None else {}
    k = ("pstamp", name)
    if k not in sh:
        sh[k] = plugins.card_stamp(M.read_json(os.path.join(M.recipe_dir(), M.safe(name) + ".json"), None))
    return sh[k]


_FG_RENDERS = 0  # card.jpg requests drawing a missing preview right now; the background warm-up lets them go first


_FG_LOCK = threading.Lock()


class _Turns:
    """One card preview is drawn at a time, in the order they were asked for (Tristan: the thumbnails draw one after another, top first).
    A plain lock lets any waiter go next; this hands the turn to the one that has waited longest."""

    def __init__(self):
        self._c = threading.Condition()
        self._next = 0   # the next ticket to hand out
        self._now = 0    # the ticket whose turn it is

    def __enter__(self):
        with self._c:
            t = self._next
            self._next += 1
            while t != self._now:
                self._c.wait()

    def __exit__(self, *a):
        with self._c:
            self._now += 1
            self._c.notify_all()


_CARD_TURNS = _Turns()


THUMB_WIDTHS = (640, 960, 1280)  # the widths a card thumbnail is drawn at: the page asks for the one that covers its screen's pixels


def thumb_width(w) -> int:
    """The smallest of THUMB_WIDTHS that is at least w (the biggest if w is larger, 640 if it isn't a number)."""
    try:
        w = int(w)
    except (TypeError, ValueError):
        return THUMB_WIDTHS[0]
    return next((x for x in THUMB_WIDTHS if w <= x), THUMB_WIDTHS[-1])


def _make_preview(sid: int, ep: dict, key: str, w: int, out: str) -> bytes | None:
    """Draw one card preview into the cache file `out`. Returns None when the file exists afterwards (drawn here or
    while this waited), or the JPEG bytes when a stand-in font was used (those are not cached)."""
    from . import main as M
    with _CARD_TURNS, M._RENDERS:  # one at a time, in the order asked for; M._RENDERS is still taken so posters and other previews share the NAS fairly
        if os.path.exists(out):  # made while this one waited
            return None
        img, warn = M.render_ep(sid, ep, preview=True, fit=w)  # drawn at the size it will be shown (a template that can't be: full size)
        # the slot is kept until the file is in place, so another request for this card can't take it, see no file yet and draw again
        img.thumbnail((w, w))
        if any(x.startswith("Font not found") for x in warn):  # don't keep a stand-in-font preview
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=88)
            return buf.getvalue()
        tmp = f"{out}.tmp-{uuid.uuid4().hex}"  # written beside it, then moved in: nobody ever reads a half-written file
        try:
            img.save(tmp, "JPEG", quality=88)
            os.replace(tmp, out)
        except BaseException:
            with contextlib.suppress(OSError):
                os.remove(tmp)
            raise
    return None


@router.get("/api/show/{sid}/ep/{season}/{code}/card.jpg")
def api_card_jpg(sid: int, season: int, code: str, w: int = 640, k: str = ""):
    from . import main as M
    global _FG_RENDERS
    w = thumb_width(w)
    ep = ep_for_render(sid, season, code)
    if not ep.get("still"):
        raise HTTPException(404, "no still")
    key = card_key(sid, ep, M.show_cfg(sid))
    out = M.imgcache("cards", f"{sid}-{code}-{key}-{w}.jpg")
    if not os.path.exists(out):
        with _FG_LOCK:
            _FG_RENDERS += 1
        try:
            data = _make_preview(sid, ep, key, w, out)
        finally:
            with _FG_LOCK:
                _FG_RENDERS -= 1
        if data is not None:
            return Response(data, media_type="image/jpeg", headers={"Cache-Control": "no-store"})
    cache = "public, max-age=31536000, immutable" if k == key else "no-cache"
    return FileResponse(out, media_type="image/jpeg", headers={"Cache-Control": cache})


# Background warm-up: a show's card previews are drawn before he opens them (the open season first, then the others;
# one thread at a time, one draw at a time; it waits while a card.jpg request is drawing, and stops when a newer
# warm-up starts).
_WARM = {"gen": 0}


_WARM_LOCK = threading.Lock()


_WARM_DRAWS = 1  # card previews the background warm-up draws at the same time (Tristan wants them one after another; _CARD_TURNS enforces it too)
_WARM_DRAW = threading.Semaphore(_WARM_DRAWS)
_WARM_PREP = threading.Lock()


_WARM_WAIT = 60.0  # the longest it waits for foreground drawing to finish before carrying on


_WARM_POLL = 0.3


_WARM_ACTIVE = [0]  # background warm-ups running now (the template warm-up waits for these and for card.jpg draws to finish)


def _cards_idle() -> bool:
    return _FG_RENDERS == 0 and _WARM_ACTIVE[0] == 0


def _warm_run(sid: int, first_season: int, gen: int, w: int = 640) -> None:
    from . import main as M
    with _WARM_LOCK:
        _WARM_ACTIVE[0] += 1
    try:
        _warm_run_inner(sid, first_season, gen, M, w)
    finally:
        with _WARM_LOCK:
            _WARM_ACTIVE[0] -= 1


def _warm_run_inner(sid: int, first_season: int, gen: int, M, w: int = 640) -> None:
    def current() -> bool:
        with _WARM_LOCK:
            return _WARM["gen"] == gen
    try:
        seasons = sorted({int(n["seasonNumber"] if isinstance(n, dict) else n) for n in M.series(sid)["seasons"]},
                         key=lambda n: (abs(n - first_season), -n))
        if first_season in seasons:
            seasons.remove(first_season)
            seasons.insert(0, first_season)
    except Exception:
        return
    stand_in: set = set()  # keys drawn with a stand-in font in this run: not cached, so not drawn again
    _warm_seasons(sid, seasons, current, stand_in, M, w)


def _warm_seasons(sid, seasons, current, stand_in, M, w: int = 640) -> None:
    for sn in seasons:
        if not current():
            return
        try:
            codes = [e["code"] for e in M.season_light(sid, sn, M.show_cfg(sid)) if e.get("still")]
        except Exception:
            continue
        todo = list(codes)  # taken from the front by the draw threads below
        todo.reverse()
        halt = threading.Event()  # the run was replaced, or a font is missing and the rest of the season would be the same

        def worker():
            while not halt.is_set():
                try:
                    code = todo.pop()
                except IndexError:
                    return
                if not current():
                    halt.set()
                    return
                try:
                    waited = 0.0
                    while True:
                        if not current():
                            halt.set()
                            return
                        if _FG_RENDERS > 0 and waited < _WARM_WAIT:
                            time.sleep(_WARM_POLL)
                            waited += _WARM_POLL
                            continue
                        with _WARM_DRAW:
                            if _FG_RENDERS > 0 and waited < _WARM_WAIT:
                                continue  # one started meanwhile: let it go first
                            with _WARM_PREP:  # reading the show's settings and the keys is done one at a time; only the drawing overlaps
                                cfg = M.show_cfg(sid)  # fresh, so a change mid-run can't file a drawing under an old key
                                ep = next((e for e in M.season_light(sid, sn, cfg) if e["code"] == code), None)
                                if not ep or not ep.get("still"):
                                    break
                                key = card_key(sid, ep, cfg)
                                out = M.imgcache("cards", f"{sid}-{code}-{key}-{w}.jpg")
                                if os.path.exists(out) or key in stand_in:
                                    break
                            if _make_preview(sid, ep, key, w, out) is not None:
                                stand_in.add(key)
                                stand_in.add("season")
                            break
                    if "season" in stand_in:  # a font is missing: the rest of this season would be the same
                        halt.set()
                        return
                except Exception:
                    continue  # a failed draw never stops the rest

        threads = [threading.Thread(target=worker, daemon=True, name="card-warm-draw") for _ in range(_WARM_DRAWS)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        if not current():
            return
        stand_in.discard("season")


@router.post("/api/show/{sid}/warm")
def api_warm(sid: int, season: int = 0, w: int = 640):
    from . import main as M
    M.series(sid)  # 404 for an unknown show
    with _WARM_LOCK:
        _WARM["gen"] += 1
        gen = _WARM["gen"]
    threading.Thread(target=_warm_run, args=(sid, season, gen, thumb_width(w)), daemon=True, name="card-warm").start()
    return {"ok": True}


_FILE_SHA: dict = {}  # (path, size, modified time in ns) -> its SHA-1, for a file already read (so a touched-only file is read once)


def card_file_state(rec, current=None) -> str:
    """Is a saved card file still the one CardForge wrote? Cheap on a slow NAS: one stat; a different size is "changed"
    without reading anything; the same size and modified time is "ok"; the same size with a different time is read once
    (SHA-1) and remembered. "missing": the folder is there and the file isn't. "unknown": nothing was recorded (a card saved
    before this existed), or the folder can't be reached (an unmounted share is not a missing card), or anything else odd:
    never "changed" without evidence. current: the card paths in use now (beside the video, in Backup); a record of any other
    path (File names changed since, the card moved) says nothing."""
    from . import main as M
    if not isinstance(rec, dict) or not isinstance(rec.get("path"), str) or not rec.get("sha1") or not isinstance(rec.get("size"), int):
        return "unknown"
    path = rec["path"]
    if current is not None and path not in [c for c in current if c]:
        return "unknown"
    try:
        st = os.stat(path)
    except FileNotFoundError:
        return "missing" if os.path.isdir(os.path.dirname(path)) else "unknown"
    except OSError:
        return "unknown"
    if st.st_size != rec["size"]:
        return "changed"
    if int(st.st_mtime) == rec.get("mtime"):
        return "ok"
    key = (path, st.st_size, st.st_mtime_ns)
    sha = _FILE_SHA.get(key)
    if sha is None:
        try:
            sha = M._sha1_file(path)
        except OSError:
            return "unknown"
        if len(_FILE_SHA) > 500:
            _FILE_SHA.clear()
        _FILE_SHA[key] = sha
    return "ok" if sha == rec["sha1"] else "changed"


def _mediux_season_dir(sid: int, season: int) -> str:
    from . import main as M
    show = os.path.join(settings.MEDIUX, M.winsafe(api_show(sid)["mediux_folder"]))
    dirs = [os.path.join(show, d) for d in M.season_folders(sid, season)]
    return next((d for d in dirs if os.path.isdir(d)), dirs[0])


@router.get("/api/show/{sid}/season/{season}/mediux")
def api_mediux_season(sid: int, season: int):
    """How many of this season's cards are waiting for Mediux."""
    return {"count": len(glob.glob(os.path.join(_mediux_season_dir(sid, season), "*.jpg")))}


@router.get("/api/show/{sid}/season/{season}/mediux.zip")
def api_mediux_season_zip(sid: int, season: int):
    """Just this season's Mediux cards, for when the shared folder isn't to hand (e.g. on the phone)."""
    from . import main as M
    return M._mediux_zip(_mediux_season_dir(sid, season), f"{M.winsafe(api_show(sid)['mediux_folder'])} Season {season:02d} (Mediux).zip")
