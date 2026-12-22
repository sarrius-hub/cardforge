"""Design page endpoints: card templates (recipes) and their pictures and previews, fonts and their previews, and the saved-cards and font checks (moved out of main.py)."""
from __future__ import annotations

import asyncio
import contextlib
import copy
import functools
import glob
import hashlib
import io
import json
import os
import tempfile
import threading
import time
import zipfile

from PIL import Image
from PIL import ImageDraw
from PIL import ImageFont
from fastapi.responses import FileResponse
from fastapi.responses import JSONResponse
from fastapi.responses import Response
from fastapi import APIRouter, Body, File, Form, HTTPException, UploadFile

from . import activitylog, plugins, postertemplates, previewgate, psdimport, render, settings, sources, templatestore, templatezip

router = APIRouter()


@router.get("/api/recipes")
def api_recipes():
    from . import main as M
    names = sorted((os.path.splitext(f)[0] for f in os.listdir(M.recipe_dir()) if f.endswith(".json")), key=str.casefold)
    return sorted(names, key=lambda n: n != "Default")  # Default always first


def bundle_response(names: list, build_one, suffix: str, filename: str):
    """Export all: one zip holding, for each name, the very zip that Download template makes for it ("<name> (template).zip").
    `build_one(zipfile, name)` is that template's own zip builder. Import takes the bundle back (templatezip.import_bundle)."""
    def build(z):
        for n in names:
            tmp = tempfile.NamedTemporaryFile(prefix="bundle-", suffix=".zip", dir=os.path.join(settings.DATA, "tmp"), delete=False)
            try:
                with tmp, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as inner:
                    build_one(inner, n)
                z.write(tmp.name, f"{n.replace('/', '_')} {suffix}.zip", compress_type=zipfile.ZIP_STORED)
            finally:
                os.remove(tmp.name)
    return zip_response(build, filename)


@router.get("/api/recipes/export-all")
def api_recipes_export_all(fonts: int = 0):
    """Every card template (the built-in Default is left out: every CardForge has it) as one bundle of template zips."""
    from . import main as M
    names = [n for n in api_recipes() if n != "Default"]
    if not names:
        raise HTTPException(404, "There are no card templates of your own to export.")
    os.makedirs(os.path.join(settings.DATA, "tmp"), exist_ok=True)
    return bundle_response(names, lambda z, n: M._card_zip(z, n, bool(fonts)), "(template)", "Card templates.zip")


@router.get("/api/fonts/export-all")
def api_fonts_export_all():
    """The fonts uploaded to CardForge (not the built-in ones, which every CardForge has) in one zip; Upload fonts takes it back."""
    d = render.FONT_DIRS[0]
    files = sorted(f for f in (os.listdir(d) if os.path.isdir(d) else []) if f.lower().endswith(FONT_EXTS) and os.path.isfile(os.path.join(d, f)))
    if not files:
        raise HTTPException(404, "No fonts have been uploaded.")
    def build(z):
        for f in files:
            z.write(os.path.join(d, f), f)
    return zip_response(build, "Fonts.zip")


@router.get("/api/recipes/{name}")
def api_recipe(name: str):
    from . import main as M
    return M.load_recipe(name)


def zip_response(build, filename: str):
    """A zip built in a temporary file on disk (build(zipfile) adds the files) and sent; the file is removed afterwards."""
    from urllib.parse import quote
    from starlette.background import BackgroundTask
    tmp_dir = os.path.join(settings.DATA, "tmp")
    os.makedirs(tmp_dir, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(prefix="dl-", suffix=".zip", dir=tmp_dir, delete=False)
    with tmp, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        build(z)
    return FileResponse(tmp.name, media_type="application/zip", background=BackgroundTask(os.remove, tmp.name),
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})


@router.get("/api/recipes/{name}/download")
def api_recipe_download(name: str, fonts: int = 0):
    """A card template as a zip: the PSD it was imported from (when CardForge kept a copy), its template file as it is now,
    the pictures it uses (assets/) and a note of the fonts it needs. The fonts themselves (fonts/) are included only with
    ?fonts=1: they may be licensed, so he is asked first."""
    from . import main as M
    M.load_recipe(name)
    return zip_response(lambda z: M._card_zip(z, name, bool(fonts)), M.safe(name) + " (template).zip")


def _shows_using(name: str) -> list[dict]:
    """Shows whose cards are drawn with this template: it's the show's template, or some episode's."""
    from . import main as M
    out = []
    for s in M.all_series():
        cfg = M.show_cfg(s["id"])
        if (cfg.get("recipe") or "Default") == name or any(isinstance(e, dict) and e.get("recipe") == name for e in (cfg.get("episodes") or {}).values()) \
                or name in (cfg.get("season_templates") or {}).values():
            out.append({"id": s["id"], "title": s["title"]})
    return out


@router.get("/api/recipes/{name}/font-check-shows")
def api_font_check_shows(name: str):
    """Check font, step 1: the shows that use this template (from the show list the app already keeps)."""
    return _shows_using(name)


@router.post("/api/recipes/{name}/font-check")
def api_font_check(name: str, body: dict = Body(...)):
    """Check font, step 2, one show at a time: the template as it is in the editor (body.recipe) against the titles of
    that show's episodes drawn with this template. The episode list is the one the show's own page uses (Sonarr answers are
    kept for 60 seconds), with the titles he has edited in place of Sonarr's."""
    from . import main as M
    from . import fontcheck, plugins
    recipe, sid = body.get("recipe") or M.load_recipe(name), int(body.get("sid") or 0)
    prof = plugins.card_profile_for(recipe)
    if prof and not prof["font_check"]:  # a plugin's own layout draws its own text
        raise HTTPException(400, f"The {prof['plugin_name']} plugin's layout draws its own text, so Check font doesn't apply to it.")
    cfg, title = M.show_cfg(sid), M.series(sid)["title"]
    # grouped and keyed exactly as season_episodes does: episodes in one video file are one card, its settings sit under the
    # first episode's code and its title is the joined titles unless he edited it
    groups: dict = {}
    for e in sorted(M.sonarr("/episode", seriesId=sid), key=lambda e: (e["seasonNumber"], e["episodeNumber"])):
        groups.setdefault((e["seasonNumber"], e.get("episodeFileId") or f"nofile{e['episodeNumber']}"), []).append(e)
    titles = []
    for (season, _), grp in groups.items():
        code = f"S{season:02d}E{grp[0]['episodeNumber']:02d}" + (f"-E{grp[-1]['episodeNumber']:02d}" if len(grp) > 1 else "")
        ov = cfg.get("episodes", {}).get(code, {})
        t = ov.get("title") or M.join_titles([g.get("title") or "" for g in grp])
        if ov.get("skip") or M.template_name(cfg, ov, season) != name or not t:
            continue
        titles.append({"show": title, "code": code, "title": t})
    return {"show": title, "episodes": len(titles), "fonts": fontcheck.check(recipe, titles)}


@router.get("/api/recipes/{name}/saved-cards")
def api_recipe_saved_cards(name: str):
    """Saved cards (in every show) drawn with this template, so they can be saved again after it's edited."""
    from . import main as M
    from . import showroutes
    try:
        titles = {s["id"]: s["title"] for s in M.all_series()}
    except HTTPException:  # Sonarr off: still list them, by id
        titles = {}
    out = []
    folder = M.dpath("shows")
    for f in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if not f.endswith(".json") or not f[:-5].isdigit():
            continue
        sid = int(f[:-5])
        cfg = M.show_cfg(sid)
        for code, ep in (cfg.get("episodes") or {}).items():
            m = M.EP_RANGE.search(code)
            if isinstance(ep, dict) and m and ep.get("saved_at") and ep.get("still") and M.template_name(cfg, ep, int(m.group(1))) == name:
                out.append({"sid": sid, "title": titles.get(sid, f"Show {sid}"), "season": int(m.group(1)), "code": code})
    # what each saved card file looks like now, so a re-save can leave alone one that was changed outside CardForge (or is gone),
    # and guard the rest. Like the save dialog, a record only counts when its path is where the card goes NOW (beside the video as it
    # is named today, or in Backup): after a renamed video the old file says nothing (unknown, no guard), and the card is saved
    # beside the new name. "expect" is the file as it is now (save_one skips a place whose file differs by then).
    now = {}
    for sn in {(c["sid"], c["season"]) for c in out}:
        try:
            now[sn] = {e["code"]: e for e in M.season_episodes(sn[0], sn[1], only={c["code"] for c in out if (c["sid"], c["season"]) == sn}, stills=False)}
        except Exception:  # Sonarr or the folders can't be reached: nothing is known, nothing is left alone
            now[sn] = None
    for item in out:
        ep = (M.show_cfg(item["sid"]).get("episodes") or {}).get(item["code"]) or {}
        rec = ep.get("saved_file")
        cur = (now.get((item["sid"], item["season"])) or {}).get(item["code"])
        item["file_check"] = "unknown"
        if cur is not None and isinstance(rec, dict):
            item["file_check"] = showroutes.card_file_state(rec, (cur.get("y_path"), cur.get("z_card_path")))
        place = M._place_of(rec.get("path")) if item["file_check"] == "ok" else None
        if place:
            item["expect"] = {place: M._place_stat(rec["path"])}
    return out


@router.delete("/api/recipes/{name}")
def api_recipe_delete(name: str):
    from . import main as M
    templatestore.delete(M.CARDS, name)
    thumb_forget("cards", M.safe(name))
    return {"ok": True}


@router.post("/api/recipes/{name}/copy")
def api_recipe_copy(name: str, body: dict = Body(...)):
    """New template from an existing one (e.g. Default). With sid, it's added to that show and,
    if the show was still on Default, becomes the show's template."""
    from . import main as M
    new = templatestore.copy(M.CARDS, name, body.get("name", ""))
    default = None
    if body.get("sid"):
        sid = int(body["sid"])
        cfg = M.show_cfg(sid)
        cfg.setdefault("templates", [])
        if new not in cfg["templates"]:
            cfg["templates"].append(new)
        if cfg.get("recipe") in (None, "Default"):
            cfg["recipe"] = new
        default = cfg["recipe"]
        M.save_show_cfg(sid, cfg)
        templatestore.backup_soon(M.CARDS, new)
    return {"ok": True, "name": new, "default": default}


@router.post("/api/recipes/{name}/rename")
def api_recipe_rename(name: str, body: dict = Body(...)):
    from . import main as M
    new = templatestore.rename(M.CARDS, name, body.get("name", ""))
    thumb_forget("cards", M.safe(name))
    return {"ok": True, "name": new}


@router.put("/api/recipes/{name}")
def api_recipe_put(name: str, body: dict = Body(...)):
    from . import main as M
    if M.safe(name) == "Default":  # the Default template is never changed through the editor (the page offers a new template for the show instead)
        raise HTTPException(409, "The Default template can't be changed. Make a new template from it instead.")
    too_big = templatezip.size_problem(body)
    if too_big:
        raise HTTPException(400, too_big)
    block = plugins.card_block(body)
    if block:  # a template that needs a plugin that is off or missing is not edited without it: the editor could not draw it as it will look
        raise HTTPException(409, block)
    M.write_json(os.path.join(M.recipe_dir(), M.safe(name) + ".json"), body)
    templatestore.backup_soon(M.CARDS, name)
    return {"ok": True, "name": M.safe(name)}


def _dir_stamp(d: str, exts: tuple) -> list:
    """(name, modified time, size) of every file in a folder with one of these endings: a cheap "has anything changed" check."""
    out = []
    try:
        with os.scandir(d) as it:
            for e in it:
                if e.name.lower().endswith(exts):
                    try:
                        st = e.stat()
                        out.append((e.name, st.st_mtime_ns, st.st_size))
                    except OSError:
                        out.append((e.name, 0, -1))
    except OSError:
        return []
    return sorted(out)


_FONTS_ANSWER: dict = {"sig": None, "value": None}


_FONTS_LOCK = threading.Lock()


_TITLES_LOCK = threading.Lock()  # read-modify-write of the font titles file


FONT_TITLE_MAX = 120


def _titles_path() -> str:
    """Titles given to fonts in Design → Fonts ({file name: title}). Kept beside the data, not in the fonts folder, and only
    shown: a font is always found by its file name or its own names, never by this title."""
    from . import main as M
    return M.dpath("fonts_titles.json")


def _font_titles() -> dict:
    from . import main as M
    t = M.read_json(_titles_path(), {})
    return {k: v for k, v in t.items() if isinstance(k, str) and isinstance(v, str) and v} if isinstance(t, dict) else {}


def _titles_stamp() -> tuple:
    try:
        st = os.stat(_titles_path())
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return (0, -1)


def _forget_font_title(file: str):
    from . import main as M
    with _TITLES_LOCK:
        t = _font_titles()
        if file in t:
            del t[file]
            M.write_json(_titles_path(), t)


FONT_FIRST_NOT = "Default"


def _first_stamp() -> tuple:
    from . import main as M
    try:
        st = os.stat(M._first_path())
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return (0, -1)


def _first_sync(used: dict) -> dict:
    """Make fonts_first.json agree with `used` ({font file: [template names]}) by the rule above; answers the new {font: template}.
    An entry stays as long as its template still exists, even if that template doesn't use the font right now (a temporary font
    switch or a missing font file must not hand it over)."""
    from . import main as M
    with M._FIRST_LOCK:
        old = M._fonts_first()
        have = set(os.path.splitext(f)[0] for f in os.listdir(M.recipe_dir()) if f.endswith(".json"))
        want = {}
        for f, users in used.items():
            if any(u.strip() == FONT_FIRST_NOT for u in users):  # a font the Default template uses belongs to no show: no entry, even an older one
                continue
            if old.get(f) in have and old[f].strip() != FONT_FIRST_NOT:
                want[f] = old[f]
            elif users:
                def born(n):
                    try:
                        return os.stat(os.path.join(M.recipe_dir(), n + ".json")).st_mtime_ns
                    except OSError:
                        return 0
                want[f] = min(users, key=lambda n: (born(n), n))
        if want != old:
            M._first_write(want)
        return want


def _first_move(old_file: str, new_file: str | None) -> None:
    """A font file was renamed (new_file) or deleted (None): its entry moves or goes."""
    from . import main as M
    with M._FIRST_LOCK:
        t = M._fonts_first()
        want = dict(t)
        n = want.pop(old_file, None)
        if n and new_file:
            want[new_file] = n
        if want != t:
            M._first_write(want)


@router.get("/api/fonts")
def api_fonts():
    """The font lists. Reading every font file's names is slow on the NAS, so the answer is kept until a font file or a template
    changes (the folders' listings with modified times and sizes are the check)."""
    from . import main as M
    rdir = M.recipe_dir()  # first: it also copies the built-in templates in, which the check below should see
    sig = ([_dir_stamp(d, (".ttf", ".otf", ".ttc")) for d in render.FONT_DIRS], _dir_stamp(rdir, (".json",)), _dir_stamp(postertemplates.tdir(), (".json",)),
           _dir_stamp(os.path.join(settings.DATA, "posters"), (".json",)), _titles_stamp(), _first_stamp())
    with _FONTS_LOCK:
        if _FONTS_ANSWER["sig"] == sig:
            return copy.deepcopy(_FONTS_ANSWER["value"])
    value = _fonts_answer()
    sig = sig[:-1] + (_first_stamp(),)  # the answer may have just written the first-template file
    with _FONTS_LOCK:
        _FONTS_ANSWER["sig"], _FONTS_ANSWER["value"] = sig, copy.deepcopy(value)
    return value


def _poster_font_use(used: dict) -> None:
    """Adds to `used` ({font file: [labels]}) the fonts that poster templates ("Poster template: name") and saved posters ("Poster: title")
    name, resolved the same way as a card template's. A font CardForge doesn't have is skipped here (the Missing fonts box covers it)."""
    from . import main as M
    def add(font, label):
        path = render.resolve_font(font) if font else None
        if path and label not in used.setdefault(os.path.basename(path), []):
            used[os.path.basename(path)].append(label)
    tdir = postertemplates.tdir()
    for f in sorted(os.listdir(tdir), key=str.casefold):
        if f.endswith(".json"):
            t = M.read_json(os.path.join(tdir, f), {})
            if isinstance(t, dict):
                for x in postertemplates.template_fonts(t):
                    add(x.get("font"), "Poster template: " + str(t.get("name") or f[:-5]))
    pdir = os.path.join(settings.DATA, "posters")
    for f in sorted(os.listdir(pdir), key=str.casefold) if os.path.isdir(pdir) else []:
        if f.endswith(".json"):
            j = M.read_json(os.path.join(pdir, f), {})
            d = j.get("design") if isinstance(j, dict) else None
            if isinstance(d, dict):
                label = "Poster: " + str(j.get("title") or f[:-5])
                for x in (d.get("logo"), d.get("label"), *[x for x in d.get("texts") or [] if isinstance(x, dict)]):
                    if isinstance(x, dict):
                        add(x.get("font"), label)


def _show_font_refs(cfg):
    """(holder, key) for every title font a show's settings name: its seasons' list and each episode's own."""
    tbl = cfg.get("season_title_fonts") if isinstance(cfg, dict) else None
    if isinstance(tbl, dict):
        for k, v in tbl.items():
            if isinstance(v, str) and v:
                yield tbl, k
    eps = cfg.get("episodes") if isinstance(cfg, dict) else None
    for e in (eps.values() if isinstance(eps, dict) else []):
        if isinstance(e, dict) and isinstance(e.get("title_font"), str) and e["title_font"]:
            yield e, "title_font"


def _show_font_use(used: dict) -> None:
    """Adds "Show: <title or id>" to `used` for the fonts a show's Title font per season or a card's own title font names."""
    from . import main as M
    sdir = os.path.dirname(M.dpath("shows", "x.json"))
    for f in sorted(os.listdir(sdir), key=str.casefold) if os.path.isdir(sdir) else []:
        if not f.endswith(".json"):
            continue
        cfg = M.read_json(os.path.join(sdir, f), None)
        for holder, key in _show_font_refs(cfg):
            path = render.resolve_font(holder[key])
            label = "Show: " + str(cfg.get("title") or f[:-5])
            if path and label not in used.setdefault(os.path.basename(path), []):
                used[os.path.basename(path)].append(label)


def _fonts_answer() -> dict:
    from . import main as M
    names, display = set(), {}
    titles = _font_titles()
    for d in render.FONT_DIRS:
        if os.path.isdir(d):
            for f in os.listdir(d):
                if f.lower().endswith((".ttf", ".otf", ".ttc")):
                    names.add(f)
                    display.setdefault(f, render.font_display_name(os.path.join(d, f)))
    for f, t in titles.items():  # a title of his, only for a font in the uploaded fonts folder
        if f in names and os.path.isfile(os.path.join(render.FONT_DIRS[0], f)):
            display[f] = t
    with M._FIRST_LOCK:  # a font rename in progress finishes first
        known = render.font_index(refresh=True)
        used: dict = {}
        missing: dict = {}  # fonts a template uses that CardForge doesn't have (drawn with a stand-in until added)
        for name in api_recipes():
            r = M.read_json(os.path.join(M.recipe_dir(), name + ".json"), {})
            for font in render.recipe_fonts(r):
                path = render.resolve_font(font)
                if path:
                    used.setdefault(os.path.basename(path), [])
                    if name not in used[os.path.basename(path)]:
                        used[os.path.basename(path)].append(name)
                elif name not in missing.setdefault(font, []):
                    missing[font].append(name)
        first = _first_sync(used)  # only card templates decide a font's "first template" (the show named in the font pickers)
        _poster_font_use(used)  # then the posters' own use is added, for the lists and the Remove warning
        _show_font_use(used)  # and the shows' title fonts (per season, per card)
    builtin = render.FONT_DIRS[1]
    return {"files": sorted(names, key=lambda f: display.get(f, f).casefold()), "names": display, "known": sorted(known.keys()), "used": used,
            "builtin": sorted(f for f in names if os.path.exists(os.path.join(builtin, f))), "preview": font_preview_keys(first),
            "show": {f: t.translate(_UNLOOKALIKE).strip() for f, t in first.items() if f in names and t.strip()},  # the template (show) a font was first used in: the font pickers name it
            "missing": [{"font": f, "templates": sorted(t)} for f, t in sorted(missing.items(), key=lambda x: x[0].casefold())]}


def _layers_on(raw: str) -> list[int]:
    """The layer numbers the page sends in `on` (a JSON list), nothing else."""
    try:
        v = json.loads(raw or "[]")
    except ValueError:
        raise HTTPException(400, "on must be a list of layer numbers")
    if not isinstance(v, list) or len(v) > 5000 or not all(isinstance(i, int) and not isinstance(i, bool) for i in v):
        raise HTTPException(400, "on must be a list of layer numbers")
    return v


@router.post("/api/recipes/psd-layers")
async def api_psd_layers(file: UploadFile = File(...)):
    """The layers a PSD has switched off, for the question asked before Import (psdimport.switched_off). A zip, or anything that is not a
    readable PSD, has none to ask about: {"off": []} (Import itself says what is wrong with it)."""
    from . import templatezip
    tmp = os.path.join(tempfile.gettempdir(), f"cardforge-{os.getpid()}-{time.time_ns()}.psd")
    try:
        try:
            is_zip = await templatezip.spool_upload(file, tmp)
        except templatezip.Refused as ex:
            raise HTTPException(ex.status, str(ex))
        if is_zip:
            return {"off": []}
        try:
            return {"off": await asyncio.to_thread(psdimport.switched_off, tmp)}
        except Exception:
            return {"off": []}
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


@router.post("/api/recipes/import")
async def api_import_psd(file: UploadFile = File(...), name: str = Form(""), on: str = Form("")):
    """Import template: a PSD (named by `name`, as always) or the zip that Download template makes (the template's own name unless
    `name` is sent; 409 with `exists` when that name is taken, never replaced). A zip is told by what is in it, not by its name."""
    from . import main as M
    layers_on = _layers_on(on)
    tmp = os.path.join(tempfile.gettempdir(), f"cardforge-{os.getpid()}-{time.time_ns()}.psd")
    try:
        is_zip = await templatezip.spool_upload(file, tmp)  # streamed to disk, never all in memory
    except templatezip.Refused as ex:
        raise HTTPException(ex.status, str(ex))
    if is_zip and not name and (members := templatezip.bundle_members(tmp)):  # an Export all bundle: every template in it
        try:
            result = await asyncio.to_thread(templatezip.import_bundle, tmp, templatezip.import_cards)
        except templatezip.Refused as ex:
            raise HTTPException(ex.status, str(ex))
        finally:
            os.remove(tmp)
        return {"bundle": result, "zip": True}
    if is_zip:
        try:
            got, notes = await asyncio.to_thread(templatezip.import_cards, tmp, name)
        except templatezip.Taken as ex:
            return JSONResponse({"error": str(ex), "exists": ex.exists}, status_code=409)
        except templatezip.Refused as ex:
            raise HTTPException(ex.status, str(ex))
        finally:
            os.remove(tmp)
        return {"name": got, "notes": notes, "zip": True}
    name = M.safe(name or os.path.splitext(file.filename or "imported")[0])
    try:
        recipe, notes = psdimport.import_psd(tmp, render.ASSET_DIRS[0], name, on=layers_on)
        M.keep_psd("cards", name, tmp, notes)
    except Exception as ex:
        raise HTTPException(400, f"Couldn't read that PSD: {ex}")
    finally:
        os.remove(tmp)
    known = render.font_index(refresh=True)
    missing = sorted(f for f in render.recipe_fonts(recipe) if f.lower() not in known)
    if missing:
        notes.append("Upload these fonts on the Fonts page: " + ", ".join(missing))
    M.write_json(os.path.join(M.recipe_dir(), name + ".json"), recipe)
    templatestore.backup_soon(M.CARDS, name)
    return {"name": name, "notes": notes, "missing_fonts": missing}


FONT_EXT = (".ttf", ".otf")


def _font_dirs(folder_path: str) -> list[str]:
    """Where a show keeps fonts: its Fonts folder, then its Template folder (loose files or zips in either)."""
    return [d for d in sources.zdirs(os.path.relpath(folder_path, settings.COVERS), "fonts") if os.path.isdir(d)] + _template_dirs(folder_path)


def _template_dirs(folder_path: str) -> list[str]:
    """A show's Template folder (or the earlier "00 Template…")."""
    return [e.path for e in os.scandir(folder_path) if e.is_dir() and e.name.lower().startswith(("template", "00 template"))]


def _walk(top: str, exts: tuple) -> list[str]:
    out = []
    for root, dirs, files in os.walk(top):
        dirs[:] = [d for d in dirs if not d.lower().startswith(("datasets", "jpeg"))]
        out += [os.path.join(root, f) for f in files if f.lower().endswith(exts) and not f.startswith("._")]
    return sorted(out)


_FONT_NAMES: dict = {}


def _font_names(path: str) -> set:
    key = (path, os.path.getmtime(path) if os.path.exists(path) else 0)
    if key not in _FONT_NAMES:
        _FONT_NAMES[key] = _read_font_names(path)
    return _FONT_NAMES[key]


def _read_font_names(path: str) -> set:
    names = {os.path.splitext(os.path.basename(path))[0].lower()}
    try:
        from fontTools.ttLib import TTFont
        for rec in TTFont(path, lazy=True)["name"].names:
            if rec.nameID in (4, 6):
                names.add(rec.toUnicode().strip().lower())
    except Exception as ex:  # an unreadable font keeps its file name as its only name
        activitylog.add_once("errors", f"Font names not read from {os.path.basename(path)}: {ex.__class__.__name__}", "warn")
    return names


def shared_template_dirs() -> list[str]:
    """The "00 Template…" folders at the top of the shared fonts folder (settings.MEDIA_COVERS), when that folder is mounted."""
    root = settings.MEDIA_COVERS
    if not os.path.isdir(root):
        return []
    try:
        return [e.path for e in os.scandir(root) if e.is_dir() and e.name.lower().startswith("00 template")]
    except OSError:
        return []


def _fonts_from(tpl_dir: str, left: set) -> tuple[list, set]:
    import zipfile
    import shutil
    dest = render.FONT_DIRS[0]
    os.makedirs(dest, exist_ok=True)
    copied = []
    cands = _walk(tpl_dir, FONT_EXT)
    tmpd = tempfile.mkdtemp(prefix="cardforge-fonts-")
    for z in _walk(tpl_dir, (".zip",)):
        try:
            with zipfile.ZipFile(z) as zf:
                for m in zf.namelist():
                    if m.lower().endswith(FONT_EXT) and not os.path.basename(m).startswith("._"):
                        os.makedirs(tmpd, exist_ok=True)
                        p = os.path.join(tmpd, os.path.basename(m))
                        with open(p, "wb") as fh:
                            fh.write(zf.read(m))
                        cands.append(p)
        except Exception:
            continue
    for p in cands:
        if not left:
            break
        have = {render.squash(n) for n in _font_names(p)}
        hit = {n for n in left if n in _font_names(p) or render.squash(n) in have}  # "TSS-Scrubs-Logo" = "TSS Scrubs Logo"
        if hit:
            target = os.path.join(dest, os.path.basename(p))
            if not os.path.exists(target):
                shutil.copy2(p, target)
                copied.append(os.path.basename(p))
            left -= hit
    if os.path.isdir(tmpd):
        shutil.rmtree(tmpd, ignore_errors=True)
    return copied, left


@router.post("/api/fonts/find-missing")
def api_fonts_find_missing():
    """Fonts any template needs but CardForge doesn't have: look for them in every show's Fonts and Template
    folder and the shared fonts folder (when mounted), and copy them in."""
    from . import main as M
    known = render.font_index(refresh=True)
    needed = set()
    for name in api_recipes():
        r = M.read_json(os.path.join(M.recipe_dir(), name + ".json"), {})
        needed |= {f for f in render.recipe_fonts(r) if f.lower() not in known}
    if not needed:
        return {"added": [], "missing": []}
    dirs = [d for f in M.z_folders() for d in _font_dirs(os.path.join(settings.COVERS, f))] + shared_template_dirs()
    left, added = {n.lower() for n in needed}, []
    for d in dirs:
        if not left:
            break
        got, left = _fonts_from(d, left)
        added += got
    render.font_index(refresh=True)
    return {"added": added, "missing": sorted(n for n in needed if n.lower() in left),
            "shared_folder": bool(shared_template_dirs())}


SAMPLE = None


def _picture_sprite(recipe: dict, only: str) -> Response | None:
    """A picture layer's see-through sprite made straight from its file (scaled, mirrored, faded by its opacity), with no
    card drawn at all. Only for a plain 'normal' blend, where that is exactly what the card shows; anything else (a
    gradient, a blend mode) answers None and is worked out by drawing it, as element_sprite does."""
    if not only.startswith("ov") or not only[2:].isdigit():
        return None
    try:
        ov = (recipe.get("overlays") or [])[int(only[2:])]
    except IndexError:
        return None
    if not ov.get("image") or ov.get("blend", "normal") != "normal":
        return None
    path = render.find_file(ov["image"], render.ASSET_DIRS)
    if not path:
        return None
    w, h = int(recipe.get("width", 1280)), int(recipe.get("height", 720))
    top = Image.open(path).convert("RGBA")
    if ov.get("black_clear"):
        top = render.black_to_clear(top)
    sc = float(ov.get("scale", 1) or 1)
    if sc != 1:
        top = top.resize((max(1, round(top.width * sc)), max(1, round(top.height * sc))), Image.LANCZOS)
    if ov.get("flip"):
        top = top.transpose(Image.FLIP_LEFT_RIGHT)
    op = float(ov.get("opacity", 1.0))
    if op < 1:
        top.putalpha(top.getchannel("A").point(lambda v: round(v * op)))
    x, y = round(ov.get("x", 0)), round(ov.get("y", 0))
    ink = top.getchannel("A").point(lambda v: 255 if v > 2 else 0).getbbox()
    if not ink:
        return None
    box = (max(0, x + ink[0]), max(0, y + ink[1]), min(w, x + ink[2]), min(h, y + ink[3]))
    if box[0] >= box[2] or box[1] >= box[3]:
        return None
    buf = io.BytesIO()
    top.crop((box[0] - x, box[1] - y, box[2] - x, box[3] - y)).save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png", headers={"X-Box": json.dumps(list(box)), "Cache-Control": "no-store"})


def element_sprite(recipe: dict, only: str, ctx: dict) -> Response:
    """One element of a template (the title, a text, or a picture) on a see-through background, cut to its
    own edges, for dragging it around the editor. A plain picture comes straight from its file; the rest is drawn
    alone on black and on white: what differs between the two is see-through."""
    import numpy as np
    fast = _picture_sprite(recipe, only)
    if fast:
        return fast
    r = json.loads(json.dumps(recipe))
    r["image"], r["boost_contrast"] = {}, False
    for i, o in enumerate(r.get("overlays") or []):
        o["hidden"] = only != f"ov{i}"
    for i, t in enumerate(r.get("texts") or []):
        t["hidden"] = only != f"text{i}"
    if only != "title":
        r["title"] = None
    w, h = int(r.get("width", 1280)), int(r.get("height", 720))
    b = np.asarray(render.render(r, Image.new("RGB", (w, h), (0, 0, 0)), ctx)[0], float)
    wt = np.asarray(render.render(r, Image.new("RGB", (w, h), (255, 255, 255)), ctx)[0], float)
    alpha = np.clip(1 - (wt - b).mean(-1) / 255, 0, 1)
    rgb = np.clip(b / np.maximum(alpha, 1e-3)[..., None], 0, 255)
    rgba = Image.fromarray(np.dstack([rgb, alpha * 255]).round().astype("uint8"), "RGBA")
    box = rgba.getchannel("A").point(lambda v: 255 if v > 2 else 0).getbbox() or (0, 0, 1, 1)
    buf = io.BytesIO()
    rgba.crop(box).save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png", headers={"X-Box": json.dumps(list(box)), "Cache-Control": "no-store"})


def _picture_stamps(node) -> list:
    """When each picture file a recipe names was last changed, so a replaced file is never answered from the kept previews."""
    out: list = []
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "image" and isinstance(v, str):
                f = render.find_file(v, render.ASSET_DIRS)
                out.append(os.path.getmtime(f) if f else None)
            else:
                out += _picture_stamps(v)
    elif isinstance(node, list):
        for v in node:
            out += _picture_stamps(v)
    return out


# the last few template previews, by what was asked: pressing an element, letting go and pressing again asks the same
# thing twice, and the NAS is slow
_TPL_CACHE: dict = {}


_TPL_LOCK = threading.Lock()
_TPL_SLOT = threading.BoundedSemaphore(1)  # its own place: a season of card previews holds both of the shared two, and the editor must not wait behind them
_TPL_FLIGHT: dict = {}  # key -> {ev, res}: template previews being drawn right now


@router.post("/api/template-preview")
def api_template_preview(body: dict = Body(...)):
    """Render a template on a neutral sample image (for adjusting a template). Answers are kept for a few requests."""
    from . import main as M
    tm = previewgate.Timing(body, "template")
    key = None if body.get("still") else M._hash([json.dumps({k: v for k, v in body.items() if k not in ("stream", "gen")}, sort_keys=True), "tp1", (isinstance(body.get("sid"), int) and M.season_mode(body["sid"])), bool(isinstance(body.get("sid"), int) and M.cfg_letters(body["sid"])), os.path.getmtime(render.__file__), _picture_stamps(body.get("recipe")), [_dir_stamp(d, FONT_EXTS) for d in render.FONT_DIRS]])
    if key:
        with _TPL_LOCK:
            hit = _TPL_CACHE.get(key)
            if hit:
                _TPL_CACHE[key] = _TPL_CACHE.pop(key)  # most recent last
        if hit:
            return tm.stamp(Response(hit[0], media_type=hit[1], headers=hit[2]))
    flight, owner = None, True
    if key:  # the same picture is already being drawn (the show page's warm-up): wait for that one instead of drawing it a second time
        with _TPL_LOCK:
            flight = _TPL_FLIGHT.get(key)
            if flight is None:
                flight = _TPL_FLIGHT[key] = {"ev": threading.Event(), "res": None}
            else:
                owner = False
    if not owner:
        flight["ev"].wait(60)
        got = flight["res"]
        if got is not None:
            return tm.stamp(Response(got[0], media_type=got[1], headers=got[2]))
        owner = True  # that one failed or took too long: draw it here
    try:
        with tm.slot(_TPL_SLOT):  # one template preview at a time, apart from the card previews
            res = _template_preview(body)
    except BaseException:
        if key and flight is not None:
            with _TPL_LOCK:
                if _TPL_FLIGHT.get(key) is flight:
                    del _TPL_FLIGHT[key]
            flight["ev"].set()
        raise
    if key:
        with _TPL_LOCK:
            if _TPL_FLIGHT.get(key) is flight:
                del _TPL_FLIGHT[key]
        flight["res"] = (res.body, res.media_type, {k: v for k, v in res.headers.items() if k.lower().startswith("x-") or k.lower() == "cache-control"})
        flight["ev"].set()
    if key and "Font not found" not in (res.headers.get("X-Warnings") or ""):  # a stand-in drawn: a font uploaded a moment later must show
        with _TPL_LOCK:
            _TPL_CACHE[key] = (res.body, res.media_type, {k: v for k, v in res.headers.items() if k.lower().startswith("x-") or k.lower() == "cache-control"})
            while len(_TPL_CACHE) > 12:
                _TPL_CACHE.pop(next(iter(_TPL_CACHE)))
    return tm.stamp(res)


_TPL_WARM_QUIET = 1.5   # seconds the card previews must have been idle before the template warm-up draws (tests set 0)
_TPL_WARM_MAX = 90.0    # the longest it waits


def _wait_for_card_previews() -> None:
    """The show page's own card thumbnails are drawn first (Tristan: thumbnails first): this waits until no card preview is being drawn on request
    or in the background and none has been for `_TPL_WARM_QUIET` seconds, or `_TPL_WARM_MAX` seconds have passed."""
    if _TPL_WARM_QUIET <= 0:
        return
    from . import showroutes as SR
    quiet = waited = 0.0
    while waited < _TPL_WARM_MAX and quiet < _TPL_WARM_QUIET:
        time.sleep(0.25)
        waited += 0.25
        quiet = quiet + 0.25 if SR._cards_idle() else 0.0


@router.post("/api/template-warm")
def api_template_warm(body: dict = Body(...)):
    """Draws a template's editor preview ahead of time (the show page asks for this), so the template editor finds it already drawn: the first draw
    of a template reads its fonts and pictures, which is slow on a NAS. Asks exactly what the editor asks (the same recipe, sample title and show) so
    the kept answer is the one it gets; the picture itself isn't sent. Nothing is changed or saved."""
    from . import main as M
    name, sid = body.get("name"), body.get("sid")
    if not isinstance(name, str):
        raise HTTPException(400, "A template name is needed")
    try:
        recipe = M.load_recipe(name)
    except Exception:
        return {"ok": False}
    recipe["overlays"] = recipe.get("overlays") or []  # as the editor does when it opens
    ask = {"recipe": recipe, "title": "Sample Episode|Title Second Line"}
    if isinstance(sid, int) and not isinstance(sid, bool):
        ask["sid"] = sid
    _wait_for_card_previews()
    res = api_template_preview(ask)
    return {"ok": True, "status": res.status_code}


def _template_preview(body: dict) -> Response:
    return _template_preview_warn(body)[0]


def _template_preview_warn(body: dict) -> tuple[Response, list]:
    """The picture and the whole warning list (the X-Warnings header is cut at 2000 characters)."""
    from . import main as M
    global SAMPLE
    recipe = body["recipe"]
    too_big = templatezip.size_problem(recipe)  # the editor, the list pictures and the warm-up all draw through here: no canvas beyond the caps
    if too_big:
        raise HTTPException(400, too_big)
    w, h = int(recipe.get("width", 1280)), int(recipe.get("height", 720))
    if SAMPLE is None or SAMPLE.size != (w, h):
        SAMPLE = Image.new("RGB", (w, h), (72, 72, 76))  # a flat neutral grey, so the template is what you see
    still, base_key = SAMPLE, "sample-grey"
    if body.get("still"):
        try:
            still = Image.open(body["still"])
            st = os.stat(body["still"])
            base_key = f"still|{body['still']}|{st.st_mtime_ns}|{st.st_size}"
        except OSError:
            pass
    boxes: list = []
    ctx = render.context("Show", 1, 3, body.get("title") or "Sample Episode Title")
    mode = M.season_mode(body["sid"], fetch=True) if isinstance(body.get("sid"), int) else False
    if mode:
        ctx["series"] = mode  # opened from a show whose seasons are called "Series" (his choice, or a UK show) or "Miniseries"
    if isinstance(body.get("sid"), int) and M.cfg_letters(body["sid"]):
        ctx["season"] = M.season_letter(1)
    if body.get("only"):
        return element_sprite(recipe, body["only"], ctx), []
    img, warn = render.render(recipe, still, ctx, None, boxes, base_key=base_key + "|" + json.dumps(_picture_stamps(recipe)))
    w = body.get("w")  # a smaller picture while a slider or an element is being dragged (same shape; never larger, never under 320 wide)
    if isinstance(w, int) and not isinstance(w, bool) and 320 <= w < img.width:
        img = img.resize((w, round(img.height * w / img.width)), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    return Response(buf.getvalue(), media_type="image/jpeg",
                    headers={"X-Warnings": json.dumps(warn)[:2000], "X-Boxes": json.dumps(boxes), "Cache-Control": "no-store"}), warn


# A small picture of each card template and poster template for the Templates list, kept in imgcache/tplthumbs/ (disposable).
THUMB_W = 640  # width of a card template's gallery picture: twice the 320 it was, so text stays sharp on a 4K screen at 150%
_THUMB_SEM: asyncio.Semaphore | None = None


_THUMB_LOOP = None


def thumb_sem() -> asyncio.Semaphore:
    """Two template pictures drawn at a time; the rest wait here, not in the server's thread pool (like fetch_remote)."""
    global _THUMB_SEM, _THUMB_LOOP
    if _THUMB_LOOP is not asyncio.get_running_loop():
        _THUMB_LOOP = asyncio.get_running_loop()
        _THUMB_SEM = asyncio.Semaphore(2)
    return _THUMB_SEM


def font_stamps() -> list:
    return [_dir_stamp(d, FONT_EXTS) for d in render.FONT_DIRS]


def thumb_file(kind: str, name: str, key: str) -> str:
    """imgcache/tplthumbs/<kind>/<first 12 of sha1(name)>-<key>.jpg"""
    from . import main as M
    return M.imgcache("tplthumbs", kind, f"{hashlib.sha1(name.encode()).hexdigest()[:12]}-{key}.jpg")


def thumb_store(kind: str, name: str, key: str, data: bytes) -> None:
    """Keeps the picture and removes this template's older pictures (the same name, another key): only files not newer than
    the one just written, and a file that can't be removed is left. The caller answers with `data`, never by re-opening the file."""
    from . import main as M
    out = thumb_file(kind, name, key)
    M.write_whole(out, data)
    folder, mine = os.path.dirname(out), os.path.basename(out)
    prefix = mine.split("-")[0] + "-"
    with contextlib.suppress(OSError):
        born = os.stat(out).st_mtime_ns
        for f in os.listdir(folder):
            if f.startswith(prefix) and f.endswith(".jpg") and f != mine:
                with contextlib.suppress(OSError):
                    if os.stat(os.path.join(folder, f)).st_mtime_ns <= born:
                        os.remove(os.path.join(folder, f))


def thumb_forget(kind: str, name: str) -> None:
    """A template was renamed or deleted: its old name's pictures go (imgcache is disposable). Errors are ignored."""
    from . import main as M
    with contextlib.suppress(Exception):
        folder = M.imgcache("tplthumbs", kind, "x")
        folder = os.path.dirname(folder)
        prefix = hashlib.sha1(name.encode()).hexdigest()[:12] + "-"
        for f in os.listdir(folder):
            if f.startswith(prefix) and f.endswith(".jpg"):
                with contextlib.suppress(OSError):
                    os.remove(os.path.join(folder, f))


def thumb_context() -> dict:
    """What every card template's picture key shares: worked out once per call, not once per template."""
    from . import main as M
    return {"rdir": M.recipe_dir(), "fonts": font_stamps(),
            "code": [M._mtime(render.__file__)]}


def card_thumb_key(name: str, ctx: dict | None = None):
    """(key, recipe) for a card template: what its picture is drawn from. Raises HTTPException 404 for a missing template;
    the recipe is None when its file isn't readable JSON. `ctx` (thumb_context()) is given when many keys are worked out."""
    from . import main as M
    ctx = ctx or thumb_context()
    p = os.path.join(ctx["rdir"], M.safe(name) + ".json")
    try:
        with open(p, "rb") as f:
            raw = f.read()
    except (OSError, ValueError):  # ValueError: a null byte in the name
        raise HTTPException(404, "No such template")
    try:
        recipe = json.loads(raw)
    except ValueError:
        recipe = None
    stamps = _picture_stamps(recipe) if recipe is not None else []
    # "tt1": main.py's _template_preview (what is drawn, and how it is sized) is not in this key: bump "tt3" if it changes (tt3: pictures drawn 640 px wide, was 320, so card text is sharp on a big screen)
    parts = [hashlib.sha1(raw).hexdigest(), "tt3", *ctx["code"], stamps, ctx["fonts"]]
    stamp = plugins.card_stamp(recipe) if recipe is not None else ""
    if stamp:  # a template a plugin draws: its picture changes with the plugin; every other template's key is as it always was
        parts.append("plugin:" + stamp)
    down = plugins.down_stamp()
    if down:  # a plugin that draws card layouts is installed but not running: the picture is drawn again, plain
        parts.append("plugin-" + down)
    return M._hash(parts), recipe


@router.get("/api/recipes/{name}/thumb.jpg")
async def api_recipe_thumb(name: str, v: str = ""):
    """The saved card template drawn on the sample picture, 640 px wide. Kept for good only when ?v is the current key."""
    from . import main as M
    key, recipe = await asyncio.to_thread(card_thumb_key, name)
    cache = M.THUMB_CACHE if v == key else "no-cache"
    out = thumb_file("cards", M.safe(name), key)
    if os.path.exists(out):
        return FileResponse(out, media_type="image/jpeg", headers={"Cache-Control": cache})
    if not isinstance(recipe, dict):
        return Response(status_code=404, headers={"Cache-Control": "no-store"})
    async with thumb_sem():
        if os.path.exists(out):  # made while this one waited
            return FileResponse(out, media_type="image/jpeg", headers={"Cache-Control": cache})

        def draw():
            with M._RENDERS:  # the same two-at-a-time limit as the card previews
                return _template_preview_warn({"recipe": recipe, "w": THUMB_W})
        try:
            res, warn = await asyncio.to_thread(draw)
        except Exception as e:  # broken JSON values, a missing picture...: no picture, the page keeps its placeholder
            print(f"template picture for {name!r} failed: {e!r}", flush=True)
            return Response(status_code=404, headers={"Cache-Control": "no-store"})
        if any("Font not found" in str(x) for x in warn):  # a stand-in font drawn: a font uploaded later must show
            return Response(res.body, media_type="image/jpeg", headers={"Cache-Control": "no-store"})
        await asyncio.to_thread(thumb_store, "cards", M.safe(name), key, res.body)  # inside the wait: the next one finds the file
        return Response(res.body, media_type="image/jpeg", headers={"Cache-Control": cache})


@router.get("/api/templates/thumbkeys")
async def api_template_thumbkeys():
    """The current picture key of every template, so the list asks for a picture's address that never goes stale."""
    def work():
        cards = {}
        ctx = thumb_context()  # fonts, code times and folder once for all
        for f in os.listdir(ctx["rdir"]):
            if f.endswith(".json"):
                n = f[:-5]
                try:
                    key, recipe = card_thumb_key(n, ctx)
                except HTTPException:
                    continue
                if isinstance(recipe, dict):
                    cards[n] = key
        return {"cards": cards, "posters": postertemplates.thumb_keys()}
    return await asyncio.to_thread(work)


@router.get("/api/templates/plugins")
async def api_template_plugins():
    """The templates that need a plugin: {"cards": {name: plugin}, "posters": {name: plugin}}, plugin = {"id", "name", "state": "on" | "off" |
    "missing", and for a card template "layers", "font_check"}. A plain template is not listed. The Design lists and both template editors show
    "Uses the <name> plugin" (or, when it is off or missing, a warning) from this."""
    return await asyncio.to_thread(plugins.template_plugins)


# A small picture of "Sample Episode Title" drawn in an uploaded font, kept in imgcache/fontprev/ (disposable). It is a picture, not
# the font file: the paid fonts are never sent to the page.
FONTPREV_VER = "fp2"  # bump if the drawing below changes


FONTPREV_TEXT = "Sample Episode Title"  # when no show's template uses the font


def font_preview_path(ref: str) -> str | None:
    """The font file a preview is for: only a font file inside the fonts folders, else None."""
    try:
        return templatestore.font_file_in((ref or "").strip(), render.resolve_font, render.FONT_DIRS)
    except (OSError, ValueError):  # ValueError: a null byte in the name
        return None


_UNLOOKALIKE = {ord(v): k for k, v in {":": "\u2236", "?": "\uff1f", "*": "\uff0a", '"': "\u201d", "<": "\u2039", ">": "\u203a",
                                       "|": "\u2223", "/": "\u2215", "\\": "\u29f5"}.items()}  # safe()'s table, backwards


@functools.lru_cache(maxsize=4096)
def _font_has_glyphs(path: str, size: int, mtime_ns: int, text: str) -> bool:
    """Whether the font file has a glyph for every visible character of text (Pillow doesn't fall back to another font: a missing
    one is drawn as an empty box). A font that can't be read as a font answers True, so its own failure shows as before."""
    try:
        from fontTools.ttLib import TTFont
        with TTFont(path, fontNumber=0, lazy=True) as tt:
            cmap = tt.getBestCmap() or {}
    except Exception:
        return True
    return all(ch.isspace() or ord(ch) in cmap for ch in text)


def font_preview_text(first: dict, path: str) -> str:
    """The words a font is drawn with: the name of the template it was first used in (see _first_sync), else the sample.
    A template name is stored with look-alike characters for ':' '?' and so on (safe()); they are turned back into the real
    ones, and if the font lacks a glyph for any character of the name the sample words are used instead of boxes."""
    name = (first.get(os.path.basename(path)) or "").translate(_UNLOOKALIKE).strip()
    if not name:
        return FONTPREV_TEXT
    try:
        st = os.stat(path)
    except OSError:
        return name
    return name if _font_has_glyphs(path, st.st_size, st.st_mtime_ns, name) else FONTPREV_TEXT


def font_preview_key(path: str, text: str = FONTPREV_TEXT):
    """Changes with the font file (its size and modified time), the words and the drawing code; None when it can't be read."""
    from . import main as M
    try:
        st = os.stat(path)
    except OSError:
        return None
    return M._hash([os.path.realpath(path), st.st_size, st.st_mtime_ns, M._mtime(render.__file__), FONTPREV_VER, text])


def font_preview_keys(first: dict | None = None) -> dict:
    """file name -> key for every font file, for the Fonts page (uploaded fonts win over a built-in one of the same name).
    `first` is the {font file: template} the words come from (read once by the caller)."""
    first = first or {}
    out = {}
    for d in reversed(render.FONT_DIRS):
        if os.path.isdir(d):
            for f in os.listdir(d):
                if f.lower().endswith(FONT_EXTS):
                    p = os.path.join(d, f)
                    k = font_preview_key(p, font_preview_text(first, p))
                    if k:
                        out[f] = k
    return out


def font_preview_file(path: str, key: str) -> str:
    from . import main as M
    return M.imgcache("fontprev", f"{hashlib.sha1(path.encode()).hexdigest()[:12]}-{key}.png")


def draw_font_preview(path: str, text: str = FONTPREV_TEXT) -> bytes:
    """640 x 72 transparent PNG: the words in the font, white, left aligned, made smaller until they fit (down to 14); words still
    too wide then are cut short with an ellipsis, a letter at a time. Raises when the file can't be read as a font."""
    W, H, pad = 640, 72, 12
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    size = 44
    base = ImageFont.truetype(path, size, layout_engine=render.LAYOUT)  # read once; each smaller try is a variant of it
    font = base

    def measure(t):
        nonlocal font
        try:
            return font.getbbox(t)
        except OSError:  # some hinting code fails: the same font without it
            font = render.unhinted(font)
            return font.getbbox(t)

    while True:
        font = base if size == 44 else base.font_variant(size=size)
        box = measure(text)
        if (box[2] - box[0] <= W - 2 * pad and box[3] - box[1] <= H - 8) or size <= 14:
            break
        size -= 2
    if box[2] - box[0] > W - 2 * pad:
        cut = text.rstrip()
        while len(cut) > 1 and box[2] - box[0] > W - 2 * pad:
            cut = cut[:-1].rstrip()
            text = cut + "\u2026"
            box = measure(text)
    ImageDraw.Draw(img).text((pad - box[0], (H - (box[3] - box[1])) / 2 - box[1]), text, font=font, fill=(255, 255, 255, 255))
    if not img.getchannel("A").getbbox():  # nothing was drawn (a font with no Latin letters): the same as a failed draw
        raise ValueError("the font drew nothing")
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def font_preview_forget(path: str) -> None:
    """A font was deleted or renamed: its old pictures go from imgcache/fontprev (disposable). Errors are ignored."""
    with contextlib.suppress(Exception):
        out = font_preview_file(path, "x")
        folder, prefix = os.path.dirname(out), os.path.basename(out).split("-")[0] + "-"
        for f in os.listdir(folder):
            if f.startswith(prefix) and f.endswith(".png"):
                with contextlib.suppress(OSError):
                    os.remove(os.path.join(folder, f))


@router.get("/api/fonts/preview.png")
async def api_font_preview(font: str = "", v: str = ""):
    """The sample title in one font. Kept for good only when ?v is the current key; 404 (not kept) when the file can't be drawn."""
    from . import main as M
    path = await asyncio.to_thread(font_preview_path, font)
    text = font_preview_text(await asyncio.to_thread(M._fonts_first), path) if path else FONTPREV_TEXT
    key = await asyncio.to_thread(font_preview_key, path, text) if path else None
    if not key:
        return Response(status_code=404, headers={"Cache-Control": "no-store"})
    cache = M.THUMB_CACHE if v == key else "no-cache"
    out = font_preview_file(path, key)
    if os.path.exists(out):
        return FileResponse(out, media_type="image/png", headers={"Cache-Control": cache})
    async with thumb_sem():
        if os.path.exists(out):  # made while this one waited
            return FileResponse(out, media_type="image/png", headers={"Cache-Control": cache})
        try:
            data = await asyncio.to_thread(draw_font_preview, path, text)
        except Exception as e:  # not a readable font: the page shows the name as text
            print(f"font preview for {font!r} failed: {e!r}", flush=True)
            return Response(status_code=404, headers={"Cache-Control": "no-store"})

        def keep():
            M.write_whole(out, data)
            prefix = os.path.basename(out).split("-")[0] + "-"
            with contextlib.suppress(OSError):
                born = os.stat(out).st_mtime_ns
                for f in os.listdir(os.path.dirname(out)):
                    if f.startswith(prefix) and f.endswith(".png") and f != os.path.basename(out):
                        with contextlib.suppress(OSError):
                            if os.stat(os.path.join(os.path.dirname(out), f)).st_mtime_ns <= born:
                                os.remove(os.path.join(os.path.dirname(out), f))
        await asyncio.to_thread(keep)
        return Response(data, media_type="image/png", headers={"Cache-Control": cache})


_USAGE: dict = {"sig": None, "value": None}  # the last /api/templates/usage answer and the folder listings it was made from
_USAGE_LOCK = threading.Lock()


@router.get("/api/templates/usage")
async def api_template_usage():
    """How many shows use each card template and how many posters use each poster template, in one pass over the saved files.
    Cards (DATA_DIR/shows/*.json, no Sonarr needed): a show counts once for a template when it is the show's template (empty
    = Default), a season's template or any episode's own template. The show's offer list (cfg["templates"]) is not counted. Names are compared
    through safe() on both sides. Posters: posters/*.json, design["template"] compared through safe_name(). A file that
    can't be read is skipped."""
    from . import main as M
    def work():
        # kept until a show, poster, card template or poster template file changes (the folders' listings with modified times and
        # sizes are the check, as for /api/fonts): reading every show file again for each call is slow on the NAS
        sig = (_dir_stamp(os.path.join(settings.DATA, "shows"), (".json",)), _dir_stamp(os.path.join(settings.DATA, "posters"), (".json",)),
               _dir_stamp(M.recipe_dir(), (".json",)), _dir_stamp(postertemplates.tdir(), (".json",)))
        with _USAGE_LOCK:
            if _USAGE["sig"] == sig:
                return copy.deepcopy(_USAGE["value"])
        used: dict = {}
        for f in glob.glob(os.path.join(settings.DATA, "shows", "*.json")):
            try:
                with open(f, encoding="utf-8") as fh:  # not read_json: a file that can't be read is skipped, not counted as Default
                    cfg = json.load(fh)
                names = {M.safe(cfg.get("recipe") or "Default")}
                if isinstance(cfg.get("season_templates"), dict):
                    names.update(M.safe(t) for t in cfg["season_templates"].values() if isinstance(t, str) and t)
                for e in (cfg.get("episodes") or {}).values():
                    if isinstance(e, dict) and e.get("recipe"):
                        names.add(M.safe(e["recipe"]))
            except Exception:
                continue
            for n in names:
                used[n] = used.get(n, 0) + 1
        cards = {f[:-5]: used.get(M.safe(f[:-5]), 0) for f in os.listdir(M.recipe_dir()) if f.endswith(".json")}
        value = {"cards": cards, "posters": postertemplates.usage()}
        with _USAGE_LOCK:
            _USAGE["sig"], _USAGE["value"] = sig, copy.deepcopy(value)
        return value
    return await asyncio.to_thread(work)


@router.get("/api/thumb")
def api_thumb(path: str, w: int = 400, alpha: bool = False):
    """A small copy of a picture (JPEG; with alpha=true a PNG that keeps its see-through areas)."""
    from . import main as M
    real = os.path.realpath(path)
    allowed = [os.path.realpath(x) for x in (settings.DATA, settings.COVERS, settings.TV)]
    if not any(real.startswith(a + os.sep) for a in allowed) or not os.path.isfile(real):
        raise HTTPException(404)
    st = os.stat(real)
    key = sources.hashlib.sha1(f"{real}|{st.st_mtime}|{w}|{alpha}".encode()).hexdigest()[:20]
    out = M.imgcache("thumbs", key + (".png" if alpha else ".jpg"))
    if not os.path.exists(out):
        with Image.open(real) as im:
            im = im.convert("RGBA" if alpha else "RGB")
            im.thumbnail((w, w * 2))
            im.save(out, "PNG" if alpha else "JPEG", **({} if alpha else {"quality": 85}))
    return FileResponse(out, headers={"Cache-Control": "public, max-age=31536000, immutable"})


@router.delete("/api/fonts/{name}")
def api_font_delete(name: str):
    p = os.path.join(render.FONT_DIRS[0], os.path.basename(name))
    if os.path.exists(p):
        os.remove(p)
    font_preview_forget(p)
    _forget_font_title(os.path.basename(name))
    _first_move(os.path.basename(name), None)
    render._font.cache_clear()
    render.font_index(refresh=True)
    return {"ok": True}


FONT_EXTS = (".ttf", ".otf", ".ttc")


def _font_own_names(path: str) -> set:
    """Lower-case PostScript and full names of a font file (a reference by one of these keeps working after a rename)."""
    out = set()
    try:
        from fontTools.ttLib import TTCollection, TTFont
        fonts = TTCollection(path).fonts if path.lower().endswith(".ttc") else [TTFont(path, lazy=True)]
        for tt in fonts:
            for rec in tt["name"].names:
                if rec.nameID in (4, 6):
                    out.add(rec.toUnicode().strip().lower())
    except Exception as ex:  # an unreadable font simply has no PostScript or full names
        activitylog.add_once("errors", f"Font names not read from {os.path.basename(path)}: {ex.__class__.__name__}", "warn")
    return out


def _font_refs(node):
    """Every dict in a recipe, poster template or saved poster design that holds a text style's "font"."""
    if isinstance(node, dict):
        if isinstance(node.get("font"), str):
            yield node
        for v in node.values():
            yield from _font_refs(v)
    elif isinstance(node, list):
        for v in node:
            yield from _font_refs(v)


def _rewrite_font_refs(obj, old_path: str, own: set, new_file: str, new_stem: str) -> int:
    n = 0
    for d in _font_refs(obj):
        ref = d["font"]
        if not ref or render.resolve_font(ref) != old_path:
            continue
        low = ref.lower()
        if low in own or low.replace(" ", "-") in own or render.squash(ref) in {render.squash(x) for x in own}:
            continue  # still found by the font's own name
        d["font"] = new_file if ref.lower().endswith(FONT_EXTS) else new_stem
        n += 1
    return n


@router.post("/api/fonts/{name}/rename")
def api_font_rename(name: str, body: dict = Body(...)):
    from . import main as M
    base = os.path.basename(name)
    d = render.FONT_DIRS[0]
    old_path = os.path.join(d, base)
    if os.path.exists(os.path.join(render.FONT_DIRS[1], base)):
        raise HTTPException(400, "A built-in font can't be renamed.")
    if not os.path.isfile(old_path):
        raise HTTPException(404, "That font isn't there.")
    title = None  # None: leave the title alone
    if body.get("title") is not None:
        title = str(body["title"]).strip()
        if "\x00" in title or "\n" in title or "\r" in title or len(title) > FONT_TITLE_MAX:
            raise HTTPException(400, f"The title can be up to {FONT_TITLE_MAX} characters on one line.")
        if title == render.font_display_name(old_path):
            title = ""  # the font's own title: nothing to remember
    ext = os.path.splitext(base)[1]
    if body.get("name") is None:
        new = os.path.splitext(base)[0]
    else:
        new = str(body.get("name") or "").strip()
    if not new:
        raise HTTPException(400, "Give the font a name.")
    if new.lower().endswith(FONT_EXTS + (".zip",)):
        new = os.path.splitext(new)[0]
    new = M.safe(new).replace("/", "").replace("\\", "").strip().strip(".")
    if not new:
        raise HTTPException(400, "Give the font a name.")
    new_file = new + ext
    if new_file == base:
        if title is not None:
            with _TITLES_LOCK:
                t = _font_titles()
                want = dict(t)
                if title:
                    want[base] = title
                else:
                    want.pop(base, None)
                if want != t:
                    M.write_json(_titles_path(), want)
        return {"ok": True, "name": base, "updated": 0}
    if "\x00" in new or len(new_file.encode("utf-8")) > 255:
        raise HTTPException(400, "That name is too long or has characters a file name can't hold.")
    for folder in render.FONT_DIRS:
        if os.path.isdir(folder):
            for f in os.listdir(folder):
                if f.lower().endswith(FONT_EXTS) and os.path.splitext(f)[0].lower() == new.lower() \
                        and not (folder == d and f == base):
                    raise HTTPException(409, f"A font called '{new}' already exists")
    other = render.font_index().get(new.lower())  # another font's PostScript or full name: references would start drawing it
    if other and other != old_path:
        raise HTTPException(409, f"A font called '{new}' already exists")
    own = _font_own_names(old_path)
    # what to write, worked out before anything changes (a reference is found through the old file)
    plan = []  # (path, writer, object, original bytes)
    tpl_changed = []
    for f in sorted(glob.glob(os.path.join(M.recipe_dir(), "*.json"))):
        r = M.read_json(f, None)
        if isinstance(r, dict) and _rewrite_font_refs([r.get("title") or {}, r.get("texts") or []], old_path, own, new_file, new):
            plan.append((f, "recipe", r))
    for tname in templatestore.names(postertemplates.POSTER):
        t = templatestore.read(postertemplates.POSTER, tname)
        if _rewrite_font_refs(postertemplates.template_fonts(t), old_path, own, new_file, new):
            plan.append((templatestore.path(postertemplates.POSTER, tname), "template", t))
            tpl_changed.append(tname)
    pdir = os.path.dirname(M.dpath("posters", "x.json"))
    for f in sorted(os.listdir(pdir)) if os.path.isdir(pdir) else []:
        if not f.endswith(".json"):
            continue
        saved = M.read_json(os.path.join(pdir, f), None)
        des = saved.get("design") if isinstance(saved, dict) else None
        if isinstance(des, dict) and _rewrite_font_refs([des.get("logo") or {}, des.get("label") or {}, des.get("texts") or []], old_path, own, new_file, new):
            plan.append((os.path.join(pdir, f), "poster", saved))
    sdir = os.path.dirname(M.dpath("shows", "x.json"))  # shows' title fonts (file names): they would stop finding the font
    for f in sorted(os.listdir(sdir)) if os.path.isdir(sdir) else []:
        if f.endswith(".json"):
            cfg = M.read_json(os.path.join(sdir, f), None)
            hit = False
            for holder, key in _show_font_refs(cfg):
                if holder[key].lower() == base.lower() or render.resolve_font(holder[key]) == old_path:
                    holder[key] = new_file
                    hit = True
            if hit:
                plan.append((os.path.join(sdir, f), "show", cfg))
    with M._FIRST_LOCK:  # the font list can't be read half way (file renamed, its template entry not yet moved)
        new_path = os.path.join(d, new_file)
        os.rename(old_path, new_path)
        font_preview_forget(old_path)
        done = []
        titles_orig = None  # the titles file as it was, if it was changed
        try:
            for path, kind, obj in plan:
                with open(path, "rb") as fh:
                    orig = fh.read()
                st = os.stat(path)
                done.append((path, orig, st))
                if kind == "template":
                    with open(path + ".part", "w", encoding="utf-8") as fh:
                        json.dump(obj, fh, indent=postertemplates.POSTER.indent, ensure_ascii=postertemplates.POSTER.ensure_ascii)
                    os.replace(path + ".part", path)
                else:
                    M.write_json(path, obj)
                if kind == "recipe":  # design_key uses the template's modified time: keep it, so saved cards don't show Changed
                    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
            with _TITLES_LOCK:  # last: the title follows the file to its new name
                t = _font_titles()
                want = dict(t)
                keep = t.get(base) if title is None else title
                want.pop(base, None)
                want.pop(new_file, None)
                if keep:
                    want[new_file] = keep
                if want != t:
                    tp = _titles_path()
                    try:
                        with open(tp, "rb") as fh:
                            titles_orig = fh.read()
                    except OSError:
                        titles_orig = b""
                    titles_orig = (titles_orig, True)
                    M.write_json(tp, want)
        except Exception as ex:
            if titles_orig:
                with contextlib.suppress(OSError):
                    if titles_orig[0]:
                        with open(_titles_path(), "wb") as fh:
                            fh.write(titles_orig[0])
                    else:
                        os.remove(_titles_path())
            for path, orig, st in done:
                with contextlib.suppress(OSError):
                    with open(path, "wb") as fh:
                        fh.write(orig)
                    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
            with contextlib.suppress(OSError):
                os.rename(new_path, old_path)
            raise HTTPException(500, f"Couldn't rename the font: {ex}")
        updated = len(plan)
        _first_move(base, new_file)  # the show its pictures use follows the font to its new name
        render._font.cache_clear()
        render._optical_profile.cache_clear()
        render.optical_kern.cache_clear()
        render._UNHINTED.clear()
        render.font_index(refresh=True)
    for tname in tpl_changed:  # now the new name resolves, so the "missing fonts" note is right
        t = templatestore.read(postertemplates.POSTER, tname)
        if "missing_fonts" in t:
            t["missing_fonts"] = postertemplates.missing_now(t)
            templatestore.write(postertemplates.POSTER, tname, t)
    return {"ok": True, "name": new_file, "updated": updated}


@router.post("/api/fonts")
async def api_font_upload(file: UploadFile = File(...)):
    """A font file, or a .zip of them (as DaFont and 1001 Fonts download): every font in it is added.
    Answers the names added (the file names without .ttf / .otf / .ttc)."""
    d = render.FONT_DIRS[0]
    os.makedirs(d, exist_ok=True)
    data, name = await file.read(), os.path.basename(file.filename or "")
    files = []
    if name.lower().endswith(".zip"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for m in z.infolist():
                    base = os.path.basename(m.filename.replace("\\", "/"))
                    if not m.is_dir() and base.lower().endswith(FONT_EXTS) and not base.startswith((".", "._")) and "__MACOSX" not in m.filename:
                        files.append((base, z.read(m)))
        except zipfile.BadZipFile:
            raise HTTPException(400, f"{name} isn't a zip that can be opened.")
        if not files:
            raise HTTPException(400, f"No font (.ttf, .otf or .ttc) in {name}.")
    elif name.lower().endswith(FONT_EXTS):
        files.append((name, data))
    else:
        raise HTTPException(400, f"{name or 'That file'} isn't a font (.ttf, .otf or .ttc) or a .zip of fonts.")
    for base, content in files:
        if os.path.exists(os.path.join(d, base)):
            _forget_font_title(base)  # a new file under this name: the old title no longer fits it
        with open(os.path.join(d, base), "wb") as f:
            f.write(content)
    render._font.cache_clear()
    render.font_index(refresh=True)
    return {"ok": True, "added": [os.path.splitext(b)[0] for b, _ in files]}
