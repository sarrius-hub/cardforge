"""Posters: show, season, movie and collection posters (1000 x 1500), drawn with Pillow like the cards.

A poster is a "design" (art + framing, a title logo or text, a gradient, a label), kept in DATA_DIR/posters/<key>.json
while you work on it. Saving writes it as a JPEG at quality 95, named the way Plex reads local artwork:
  show       Z \\<show>\\Posters\\poster.jpg, and Y \\<show>\\poster.jpg (the TV Shows folder, where Plex reads it)
  season     Z \\<show>\\Posters\\Season01.jpg (specials: season-specials-poster.jpg), and the same name in the
             season's own TV Shows folder (where its episodes are), as Plex's "Local Media Assets – TV Shows" names them
  movie      Movies backup\\<letter>\\<Title (Year)>\\poster.jpg   (letter: "The"/"A"/"An" skipped, digits under 0-9)
  collection Collections backup\\<letter>\\<Collection name>\\poster.jpg
Keys: tv-<sonarr id>, tv-<sonarr id>-s<season>, movie-<tmdb id>, collection-<tmdb id>.
"""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import io
import json
import math
import os
import re
import threading
import time
import unicodedata
from collections import OrderedDict
from urllib.parse import quote

import httpx
import numpy as np
from fastapi import APIRouter, Body, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from PIL import Image, ImageFilter, ImageOps

from . import activitylog, mediaserver, naming, previewgate, render, settings, sources, webclient


class _Main:
    """main.py's helpers (Sonarr, show settings, folders), looked up when used: main.py imports this module."""
    def __getattr__(self, name):
        from . import main
        return getattr(main, name)


M = _Main()

router = APIRouter()
W, H = 1000, 1500
TMDB_IMG = "https://image.tmdb.org/t/p/"
_RENDERS = threading.BoundedSemaphore(2)  # the NAS is slow: two posters at a time, like the cards


# ================================================================ what a poster is for
def parse_key(key: str) -> dict:
    t = re.fullmatch(r"tpl-([A-Za-z0-9_-]+)", key or "")
    if t:  # a poster template, opened in the editor on a sample poster (Design → Poster templates)
        import base64
        try:
            name = base64.urlsafe_b64decode(t.group(1) + "=" * (-len(t.group(1)) % 4)).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            raise HTTPException(404, "Not a poster")
        return {"kind": "template", "name": name}
    m = re.fullmatch(r"tv-(\d+)(?:-s(\d+))?|(movie|collection)-(\d+)", key or "")
    if not m:
        raise HTTPException(404, "Not a poster")
    if m.group(1):
        return {"kind": "season" if m.group(2) is not None else "show", "sid": int(m.group(1)),
                "season": int(m.group(2)) if m.group(2) is not None else None}
    return {"kind": m.group(3), "tmdb": int(m.group(4))}


def _tmdb(path: str, **params) -> dict:
    try:
        return sources.tmdb_get(path, **params)
    except LookupError:
        raise HTTPException(404, "Not on TMDB")
    except ValueError as e:
        raise HTTPException(M.UPSTREAM, str(e))


_SUBJECTS: dict = {}


def subject(key: str) -> dict:
    """Title, year and TMDB id of what the poster is for (movies and collections: TMDB's answer kept 10 minutes)."""
    k = parse_key(key)
    hit = _SUBJECTS.get(key)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    out = _subject(k)
    if k["kind"] in ("movie", "collection"):
        _SUBJECTS[key] = (time.time(), out)
    return out


def _subject(k: dict) -> dict:
    if k["kind"] == "template":
        return {**k, "title": "Sample Show", "year": None, "label": "", "template": True}
    if k["kind"] in ("show", "season"):
        s = M.series(k["sid"])
        tid = M.tmdb_id(k["sid"], M.show_cfg(k["sid"]))
        sn = k["season"]
        series = M.season_mode(k["sid"], fetch=True)  # Show settings → Seasons are called "Series" (UK shows say Series unless he chose Season) or "Miniseries"
        label = "" if sn is None else render.season_name(sn, series)
        return {**k, "title": s["title"], "year": s.get("year"), "tmdb": tid, "label": label, "series": series,
                "seasons": [n for n in s["seasons"]]}
    movie = k["kind"] == "movie"
    try:
        j = _tmdb(f"/{'movie' if movie else 'collection'}/{k['tmdb']}")
    except HTTPException as ex:
        if ex.status_code != 404:
            raise
        # TMDB doesn't know it (a collection from a Radarr list, say): its name from Radarr, and no TMDB pictures
        mine = next((m for m in radarr("/movie" if movie else "/collection") if m.get("tmdbId") == k["tmdb"]), None)
        if not mine:
            raise
        return {**k, "title": mine.get("title") or "", "year": (mine.get("year") or None) if movie else None, "label": "", "not_on_tmdb": True}
    if movie:
        return {**k, "title": j.get("title") or "", "year": (j.get("release_date") or "")[:4] or None, "label": ""}
    return {**k, "title": j.get("name") or "", "year": None, "label": ""}


# ================================================================ the design
def label_text(sub: dict) -> str:
    """The text a new poster's label starts with: the season in words (SEASON FOUR, SERIES FOUR, SPECIALS), as poster
    templates write it; anything without a season number keeps the plain label."""
    from . import postertemplates as PT
    sn = sub.get("season")
    return PT.season_label(sn, sub.get("series") or False) if sub.get("kind") == "season" and sn is not None else (sub.get("label") or "").upper()


def default_design(sub: dict) -> dict:
    season = sub["kind"] == "season"
    return {
        "art": None,                      # {"path": file in DATA_DIR/stills, "source": "tmdb" | "upload" | "url"}
        "fit": {"mode": "fill", "zoom": 1.0, "x": 0.0, "y": 0.0},  # fill (crop), fit (bars), stretch
        "canvas": "#000000",              # behind the picture where it doesn't reach (Fit)
        "logo": {"style": "none", "image": None, "tint": None,
                 "text": sub["title"], "font": "Montserrat ExtraBold", "size": 150, "line": 92, "spacing": 0,
                 "color": "#FFFFFF", "upper": True,
                 "width": 80, "x": 50, "y": 76 if season else 80},  # width: most of the poster's width it takes, %; x, y: centre, %
        "shadow": {"on": False, "color": "#000000", "opacity": 85, "blur": 20, "distance": 3, "angle": 90},
        "glow": {"on": False, "color": "#000000", "size": 28, "intensity": 60},
        "gradient": {"on": True, "from": "bottom", "color": "#000000", "opacity": 70, "height": 50},
        "label": {"on": season, "text": label_text(sub), "font": "Montserrat SemiBold", "size": 38, "spacing": 10,
                  "color": "#FFFFFF", "y": 94, "shadow": True},
        "texts": [],                      # extra texts: [{text, font, size, spacing, color, upper, x, y, width, align, shadow, hidden}]
    }


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in (over or {}).items():
        out[k] = _merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out


def design_path(key: str) -> str:
    return M.dpath("posters", key + ".json")


def _named(d: dict) -> dict:
    """A poster saved before the core named the plugin of a complete design (its `fixed` has no _plugin, _name or _kind) gets them from its template's
    kind now, so the page knows which plugin draws it. Nothing else in the design changes, and a poster with no such design is returned as it is."""
    fx = d.get("fixed")
    if not (isinstance(fx, dict) and d.get("template")) or all(k in fx for k in ("_plugin", "_name", "_kind")):  # (_save is not asked for: FastAPI drops dict keys that start with "_sa", so the page never gets it)
        return d
    from . import postertemplates as PT
    try:
        tpl = PT.load_template(d["template"])
    except HTTPException:
        return d
    if not PT.plugins.is_plugin_kind(tpl.get("kind")):
        return d
    return {**d, "fixed": {**fx, **{k: v for k, v in PT.fixed_meta(tpl).items() if k not in fx}}}


def load(key: str, sub: dict | None = None) -> dict:
    sub = sub or subject(key)
    if sub["kind"] == "template":  # the template, shown on a sample poster
        from . import postertemplates as PT
        return {"design": PT.sample_design(sub["name"]), "saved_at": None, "saved_to": None, "saved_beside": None,
                "saved_mediux": None, "plex_at": None, "new": False}
    saved = M.read_json(design_path(key), {})
    return {"design": _named(_merge(default_design(sub), saved.get("design") or {})), "saved_at": saved.get("saved_at"),
            "saved_to": saved.get("saved_to"), "saved_beside": saved.get("saved_beside"), "saved_mediux": saved.get("saved_mediux"), "plex_at": saved.get("plex_at"), "new": not saved}


def store(key: str, **fields):
    cur = M.read_json(design_path(key), {})
    cur.update(fields)
    M.write_json(design_path(key), cur)


# ================================================================ drawing
def _open(path: str | None) -> Image.Image | None:
    if not path or not os.path.isfile(path):
        return None
    with Image.open(path) as im:
        return ImageOps.exif_transpose(im).convert("RGBA")


def place_art(canvas: Image.Image, art: Image.Image, fit: dict, bg: str):
    mode = fit.get("mode", "fill")
    if mode == "stretch":
        canvas.alpha_composite(art.resize((W, H), Image.LANCZOS))
    elif mode == "fit":  # the whole picture, with bars in the canvas colour
        s = min(W / art.width, H / art.height)
        im = art.resize((max(1, round(art.width * s)), max(1, round(art.height * s))), Image.LANCZOS)
        canvas.alpha_composite(im, ((W - im.width) // 2, (H - im.height) // 2))
    else:  # fill: cover the poster, then zoom and pan (render.cover, the same as the cards' framing)
        flat = Image.new("RGB", art.size, render.hex_rgb(bg))
        flat.paste(art, (0, 0), art)
        canvas.alpha_composite(render.cover(flat, W, H, fit).convert("RGBA"))


GRADIENT_FROM = {"bottom": 0.0, "left": 90.0, "top": 180.0, "right": 270.0}  # the edge it starts from, as an angle (0 = from the bottom up)


def gradient(canvas: Image.Image, g: dict):
    """A straight gradient from one edge (or an angle: 0 = from the bottom up, 90 = from the left) over `height` % of the poster's
    length that way. It starts at `color` with `opacity` and ends at `color_end` (default: the same colour) with `opacity_end`
    (default 0: it fades out)."""
    if not g.get("on"):
        return
    try:
        ang = float(g["angle"]) if g.get("angle") is not None else GRADIENT_FROM.get(g.get("from"), 0.0)
    except (TypeError, ValueError):
        ang = 0.0
    th = math.radians(ang)
    ux, uy = math.sin(th), -math.cos(th)  # the way it runs, into the poster (0°: straight up)
    corners = [x * ux + y * uy for x in (0, W) for y in (0, H)]
    lo, span = min(corners), max(corners) - min(corners)
    length = max(1.0, span * min(100, max(1, float(g.get("height", 50)))) / 100)
    op0 = min(100, max(0, float(g.get("opacity", 70)))) / 100
    op1 = min(100, max(0, float(g["opacity_end"]))) / 100 if g.get("opacity_end") is not None else 0.0
    c0 = np.array(render.hex_rgb(g.get("color", "#000000")), dtype=np.float32)
    c1 = np.array(render.hex_rgb(g["color_end"]), dtype=np.float32) if g.get("color_end") else c0
    # t is built from one row and one column of numbers (the same arithmetic as per pixel, so the same values); a gradient that runs
    # straight across or up and down is the same along the other way, so its colours are worked out on one line and repeated
    xs = np.arange(W, dtype=np.float32)[None, :]
    ys = np.arange(H, dtype=np.float32)[:, None]
    t = np.clip(((xs + .5) * ux + (ys + .5) * uy - lo) / length, 0, 1)
    same_down = bool((t == t[:1]).all())  # every row alike: it only changes across
    same_across = not same_down and bool((t == t[:, :1]).all())  # every column alike: it only changes up and down
    if same_down:
        t = t[:1]
    elif same_across:
        t = t[:, :1]
    alpha = (op0 + (op1 - op0) * t) * 255
    # as it always was drawn: the colour is scaled by its own strength before it's laid over the poster (so a light colour at a low
    # opacity looks darker than the colour chosen; a black gradient is not affected)
    rgb = (c0[None, None, :] + (c1 - c0)[None, None, :] * t[..., None]) * (alpha[..., None] / 255)
    px = np.dstack([rgb, alpha]).round().astype(np.uint8)
    if px.shape[:2] != (H, W):
        px = np.ascontiguousarray(np.broadcast_to(px, (H, W, 4)))
    layer = Image.fromarray(px, "RGBA")
    canvas.alpha_composite(layer)


def _effects(sh: dict, gl: dict) -> list[dict]:
    """Shadow and glow in the cards' text-effect form. Angle 90 puts the shadow straight below."""
    out = []
    if gl.get("on"):
        out.append({"color": gl.get("color", "#000000"), "opacity": min(1, float(gl.get("intensity", 60)) / 100),
                    "blur": float(gl.get("size", 28)) / 2, "spread": 0.15, "dx": 0, "dy": 0})
    if sh.get("on"):
        a, d = math.radians(float(sh.get("angle", 90))), float(sh.get("distance", 3))
        out.append({"color": sh.get("color", "#000000"), "opacity": min(1, float(sh.get("opacity", 85)) / 100),
                    "blur": float(sh.get("blur", 20)) / 2, "dx": math.cos(a) * d, "dy": math.sin(a) * d})
    return out


def _paint_effects(canvas: Image.Image, mask: Image.Image, effects: list[dict]):
    def run(rgb):
        for e in effects:
            if e.get("spread"):
                render.paint_glow(rgb, mask, e)
            else:
                render.paint(rgb, mask, e["color"], e["opacity"], e["dx"], e["dy"], e["blur"])
    if canvas.getchannel("A").getextrema()[1] == 0:
        # a see-through canvas (the title lifted off the poster while it's dragged): the effects paint onto flat RGB, which
        # would turn it opaque black. Paint on black and on white and work the transparency out from the difference
        on_black, on_white = Image.new("RGB", canvas.size, (0, 0, 0)), Image.new("RGB", canvas.size, (255, 255, 255))
        run(on_black); run(on_white)
        k, w = np.asarray(on_black).astype(np.float32), np.asarray(on_white).astype(np.float32)
        alpha = np.clip(1 - (w - k).mean(axis=2) / 255, 0, 1)
        colour = np.where(alpha[..., None] > 0, k / np.maximum(alpha[..., None], 1e-6), 0)
        canvas.paste(Image.fromarray(np.dstack([np.clip(colour, 0, 255), alpha * 255]).round().astype(np.uint8), "RGBA"))
        return
    rgb = canvas.convert("RGB")
    run(rgb)
    canvas.paste(rgb.convert("RGBA"))


def text_lines(canvas: Image.Image, lines: list[str], spec: dict, cx: float, cy: float, effects: list[dict], warn: list,
               max_w: float | None = None, align: str = "center") -> tuple | None:
    """Lines of text centred on (cx, cy); align "left" or "right" puts their left or right edge at cx instead: font, size (px), line (line spacing, % of size), spacing (letter spacing, px).
    With max_w, text wider than that is drawn smaller until it fits."""
    lines = [l for l in lines if l.strip()]
    if not lines:
        return None
    size = max(4.0, float(spec.get("size", 100)))
    font = render.get_font(spec.get("font", ""), size, [])
    if max_w:
        widest = max(render.line_width(l, font, float(spec.get("spacing", 0))) for l in lines)
        if widest > max_w:
            size = max(4.0, size * max_w / widest)
    font = render.get_font(spec.get("font", ""), size, warn)
    cap = -font.getbbox("H", anchor="ls")[1]  # height of a capital above the baseline
    step = size * float(spec.get("line", 92)) / 100
    top = cy - (cap + step * (len(lines) - 1)) / 2
    tspec = {"font": spec.get("font", ""), "size": size, "x": cx, "align": align if align in ("left", "right") else "center", "color": spec.get("color", "#FFFFFF"),
             "tracking": float(spec.get("spacing", 0)) / size * 1000, "shadows": effects, "_boost": False}
    baselines = [top + cap + i * step for i in range(len(lines))]
    boxes: list = []
    if canvas.getchannel("A").getextrema()[1] == 0:  # a see-through canvas (the element lifted off the poster while it's dragged)
        # text_block paints onto flat RGB, so draw it on black and on white and work out the transparency from the difference:
        # an exact see-through copy, with its shadow or glow
        on_black, on_white = Image.new("RGB", canvas.size, (0, 0, 0)), Image.new("RGB", canvas.size, (255, 255, 255))
        render.text_block(on_black, tspec, lines, baselines, 1, warn, boxes, "t")
        render.text_block(on_white, tspec, lines, baselines, 1, [], None, "t")
        k, w = np.asarray(on_black).astype(np.float32), np.asarray(on_white).astype(np.float32)
        alpha = np.clip(1 - (w - k).mean(axis=2) / 255, 0, 1)
        colour = np.where(alpha[..., None] > 0, k / np.maximum(alpha[..., None], 1e-6), 0)
        out = np.dstack([np.clip(colour, 0, 255), alpha * 255]).round().astype(np.uint8)
        canvas.paste(Image.fromarray(out, "RGBA"))
        return boxes[0]["bbox"] if boxes else None
    rgb = canvas.convert("RGB")
    render.text_block(rgb, tspec, lines, baselines, 1, warn, boxes, "t")
    canvas.paste(rgb.convert("RGBA"))
    return boxes[0]["bbox"] if boxes else None


LOGO_MARGIN = 0.06  # Left / Right logo alignment: the edge's distance from the side, as a share of the poster's width


def logo_image(canvas: Image.Image, lg: dict, effects: list[dict], warn: list) -> tuple | None:
    im = _open(lg.get("image"))
    if im is None:
        warn.append("The title logo picture is missing: pick one again.")
        return None
    bb = im.getchannel("A").getbbox()  # trim see-through edges, so the size and position fit what you see
    if bb:
        im = im.crop(bb)
    bw = W * float(lg.get("width", 72)) / 100
    s = min(bw / im.width, bw * 0.6 / im.height)  # a tall logo is held to 60% of its width in height
    im = im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.LANCZOS)
    if lg.get("tint"):  # one colour, keeping the logo's shape and see-through edges
        flat = Image.new("RGBA", im.size, render.hex_rgb(lg["tint"]) + (255,))
        flat.putalpha(im.getchannel("A"))
        im = flat
    x = round(W * float(lg.get("x", 50)) / 100 - im.width / 2)
    # aligned left or right: the logo's edge sits LOGO_MARGIN of the poster's width from that side (centre: centred),
    # whatever its width; dragging it or moving Across sets it free again (align None)
    align = lg.get("align")
    if align == "left":
        x = round(W * LOGO_MARGIN)
    elif align == "right":
        x = round(W * (1 - LOGO_MARGIN) - im.width)
    elif align == "centre":
        x = round((W - im.width) / 2)
    y = round(H * float(lg.get("y", 80)) / 100 - im.height / 2)
    if effects:
        mask = Image.new("L", (W, H), 0)
        mask.paste(im.getchannel("A"), (x, y))
        _paint_effects(canvas, mask, effects)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    layer.paste(im, (x, y))
    canvas.alpha_composite(layer)
    return (x, y, x + im.width, y + im.height)


BLENDS = ("normal", "multiply", "screen", "overlay", "hard_light")


def _opacity(o: dict) -> float:
    try:
        return max(0.0, min(1.0, float(o.get("opacity", 1))))
    except (TypeError, ValueError):
        return 1.0


def overlay(canvas: Image.Image, o: dict, warn: list):
    """One of a poster template's pictures, at its place (box: x, y, width, height in poster pixels)."""
    from .postertemplates import picture_ok
    path = o.get("image")
    if not picture_ok(path):
        warn.append("A picture from the poster template is missing: apply the template again.")
        return
    im = _open(path)
    x, y, w, h = (float(v) for v in o.get("box") or (0, 0, im.width, im.height))
    w, h = max(1, round(w)), max(1, round(h))
    if im.size != (w, h):
        im = im.resize((w, h), Image.LANCZOS)
    try:
        turn = float(o.get("angle") or 0) % 360
    except (TypeError, ValueError):
        turn = 0
    if turn:  # turned clockwise about the middle of its box; the box itself stays where it is
        im = im.rotate(-turn, resample=Image.BICUBIC, expand=True)
        x, y = x + w / 2 - im.width / 2, y + h / 2 - im.height / 2
    op = _opacity(o)
    if op < 1:
        im = im.copy()
        im.putalpha(im.getchannel("A").point(lambda v: round(v * op)))
    mode = o.get("blend") if o.get("blend") in BLENDS else "normal"
    x, y = round(x), round(y)
    if isinstance(o.get("shadow"), dict):  # a drop shadow of the picture's own shape, under it
        sh = _effects({"on": True, **o["shadow"]}, {})[0]
        m = Image.new("L", canvas.size, 0)
        m.paste(im.getchannel("A"), (x + round(sh["dx"]), y + round(sh["dy"])))
        if sh["blur"]:
            m = m.filter(ImageFilter.GaussianBlur(sh["blur"]))
        m = m.point(lambda v: round(v * sh["opacity"]))
        sl = Image.new("RGBA", canvas.size, render.hex_rgb(sh["color"]) + (0,))
        sl.putalpha(m)
        canvas.alpha_composite(sl)
    if mode == "normal":
        layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        layer.paste(im, (x, y))
        canvas.alpha_composite(layer)
        return
    # Multiply, Screen, Overlay, Hard light: the card editor's blend, only over the part of the poster the picture covers
    x0, y0, x1, y1 = max(0, x), max(0, y), min(canvas.width, x + im.width), min(canvas.height, y + im.height)
    if x0 >= x1 or y0 >= y1:
        return
    base = np.asarray(canvas.crop((x0, y0, x1, y1)).convert("RGB"), dtype=np.float32)
    top = np.asarray(im.crop((x0 - x, y0 - y, x1 - x, y1 - y)), dtype=np.float32)
    a = top[..., 3:4] / 255.0
    out = base * (1 - a) + render.blend(base, top[..., :3], mode) * a
    canvas.paste(Image.fromarray(np.clip(out + 0.5, 0, 255).astype("uint8"), "RGB"), (x0, y0))


def _small_shadow(sp: dict) -> list[dict]:
    """The drop shadow of a label or an extra text: its own settings (shadow_set), else the plain small one; none when it's off."""
    if not sp.get("shadow"):
        return []
    if isinstance(sp.get("shadow_set"), dict):
        return _effects({"on": True, **sp["shadow_set"]}, {})
    return [{"color": "#000000", "opacity": .8, "blur": 6, "dx": 0, "dy": 2}]


_ART_CACHE: "OrderedDict[tuple, Image.Image]" = OrderedDict()  # the art laid on the canvas, as the editor redraws with only text or colours changed
_ART_CACHE_LOCK = threading.Lock()
_ART_CACHE_MAX = 3


def _art_canvas(d: dict) -> Image.Image | None:
    """The canvas colour with the poster's picture placed on it (a copy the caller can draw on), or None when there is no picture
    to place. Decoding a big picture and fitting it to 1000×1500 is the slow part of a redraw, so the result is kept for the same
    file (name, modified time, size), framing and canvas colour."""
    path = (d.get("art") or {}).get("path")
    if not path or not os.path.isfile(path):
        return None
    try:
        st = os.stat(path)
        key = (path, st.st_mtime_ns, st.st_size, json.dumps(d.get("fit") or {}, sort_keys=True, default=str), d.get("canvas") or "#000000")
    except (OSError, TypeError, ValueError):
        key = None
    if key is not None:
        with _ART_CACHE_LOCK:
            hit = _ART_CACHE.get(key)
            if hit is not None:
                _ART_CACHE.move_to_end(key)
                return hit.copy()
    canvas = Image.new("RGBA", (W, H), render.hex_rgb(d.get("canvas") or "#000000") + (255,))
    art = _open(path)
    if art is None:
        return None
    place_art(canvas, art, d.get("fit") or {}, d.get("canvas") or "#000000")
    if key is not None:
        with _ART_CACHE_LOCK:
            _ART_CACHE[key] = canvas.copy()
            _ART_CACHE.move_to_end(key)
            while len(_ART_CACHE) > _ART_CACHE_MAX:
                _ART_CACHE.popitem(last=False)
    return canvas


def draw(d: dict, warn: list | None = None, only: str | None = None) -> tuple[Image.Image, list, dict]:
    """The poster as an RGB picture, warnings, and where the title and label landed (for dragging). only "logo" or
    "label": just that element, with its shadow or glow, on a see-through poster-sized picture (RGBA), so the editor can
    move it with the pointer while it's dragged."""
    warn = [] if warn is None else warn
    if d.get("fixed") and d.get("template"):  # a complete design (a plugin's kind of poster template): the template draws it all
        from . import plugins, postertemplates as PT
        try:
            tpl = PT.load_template(d["template"])
        except HTTPException:
            tpl = None
            warn.append(f"The poster template “{d['template']}” is gone: pick another in the Template tab.")
        if tpl and plugins.is_plugin_kind(tpl.get("kind")):
            if only:
                return Image.new("RGBA", (W, H), (0, 0, 0, 0)), warn, {}
            boxes: dict = {}
            dec = plugins.poster_kind_on(tpl["kind"])
            canvas = None
            if dec:
                try:
                    canvas = dec["draw"](d["fixed"], tpl, warn, boxes)
                except Exception as ex:
                    plugins.hook_failed(dec["plugin_name"], "drawing a poster", ex)
                    warn.append(f"The {dec['plugin_name']} plugin couldn't draw this poster ({ex.__class__.__name__}): {ex}")
                if canvas is not None and canvas.size != (W, H):
                    warn.append(f"The {dec['plugin_name']} plugin drew a poster of the wrong size, so it was not used.")
                    canvas = None
            else:
                warn.append(PT.needs_kind(tpl["kind"]))
            if canvas is None:  # the plugin is off or gone, or failed: a plain grey stand-in, never an error
                canvas, boxes = Image.new("RGBA", (W, H), (58, 60, 66, 255)), {}
            canvas = canvas.convert("RGBA")
            for o in d.get("overlays") or []:  # the template's own pictures (Layers tab), over the finished poster
                if not o.get("hidden"):
                    overlay(canvas, o, warn)
            return canvas.convert("RGB"), warn, boxes
    if only:
        canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    else:
        canvas = _art_canvas(d)
        if canvas is None:
            canvas = Image.new("RGBA", (W, H), render.hex_rgb(d.get("canvas") or "#000000") + (255,))
            if d.get("art"):
                warn.append("The poster picture is missing: pick one again.")
        # a poster template's pictures (a gradient, a colour band), the Gradient switch, then its corner logo: over the art, under the text.
        # The switch sits over the pictures too: a full-size template background would otherwise hide it.
        ovs, g = d.get("overlays") or [], d.get("gradient") or {}
        at = len(ovs) if g.get("at") is None else max(0, min(len(ovs), int(g["at"])))  # the pictures drawn under the gradient (Layers tab); all by default
        sk = (d.get("sample") or {}).get("kind")  # the template editor previews as a kind of poster: pictures for other kinds are left out
        for i, o in enumerate(ovs):
            if i == at:
                gradient(canvas, g)
            if not o.get("hidden") and not (sk and o.get("kinds") and sk not in o["kinds"]):
                overlay(canvas, o, warn)
        if at >= len(ovs):
            gradient(canvas, g)
        if d.get("corner") and not d["corner"].get("hidden"):
            overlay(canvas, d["corner"], warn)
    boxes = {}
    lg, fx = d.get("logo") or {}, _effects(d.get("shadow") or {}, d.get("glow") or {})
    if only and only != "logo":
        lg = {}
    if lg.get("style") == "image" and lg.get("image"):
        boxes["logo"] = logo_image(canvas, lg, fx, warn)
    elif lg.get("style") == "text":
        t = lg.get("text") or ""
        lines = [l.upper() if lg.get("upper") else l for l in re.split(r"\s*\|\s*|\n", t)]
        boxes["logo"] = text_lines(canvas, lines, lg, W * float(lg.get("x", 50)) / 100, H * float(lg.get("y", 80)) / 100, fx, warn,
                                   W * float(lg.get("width", 72)) / 100)
    lb = d.get("label") or {}
    if lb.get("on") and (lb.get("text") or "").strip() and only in (None, "label"):
        al = lb.get("align") if lb.get("align") in ("left", "right") else "center"  # Left / Right: the edge LOGO_MARGIN in from that side
        lx = W * LOGO_MARGIN if al == "left" else W * (1 - LOGO_MARGIN) if al == "right" else W / 2
        boxes["label"] = text_lines(canvas, [lb["text"]], lb, lx, H * float(lb.get("y", 94)) / 100, _small_shadow(lb), warn, align=al)
    for i, t in enumerate(d.get("texts") or []):  # extra texts (id text0, text1 ...): free place, their own wording
        if not isinstance(t, dict) or t.get("hidden") or not (t.get("text") or "").strip() or only not in (None, f"text{i}"):
            continue
        lines = [l.upper() if t.get("upper") else l for l in re.split(r"\s*\|\s*|\n", t["text"])]
        al = t.get("align") if t.get("align") in ("left", "right") else "center"  # x is the text's left edge, middle or right edge
        boxes[f"text{i}"] = text_lines(canvas, lines, t, W * float(t.get("x", 50)) / 100, H * float(t.get("y", 50)) / 100, _small_shadow(t), warn,
                                       W * float(t.get("width", 80)) / 100, align=al)
    return (canvas if only else canvas.convert("RGB")), warn, {k: v for k, v in boxes.items() if v}


# ================================================================ art and logos
def _img(path: str, size: str = "w342") -> str:
    return TMDB_IMG + size + path


def _lang(i: dict) -> str:
    return (i.get("iso_639_1") or "").upper() or "No text"


def _tiles(sub: dict) -> dict:
    """The picture on each tile of a show's poster picker (Show, every season, Specials), as the show page's season buttons
    have them: the poster in the show's Posters folder, else TMDB's, else the show's. A poster saved from the editor
    replaces its thumbnail (Save poster), so the next page shows it."""
    if sub["kind"] not in ("show", "season"):
        return {}
    sid = sub["sid"]
    tiles = {f"tv-{sid}": tv_thumb_url(sid)}
    for n in sub.get("seasons") or []:
        tiles[f"tv-{sid}-s{int(n)}"] = season_thumb_url(sid, int(n))
    return {"tiles": tiles}


@router.get("/api/poster/{key}")
def api_poster(key: str):
    sub = subject(key)
    return {**sub, **load(key, sub), "width": W, "height": H, "media": mediaserver.server_name(), **_tiles(sub)}  # media: Plex, Jellyfin or Emby, for the words on the page


def _with_template(d: dict, name: str, sub: dict) -> dict:
    """A poster's design with the poster template `name` applied (name "": taken off, its text styles stay)."""
    from . import postertemplates as PT
    if not name:
        return {**d, "template": None, "overlays": [], "corner": None, "fixed": None}
    network = ""
    if sub["kind"] in ("show", "season"):
        try:
            network = M.series(sub["sid"]).get("network") or ""
        except HTTPException:
            pass
    return PT.apply(d, PT.load_template(name), sub, network)


@router.post("/api/poster/{key}/template")
def api_poster_template(key: str, body: dict = Body(...)):
    """Applies a poster template (body: name, design: the editor's current design) and keeps the result. name ""
    takes the template off: its pictures go, the styles it set stay. `also`: other posters of the same show (their keys,
    e.g. tv-12, tv-12-s3) that get it too, each keeping its own picture and wording; `self` false leaves this one
    alone (the template is only for those). Answers this poster's new design (null when `self` is false)."""
    sub = subject(key)
    name = str(body.get("name") or "")
    others = [k for k in dict.fromkeys(body.get("also") or []) if k != key]
    for k in others:  # only this show's own posters
        s2 = parse_key(k)
        if s2["kind"] not in ("show", "season") or sub["kind"] not in ("show", "season") or s2["sid"] != sub["sid"]:
            raise HTTPException(400, "A template can only be added to this show's own posters.")
    t = time.strftime("%Y-%m-%d %H:%M")
    d = None
    if body.get("self", True):
        d = _with_template(_merge(default_design(sub), body.get("design") or load(key, sub)["design"]), name, sub)
        store(key, design=d, edited_at=t)
    for k in others:
        s2 = subject(k)
        store(k, design=_with_template(load(k, s2)["design"], name, s2), edited_at=t)
    return {"design": d, "applied": ([key] if d else []) + others}


@router.post("/api/poster/{key}/save-as-template")
def api_poster_save_as_template(key: str, body: dict = Body(...)):
    """body: {name, design: the editor's current design}. A new poster template from this poster's look (its title, label and
    extra text styles, gradient, shadow, glow, background and pictures, as moved and resized here), which the poster then uses.
    The poster's own picture and wording are not part of it. Answers {name, notes}."""
    from . import postertemplates as PT
    sub = subject(key)
    if sub["kind"] == "template":
        raise HTTPException(400, "This is a template already: Save it, or copy it under Templates.")
    d = _merge(default_design(sub), body.get("design") or load(key, sub)["design"])
    r = PT.create_from_poster(str(body.get("name") or ""), d)
    mp = r.pop("images")

    def own(o):  # the poster's pictures now point at the new template's own copies
        return {**o, **{k: mp.get(o[k], o[k]) for k in ("image", "original", "mask") if o.get(k)}}
    d["overlays"] = [own(o) for o in d.get("overlays") or []]
    if isinstance(d.get("corner"), dict):
        d["corner"] = own(d["corner"])
    d["template"] = r["name"]
    store(key, design=d, edited_at=time.strftime("%Y-%m-%d %H:%M"))
    return {**r, "design": d}


@router.put("/api/poster/{key}")
def api_poster_put(key: str, body: dict = Body(...)):
    k = parse_key(key)
    if k["kind"] == "template":  # the sample poster's title, label and finishing touches are written back to the template
        from . import postertemplates as PT
        return {"ok": True, "missing": PT.save_from_design(k["name"], body.get("design") or {})}
    store(key, design=body.get("design") or {}, title=str(body.get("title") or "")[:200],
          thumb=body.get("thumb") if str(body.get("thumb") or "").startswith(TMDB_IMG) else None,
          edited_at=time.strftime("%Y-%m-%d %H:%M"))
    return {"ok": True}


_SEASON_ART: dict = {}  # (tmdb id, season) -> (time, posters): TMDB's answers kept 10 minutes
_SEASON_ART_POOL = ThreadPoolExecutor(max_workers=6, thread_name_prefix="seasonart")


def _season_posters(tmdb_id: int, seasons: list[int]) -> list[list]:
    """Each season's posters on TMDB (textless and English), asked six at a time; a season TMDB doesn't have is empty."""
    def one(n):
        hit = _SEASON_ART.get((tmdb_id, n))
        if hit and time.time() - hit[0] < 600:
            return hit[1]
        try:
            posters = sources.tmdb_get(f"/tv/{tmdb_id}/season/{n}/images", include_image_language="en,null").get("posters", [])
        except (LookupError, ValueError):
            posters = []
        _SEASON_ART[(tmdb_id, n)] = (time.time(), posters)
        return posters
    return list(_SEASON_ART_POOL.map(one, seasons))


@router.get("/api/poster/{key}/art")
def api_poster_art(key: str):
    """Pictures for the poster from TMDB: posters only (no backgrounds). Textless ones (TMDB: no language) come first;
    within that, for a TV show: the season's own (for a season), the show's, then the other seasons'; for a movie or
    collection, its posters; best rated first. Each is labelled with where TMDB lists it. A new poster starts from the first."""
    sub = subject(key)
    if sub.get("not_on_tmdb"):
        return []  # the page says TMDB has no pictures for it: upload one
    if not sub.get("tmdb"):
        raise HTTPException(404, "This show isn't matched to TMDB (Show settings). Upload a picture instead.")
    lists = []
    langs = {"include_image_language": "en,null"}
    base = {"show": "tv", "season": "tv", "movie": "movie", "collection": "collection"}[sub["kind"]]
    j = _tmdb(f"/{base}/{sub['tmdb']}/images", **langs)
    if sub["kind"] in ("show", "season"):
        # a TV show: its own posters and every season's, each labelled with where TMDB lists it ("Show", "Season 3",
        # "Specials"); for a season, that season's come first, then the show's, then the other seasons'
        here = sub.get("season")
        seasons = sorted({int(n) for n in (sub.get("seasons") or [])}, key=lambda n: (n == 0, n))
        found = dict(zip(seasons, _season_posters(sub["tmdb"], seasons)))
        name = lambda n: render.season_name(n, sub.get("series") or False)  # noqa: E731
        if here is not None:
            lists.append((name(here), found.get(here, [])))
        lists.append(("Show", j.get("posters", [])))
        lists += [(name(n), found[n]) for n in seasons if n != here]
    else:
        lists.append(("Poster", j.get("posters", [])))
    seen: set = set()  # a picture TMDB lists twice (show and season) is offered once, under where it's listed first
    ranked = sorted((((i.get("iso_639_1") is not None, n, -(i.get("vote_average") or 0)), kind, i)
                     for n, (kind, items) in enumerate(lists) for i in items
                     if i.get("file_path") and not (i["file_path"] in seen or seen.add(i["file_path"]))), key=lambda r: r[0])
    return [{"url": _img(i["file_path"], "original"), "thumb": _img(i["file_path"]), "kind": kind, "textless": not text,
             "label": f"{kind} · {_lang(i)} · {i.get('width')}×{i.get('height')}", "w": i.get("width"), "h": i.get("height")}
            for (text, _, _), kind, i in ranked]


@router.get("/api/poster/{key}/logos")
def api_poster_logos(key: str):
    """Title logos from TMDB (PNG only: Pillow can't draw TMDB's SVG logos)."""
    sub = subject(key)
    if not sub.get("tmdb") or sub.get("not_on_tmdb"):
        return []
    base = {"show": "tv", "season": "tv", "movie": "movie", "collection": "collection"}[sub["kind"]]
    j = _tmdb(f"/{base}/{sub['tmdb']}/images", include_image_language="en,null")
    items = [i for i in j.get("logos", []) if i.get("file_path", "").lower().endswith(".png")]
    items.sort(key=lambda i: (i.get("iso_639_1") != "en", -(i.get("vote_average") or 0)))
    return [{"url": _img(i["file_path"], "original"), "thumb": _img(i["file_path"], "w300"),
             "label": f"{_lang(i)} · {i.get('width')}×{i.get('height')}"} for i in items]


_FANART_CACHE: dict = {}  # (TVDB id, a hash of the key) -> (when, the answer): the Title tab asks again each time it opens, and each ask can take 20 s twice
_FANART_TTL = 60


@router.get("/api/poster/{key}/logos/fanart")
def api_poster_logos_fanart(key: str):
    """The show's clear logo from fanart.tv, as a second place to look for a title logo (a separate answer, so the
    TMDB list is never held up by it). TV shows and seasons only (by the show's TVDB id, from Sonarr), and only a PNG
    (Pillow can't use anything else with see-through areas). Empty when there is no fanart.tv key (Settings →
    Connections), no logo, or fanart.tv can't be reached: nothing is offered then."""
    from . import fontfind
    try:
        k = parse_key(key)  # only the key is read: no TMDB call, and Sonarr only for the TVDB id
        if k["kind"] not in ("show", "season"):
            return []
        tvdb = M.series(k["sid"]).get("tvdbId")
        ck = (tvdb, hash(settings.load().get("FANART_API_KEY") or ""))  # (a changed key is a new question)
        hit = _FANART_CACHE.get(ck)
        if hit and time.time() - hit[0] < _FANART_TTL:  # reopening the tab: the same answer, nothing asked of fanart.tv
            return hit[1]
        url = fontfind.fanart_logo(tvdb, png_only=True, who="Poster editor")
        out = [] if not url or not url.lower().split("?")[0].endswith(".png") else [{"url": url, "thumb": url, "label": "fanart.tv · best match", "source": "fanart.tv"}]  # (fanart_logo already took the best PNG; checked again here)
        if len(_FANART_CACHE) > 200:
            _FANART_CACHE.clear()
        _FANART_CACHE[ck] = (time.time(), out)  # (no logo, or fanart.tv not answering, is remembered too: a slow failure isn't repeated each time)
        return out
    except Exception as ex:  # a bad key, Sonarr or fanart.tv trouble, anything: nothing is offered, and the TMDB logos are unaffected
        print(f"CardForge: fanart.tv logo skipped: {type(ex).__name__}", flush=True)
        return []


def _download(url: str) -> str:
    if not re.match(r"^https?://", url or ""):
        raise HTTPException(400, "Not an image address")
    try:
        r = httpx.get(url, headers=sources.UA, timeout=60, follow_redirects=True)
        r.raise_for_status()
    except httpx.HTTPError:
        raise HTTPException(M.UPSTREAM, "Couldn't download that picture")
    return _keep(r.content, sources.ext_from(url, r.headers.get("content-type", "")))


def _keep(data: bytes, ext: str) -> str:
    try:
        with Image.open(io.BytesIO(data)) as im:
            im.verify()
    except Exception:
        raise HTTPException(400, "That file isn't a picture CardForge can read")
    return sources.cache_bytes(data, ext)  # kept in DATA_DIR/stills: the poster is drawn from it


@router.post("/api/poster/{key}/choose")
def api_poster_choose(key: str, body: dict = Body(...)):
    """body: {url, what: "art" | "logo"}: downloads the full-size picture and returns its kept path."""
    parse_key(key)
    return {"path": _download(body.get("url", "")), "source": body.get("source") or "url"}


@router.post("/api/poster/{key}/upload")
async def api_poster_upload(key: str, file: UploadFile = File(...)):
    parse_key(key)
    data = await file.read()
    ext = os.path.splitext(file.filename or "")[1].lower()
    return {"path": _keep(data, ext if ext in sources.IMG_EXT else ".png"), "source": "upload"}


@router.post("/api/poster/preview")
def api_poster_preview(body: dict = Body(...)):
    """body: {design, w}: the poster drawn as it would be saved, sent smaller (JPEG) for the editor."""
    tm = previewgate.Timing(body, "poster")
    with tm.slot(_RENDERS):
        img, warn, boxes = draw(body.get("design") or {})
    w = min(W, max(200, int(body.get("w") or 700)))
    img = img.resize((w, round(H * w / W)), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return tm.stamp(Response(buf.getvalue(), media_type="image/jpeg",
                             headers={"X-Warnings": json.dumps(warn)[:2000], "X-Boxes": json.dumps(boxes), "Cache-Control": "no-store"}))


# ================================================================ label colour suggestions
def _lum(rgb) -> float:
    """WCAG relative luminance of an sRGB colour (0-255 channels)."""
    c = [v / 255 for v in rgb]
    c = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def _contrast(a: float, b: float) -> float:
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


MIN_CONTRAST = 4.5  # WCAG's level for normal text


def _label_backdrop(d: dict) -> tuple[bool, float]:
    """(light text wanted, luminance of the worst spot behind the label): what is under the label now, the poster drawn without any text."""
    lb = {**(d.get("label") or {}), "on": True}
    lb["text"] = lb.get("text") or "SEASON"
    _, _, boxes = draw({**d, "label": lb}, only="label")
    bb = boxes.get("label")
    clean, _, _ = draw({**d, "label": {**lb, "on": False}, "texts": [], "logo": {**(d.get("logo") or {}), "style": "none"}})
    if bb:
        pad = 12
        region = clean.crop((max(0, int(bb[0]) - pad), max(0, int(bb[1]) - pad), min(W, int(bb[2]) + pad), min(H, int(bb[3]) + pad)))
    else:
        y = H * float(lb.get("y", 94)) / 100
        region = clean.crop((int(W * .2), max(0, int(y - 40)), int(W * .8), min(H, int(y + 40))))
    lums = np.sort(np.array([_lum(p) for p in np.asarray(region.resize((40, max(1, region.height * 40 // max(1, region.width)))), dtype=np.uint8).reshape(-1, 3)]))
    median = float(lums[len(lums) // 2])
    light = median < 0.3  # a dark place behind the label wants light text, a bright one dark
    worst = float(lums[int(len(lums) * .95)]) if light else float(lums[int(len(lums) * .05)])  # the brightest (or darkest) spot under it
    return light, worst


def _logo_colours(lg: dict, n: int = 4) -> list[tuple[float, tuple]]:
    """The title logo's main colours as (score, rgb), best first: a tinted or text logo is its one colour; a picture logo's
    see-through parts are ignored. Scored like the picture's colours (share of the logo x its saturation)."""
    import colorsys
    style = lg.get("style")
    if style == "text":
        return [(1.0, render.hex_rgb(lg.get("color") or "#FFFFFF"))]
    if style != "image":
        return []
    if lg.get("tint"):
        return [(1.0, render.hex_rgb(lg["tint"]))]
    try:
        im = _open(lg.get("image"))
    except Exception:
        return []  # a logo file that can't be read shouldn't stop the picture's colours being offered
    if im is None:
        return []
    im = im.convert("RGBA")
    im.thumbnail((160, 160))
    px = np.asarray(im, dtype=np.uint8).reshape(-1, 4)
    px = px[px[:, 3] > 128][:, :3]
    if len(px) < 4:
        return []
    strip = Image.fromarray(px.reshape(1, -1, 3), "RGB")
    pal = strip.quantize(colors=6, method=Image.Quantize.MEDIANCUT)
    cols = pal.getpalette()[:18]
    out = []
    for cnt, i in sorted(pal.getcolors() or [], reverse=True):
        rgb = tuple(cols[i * 3:i * 3 + 3])
        sat = colorsys.rgb_to_hls(*(v / 255 for v in rgb))[2]
        out.append((cnt / len(px) * (0.35 + sat), rgb))
    out.sort(reverse=True)
    return out[:n]


def label_colours(d: dict, n: int = 6) -> list[dict]:
    """A handful of colours for the label, taken from the title logo's colours and the most prominent colours of the poster's picture, each nudged
    lighter or darker only as far as needed to read against what is behind the label now (contrast at least 4.5).
    Returns [{"hex", "tweaked"}], most prominent first; empty when the poster has no picture."""
    import colorsys
    art = _open((d.get("art") or {}).get("path"))
    if art is None:
        return []
    # the picture as placed on the poster, before the gradient and pictures: where the prominent colours come from
    base = Image.new("RGBA", (W, H), render.hex_rgb(d.get("canvas") or "#000000") + (255,))
    place_art(base, art, d.get("fit") or {}, d.get("canvas") or "#000000")
    small = base.convert("RGB").resize((100, 150), Image.BILINEAR)
    pal = small.quantize(colors=12, method=Image.Quantize.MEDIANCUT)
    cols = pal.getpalette()[:36]
    counts = sorted(pal.getcolors() or [], reverse=True)
    cands = []
    for cnt, i in counts:
        rgb = tuple(cols[i * 3:i * 3 + 3])
        h, l, sat = colorsys.rgb_to_hls(*(v / 255 for v in rgb))
        cands.append((cnt / (100 * 150) * (0.35 + sat), rgb))
    cands.sort(reverse=True)
    cands = _logo_colours(d.get("logo") or {})[:3] + cands  # the title logo's colours come first, then the picture's
    light, worst = _label_backdrop(d)
    out: list[dict] = []
    for _, rgb in cands:
        h, l, sat = colorsys.rgb_to_hls(*(v / 255 for v in rgb))
        l0, tweaked = l, False
        while _contrast(_lum(tuple(v * 255 for v in colorsys.hls_to_rgb(h, l, sat))), worst) < MIN_CONTRAST and 0 <= l <= 1:
            l += .02 if light else -.02
            tweaked = True
            if l > 1 or l < 0:
                break
        if not 0 <= l <= 1:
            continue
        hexv = "#%02X%02X%02X" % tuple(round(v * 255) for v in colorsys.hls_to_rgb(h, l, sat))
        if tweaked and abs(l - l0) > .45:
            continue  # it would no longer look like the picture's colour
        if any(sum((a - b) ** 2 for a, b in zip(render.hex_rgb(hexv), render.hex_rgb(o["hex"]))) < 45 ** 2 for o in out):
            continue  # too close to one already offered
        out.append({"hex": hexv, "tweaked": tweaked})
        if len(out) >= n:
            break
    return out


@router.post("/api/poster/colours")
def api_poster_colours(body: dict = Body(...)):
    """body: {design}: colours for the label from the poster's picture."""
    with _RENDERS:
        return {"colours": label_colours(body.get("design") or {})}


@router.post("/api/poster/preview-part")
def api_poster_preview_part(body: dict = Body(...)):
    """body: {design, w, only: "logo" | "label" | "text0" ...}: just that element (with room for its shadow or glow), see-through
    (PNG), at the editor's size. X-Box: the part of the poster it covers, in poster pixels."""
    only = body.get("only")
    if not (only in ("logo", "label") or re.fullmatch(r"text\d{1,2}", str(only))):
        raise HTTPException(400, "logo, label or text0, text1 ...")
    tm = previewgate.Timing(body, "poster part")
    with tm.slot(_RENDERS):
        img, _, boxes = draw(body.get("design") or {}, only=only)
    bb = img.getchannel("A").getbbox()  # the element and its shadow or glow
    if not bb:
        raise HTTPException(404, "Nothing to show")
    part = img.crop(bb)
    k = min(W, max(200, int(body.get("w") or 700))) / W
    part = part.resize((max(1, round(part.width * k)), max(1, round(part.height * k))), Image.LANCZOS)
    buf = io.BytesIO()
    part.save(buf, "PNG")
    return tm.stamp(Response(buf.getvalue(), media_type="image/png", headers={"X-Box": json.dumps(list(bb)), "Cache-Control": "no-store"}))


# ================================================================ where it's saved
_WIN_BAD = re.compile(r'[\\/:*?"<>|]')


def letter(title: str) -> str | None:
    """The letter folder in Movies backup / Collections backup: "The", "A" and "An" are skipped; a title starting with a digit goes under 0-9."""
    t = unicodedata.normalize("NFKD", (title or "").translate(str.maketrans({"Æ": "AE", "æ": "ae", "Œ": "OE", "œ": "oe", "Ø": "O", "ø": "o"})))
    t = "".join(c for c in t if not unicodedata.combining(c)).strip()
    t = re.sub(r"^(the|a|an)\s+", "", t, flags=re.I)
    m = re.search(r"[A-Za-z0-9]", t)
    if not m:
        return None
    c = m.group(0)
    return "0-9" if c.isdigit() else c.upper()


def _plain(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", name or "").lower().replace("&", "and"))


def film_root(kind: str) -> str:
    """The backup folder for a kind of poster: Movies backup for a movie, Collections backup for a collection
    (settings.UNSET when that one isn't set)."""
    return settings.MOVIES_BACKUP if kind == "movie" else settings.COLLECTIONS_BACKUP


def film_name(kind: str) -> str:
    return "Movies backup" if kind == "movie" else "Collections backup"


def film_index(root: str) -> dict:
    """A movies or collections backup folder's folders, read once: {letter: {plain name: folder name}}."""
    out: dict = {}
    if os.path.isdir(root):
        for let in os.scandir(root):
            if let.is_dir():
                out[let.name] = {_plain(e.name): e.name for e in os.scandir(let.path) if e.is_dir()}
    return out


_FILM_IDX: dict = {}    # backup folder path -> (when, film_index(it)): the library tab walks the whole folder otherwise, on every open
_FILM_SAVED: dict = {}  # (kind, backup folder, Movies folder, Radarr path map, tmdb id, backup poster path, Radarr path) -> (when, saved poster path or None)
_FILM_GEN = [0]  # goes up with every _film_forget: a walk or check that began under an older number is not stored
_FILM_LOCK = threading.Lock()
FILM_TTL = 30  # seconds, like TV_URL_TTL; forgotten (_film_forget) whenever CardForge writes a movie or collection poster file


def _film_forget() -> None:
    """Forget the remembered folder walks and "saved poster" answers of the Movies / Collections library tabs. Called whenever CardForge
    writes a movie or collection poster file (Save poster, a file put back beside the movie), after Scan Radarr now and after a restore.
    A change of the Movies backup / Collections backup / Movies folder or the Radarr path map needs no call: they are part of what the answers are
    kept under. The generation goes up too, so a list that began before this call doesn't store what it read before it."""
    with _FILM_LOCK:
        _FILM_GEN[0] += 1
        _FILM_IDX.clear()
        _FILM_SAVED.clear()


def _film_index_kept(root: str) -> dict:
    """film_index(root), remembered 30 seconds (per folder path). Only the library list uses it; saving reads the folder fresh."""
    hit = _FILM_IDX.get(root)
    if hit and time.time() - hit[0] < FILM_TTL:
        return hit[1]
    gen = _FILM_GEN[0]  # read before the walk
    index = film_index(root)
    with _FILM_LOCK:
        if gen == _FILM_GEN[0]:  # nothing was saved meanwhile
            _FILM_IDX[root] = (time.time(), index)
    return index


def _saved_poster_kept(m: dict, kind: str, root: str, backup_poster: str | None) -> str | None:
    """_saved_poster(...), remembered 30 seconds per movie (the same file checks, which are slow on the NAS, ran for every movie on every open)."""
    k = (kind, root, settings.MOVIES, settings.load()["RADARR_PATH_MAP"], m.get("tmdbId"), backup_poster, m.get("path") if kind == "movie" else None)
    hit = _FILM_SAVED.get(k)
    if hit and time.time() - hit[0] < FILM_TTL:
        return hit[1]
    gen = _FILM_GEN[0]  # read before the checks
    film = _saved_poster(m, kind, backup_poster)
    with _FILM_LOCK:
        if gen == _FILM_GEN[0]:
            if len(_FILM_SAVED) > 20000:
                _FILM_SAVED.clear()
            _FILM_SAVED[k] = (time.time(), film)
    return film


def film_folder(sub: dict, index: dict | None = None) -> tuple[str | None, str | None, str]:
    """(letter, the folder already in its backup folder for it or None, the name for a new one).
    Names tried: Radarr's folder for the movie, then "Title (Year)"; a new folder takes Radarr's name when there is one."""
    let = letter(sub["title"])
    if not let:
        return None, None, ""
    want = sub["title"] + (f" ({sub['year']})" if sub.get("year") else "")
    rf = radarr_folder(sub) if sub["kind"] == "movie" else None
    have = (index if index is not None else film_index(film_root(sub["kind"]))).get(let, {})
    found = next((have[_plain(n)] for n in (rf, want) if n and _plain(n) in have), None)
    return let, found, rf or re.sub(r"\s+", " ", _WIN_BAD.sub("", want)).strip()


def film_target(sub: dict, folder: str | None = None) -> dict:
    """Where a movie's or collection's poster is kept in Movies backup / Collections backup. With that folder unset
    the answer has off: True (like show_target) and still the `folder`, `letter`, `shown`, `editable`, `reachable`
    and `exists` keys: the Mediux Upload copy is named from `folder`."""
    kind = sub["kind"]
    root = film_root(kind)
    on = root != settings.UNSET
    let, found, new = film_folder(sub, film_index(root) if on else {})
    if not let:
        raise HTTPException(400, f"Can't tell which letter folder “{sub['title']}” belongs in.")
    name = (folder or "").strip() or found or new  # a folder that's already there is used as it is
    if os.path.basename(name) != name or name in ("", ".", "..") or _WIN_BAD.search(name):
        raise HTTPException(400, 'A folder name can\'t hold \\ / : * ? " < > |')
    base = {"folder": name, "letter": let, "existing_folder": found, "from_radarr": bool(kind == "movie" and radarr_folder(sub)),
            "editable": True}
    if not on:
        return {**base, "path": "", "shown": "", "reachable": True, "exists": False, "off": True}
    path = os.path.join(root, let, name, "poster.jpg")
    return {**base, "path": path, "shown": f"{film_name(kind)}\\{let}\\{name}\\poster.jpg",
            "reachable": os.path.isdir(root), "exists": os.path.exists(path)}


# ================================================================ Radarr (on the PC, like Sonarr)
_RADARR: dict = {}
_RADARR_LOCK = threading.Lock()


def radarr(path: str):
    """Radarr's answer, kept 60 seconds (the same as Sonarr's)."""
    with _RADARR_LOCK:
        hit = _RADARR.get(path)
        if hit and time.time() - hit[0] < 60:
            return hit[1]
        s = settings.load()
        if not s["RADARR_URL"] or not s["RADARR_API_KEY"]:
            raise HTTPException(400, "Radarr URL / API key not set (Settings → Connections).")
        try:
            r = webclient.client("radarr").get(s["RADARR_URL"].rstrip("/") + "/api/v3" + path, headers={"X-Api-Key": s["RADARR_API_KEY"]}, timeout=30)
            r.raise_for_status()
        except httpx.HTTPStatusError as e:
            raise HTTPException(M.UPSTREAM, "Radarr refused the API key (check it in Settings)." if e.response.status_code == 401
                                else f"Radarr answered {e.response.status_code}.")
        except httpx.HTTPError as e:
            raise HTTPException(M.UPSTREAM, f"Radarr didn't answer ({type(e).__name__}). Is the PC on?")
        _RADARR[path] = (time.time(), r.json())
        return _RADARR[path][1]


def radarr_on() -> bool:
    s = settings.load()
    return bool(s["RADARR_URL"] and s["RADARR_API_KEY"])


def _last(p: str | None) -> str:
    return re.split(r"[\\/]", (p or "").rstrip("\\/"))[-1]


def radarr_movie(sub: dict) -> dict | None:
    """Radarr's entry for the movie, if Radarr is set up and has it."""
    if not radarr_on():
        return None
    try:
        return next((m for m in radarr("/movie") if m.get("tmdbId") == sub.get("tmdb")), None)
    except HTTPException:
        return None


def radarr_folder(sub: dict) -> str | None:
    """The movie's folder name as Radarr has it (last part of its path), if Radarr has the movie."""
    m = radarr_movie(sub)
    name = _last(m.get("path") or m.get("folderName")) if m else ""
    return name if name and not _WIN_BAD.search(name) else None


def movie_dir(win: str) -> str | None:
    """Where Radarr's movie folder is inside this container. Radarr may store a drive letter (D:\\Movies\\...) or a
    network path (\\\\server\\share\\Movies\\...), so, as for TV (video_path in main.py), the movie's folder name is
    looked for under the Movies folder; Settings → Folders' Radarr path is tried first. None when neither is there."""
    mapped = settings.map_path(win, "RADARR_PATH_MAP")
    for d in ((mapped if mapped != win.replace("\\", "/") else None), os.path.join(settings.MOVIES, _last(win))):
        if d and os.path.isdir(d):
            return d
    return None


def beside_target(sub: dict) -> dict | None:
    """poster.jpg in the movie's own folder, where Plex reads it as a local asset. None when Radarr doesn't know
    the movie; "note" says why it can't be written there now. The movie's folder is never made here: it's Radarr's."""
    m = radarr_movie(sub) if sub["kind"] == "movie" else None
    if not m or not m.get("path"):
        return None
    win = m["path"].rstrip("\\/")
    local = movie_dir(win) or ""
    path = os.path.join(local, "poster.jpg")
    note = ("" if local else
            "Movies isn't connected to CardForge (Settings → Folders)." if not os.path.isdir(settings.MOVIES) else
            "The movie's folder isn't there yet (Radarr hasn't downloaded it?).")
    return {"path": path, "shown": win.replace("/", "\\") + "\\poster.jpg", "reachable": not note, "note": note,
            "exists": not note and os.path.exists(path)}


@router.get("/api/radarr-folders")
def api_radarr_folders():
    """Radarr's root folders (its movie library), each with where CardForge reaches it and whether it's connected."""
    if not radarr_on():
        return {"radarr": False, "folders": []}
    movies = radarr("/movie")
    norm = lambda p: (p or "").replace("\\", "/").rstrip("/").lower()
    out = []
    for f in radarr("/rootfolder"):
        win = f.get("path") or ""
        # connected when CardForge finds this folder's movies (checks up to 20 of them; the same search as saving)
        under = [m["path"] for m in movies if m.get("path") and norm(m["path"]).startswith(norm(win) + "/")][:20]
        found = next((d for d in map(movie_dir, under) if d), None)
        local = os.path.dirname(found) if found else None
        if not under:  # no movies in it yet: only the Radarr path in Settings → Folders can say where it is
            mapped = settings.map_path(win, "RADARR_PATH_MAP")
            local = mapped if mapped != win.replace("\\", "/") and os.path.isdir(mapped) else None
        out.append({"path": win, "free": f.get("freeSpace"), "local": local, "ok": bool(local), "movies": len(under)})
    return {"radarr": True, "folders": out}


# ---- tile thumbnails (Posters → TV shows, Movies, Collections; and TV posters on Shows, Ready for cards and the show
# page), kept on the NAS in DATA_DIR/posterthumbs (not the image cache: never removed automatically or by Clear image
# cache). Made once, in the background, the first time a list mentions one (so a show or movie new to Sonarr or Radarr
# gets one), from:
#   1. the poster you saved (a show's Posters\\poster.jpg; a movie's or collection's backup poster)
#   2. Sonarr's or Radarr's own copy of the poster (poster-500.jpg, over the home network; they let the NAS in when their
#      Authentication is "Disabled for Local Addresses")
#   3. the poster's link (TMDB at tile size; Sonarr's link)
# Until it's made, the tile shows the picture straight from TMDB / Sonarr's link: another site, so the browser's few
# connections to the NAS stay free for the page itself (opening a poster). Replaced only when a poster is saved here
# (Save poster); a different poster in Sonarr or Radarr later doesn't change it.
THUMB_W, THUMB_Q = 342, 82  # pixels wide (a tile's size, sharp on a phone), JPEG quality: small files
_THUMB_SRC: dict = {}       # key -> (the poster's link, the poster saved or None), from the latest list
_BUILD = ThreadPoolExecutor(max_workers=4, thread_name_prefix="posterthumbs")
_BUILDING: set = set()
_BUILD_LOCK = threading.Lock()


def thumb_path(key: str) -> str:
    return os.path.join(settings.DATA, "posterthumbs", key + ".jpg")


def make_thumb(data: bytes) -> bytes:
    with Image.open(io.BytesIO(data)) as im:
        im = im.convert("RGB")
        im = im.resize((THUMB_W, max(1, round(im.height * THUMB_W / im.width))), Image.LANCZOS) if im.width > THUMB_W else im
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=THUMB_Q, optimize=True)
        return buf.getvalue()


def _picture(url: str) -> bytes | None:
    """A picture from the internet or Sonarr / Radarr, or None (not answering, or not a picture: e.g. a login page)."""
    try:
        r = httpx.get(url, headers=sources.UA, timeout=30, follow_redirects=True)
        r.raise_for_status()
        with Image.open(io.BytesIO(r.content)) as im:
            im.verify()
        return r.content
    except Exception:
        return None


def _arr_picture(which: str, item_id: int | None) -> bytes | None:
    """Sonarr's or Radarr's own poster-500.jpg for a show or movie (which: "SONARR" / "RADARR"; about 333 pixels wide)."""
    base = (settings.load().get(which + "_URL") or "").rstrip("/")
    return _picture(f"{base}/MediaCover/{int(item_id)}/poster-500.jpg") if base and item_id else None


def _saved(path: str | None) -> bytes | None:
    return open(path, "rb").read() if path and os.path.isfile(path) else None


def poster_name(sid: int, sn: int | None) -> tuple[str, bool, bool]:
    """The file name (with .jpg) a show's poster (sn None), season poster or Specials poster (0) is saved under, from
    Settings → File names; (name, from the top of the folder, custom). Empty or unusable = the standard names."""
    kind = "poster" if sn is None else "specials_poster" if sn == 0 else "season_poster"
    std = "poster.jpg" if sn is None else "season-specials-poster.jpg" if sn == 0 else f"Season{sn:02d}.jpg"
    tpl = M.name_templates()[kind]
    if tpl:
        try:
            name, top, custom = naming.render(tpl, M.name_values(sid, sn), kind)
        except HTTPException:  # Sonarr doesn't answer: the standard name for now
            return std, False, False
        if custom:
            return name + ".jpg", top, True
    return std, False, False


def backup_poster(z: str, sid: int, sn: int | None) -> str:
    """Where the poster goes in Backup: over the one already in the show's Posters folder, else into it; a name starting
    with "/" (File names) is at the top of the Backup folder."""
    name, top, _ = poster_name(sid, sn)
    if top and settings.backup_on():
        return naming.place_file("backup", os.path.join(settings.COVERS, z), settings.COVERS, name[:-4], True, ".jpg")
    return sources.zfile(z, "posters", *name.split("/"))


def _show_local(sid: int) -> str | None:
    """The show's poster saved in Backup: under its File names name if that's there, else poster.jpg (the standard name)."""
    z = M.z_folder(sid)
    if not z:
        return None
    mine = backup_poster(z, sid, None)
    return mine if os.path.isfile(mine) else sources.zfile(z, "posters", "poster.jpg")


def build_thumb(key: str, rid: int | None = None, remote: str | None = None) -> bool:
    try:
        return _build_thumb(key, rid, remote)
    finally:
        _TV_URL.clear()  # a thumbnail may now exist or have changed


def _build_thumb(key: str, rid: int | None = None, remote: str | None = None) -> bool:
    """Makes the kept thumbnail if it isn't there (sources in order, above). True when it's there afterwards."""
    p = thumb_path(key)
    if os.path.exists(p):
        return True
    k = parse_key(key)
    if k["kind"] == "show":
        z = M.z_folder(k["sid"])
        data = _saved(_show_local(k["sid"])) or _arr_picture("SONARR", k["sid"])
        if data is None:
            try:
                link = M.series(k["sid"]).get("poster")
            except HTTPException:
                link = None
            data = _picture(link) if link else None
    elif k["kind"] in ("movie", "collection"):
        link, film = _THUMB_SRC.get(key, (remote, None))
        link = link or remote
        data = _saved(film) or (_arr_picture("RADARR", rid) if k["kind"] == "movie" else None)
        if data is None and re.match(r"^https://image\.tmdb\.org/", link or ""):  # only TMDB's pictures, by link
            data = _picture(link)
    elif k["kind"] == "season":
        local = _season_local(k["sid"], k["season"])
        data = _saved(local) or _tmdb_season_poster(k["sid"], k["season"])
        if data is None and build_thumb(f"tv-{k['sid']}"):  # neither: the show's poster, as Plex shows a season without one
            data = _saved(thumb_path(f"tv-{k['sid']}"))
        if data is not None:
            M.write_whole(p, make_thumb(data))
            _set_sig(key, _sig(local) if local else "online")
        return os.path.exists(p)
    else:
        return False
    if data is not None and not os.path.exists(p):
        M.write_whole(p, make_thumb(data))
        if k["kind"] == "show":
            local = _show_local(k["sid"])
            _set_sig(key, _sig(local) if local and os.path.isfile(local) else "online")
    return os.path.exists(p)


# ---- season thumbnails (the season buttons on a show's page): the season's poster in the show's Posters folder
# (SeasonXX.jpg, as saved by Save poster or put there by hand, or SeasonXX-poster; .jpg, .jpeg or .png) first, else TMDB's poster for the season, else the
# show's. A picture put in (or changed in) the Posters folder later replaces one made from elsewhere: each thumbnail
# remembers what it was made from (its .src file: the local file's size and time, or "online").
LOCAL_EXT = (".jpg", ".jpeg", ".png")


def _season_names(sn: int) -> list[str]:
    """A season's poster names in the Posters folder, best first: Season03 (Plex's name, as Save poster writes it),
    then Season03-poster (the older naming); Specials: season-specials-poster. Each as .jpg, .jpeg or .png."""
    stems = ["season-specials-poster"] if sn == 0 else [f"Season{sn:02d}", f"Season{sn:02d}-poster"]
    return [st + ext for st in stems for ext in LOCAL_EXT]


def _season_local(sid: int, sn: int) -> str | None:
    """The season's poster in the show's Posters folder (or an older-named one), whatever the letters' case."""
    z = M.z_folder(sid)
    if not z:
        return None
    mine = backup_poster(z, sid, sn)  # saved under its File names name
    if os.path.isfile(mine):
        return mine
    for d in sources.zdirs(z, "posters"):
        try:
            have = {f.lower(): f for f in os.listdir(d)}
        except OSError:
            continue
        for name in _season_names(sn):
            f = have.get(name.lower())
            if f and os.path.isfile(os.path.join(d, f)):
                return os.path.join(d, f)
    return None


def _sig(path: str) -> str:
    st = os.stat(path)
    return f"{path}|{st.st_size}|{int(st.st_mtime)}"


def _get_sig(key: str) -> str | None:
    try:
        return open(thumb_path(key) + ".src", encoding="utf-8").read()
    except OSError:
        return None


def _set_sig(key: str, sig: str):
    _TV_URL.clear()
    M.write_whole(thumb_path(key) + ".src", sig.encode("utf-8"))


def _tmdb_season_poster(sid: int, sn: int) -> bytes | None:
    """TMDB's poster for the season (the one TMDB shows for it), at tile size."""
    try:
        tmdb = subject(f"tv-{sid}-s{sn}").get("tmdb")
        path = sources.tmdb_get(f"/tv/{tmdb}/season/{sn}").get("poster_path") if tmdb else None
    except (HTTPException, LookupError, ValueError):
        return None
    return _picture(f"https://image.tmdb.org/t/p/w342{path}") if path else None


def season_thumb_url(sid: int, sn: int) -> str:
    key = f"tv-{sid}-s{sn}"
    local = _season_local(sid, sn)
    want = _sig(local) if local else "online"
    if os.path.exists(thumb_path(key)) and _get_sig(key) != want:
        if local:  # a poster in the Posters folder that the thumbnail wasn't made from: made from it now (quick)
            try:
                M.write_whole(thumb_path(key), make_thumb(_saved(local)))
                _set_sig(key, want)
            except (OSError, ValueError) as ex:
                print(f"CardForge: season thumbnail {key} not made: {ex}", flush=True)
        else:  # made from a local poster that's gone: made again from TMDB, in the background
            _TV_URL.clear()
            os.remove(thumb_path(key))  # CardForge's own small copy in DATA_DIR/posterthumbs, not the poster
    kept = _kept(key)
    if kept:
        return kept
    _build_later(key)
    return f"/api/poster-thumb/{key}?v=0"


def _build_later(key: str, rid: int | None = None, remote: str | None = None):
    """Makes the thumbnail in the background (a few at a time), once."""
    with _BUILD_LOCK:
        if key in _BUILDING or os.path.exists(thumb_path(key)):
            return
        _BUILDING.add(key)

    def run():
        try:
            build_thumb(key, rid, remote)
        except Exception as ex:
            print(f"CardForge: poster thumbnail {key} not made: {ex}", flush=True)
        finally:
            with _BUILD_LOCK:
                _BUILDING.discard(key)
    _BUILD.submit(run)


def _kept(key: str) -> str | None:
    p = thumb_path(key)
    return f"/api/poster-thumb/{key}?v={int(os.path.getmtime(p))}" if os.path.exists(p) else None  # its time: a new one shows


def _thumb_url(key: str, remote: str | None, rid: int | None = None) -> str | None:
    """A Movies / Collections tile's picture: its kept thumbnail, or (not made yet: made now in the background) TMDB's."""
    kept = _kept(key)
    if kept:
        return kept
    if not (remote or rid or _THUMB_SRC.get(key, (None, None))[1]):
        return None
    _build_later(key, rid, remote)
    if remote and remote.startswith("https://"):
        return remote
    return f"/api/poster-thumb/{key}?v=0" + (f"&r={rid}" if rid else "") + (f"&u={quote(remote, safe='')}" if remote else "")


_TV_URL: dict = {}  # (show, Sonarr link) -> (when, url): the file checks below are slow on the NAS and ran for every show on every list load
TV_URL_TTL = 30  # seconds; cleared whenever a thumbnail is made, changed or removed


def tv_thumb_url(sid: int, remote: str | None = None) -> str:
    """A TV show's poster wherever it's shown (Shows, Ready for cards, the show page, Posters → TV shows): its kept
    thumbnail, or (not made yet: made now in the background) Sonarr's poster link. Remembered for 30 seconds, so a
    poster put into the Posters folder by hand is picked up within that time."""
    hit = _TV_URL.get((sid, remote))
    if hit and time.time() - hit[0] < TV_URL_TTL:
        return hit[1]
    url = _tv_thumb_url(sid, remote)
    _TV_URL[(sid, remote)] = (time.time(), url)
    return url


def _tv_thumb_url(sid: int, remote: str | None = None) -> str:
    key = f"tv-{sid}"
    local = _show_local(sid)
    if local and os.path.isfile(local) and _get_sig(key) != _sig(local):
        # a poster.jpg in the show's Posters folder that the thumbnail wasn't made from (put there by hand, changed,
        # or the thumbnail came from Sonarr or TMDB): the thumbnail is made from it now (quick); without one, as before
        try:
            M.write_whole(thumb_path(key), make_thumb(_saved(local)))
            _set_sig(key, _sig(local))
        except (OSError, ValueError) as ex:
            print(f"CardForge: poster thumbnail {key} not made: {ex}", flush=True)
    kept = _kept(key)
    if kept:
        return kept
    _build_later(key)
    return remote if remote and remote.startswith("https://") else f"/api/poster-thumb/{key}?v=0"


# ---- Settings → Library → Build thumbnails: every TV show's and movie's thumbnail made now, in the background (the
# same builder and sources as above); once it has run, Settings shows when instead of the button
_BULK: dict = {"keys": [], "running": False}
_BULK_LOCK = threading.Lock()


def bulk_record() -> dict | None:
    return M.read_json(M.dpath("posterthumbs-built.json"), None)


def bulk_status() -> dict:
    keys = _BULK["keys"]
    built = sum(os.path.exists(thumb_path(k)) for k in keys)
    with _BUILD_LOCK:
        busy = sum(k in _BUILDING for k in keys)
    return {"running": _BULK["running"], "total": len(keys), "built": built, "failed": len(keys) - built - busy, "busy": busy}


@router.post("/api/posterthumbs/build")
def api_posterthumbs_build():
    """Queues every TV show's and movie's missing thumbnail (TV from Sonarr; movies from Radarr when it's set up)."""
    with _BULK_LOCK:
        if _BULK["running"]:
            raise HTTPException(409, "Thumbnails are already being built.")
        _BULK.update(running=True, keys=[])
    try:
        shows = M.all_series(refresh=True)
        movies = []
        if radarr_on():
            with _RADARR_LOCK:
                _RADARR.pop("/movie", None)
            api_poster_library("movie")  # fills in each movie's sources (saved poster, Radarr's copy, TMDB's link)
            movies = [m for m in radarr("/movie") if m.get("tmdbId")]
    except BaseException:
        _BULK["running"] = False
        raise
    keys = [f"tv-{s['id']}" for s in shows] + [f"movie-{m['tmdbId']}" for m in movies]
    _BULK["keys"] = keys
    for s in shows:
        tv_thumb_url(s["id"], s.get("poster"))  # queued if missing
    for m in movies:
        _thumb_url(f"movie-{m['tmdbId']}", _cover(m.get("images")), m.get("id"))

    def watch():  # done when nothing of this run is still being built: then it's recorded, and Settings says so
        while True:
            time.sleep(1)
            st = bulk_status()
            if not st["busy"]:
                break
        M.write_json(M.dpath("posterthumbs-built.json"), {"at": M.datetime.now(M._local_tz()).strftime("%Y-%m-%d %H:%M"),
                     "tv": len(shows), "movies": len(movies), "built": st["built"], "failed": st["failed"]})
        _BULK["running"] = False
    threading.Thread(target=watch, daemon=True).start()
    return bulk_status()


@router.get("/api/posterthumbs/status")
def api_posterthumbs_status():
    return {**bulk_status(), "record": bulk_record()}


# ---- poster sets marked complete, by hand and part by part (separate from title cards' "finished"):
# a TV show's set is its show poster and a poster per season (Specials too, when it has them), so a new season in Sonarr
# arrives unticked and the show is no longer complete; a movie's or collection's set is its one poster.
# Kept in DATA_DIR/posters-complete.json: {set key: [ticked parts]}.
def set_key(key: str) -> str:
    k = parse_key(key)
    return f"tv-{k['sid']}" if k["kind"] in ("show", "season") else key


def set_parts(key: str, seasons: list | None = None) -> list[str]:
    """The parts of a set: TV "show", "s1", "s2"… ("s0" Specials last); movies and collections "poster"."""
    k = parse_key(key)
    if k["kind"] not in ("show", "season"):
        return ["poster"]
    if seasons is None:
        seasons = M.series(k["sid"]).get("seasons") or []
    ns = sorted(n for n in seasons if n > 0)
    return ["show"] + [f"s{n}" for n in ns] + (["s0"] if 0 in seasons else [])


_SET_LOCK = threading.Lock()


def _marks() -> dict:
    return M.read_json(M.dpath("posters-complete.json"), {})


def set_state(key: str, seasons: list | None = None, marks: dict | None = None) -> dict:
    sk = set_key(key)
    parts = set_parts(sk, seasons)
    ticked = [p for p in (marks if marks is not None else _marks()).get(sk, []) if p in parts]
    return {"key": sk, "parts": parts, "ticked": ticked, "done": len(ticked), "total": len(parts), "complete": len(ticked) == len(parts)}


def tick_saved(key: str):
    """Saving a poster ticks its part of the set (a poster saved is a poster done). Never unticks anything."""
    k = parse_key(key)
    part = "show" if k["kind"] == "show" else f"s{k['season']}" if k["kind"] == "season" else "poster" if k["kind"] in ("movie", "collection") else None
    if not part:
        return
    sk = set_key(key)
    try:
        with _SET_LOCK:
            marks = _marks()
            if part in set_parts(sk) and part not in marks.get(sk, []):
                marks[sk] = marks.get(sk, []) + [part]
                M.write_json(M.dpath("posters-complete.json"), marks)
    except (HTTPException, OSError) as ex:  # the show list unreachable (Sonarr), or the file: the poster is saved anyway
        print(f"CardForge: poster set not ticked for {key}: {ex}", flush=True)


@router.get("/api/poster-set/{key}")
def api_poster_set(key: str):
    return set_state(key)


@router.put("/api/poster-set/{key}")
def api_poster_set_put(key: str, body: dict = Body(...)):
    """body: {ticked: [parts]}: the parts of the set marked done (only real parts are kept)."""
    sk = set_key(key)
    parts = set_parts(sk)
    ticked = [p for p in parts if p in (body.get("ticked") or [])]
    with _SET_LOCK:
        marks = _marks()
        if ticked:
            marks[sk] = ticked
        else:
            marks.pop(sk, None)
        M.write_json(M.dpath("posters-complete.json"), marks)
    return set_state(sk)


@router.get("/api/poster-sets")
def api_poster_sets():
    """Every set's ticked parts (for tiles found by TMDB search, outside Radarr's lists)."""
    return _marks()


@router.get("/api/poster-thumb/{key}")
async def api_poster_thumb(key: str, u: str = "", r: int = 0):
    """A tile's thumbnail: kept on the NAS once made; one not made yet is made now."""
    k = parse_key(key)
    if k["kind"] not in ("movie", "collection", "show", "season"):
        raise HTTPException(404)
    p = thumb_path(key)
    if not os.path.exists(p) and not await asyncio.to_thread(build_thumb, key, r or None, u or None):
        raise HTTPException(404, "No poster for this one")
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=31536000, immutable"})


def _cover(images: list | None) -> str | None:
    """A list tile's picture: Radarr's poster link, asked of TMDB at 342 pixels wide (the size a tile shows, sharp on
    a phone's screen) whatever size the link names, so a long list doesn't download full-size posters."""
    u = next((i.get("remoteUrl") for i in images or [] if i.get("coverType") == "poster" and i.get("remoteUrl")), None)
    return re.sub(r"^(https://image\.tmdb\.org/t/p/)[^/]+/", r"\1w342/", u) if u else None


def _saved_poster(m: dict, kind: str, backup_poster: str | None) -> str | None:
    """The saved poster a library tile counts as "saved", or None. This is the ONE place that decides it: the copy in
    Movies backup / Collections backup, or (movies only) the copy beside the movie file. To count only the backup
    copy, drop the second part."""
    if backup_poster and os.path.exists(backup_poster):
        return backup_poster
    if kind == "movie" and m.get("path"):
        d = movie_dir(m["path"].rstrip("\\/"))
        if d and os.path.exists(os.path.join(d, "poster.jpg")):
            return os.path.join(d, "poster.jpg")
    return None


@router.get("/api/poster-library")
def api_poster_library(kind: str = "movie"):
    """Radarr's movies or collections, each with whether its poster is saved yet (see _saved_poster)."""
    if kind not in ("movie", "collection"):
        raise HTTPException(400, "movie or collection")
    if not radarr_on():
        return {"radarr": False, "items": []}
    root = film_root(kind)
    index = _film_index_kept(root)
    marks = _marks()
    out = []
    for m in radarr("/movie" if kind == "movie" else "/collection"):
        if not m.get("tmdbId"):
            continue
        sub = {"kind": kind, "title": m.get("title") or "", "year": m.get("year") if kind == "movie" else None, "tmdb": m["tmdbId"]}
        let = letter(sub["title"])
        rf = _last(m.get("path") or m.get("folderName")) if kind == "movie" else ""
        want = sub["title"] + (f" ({sub['year']})" if sub["year"] else "")
        have = index.get(let, {}) if let else {}
        found = next((have[_plain(n)] for n in (rf, want) if n and _plain(n) in have), None)
        key = f"{kind}-{m['tmdbId']}"
        film = _saved_poster_kept(m, kind, root, os.path.join(root, let, found, "poster.jpg") if found else None)
        done = bool(film)
        _THUMB_SRC[key] = (_cover(m.get("images")), film if done else None)
        out.append({"key": key, "title": sub["title"], "year": sub["year"], "sort": m.get("sortTitle") or sub["title"].lower(),
                    "poster": _thumb_url(key, _cover(m.get("images")), m.get("id") if kind == "movie" else None), "has_file": m.get("hasFile"),
                    "movies": len(m.get("movies") or []) if kind == "collection" else None,
                    "saved": done, "done": "poster" in marks.get(key, [])})  # done: marked complete; saved: see _saved_poster
    out.sort(key=lambda x: x["sort"])
    return {"radarr": True, "items": out, "backup_set": root != settings.UNSET, "backup_ok": os.path.isdir(root)}


@router.post("/api/radarr/scan")
def api_radarr_scan():
    """Settings → Library → Scan Radarr now: Radarr's movies and collections read again straight away (not from the
    minute's memory), with how many still have no saved poster. Kept in radarr-scan.json for Settings."""
    if not radarr_on():
        raise HTTPException(400, "Radarr isn't set up (Settings → Connections).")
    with _RADARR_LOCK:
        _RADARR.clear()
    _film_forget()
    mv, co = api_poster_library("movie"), api_poster_library("collection")
    rec = {"at": M.datetime.now(M._local_tz()).strftime("%Y-%m-%d %H:%M"),
           "movies": len(mv["items"]), "movies_todo": sum(not x["saved"] for x in mv["items"]),
           "collections": len(co["items"]), "collections_todo": sum(not x["saved"] for x in co["items"]), "movies_backup_ok": mv["backup_ok"], "movies_backup_set": mv["backup_set"],
           "collections_backup_ok": co["backup_ok"], "collections_backup_set": co["backup_set"]}
    M.write_json(M.dpath("radarr-scan.json"), rec)
    return rec


def show_target(sub: dict, create: bool = False) -> dict:
    sn = sub.get("season")
    if not settings.backup_on():  # no Backup folder set (Settings → Folders): the poster isn't saved there
        return {"path": "", "shown": "", "reachable": True, "exists": False, "editable": False, "no_folder": False, "off": True}
    z = M.z_folder(sub["sid"])
    made, pending = False, False
    if not z and create:  # the same as saving a card: a show without a Backup folder gets one
        z, made = M.ensure_z_folder(sub["sid"])
    if not z:  # ...named like its TV Shows folder (one of that name that's already there is used as it is)
        z, pending = M.winsafe(M.tv_folder(sub["sid"]) or sub["title"]), True
    path = backup_poster(z, sub["sid"], sn)  # over the poster already there, else into Posters (or 01 Posters)
    return {"path": path, "shown": os.path.relpath(path, settings.COVERS).replace("/", chr(92)), "reachable": os.path.isdir(settings.COVERS),
            "exists": os.path.exists(path), "editable": False, "no_folder": pending, **({"z_created": z} if made else {})}


def tv_beside_target(sub: dict) -> dict | None:
    """A show or season poster's copy in the TV Shows folders, where Plex reads local artwork (Plex's "Local Media
    Assets – TV Shows" article): poster.jpg, SeasonXX.jpg (Specials: season-specials-poster.jpg), all in the show's own folder (as he has
    Plex reading them, not the season folders). Folders are never made here: they're Sonarr's.
    None when Sonarr doesn't answer; "note" says why it can't be written now."""
    sid, sn = sub["sid"], sub.get("season")
    try:
        ser = M.series(sid)
    except HTTPException:
        return None
    show_dir, win = M.tv_folder(sid), (ser.get("path") or "").rstrip("\\/").replace("/", "\\")
    root = os.path.join(settings.TV, show_dir) if show_dir else ""
    name = poster_name(sid, sn)[0]  # File names (the standard names unless set)
    out = {"label": "in the TV Shows folder", "path": "", "shown": "", "reachable": False, "note": "", "exists": False}
    if not os.path.isdir(settings.TV):
        return {**out, "note": "TV Shows isn't connected to CardForge (Settings → Folders)."}
    if not root or not os.path.isdir(root):
        return {**out, "note": f"The show's folder isn't in TV Shows (Settings → Folders → Match shows to TV folders)."}
    folder, rel = root, ""  # the show's own folder, for every poster (season ones too)
    path = naming.place_file("tv", folder, settings.TV, name[:-4], False, ".jpg")
    shown = "\\".join(x for x in (win or show_dir, rel.replace("/", "\\"), name.replace("/", "\\")) if x)
    return {**out, "path": path, "shown": shown, "reachable": True, "exists": os.path.exists(path)}


def target(key: str, folder: str | None = None, create: bool = False) -> dict:
    sub = subject(key)
    if sub["kind"] in ("movie", "collection"):
        b = beside_target(sub) if sub["kind"] == "movie" else None
        return {**film_target(sub, folder), "beside": {**b, "label": "beside the movie"} if b else None}
    return {**show_target(sub, create), "beside": tv_beside_target(sub)}


@router.get("/api/poster/{key}/target")
def api_poster_target(key: str, folder: str = ""):
    return target(key, folder or None)


def _render_full(key: str) -> tuple[bytes, list]:
    d = load(key)["design"]
    if not (d.get("art") or {}).get("path"):
        raise HTTPException(400, "Choose a picture for the poster first")
    with _RENDERS:
        img, warn, _ = draw(d)
    missing = [x for x in warn if x.startswith("Font not found")]
    if missing:
        raise HTTPException(400, f"Not saved: a font is missing ({missing[0].split(':')[1].split('(')[0].strip()}). Upload it under Design → Fonts.")
    from . import plugins
    for w in warn:  # a poster a plugin's design should have drawn but didn't (off, missing, failed, wrong size) is a grey stand-in: never saved, uploaded or downloaded
        if w.startswith(plugins.NEEDS_POSTER_PREFIX):
            raise HTTPException(409, w)
        if "plugin couldn't draw this poster" in w or "plugin drew a poster of the wrong size" in w:
            raise HTTPException(409, f"Not saved. {w}")
    return render.jpg_bytes(img), warn  # JPEG quality from Settings (default 95)


def mediux_target(key: str, t: dict) -> tuple[str, str]:
    """The poster's copy in the Mediux upload folder (the Mediux Upload folder), as (path, shown):
    a show's poster and every season's straight in its folder there (the one its cards go in: Show settings → Mediux
    folder, else its title), named as Plex names them (poster.jpg, Season03.jpg, season-specials-poster.jpg); movies
    and collections all together in Movies, named like their backup folder (Dune (2021).jpg, Dune Collection.jpg)."""
    sub = subject(key)
    if sub["kind"] not in ("movie", "collection"):
        folder = M.winsafe(M.show_cfg(sub["sid"]).get("mediux_folder") or sub["title"])
        name, top, _ = poster_name(sub["sid"], sub.get("season"))
        path = naming.place_file("mediux", os.path.join(settings.MEDIUX, folder), settings.MEDIUX, name[:-4], top, ".jpg")
        return path, "Mediux Upload\\" + os.path.relpath(path, settings.MEDIUX).replace("/", "\\")
    rel = ("Movies", M.winsafe(t["folder"]) + ".jpg")
    return os.path.join(settings.MEDIUX, *rel), "Mediux Upload\\" + "\\".join(rel)


@router.post("/api/poster/{key}/save")
def api_poster_save(key: str, body: dict = Body(default={})):
    """body: {replace: bool, folder?: name (movies and collections)}. An existing poster is only replaced when
    replace is true; otherwise the answer says it's there (409) so the page can ask."""
    t = target(key, body.get("folder"))
    if not t["reachable"]:
        raise HTTPException(400, "Not saved: " + (film_name(subject(key)["kind"]) if t.get("editable") else "TV Shows backup") + " isn't connected to CardForge.")
    b = t.get("beside")  # a movie: also beside the movie, when its folder can be reached
    if t.get("off") and not (b and b["reachable"]) and not M.mediux_folder_ok():
        # a show or season poster with no Backup folder goes beside the show in TV Shows, and to Mediux Upload if that's set
        kind = subject(key)["kind"]
        if kind == "collection":
            raise HTTPException(400, "Nowhere to save it: set Collections backup in Settings → Folders.")
        raise HTTPException(400, "Nowhere to save it: " + ((b or {}).get("note") or ("set Movies backup in Settings → Folders." if kind == "movie"
                            else "set a TV Shows backup or Mediux Upload folder in Settings → Folders.")))
    there = [t["shown"]] if t["exists"] else []
    there += [b["shown"]] if b and b["exists"] else []
    if there and not body.get("replace"):
        raise HTTPException(409, f"There's already a poster at {' and '.join(there)}.")
    data, warn = _render_full(key)
    if t.get("no_folder"):
        t = target(key, create=True)
    if not t.get("off"):
        render.save_bytes(data, t["path"])
    beside, beside_note = None, (b or {}).get("note") or ""
    if b and b["reachable"]:
        try:
            render.save_bytes(data, b["path"])
            beside = b["shown"]
        except OSError as ex:
            beside_note = f"Couldn't write it there: {ex.strerror or ex}."
    # a copy for Mediux (replaced without asking, like the cards' copies), only when Mediux Upload is set and there
    mx_path, mediux = mediux_target(key, t) if M.mediux_folder_ok() else ("", None)
    if settings.mediux_on() and not mx_path:
        warn = warn + ["Not saved to Mediux Upload: the folder isn't reachable."]
    if mx_path:
        try:
            render.save_bytes(data, mx_path)
        except OSError as ex:
            mediux, warn = None, warn + [f"Not saved to Mediux Upload: {ex.strerror or ex}."]
    _film_forget()  # a movie or collection poster file may have been written: the library tabs look again
    store(key, saved_at=time.strftime("%Y-%m-%d %H:%M"), saved_to=t["shown"], saved_beside=beside, saved_mediux=mediux)
    tick_saved(key)
    if key.startswith(("movie-", "collection-")) or re.fullmatch(r"tv-\d+(-s\d+)?", key):  # the tile shows the poster just saved
        try:
            M.write_whole(thumb_path(key), make_thumb(data))
            _TV_URL.clear()
            if key.startswith("tv-"):  # what the thumbnail was made from: the poster just saved in the Posters folder
                k = parse_key(key)
                local = _season_local(k["sid"], k["season"]) if k["kind"] == "season" else t["path"]
                _set_sig(key, _sig(local) if local and os.path.isfile(local) else "online")
        except OSError:
            pass
    return {"written": t["shown"], "mediux": mediux, "beside": beside, "beside_note": beside_note if b else "", "beside_label": (b or {}).get("label") or "", "warnings": warn,
            **({"z_created": t["z_created"]} if t.get("z_created") else {})}


@router.get("/api/poster/{key}/poster.jpg")
def api_poster_download(key: str):
    data, _ = _render_full(key)
    sub = subject(key)
    name = re.sub(r"\s+", " ", _WIN_BAD.sub("", sub["title"] + (f" - {sub['label']}" if sub.get("label") else "")
                                           + (f" ({sub['year']})" if sub.get("year") and sub["kind"] == "movie" else ""))).strip()
    from urllib.parse import quote
    return Response(data, media_type="image/jpeg",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name + '.jpg')}", "Cache-Control": "no-store"})


# ================================================================ the media server (Plex, Jellyfin or Emby)
def _media_item(srv, sub: dict):
    n = srv.name
    if sub["kind"] in ("show", "season"):
        ref = M.media_show_ref(sub["sid"])
        show = srv.find_show(ref)
        if not show:
            raise LookupError(f"{n} has no show called “{ref['title']}” (set the {n} title in the show settings).")
        return show if sub["kind"] == "show" else srv.find_season(show, sub["season"])
    if sub["kind"] == "movie":
        hit = srv.find_movie(sub["tmdb"])
        if hit is None:
            raise LookupError(f"{n} has no movie matched to TMDB {sub['tmdb']} (“{sub['title']}”).")
        return hit
    hit = srv.find_collection(sub["title"])
    if hit is None:
        raise LookupError(f"{n} has no collection called “{sub['title']}”.")
    return hit


_ARTWORK = re.compile(r"(?i)^(poster|folder|cover|default|landscape|thumb|banner|backdrop|fanart|season[ ._-]?\d*[ ._-]?(poster)?|season-specials-poster|.*-poster)\.(jpe?g|png|webp|tbn)$")


def _local_copies(sub: dict) -> tuple[dict, str]:
    """(copies, problem): for Emby only, {path: bytes} of the artwork files beside the videos (poster.jpg, folder.jpg, Season01.jpg,
    season01-poster.jpg … in the show's or movie's folder and in the folders directly inside it). Emby deletes the item's current local
    image file when a poster is sent to it (Emby 4.10.2, during the call itself; Jellyfin 12.4.0 keeps it; it removed only the one file it
    used, not the others), so they are read first and any that went are put back afterwards. `problem` says why the files couldn't be listed."""
    try:
        t = tv_beside_target(sub) if sub["kind"] in ("show", "season") else beside_target(sub) if sub["kind"] == "movie" else None
    except Exception as ex:
        return {}, f"couldn't look up the folder of the saved poster files ({type(ex).__name__})"
    if not t or not t.get("path"):
        return {}, ""  # a collection, or a folder that isn't in TV Shows / Movies: no saved file beside the videos to protect
    root = os.path.dirname(t["path"])
    out, problem = {}, ""
    try:
        dirs = [root] + [e.path for e in os.scandir(root) if e.is_dir()]
        for d in dirs:
            for e in os.scandir(d):
                if e.is_file() and _ARTWORK.match(e.name) and e.stat().st_size <= 30_000_000:
                    with open(e.path, "rb") as f:
                        out[e.path] = f.read()
    except OSError as ex:
        problem = f"couldn't read the saved poster files ({type(ex).__name__})"
    return out, problem


@router.post("/api/poster/{key}/plex")
def api_poster_plex(key: str):
    """Uploads the poster to the media server (Plex, Jellyfin or Emby) for that show, season, movie or collection.
    The route keeps its name, "plex", so the page's calls and the saved "sent" times stay as they were."""
    srv = mediaserver.active()
    name = mediaserver.server_name()
    if srv is None:
        raise HTTPException(400, f"{name} isn't set up (Settings → Connections).")
    data, _ = _render_full(key)
    sub = subject(key)
    kept, warnings = {}, []
    if srv.kind == "emby":  # only Emby deletes the item's local image file when a poster is sent (see _local_copies)
        kept, why = _local_copies(sub)
        if why:
            warnings.append("Emby may remove the saved poster file beside the video, and CardForge " + why + ".")
    try:
        item = _media_item(srv, sub)
        srv.upload_poster(item, data)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except Exception as ex:  # in plain words where it's a common case; otherwise the server's own message (key hidden)
        msg = srv.explain(ex, "poster", sub)
        print(f"CardForge: Send to {name} ({key}) failed: {type(ex).__name__}: {msg}", flush=True)
        raise HTTPException(M.UPSTREAM, msg)
    finally:
        for path, old in kept.items():  # whatever the server did, the saved file is still there (an existing file is never overwritten)
            if not os.path.exists(path):
                try:
                    render.save_bytes(old, path)
                    _film_forget()  # a poster file beside the movie is back
                    activitylog.add("plex", f"{name} removed {os.path.basename(path)}; CardForge put it back.", "info", sub.get("title") or "")
                except OSError as ex:
                    msg = f"{name} removed {os.path.basename(path)} and CardForge couldn't put it back ({type(ex).__name__})."
                    print(f"CardForge: {msg}", flush=True)
                    activitylog.add("plex", msg, "warn", sub.get("title") or "")
                    warnings.append(f"Couldn't put back {os.path.basename(path)}.")
    store(key, plex_at=time.strftime("%Y-%m-%d %H:%M"))
    return {"plex": f"Sent to {name}: {sub['title']}" + (f" · {sub['label']}" if sub.get("label") else ""), "warnings": warnings}


# ================================================================ finding movies and collections
@router.get("/api/poster-search")
def api_poster_search(q: str, kind: str = "movie"):
    if kind not in ("movie", "collection") or not q.strip():
        raise HTTPException(400, "Search for a movie or a collection")
    j = _tmdb(f"/search/{kind}", query=q.strip(), include_adult="false")
    out = []
    for r in j.get("results", [])[:40]:
        title = r.get("title") or r.get("name") or ""
        year = (r.get("release_date") or "")[:4]
        out.append({"key": f"{kind}-{r['id']}", "title": title, "year": year,
                    "poster": _img(r["poster_path"]) if r.get("poster_path") else None})
    return out


@router.get("/api/posters")
def api_posters_list():
    """Every poster worked on so far, newest first."""
    d = os.path.join(settings.DATA, "posters")
    out = []
    if os.path.isdir(d):
        for f in os.listdir(d):
            if f.endswith(".json"):
                j = M.read_json(os.path.join(d, f), {})
                out.append({"key": f[:-5], "title": j.get("title"), "thumb": j.get("thumb"), "saved_at": j.get("saved_at"), "saved_to": j.get("saved_to"),
                            "plex_at": j.get("plex_at"), "edited_at": j.get("edited_at")})
    out.sort(key=lambda x: x.get("edited_at") or "", reverse=True)
    return out
