"""Card renderer: draws a title card from a recipe (JSON) with Pillow.

A recipe describes one show's look. Coordinates are in card pixels.

{
  "name": "Episode Card v2",
  "width": 1280, "height": 720,
  "overlays": [ {"image": "v2-gradient.png", "x": 0, "y": 218, "blend": "hard_light", "opacity": 0.85} ],
  "title": {
    "font": "OPTIKabelBoldCondensed.otf", "size": 62.95, "tracking": 12,
    "color": "#00A2FF", "caps": true, "align": "center", "x": 640,
    "one_line": {"baseline": 607.35}, "two_lines": {"baseline": 539.38, "leading": 67.31},
    "max_width": 1120, "min_scale": 0.6,
    "shadows": [ {"dx": 4, "dy": 4, "color": "#000000", "opacity": 1, "blur": 0} ]
  },
  "texts": [ {"text": "Season {season}", "font": "...", "size": 27.3, "tracking": 66,
              "color": "#CFCFCF", "caps": true, "align": "right", "x": 620, "baseline": 646.85,
              "shadows": []} ]
}

tracking is in 1/1000 em (Photoshop units). caps uppercases the text.
Overlay blends: normal, multiply, screen, hard_light, overlay, linear_light.
Text placeholders (a show set to "Series" reads "Season" as "Series" in any text that holds {season}): {season} {episode} {season2} {episode2} {show} {title}.
"""
from __future__ import annotations

import copy
import io
import json
import math
import os
import threading
import unicodedata
import re
from collections import OrderedDict
from functools import lru_cache

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, features

from . import activitylog

FONT_DIRS = [os.environ.get("FONTS_DIR", "/data/fonts"), os.path.join(os.path.dirname(__file__), "builtin", "fonts")]
ASSET_DIRS = [os.environ.get("ASSETS_DIR", "/data/assets"), os.path.join(os.path.dirname(__file__), "builtin", "assets")]
LAYOUT = ImageFont.Layout.RAQM if features.check("raqm") else ImageFont.Layout.BASIC
FALLBACK_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def find_file(name: str, dirs: list[str]) -> str | None:
    if not name:
        return None
    if os.path.isabs(name) and os.path.exists(name):
        return name
    for d in dirs:
        p = os.path.join(d, name)
        if os.path.exists(p):
            return p
    return None


@lru_cache(maxsize=64)
def _font(path: str, size100: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size100 / 100, layout_engine=LAYOUT)


_UNHINTED: dict = {}


def unhinted(font: ImageFont.FreeTypeFont) -> ImageFont.FreeTypeFont:
    """Same font with its hinting instructions removed. Some fonts (e.g. DS9.ttf) carry hinting code that
    makes FreeType fail with 'code overflow' at certain sizes; without it they draw normally."""
    path = getattr(font, "path", None)
    if not path:
        return font
    if path not in _UNHINTED:
        out = os.path.join(os.environ.get("DATA_DIR", "/data"), "imgcache", "unhinted", os.path.basename(path))
        if not os.path.exists(out) or os.path.getmtime(out) < os.path.getmtime(path):
            from fontTools.subset import Options, Subsetter
            from fontTools.ttLib import TTFont
            tt = TTFont(path)
            opts = Options(hinting=False, glyph_names=True, notdef_outline=True, name_IDs=["*"],
                           name_languages=["*"], layout_features=["*"], legacy_kern=True)
            sub = Subsetter(opts)
            sub.populate(unicodes=list(tt.getBestCmap() or {}))
            sub.subset(tt)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            tt.save(out)
        _UNHINTED[path] = out
    return ImageFont.truetype(_UNHINTED[path], font.size, layout_engine=LAYOUT)


_ps_index: dict = {}


def font_index(refresh: bool = False) -> dict:
    """Map lower-case PostScript name, full name and file name -> font file path.
    A refresh builds a new map and swaps it in whole, so a card being drawn at the same moment
    (requests run in parallel) never sees a half-built map and falls back to the stand-in font."""
    global _ps_index
    if _ps_index and not refresh:
        return _ps_index
    try:
        from fontTools.ttLib import TTFont, TTCollection
    except ImportError:
        TTFont = None
    idx: dict = {}
    for d in FONT_DIRS:
        if not os.path.isdir(d):
            continue
        for f in os.listdir(d):
            if not f.lower().endswith((".ttf", ".otf", ".ttc")):
                continue
            p = os.path.join(d, f)
            idx.setdefault(f.lower(), p)
            idx.setdefault(os.path.splitext(f)[0].lower(), p)
            if TTFont:
                try:
                    fonts = TTCollection(p).fonts if f.lower().endswith(".ttc") else [TTFont(p, lazy=True)]
                    for tt in fonts:
                        for rec in tt["name"].names:
                            if rec.nameID in (4, 6):
                                idx.setdefault(rec.toUnicode().strip().lower(), p)
                except Exception as ex:  # that font is just not findable by its internal names
                    activitylog.add_once("errors", f"Font names not read from {f}: {ex.__class__.__name__}", "warn")
    for k, p in list(idx.items()):  # the same names with spaces/dashes ignored (exact names are tried first)
        idx.setdefault("~" + squash(os.path.splitext(k)[0] if k.endswith((".ttf", ".otf", ".ttc")) else k), p)
    _ps_index = idx
    return _ps_index


def font_display_name(path: str) -> str:
    """The font's own name (e.g. "Akbar Plain"), not its file name."""
    try:
        from fontTools.ttLib import TTFont, TTCollection
        tt = TTCollection(path).fonts[0] if path.lower().endswith(".ttc") else TTFont(path, lazy=True)
        nt = tt["name"]
        full = (nt.getDebugName(4) or "").strip()  # full name (English record first)
        if full and not ("-" in full and " " not in full):  # skip PostScript-style names like "Foo-Bold"
            return full
        fam, sub = nt.getDebugName(16) or nt.getDebugName(1), nt.getDebugName(17) or nt.getDebugName(2)
        if fam:
            return f"{fam} {sub}".strip() if sub and sub.lower() != "regular" else fam
    except Exception as ex:  # falls back to the file name below
        activitylog.add_once("errors", f"Font name not read from {os.path.basename(path)}: {ex.__class__.__name__}", "warn")
    return os.path.splitext(os.path.basename(path))[0]


def squash(name: str) -> str:
    """A font name with only its letters and digits: Photoshop writes "TSS-Scrubs-Logo" for a font that
    calls itself "TSS Scrubs Logo", so names are also compared with spaces, dashes and underscores ignored."""
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def resolve_font(name: str) -> str | None:
    idx = font_index()
    return find_file(name, FONT_DIRS) or idx.get((name or "").lower()) \
        or idx.get((name or "").lower().replace(" ", "-")) or idx.get("~" + squash(name))


def get_font(name: str, size: float, warn: list) -> ImageFont.FreeTypeFont:
    path = resolve_font(name)
    if not path:
        warn.append(f"Font not found: {name} (put it in the fonts folder). Using a stand-in.")
        path = FALLBACK_FONT if os.path.exists(FALLBACK_FONT) else None
        if not path:
            return ImageFont.load_default(size)
    return _font(path, int(round(size * 100)))


def hex_rgb(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


MINI = "mini"  # Show settings → Seasons are called "Miniseries" (saved as series_word "mini"): always just "Miniseries", never a number


def reword_season(text: str, series=True) -> str:
    """"Season" -> "Series" for a show whose seasons are called series (Show settings → Seasons are called), keeping the
    letter case (SEASON -> SERIES, Season -> Series) and the plural ("Seasons" -> "Series": the word is the same).
    series MINI ("mini"): "Season {season}" -> "Miniseries" (the number after it goes: a miniseries needs no season but the first)
    and any other "Season" -> "Miniseries", case kept. series False: the text as it is. The one place that decides how a season is named."""
    if not series:
        return text
    word = "miniseries" if series == MINI else "series"
    if series == MINI:
        text = re.sub(r"(?i)(?<!\{)\bseasons?\b\s*\{season2?\}", lambda m: "MINISERIES" if m.group(0)[:6].isupper() else "miniseries" if m.group(0)[:6].islower() else "Miniseries", text)
    return re.sub(r"(?i)(?<!\{)\bseasons?\b(?!\})", lambda m: word.upper() if m.group(0).isupper() else word if m.group(0).islower() else word.capitalize(), text)


def season_name(n: int, series=False) -> str:
    """A season's name in plain words for a list or label: "Season 3", "Series 3", "Miniseries" (any number); Specials for 0."""
    if n == 0:
        return "Specials"
    if series == MINI:
        return "Miniseries"
    return f"{reword_season('Season', series)} {n}"


def fill_template(t: str, ctx: dict) -> str:
    try:
        return t.format(**ctx)
    except (KeyError, IndexError, ValueError):
        return t


# ------------------------------------------------------------------ text
_CMAPS: dict = {}


def _cmap(font) -> dict | None:
    path = getattr(font, "path", None)
    if not path:
        return None
    if path not in _CMAPS:
        try:
            from fontTools.ttLib import TTFont
            with TTFont(path, lazy=True, fontNumber=getattr(font, "index", 0) or 0) as f:
                _CMAPS[path] = dict(f.getBestCmap() or {})  # code point -> glyph name
        except Exception:
            _CMAPS[path] = None
    return _CMAPS[path]


# combining accent -> its stand-alone (spacing) form, drawn over/under the plain letter
_SPACING = {"\u0308": "\u00a8", "\u0301": "\u00b4", "\u0300": "`", "\u0302": "\u02c6", "\u0303": "\u02dc",
            "\u030a": "\u02da", "\u0304": "\u00af", "\u030c": "\u02c7", "\u0306": "\u02d8", "\u0327": "\u00b8"}


# punctuation a font may lack -> the plainer forms to try instead, in order
_PUNCT = {"\u2019": "'\u2018`", "\u2018": "'\u2019`", "\u201c": "\"\u201d", "\u201d": "\"\u201c",
          "\u2032": "'\u2019", "\u2033": "\"\u201d", "\u00b4": "'\u2019", "`": "'\u2018",
          "\u2013": "-", "\u2014": "-", "\u2026": None, "\u00a0": " "}


_OPENS_AFTER = set(" \t\n([{\u2014\u2013-/")


def smart_quotes(text: str, cm: dict | None) -> str:
    """Plain " and ' as opening or closing quotes, for fonts whose plain quote is drawn as a closing curly
    quote (it's the same glyph as their \u201d / \u2019, e.g. Krapopolis), so a quote that opens a word
    doesn't face the wrong way. Other fonts are left as they are."""
    if not cm:
        return text
    pairs = {q: (o, c) for q, o, c in (('"', "\u201c", "\u201d"), ("'", "\u2018", "\u2019"))
             if cm.get(ord(q)) and cm.get(ord(q)) == cm.get(ord(c)) and ord(o) in cm}
    if not pairs:
        return text
    out = []
    for i, ch in enumerate(text):
        if ch in pairs:
            opening = i == 0 or text[i - 1] in _OPENS_AFTER
            ch = pairs[ch][0 if opening else 1]
        out.append(ch)
    return "".join(out)


def _fix(text: str, font) -> tuple[str, dict, list]:
    """(text with plain letters for missing characters, {index: accent to draw on top}, missing chars)."""
    cm = _cmap(font)
    text = smart_quotes(text, cm)
    if not cm or all(ord(c) in cm or c.isspace() for c in text):
        return text, {}, []
    out, acc, missing = [], {}, []
    for c in text:
        if ord(c) in cm or c.isspace():
            out.append(c)
            continue
        if c in _PUNCT:  # e.g. a curly apostrophe the font doesn't have: its straight one
            alt = next((x for x in (_PUNCT[c] or "") if ord(x) in cm), None)
            if alt:
                out.append(alt)
                continue
            if c == "\u2026" and ord(".") in cm:
                out.extend("...")  # one list item per character, so accent positions stay right
                continue
        parts = unicodedata.normalize("NFD", c)
        if ord(parts[0]) in cm:
            sp = [_SPACING.get(m) for m in parts[1:]]
            if sp and all(a and ord(a) in cm for a in sp):
                acc[len(out)] = "".join(sp)
            else:
                missing.append(c)
            out.append(parts[0])
        else:
            out.append(c)
            missing.append(c)
    return "".join(out), acc, missing


def _ink(ch: str, font) -> tuple[float, float, float, float]:
    """Where a character's ink actually sits, relative to its origin on the baseline."""
    pad = int(font.size * 2)
    im = Image.new("L", (pad * 2, pad * 2), 0)
    ImageDraw.Draw(im).text((pad, pad), ch, font=font, fill=255, anchor="ls")
    bb = im.getbbox() or (pad, pad, pad, pad)
    return bb[0] - pad, bb[1] - pad, bb[2] - pad, bb[3] - pad


def glyph_safe(text: str, font, warn: list | None = None) -> str:
    """Text the font can draw: a missing accented letter becomes its plain letter (the accent is
    added separately by draw_line when the font has it on its own)."""
    t, _, missing = _fix(text, font)
    if missing and warn is not None:
        msg = f"The font has no {' '.join(sorted(set(missing)))}; used the plain letter instead."
        if msg not in warn:
            warn.append(msg)
    return t


# Photoshop's Optical kerning, as measured on the Fallout PSD's titles: a pair with more open space between the
# baseline and 1.025 em above it than a plain "nn" is pulled together (T-h, r-i, t-r), one with less is pushed
# apart. Open space per row is capped at 0.15 em (rows with no letter count as capped); units are 1/1000 em.
_OPTICAL_BAND, _OPTICAL_CAP, _OPTICAL_GAIN = 1025, 150.0, 1.17


@lru_cache(maxsize=512)
def _optical_profile(path: str, ch: str):
    """(left edge, right edge, advance) of a letter per row from the baseline up the band, at 1000 px/em."""
    f = ImageFont.truetype(path, 1000)
    img = Image.new("L", (3000, 1400), 0)
    ImageDraw.Draw(img).text((1000, 1300), ch, font=f, fill=255, anchor="ls")
    a = np.asarray(img)[1300 - _OPTICAL_BAND:1300] > 127
    has = a.any(axis=1)
    left = np.where(has, a.argmax(axis=1), np.nan) - 1000
    right = np.where(has, a.shape[1] - 1 - a[:, ::-1].argmax(axis=1), np.nan) - 1000
    return left, right, f.getlength(ch)


def _optical_space(path: str, a: str, b: str) -> float | None:
    la, ra, adv = _optical_profile(path, a)
    lb, rb, _ = _optical_profile(path, b)
    if np.isnan(ra).all() or np.isnan(lb).all():  # punctuation with nothing in that band: leave it alone
        return None
    gap = lb + adv - ra
    return float(np.where(np.isnan(gap), _OPTICAL_CAP, np.minimum(gap, _OPTICAL_CAP)).mean())


@lru_cache(maxsize=4096)
def optical_kern(path: str, a: str, b: str) -> float:
    """Extra space (1/1000 em, negative = closer) Optical kerning puts between letters a and b."""
    try:
        ref, here = _optical_space(path, "n", "n"), _optical_space(path, a, b)
    except Exception:
        return 0.0
    if ref is None or here is None:
        return 0.0
    return max(-80.0, min(40.0, _OPTICAL_GAIN * (ref - here)))


_ADV: dict = {}  # line_advances answers: fitting a title measures the same lines many times
_ADV_LOCK = threading.Lock()
_ADV_MAX = 4096


def kerning_mode(value) -> str:
    """The kerning choice as one of "" (the font's own pair spacing), "optical" or "off" (no pair spacing).
    Takes a text spec's "kerning" value, or the older True (optical) / False / None (the font's own)."""
    if value is True or value == "optical":
        return "optical"
    return "off" if value == "off" else ""


def line_advances(text: str, font, tracking_px: float, word_px: float = 0, optical="") -> list[float]:
    """x offset of each character, applying kerning (via pair lengths), tracking and word spacing.
    Tracking (letter spacing) goes only between two letters; word spacing only widens each space.
    optical: the kerning mode (see kerning_mode): "" the font's own pair spacing, "optical" Photoshop's Optical
    kerning (spacing worked out from the letter shapes) on top, "off" no pair spacing at all. True / False still work.
    The answer depends only on the font file (and its size), the text and these numbers, so it's kept (a copy is handed out)."""
    optical = kerning_mode(optical)
    path, size = getattr(font, "path", None), getattr(font, "size", None)
    key = None
    if isinstance(path, str) and size is not None:  # an unhinted copy has its own file, so its own entries
        try:
            st = os.stat(path)
            key = (path, st.st_mtime_ns, st.st_size, size, text, tracking_px, word_px, optical)
        except OSError:
            key = None
    if key is not None:
        with _ADV_LOCK:
            hit = _ADV.get(key)
        if hit is not None:
            return list(hit)
    out = _line_advances(text, font, tracking_px, word_px, optical)
    if key is not None:
        with _ADV_LOCK:
            if len(_ADV) >= _ADV_MAX:
                _ADV.pop(next(iter(_ADV)))
            _ADV[key] = tuple(out)
    return out


def _line_advances(text: str, font, tracking_px: float, word_px: float = 0, optical="") -> list[float]:
    text = glyph_safe(text, font)
    optical = kerning_mode(optical)
    path = getattr(font, "path", None) if optical == "optical" else None
    xs, x = [], 0.0
    for i, ch in enumerate(text):
        xs.append(x)
        if i + 1 < len(text):
            if optical == "off":  # no pair spacing: each letter moves on by its own width
                pair = font.getlength(text[i])
            else:
                pair = font.getlength(text[i] + text[i + 1]) - font.getlength(text[i + 1])
            near_space = text[i].isspace() or text[i + 1].isspace()
            x += pair + (0 if unicodedata.combining(text[i + 1]) or near_space else tracking_px)  # accents sit on their letter
            if path and not near_space and not unicodedata.combining(text[i + 1]):
                x += optical_kern(path, text[i], text[i + 1]) / 1000 * font.size
            if text[i].isspace():
                x += word_px
        else:
            x += font.getlength(ch)
    return xs + [x]


def line_width(text: str, font, tracking_px: float, word_px: float = 0, optical="") -> float:
    return line_advances(text, font, tracking_px, word_px, optical)[-1] if text else 0.0


def draw_line(mask: Image.Image, text: str, font, tracking_px: float, x: float, baseline: float, align: str,
              word_px: float = 0, optical=""):
    text, accents, _ = _fix(text, font)
    xs = line_advances(text, font, tracking_px, word_px, optical)
    w = xs[-1]
    x0 = x - w / 2 if align == "center" else (x - w if align == "right" else x)
    d = ImageDraw.Draw(mask)
    for i, (ch, off) in enumerate(zip(text, xs)):
        try:
            d.text((x0 + off, baseline), ch, font=font, fill=255, anchor="ls")
        except OSError:  # broken hinting in the font: draw with an unhinted copy
            font = unhinted(font)
            d.text((x0 + off, baseline), ch, font=font, fill=255, anchor="ls")
        for a in accents.get(i, ""):  # accent the font lacks on this letter: centre it above (cedilla below)
            bl, bt, br, bb = _ink(ch, font)
            al, at, ar, ab = _ink(a, font)
            gap = font.size * 0.06
            dy = (bb + gap - at) if a == "\u00b8" else (bt - gap - ab)
            dx = (bl + br) / 2 - (al + ar) / 2
            d.text((x0 + off + dx, baseline + dy), a, font=font, fill=255, anchor="ls")


def paint(canvas: Image.Image, mask: Image.Image, color: str, opacity: float = 1.0,
          dx: float = 0, dy: float = 0, blur: float = 0):
    m = mask
    if dx or dy:
        m = Image.new("L", mask.size, 0)
        m.paste(mask, (int(round(dx)), int(round(dy))))
    if blur:
        m = m.filter(ImageFilter.GaussianBlur(blur))
    if opacity < 1:
        m = m.point(lambda v: int(v * opacity))
    layer = Image.new("RGB", canvas.size, hex_rgb(color))
    canvas.paste(layer, (0, 0), m)


def paint_glow(canvas: Image.Image, mask: Image.Image, sh: dict):
    """A glow or shadow the way Photoshop draws one with Spread and/or Screen: Spread grows the letters by that
    share of the size (blur is half the size) and only the rest is softened; Screen lightens the picture
    and never darkens it. Checked against the Fallout PSD's own preview.
    Only the area around the letters is worked on (the whole card took ~5x longer to draw)."""
    blur, spread = float(sh.get("blur", 0) or 0), min(1.0, max(0.0, float(sh.get("spread", 0) or 0)))
    dx, dy = int(round(sh.get("dx", 0))), int(round(sh.get("dy", 0)))
    bb = mask.getbbox()
    if not bb:
        return
    grow = int(round(blur * 2 * spread))
    soft = blur * (1 - spread)
    pad = grow + int(soft * 4) + 4  # far enough that the glow has faded to nothing
    box = (max(0, bb[0] + dx - pad), max(0, bb[1] + dy - pad),
           min(canvas.width, bb[2] + dx + pad), min(canvas.height, bb[3] + dy + pad))
    if box[0] >= box[2] or box[1] >= box[3]:
        return
    # the letters (moved by dx, dy) inside that area, with the same margin around it so edges stay right
    m = Image.new("L", (box[2] - box[0] + 2 * pad, box[3] - box[1] + 2 * pad), 0)
    m.paste(mask.crop((box[0] - dx - pad, box[1] - dy - pad, box[2] - dx + pad, box[3] - dy + pad)), (0, 0))
    for _ in range(grow):  # repeated 3x3 steps grow exactly as far as one big square, much faster
        m = m.filter(ImageFilter.MaxFilter(3))
    if soft > 0:
        m = m.filter(ImageFilter.GaussianBlur(soft))
    m = m.crop((pad, pad, pad + box[2] - box[0], pad + box[3] - box[1]))
    a = np.asarray(m, dtype=np.float32)[..., None] / 255 * float(sh.get("opacity", 1))
    part = canvas.crop(box)
    c = np.asarray(part.convert("RGB"), dtype=np.float32) / 255
    g = np.array(hex_rgb(sh.get("color", "#000000")), dtype=np.float32) / 255
    out = 1 - (1 - c) * (1 - g * a) if sh.get("blend") == "screen" else c * (1 - a) + g * a
    img = Image.fromarray(np.round(out * 255).clip(0, 255).astype("uint8"))
    if canvas.mode == "RGBA":  # keep the canvas's own see-through parts
        img.putalpha(part.getchannel("A"))
    canvas.paste(img.convert(canvas.mode), box[:2])


def _bnum(v, default: float, lo: float, hi: float) -> float:
    """A number from a template that may hold anything: not a number, NaN or infinite gives the default, else it is held to lo..hi."""
    try:
        x = float(v)
    except Exception:
        return default
    if x != x or x in (float("inf"), float("-inf")):
        return default
    return min(hi, max(lo, x))


def _bcolour(c, default: str) -> tuple[int, int, int]:
    try:
        if isinstance(c, str) and re.fullmatch(r"#?[0-9a-fA-F]{6}", c.strip()):
            return hex_rgb(c.strip())
    except Exception:
        pass
    return hex_rgb(default)


def _box_blur(a: np.ndarray, r: int, axis: int) -> np.ndarray:
    """Mean over a window of 2r+1 along one axis (zero outside), by running sums: the cost doesn't grow with r."""
    if r <= 0:
        return a
    n = a.shape[axis]
    c = np.cumsum(np.pad(a, [(r + 1, r) if i == axis else (0, 0) for i in range(2)]), axis=axis, dtype=np.float64)
    hi = c[2 * r + 1:2 * r + 1 + n] if axis == 0 else c[:, 2 * r + 1:2 * r + 1 + n]
    lo = c[:n] if axis == 0 else c[:, :n]
    return ((hi - lo) / (2 * r + 1)).astype(np.float32)


def _gauss(a: np.ndarray, sigma: float) -> np.ndarray:
    """Gaussian blur of a float picture (Pillow's blur only takes 8-bit pictures, which would make the bevel's slopes step)."""
    if sigma < 0.3:
        return a
    if sigma <= 4:  # an exact kernel
        r = int(math.ceil(sigma * 3))
        k = np.exp(-(np.arange(-r, r + 1) ** 2) / (2 * sigma * sigma))
        k = (k / k.sum()).astype(np.float32)
        for axis in (0, 1):
            n = a.shape[axis]
            p = np.pad(a, [(r, r) if i == axis else (0, 0) for i in range(2)])
            out = np.zeros_like(a)
            for i, w in enumerate(k):
                out += w * (p[i:i + n] if axis == 0 else p[:, i:i + n])
            a = out
        return a
    r = max(1, int(round((math.sqrt(4 * sigma * sigma + 1) - 1) / 2)))  # three box blurs come out as a Gaussian
    for _ in range(3):
        a = _box_blur(_box_blur(a, r, 0), r, 1)
    return a


def _erode8(im: Image.Image, plus: bool) -> Image.Image:
    """One step of grey-scale erosion on an 8-bit mask (the smallest value among the neighbours; an erosion only produces
    values the mask already has, so 8 bits lose nothing). Plus: the pixel and its four neighbours. Square: the 3x3
    neighbourhood, done as a sideways pass then an up-and-down pass (the same result as MinFilter(3), which was five
    times slower here). Neighbours come from 1-px shifted copies with empty (0) shifted in at the border."""
    def darker_of(img, shifts):
        out = img
        for dx, dy in shifts:
            sh = Image.new("L", img.size, 0)
            sh.paste(img, (dx, dy))
            out = ImageChops.darker(out, sh)
        return out
    if plus:
        return darker_of(im, ((1, 0), (-1, 0), (0, 1), (0, -1)))
    return darker_of(darker_of(im, ((1, 0), (-1, 0))), ((0, 1), (0, -1)))


def paint_bevel(canvas: Image.Image, mask: Image.Image, bv: dict, opacity: float = 1.0):
    """Photoshop's Bevel & Emboss (inner bevel) on the letters: a height map from the letter shapes, shaded by a light
    at angle / altitude; the lit slopes get the highlight colour and the others the shadow colour, each with its own blend.
    Chisel hard and soft slope straight in from the edge for `size` pixels (the distance to the edge, measured with
    alternating square and plus-shaped steps, which gives Photoshop's eight-sided corners); smooth rounds the letters off.
    The slope is depth/100 whatever the size. Only the area around the letters is worked on. Values are held to
    sane ranges (Soften at most 16, as in Photoshop; a template zip or the editor's save does not check them), so nothing here can fail or run for long."""
    if not isinstance(bv, dict) or str(bv.get("style", "inner")).lower() != "inner":
        return
    size = _bnum(bv.get("size"), 4, 0, 250)
    if size < 1:
        return
    steps = max(1, int(round(size)))
    depth = _bnum(bv.get("depth"), 100, 1, 1000)
    soften = _bnum(bv.get("soften"), 0, 0, 16)
    opacity = _bnum(opacity, 1, 0, 1)  # the text's own opacity fades its effects
    angle = math.radians(_bnum(bv.get("angle"), 120, -3600, 3600))
    alt = math.radians(_bnum(bv.get("altitude"), 30, 0, 90))
    tech = bv.get("technique") if bv.get("technique") in ("smooth", "chisel_hard", "chisel_soft") else "smooth"
    down = bv.get("direction") == "down"
    bb = mask.getbbox()
    if not bb:
        return
    pad = int(steps + soften * 3 + 6)
    box = (bb[0] - pad, bb[1] - pad, bb[2] + pad, bb[3] + pad)
    mm = mask.crop(box)  # outside the card it is empty
    m = np.asarray(mm, dtype=np.float32) / 255
    if tech == "smooth":
        h = np.clip(_gauss(m, size / 2) * 2 - 1, 0, 1) * (m > 0)
    else:
        cur, total = mm, np.zeros(m.shape, np.uint16)  # 255 x 250 steps fits
        for k in range(steps):
            total += np.asarray(cur)
            if k + 1 < steps:
                cur = _erode8(cur, plus=bool(k % 2))
                if not cur.getbbox():  # nothing left: the rest would add nothing
                    break
        h = total.astype(np.float32) / (255 * steps)
        if tech == "chisel_soft":
            h = _gauss(h, size / 4) * (m > 0)
    if soften >= 0.3:
        h = _gauss(h, soften / 2) * (m > 0)
    h = h * (size * depth / 100) * (-1 if down else 1)  # height in pixels: the slope is depth/100
    gy, gx = np.gradient(h)
    nz = 1 / np.sqrt(gx * gx + gy * gy + 1)
    lx, ly, lz = math.cos(alt) * math.cos(angle), -math.cos(alt) * math.sin(angle), math.sin(alt)  # towards the light (picture y runs down)
    shade = (-gx * lx - gy * ly + lz) * nz - lz
    # a slope facing the light squarely only reaches 1 - sin(altitude), so the highlight is scaled up to count fully there
    # (measured against Photoshop's own render of two titles: without it the highlights came out 2.3x too weak)
    hi_gain = 1 / max(0.1, 1 - lz)
    cx0, cy0, cx1, cy1 = max(0, box[0]), max(0, box[1]), min(canvas.width, box[2]), min(canvas.height, box[3])
    if cx0 >= cx1 or cy0 >= cy1:
        return
    sl = (slice(cy0 - box[1], cy1 - box[1]), slice(cx0 - box[0], cx1 - box[0]))
    shade, inside = shade[sl], m[sl][..., None]
    part = canvas.crop((cx0, cy0, cx1, cy1))
    c = np.asarray(part.convert("RGB"), dtype=np.float32) / 255
    for key, sign, dcol, dblend in (("highlight", 1, "#FFFFFF", "screen"), ("shadow", -1, "#000000", "multiply")):
        d = bv.get(key) if isinstance(bv.get(key), dict) else {}
        col = np.array(_bcolour(d.get("color"), dcol), dtype=np.float32) / 255
        mode = str(d.get("blend", dblend)).lower()
        a = np.clip(shade * sign * (hi_gain if sign > 0 else 1), 0, 1)[..., None] * inside * _bnum(d.get("opacity"), 0.75, 0, 1) * opacity
        if mode == "screen":
            c = 1 - (1 - c) * (1 - col * a)
        elif mode == "multiply":
            c = c * (1 - a) + c * col * a
        else:
            c = c * (1 - a) + col * a
    img = Image.fromarray(np.round(c * 255).clip(0, 255).astype("uint8"))
    if canvas.mode == "RGBA":
        img.putalpha(part.getchannel("A"))
    canvas.paste(img.convert(canvas.mode), (cx0, cy0))


def text_block(canvas, spec: dict, lines: list[str], baselines: list[float], scale: float, warn: list,
               boxes: list | None = None, box_id: str = ""):
    size = spec["size"] * scale
    font = get_font(spec.get("font", ""), size, warn)
    track = spec.get("tracking", 0) / 1000 * size
    ax = spec.get("x", canvas.width / 2)
    hs = text_width(spec)
    # A squeezed title is drawn wider first (see below), so it can be wider than the card before the squeeze: draw it
    # on a mask with room on both sides, or its ends would be cut off.
    pad = canvas.width if hs < 1 else 0
    mask = Image.new("L", (canvas.width + 2 * pad, canvas.height), 0)
    ax_d = ax + pad
    # Photoshop's Horizontal Scale narrows the letters, not the spacing: draw the spacing
    for ln, bl in zip(lines, baselines):  # wider by the same factor, so it comes out right after the squeeze
        glyph_safe(ln, font, warn)
        draw_line(mask, ln, font, track / hs, ax_d, bl, spec.get("align", "center"), word_gap(spec, size) / hs,
                  kerning_mode(spec.get("kerning")))
    if hs != 1:  # Horizontal Scale: squeeze (or stretch) the drawn letters about the text's anchor point
        bb = mask.getbbox()
        part = None
        if bb:
            part = mask.crop(bb)
            part = part.resize((max(1, round(part.width * hs)), part.height), Image.LANCZOS)
        mask = Image.new("L", canvas.size, 0)
        if part is not None:
            mask.paste(part, (round(ax + (bb[0] - ax_d) * hs), bb[1]))
    if boxes is not None:
        bb = mask.getbbox()
        if bb:
            boxes.append({"id": box_id, "bbox": bb})
    st = spec.get("stroke") or {}
    pos, sw = st.get("position", "outside"), float(st.get("width", 2))
    outlined = bool(st) and pos != "inside" and st.get("opacity", 1) >= 0.5
    if spec.get("_boost", True) and not outlined:  # outlined text already stands out
        boost_contrast(canvas, mask, spec, size)
    for sh in spec.get("shadows", []):
        if sh.get("blend") == "color_burn":
            paint_burn(canvas, mask, sh)
        elif sh.get("spread") or sh.get("blend") == "screen":
            paint_glow(canvas, mask, sh)
        else:
            paint(canvas, mask, sh.get("color", "#000000"), sh.get("opacity", 1), sh.get("dx", 0), sh.get("dy", 0), sh.get("blur", 0))
    out_w = 0 if pos == "inside" else sw / 2 if pos == "center" else sw  # how far the stroke reaches outside the letters
    in_w = sw if pos == "inside" else sw / 2 if pos == "center" else 0   # ...and inside them
    if st and out_w >= 0.5:
        grown = mask.filter(ImageFilter.MaxFilter(int(round(out_w)) * 2 + 1))
        paint(canvas, grown, st.get("color", "#000000"), st.get("opacity", 1))
    if spec.get("gradient"):
        paint_gradient(canvas, mask, spec["gradient"], spec.get("opacity", 1))
    else:
        paint(canvas, mask, spec.get("color", "#FFFFFF"), spec.get("opacity", 1))
    if spec.get("texture"):  # a picture inside the letters (Photoshop: an image clipped to the text, or a Pattern Overlay)
        paint_texture(canvas, mask, spec["texture"], spec.get("opacity", 1), warn)
    if spec.get("bevel"):  # Bevel & Emboss: over the fill and the texture, under the inside part of the outline
        paint_bevel(canvas, mask, spec["bevel"], spec.get("opacity", 1))
    if st and in_w >= 0.5:  # the part of the stroke that lies over the letters' edges
        band = ImageChops.subtract(mask, mask.filter(ImageFilter.MinFilter(int(round(in_w)) * 2 + 1)))
        paint(canvas, band, st.get("color", "#000000"), st.get("opacity", 1))


def _lum(rgb) -> float:
    """WCAG relative luminance (linear light) of an sRGB colour."""
    def lin(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def boost_contrast(canvas: Image.Image, mask: Image.Image, spec: dict, size: float):
    """When the picture behind some light text is too bright (light text on a bright still), lay a soft
    dark glow behind it. Dark or coloured text is left alone. It aims for a WCAG
    contrast ratio of 3.5:1 and adds only as much as needed; text that already stands out is untouched."""
    bb = mask.getbbox()
    if not bb:
        return
    pad = int(size * 0.4) + 2
    x0, y0, x1, y1 = max(0, bb[0] - pad), max(0, bb[1] - pad), min(canvas.width, bb[2] + pad), min(canvas.height, bb[3] + pad)
    area = np.asarray(canvas.crop((x0, y0, x1, y1)).convert("RGB")).astype(float) / 255
    m = np.asarray(mask.crop((x0, y0, x1, y1)).filter(ImageFilter.MaxFilter(5))) > 40
    if m.sum() < 10:
        return
    lin = np.where(area <= 0.04045, area / 12.92, ((area + 0.055) / 1.055) ** 2.4)
    lum = 0.2126 * lin[..., 0] + 0.7152 * lin[..., 1] + 0.0722 * lin[..., 2]
    if spec.get("gradient"):
        stops = spec["gradient"].get("stops") or [[0, "#FFFFFF"]]
        txt = sum(_lum(hex_rgb(c)) for _, c in stops) / len(stops)
    else:
        txt = _lum(hex_rgb(spec.get("color", "#FFFFFF")))
    light_text = txt >= 0.18  # brighter than middle grey
    if not light_text:  # a light haze behind dark or coloured text looks like a smudge, not a shadow: leave it
        return
    bg = float(np.percentile(lum[m], 75 if light_text else 25))  # the brighter (or darker) parts behind it
    ratio = (max(txt, bg) + 0.05) / (min(txt, bg) + 0.05)
    if (light_text and bg > txt) or (not light_text and bg < txt):
        ratio = 1.0
    if ratio >= 3.5:
        return
    strength = min(0.9, (3.5 - ratio) / 2.0)
    glow = mask.filter(ImageFilter.MaxFilter(max(3, int(size * 0.1) | 1)))
    glow = glow.filter(ImageFilter.GaussianBlur(max(2.0, size * 0.18))).point(lambda v: min(255, int(v * 2)))  # dense near the letters, soft edge
    paint(canvas, glow, "#000000" if light_text else "#FFFFFF", strength)


def paint_burn(canvas: Image.Image, mask: Image.Image, sh: dict):
    """A Colour Burn shadow the way Photoshop draws it: the layer's opacity fades the shadow colour towards
    white, then burns the picture. With a black shadow that gives a solid dark core next to the letters
    and a short falloff, rather than a soft grey haze."""
    m = Image.new("L", mask.size, 0)
    m.paste(mask, (int(round(sh.get("dx", 0))), int(round(sh.get("dy", 0)))))
    if sh.get("blur"):
        m = m.filter(ImageFilter.GaussianBlur(sh["blur"]))
    bb = m.getbbox()
    if not bb:
        return
    a = np.asarray(m.crop(bb)).astype(float)[..., None] / 255 * sh.get("opacity", 1)
    c = np.array(hex_rgb(sh.get("color", "#000000")), dtype=float) / 255
    blend = 1 - a * (1 - c)  # shadow colour faded towards white by its opacity
    base = np.asarray(canvas.crop(bb).convert("RGB")).astype(float) / 255
    out = np.clip(1 - (1 - base) / np.maximum(blend, 1e-4), 0, 1)
    canvas.paste(Image.fromarray((out * 255 + 0.5).astype("uint8"), "RGB"), bb[:2])


def paint_gradient(canvas: Image.Image, mask: Image.Image, g: dict, opacity: float = 1.0):
    """Photoshop-style Gradient Overlay on text: linear or reflected, angle (90 = bottom to top), scale %,
    reversed, and aligned to the text (or the whole card)."""
    box = mask.getbbox() if g.get("aligned", True) else (0, 0, canvas.width, canvas.height)
    if not box:
        return
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    a = math.radians(g.get("angle", 90))
    dx, dy = math.cos(a), -math.sin(a)  # picture y runs down
    ys, xs = np.mgrid[y0:y1, x0:x1].astype(float)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    proj = (xs - cx) * dx + (ys - cy) * dy
    half = max(1e-6, (abs(w * dx) + abs(h * dy)) / 2 * g.get("scale", 100) / 100)
    t = np.abs(proj) / half if g.get("type") == "reflected" else (proj + half) / (2 * half)
    t = np.clip(t, 0, 1)
    if g.get("reversed"):
        t = 1 - t
    stops = sorted(g.get("stops") or [[0, "#000000"], [1, "#FFFFFF"]], key=lambda s: s[0])
    locs = [s[0] for s in stops]
    rgb = np.stack([np.interp(t, locs, [hex_rgb(s[1])[k] for s in stops]) for k in range(3)], axis=-1)
    tile = Image.fromarray(rgb.round().clip(0, 255).astype("uint8"), "RGB")
    m = mask.crop(box)
    op = opacity * g.get("opacity", 1)
    if op < 1:
        m = m.point(lambda v: int(v * op))
    canvas.paste(tile, (x0, y0), m)


def split_title(text: str, font, track: float, max_w: float, word: float = 0, optical="", n: int = 2) -> list[str]:
    """Two lines (or n = 3) split at the spaces that best balance the widths: the narrowest widest line."""
    words = text.split(" ")
    if len(words) < 2:
        return [text]
    n = min(n, len(words))
    best = None
    # every way to cut the words into n runs: the cut positions i < j (< k ...)
    cuts = [[i] for i in range(1, len(words))] if n == 2 else \
        [[i, j] for i in range(1, len(words) - 1) for j in range(i + 1, len(words))]
    for cut in cuts:
        edges = [0, *cut, len(words)]
        lines = [" ".join(words[a:b]) for a, b in zip(edges, edges[1:])]
        w = max(line_width(ln, font, track, word, optical) for ln in lines)
        if best is None or w < best[0]:
            best = (w, lines)
    return best[1]


def recase(text: str, spec: dict) -> str:
    """The text in the template's letter case: "case" is "upper", "lower" or absent (as written);
    the older "caps": true means upper."""
    case = spec.get("case") or ("upper" if spec.get("caps") else "")
    return text.upper() if case == "upper" else text.lower() if case == "lower" else text


def word_gap(spec: dict, size: float) -> float:
    """Extra width of each space, in pixels (word spacing is set in thousandths of the size, like tracking).
    Not set: twice the tracking, which is how Photoshop spaces words (its tracking lands on both sides of a
    space), so templates made before word spacing existed look exactly as they did."""
    ws = spec.get("word_spacing")
    if ws is None:
        ws = 2 * float(spec.get("tracking", 0) or 0)
    return float(ws or 0) / 1000 * size


def text_width(spec: dict) -> float:
    """Horizontal scale of the letters (Photoshop's Horizontal Scale), 1 = as the font draws them."""
    return min(4.0, max(0.1, float(spec.get("width", 100) or 100) / 100))


def layout_title(spec: dict, title: str, warn: list, canvas_w: int, max_lines: int = 2) -> tuple[list[str], float]:
    """Returns (lines, scale). A '|' or newline in the title forces the break. Titles are one or two lines; with
    max_lines 3 (a show's "Allow 3 lines of title"), one that wouldn't fit in two lines even at the smallest size
    is split into three."""
    raw = title.replace("\r", "")
    forced = "|" in raw or "\n" in raw
    parts = [p.strip() for p in raw.replace("\n", "|").split("|") if p.strip()] if forced else [raw.strip()]
    parts = [recase(p, spec) for p in parts]
    size = spec["size"]
    font = get_font(spec.get("font", ""), size, warn)
    hs = text_width(spec)
    track = spec.get("tracking", 0) / 1000 * size / hs  # as drawn before the squeeze (see text_block)
    # never wider than the room the title has on the card: a title centred near one edge (Fallout) stays on the card
    x, align, margin = float(spec.get("x", canvas_w / 2)), spec.get("align", "center"), canvas_w * 0.04
    room = {"left": canvas_w - x, "right": x}.get(align, 2 * min(x, canvas_w - x)) - margin
    max_w = min(spec.get("max_width", canvas_w * 0.85), max(room, canvas_w * 0.2)) / hs  # narrowed text fits more letters
    word = word_gap(spec, size) / hs
    opt = kerning_mode(spec.get("kerning"))
    if not forced and line_width(parts[0], font, track, word, opt) > max_w and spec.get("two_lines"):
        parts = split_title(parts[0], font, track, max_w, word, opt)
    widest = max(line_width(p, font, track, word, opt) for p in parts)
    min_scale = spec.get("min_scale", 0.6)
    if (not forced and max_lines >= 3 and len(parts) == 2 and widest > max_w and max_w / widest < min_scale):
        parts = split_title(" ".join(parts), font, track, max_w, word, opt, n=3)  # two lines can't fit it: three
        widest = max(line_width(p, font, track, word, opt) for p in parts)
    scale = 1.0
    if widest > max_w:
        scale = max(min_scale, max_w / widest)
        if scale == min_scale:
            warn.append("Title is too long even at the smallest size; add a | to split it"
                        + (" (or turn on Allow 3 lines of title in Show settings)." if max_lines < 3 else "."))
    return parts[:max_lines], scale


# ------------------------------------------------------------------ image
ZOOM_MIN, ZOOM_MAX = 0.1, 3.0  # 10% to 300% (the editors show zoom in percent)


def main_colour(img: Image.Image) -> tuple[int, int, int]:
    """The picture's most common colour (its pixels grouped into 16 colours, the biggest group's colour): fills the
    space around a picture zoomed below 100%."""
    small = img.convert("RGB").resize((64, 64), Image.BILINEAR)
    q = small.quantize(colors=16, method=Image.Quantize.MEDIANCUT)
    count, index = max(q.getcolors())
    pal = q.getpalette()
    return tuple(pal[index * 3:index * 3 + 3])


def cover(img: Image.Image, w: int, h: int, crop: dict | None) -> Image.Image:
    """Scale to cover w x h. crop = {zoom, x: -1..1, y: -1..1}: zoom 1 covers exactly; above 1 zooms in, and x / y pan
    within the spare area; below 1 the picture is smaller than the frame, x / y move it within the free space, and the
    space around it takes the picture's most common colour. shift (card pixels, + = right) slides the picture sideways
    past the card's edge, leaving black where it uncovers (e.g. under a template's dark gradient), to keep faces clear
    of a title."""
    crop = crop or {}
    zoom = min(ZOOM_MAX, max(ZOOM_MIN, float(crop.get("zoom", 1.0) or 1.0)))
    s = max(w / img.width, h / img.height) * zoom
    if zoom >= 1:
        nw, nh = max(w, round(img.width * s)), max(h, round(img.height * s))
        big = img.resize((nw, nh), Image.LANCZOS)
        px = (nw - w) / 2 * (1 + float(crop.get("x", 0))) - float(crop.get("shift", 0) or 0)
        py = (nh - h) / 2 * (1 + float(crop.get("y", 0)))
        return big.crop((round(px), round(py), round(px) + w, round(py) + h))  # outside the picture: black
    nw, nh = max(1, round(img.width * s)), max(1, round(img.height * s))
    small = img.resize((nw, nh), Image.LANCZOS)
    px = (nw - w) / 2 * (1 + float(crop.get("x", 0))) - float(crop.get("shift", 0) or 0)
    py = (nh - h) / 2 * (1 + float(crop.get("y", 0)))
    out = Image.new(img.mode, (w, h), main_colour(img) if img.mode == "RGB" else main_colour(img) + (255,))
    out.paste(small, (-round(px), -round(py)))
    return out


def blend(base: np.ndarray, top: np.ndarray, mode: str) -> np.ndarray:
    b, t = base / 255.0, top / 255.0
    if mode == "multiply":
        r = b * t
    elif mode == "screen":
        r = 1 - (1 - b) * (1 - t)
    elif mode == "hard_light":
        r = np.where(t <= 0.5, 2 * b * t, 1 - 2 * (1 - b) * (1 - t))
    elif mode == "overlay":
        r = np.where(b <= 0.5, 2 * b * t, 1 - 2 * (1 - b) * (1 - t))
    elif mode == "linear_light":  # Photoshop's Linear Light: base + 2 * top - 1
        r = np.clip(b + 2 * t - 1, 0, 1)
    else:
        r = t
    return r * 255.0


_TEX: dict = {}

# A big texture picture (a 42 MP one shown at a quarter size) takes a second or more to decode and shrink, again for
# every size and every restart. The shrunken result is kept as a lossless PNG in imgcache/texturetiles/ (disposable
# like the rest of imgcache). The file name holds a hash of the source's path, a hash of its time and size, and a hash
# of the scale and Pillow's version, so an edited picture, another scale or a new Pillow never reuses a wrong tile.
# PNG level 1: measured fastest to write (0.15 s) with a 0.04 s read for 1375x1925; lossless WebP drops the alpha channel.
_TILE_MIN_SRC_PX = 4_000_000
_TILE_LEVEL = 1
_TILE_MAX_FILES = 40
_TILE_MAX_BYTES = 200 * 1024 * 1024


def _tile_name(p: str, sc: float, st):
    import hashlib
    ph = hashlib.sha1(os.path.abspath(p).encode("utf-8", "surrogatepass")).hexdigest()[:16]
    mt = hashlib.sha1(f"{st.st_mtime_ns}|{st.st_size}".encode()).hexdigest()[:12]
    rest = hashlib.sha1(f"{sc!r}|{Image.__version__}|t1".encode()).hexdigest()[:12]
    return ph, mt, f"{ph}-{mt}-{rest}.png"


def _tile_dir() -> str:
    return os.path.join(os.environ.get("DATA_DIR", "/data"), "imgcache", "texturetiles")


def _tile_read(p: str, sc: float, st):
    """The kept shrunken texture, or None (no tile, or a bad one: then it is built as usual and rewritten)."""
    if sc == 1:
        return None
    try:
        f = os.path.join(_tile_dir(), _tile_name(p, sc, st)[2])
        if not os.path.isfile(f):
            return None
        with Image.open(f) as im:
            im.load()
            if im.mode != "RGBA":
                return None
            return im.copy()
    except Exception:
        return None


def _tile_prune(d: str, keep: str) -> None:
    """Keep the folder small: over _TILE_MAX_FILES tiles or _TILE_MAX_BYTES, the oldest go (never `keep`)."""
    rows = []
    for n in os.listdir(d):
        if n.endswith(".png") and not n.startswith("."):
            try:
                st = os.stat(os.path.join(d, n))
                rows.append([st.st_mtime, n, st.st_size])
            except OSError:
                pass
    rows.sort()
    total = sum(r[2] for r in rows)
    while rows and (len(rows) > _TILE_MAX_FILES or total > _TILE_MAX_BYTES):
        _, n, size = rows.pop(0)
        if n == keep:
            continue
        try:
            os.remove(os.path.join(d, n))
        except OSError:
            pass
        total -= size


def _tile_write(p: str, sc: float, img: Image.Image, src_px: int, st) -> None:
    """Keep the shrunken texture when the source is big. Never raises; writes only inside imgcache/texturetiles.
    `st` is the source's stat taken BEFORE it was read; if the file has changed since, nothing is kept."""
    if sc == 1 or src_px <= _TILE_MIN_SRC_PX or img.width * img.height >= src_px:
        return
    try:
        now = os.stat(p)
        if (now.st_mtime_ns, now.st_size) != (st.st_mtime_ns, st.st_size):
            return
        ph, mt, name = _tile_name(p, sc, st)
        d = _tile_dir()
        os.makedirs(d, exist_ok=True)
        tmp = os.path.join(d, f".{name}.{os.getpid()}.{threading.get_ident()}.part")
        try:
            img.save(tmp, "PNG", compress_level=_TILE_LEVEL)
            os.replace(tmp, os.path.join(d, name))
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
        for other in os.listdir(d):  # tiles of an older version of this same picture file
            if other.startswith(ph + "-") and not other.startswith(f"{ph}-{mt}-") and other.endswith(".png"):
                try:
                    os.remove(os.path.join(d, other))
                except OSError:
                    pass
        _tile_prune(d, name)
    except Exception:
        pass


def texture_layer(tex: dict, size: tuple[int, int], warn: list, centre: tuple[float, float] | None = None) -> Image.Image | None:
    """The texture picture over the whole card: scaled, placed at (x, y) and repeated to fill the card.
    A texture with "center" true (every one added in the editor since Dec 2026) is placed so that one copy of the
    picture is centred on `centre` (the middle of the text it fills), then moved by (x, y). Without "center"
    (older templates) (x, y) is the offset from the card's top-left corner, as always."""
    if not tex.get("center"):
        centre = None
    p = find_file(tex.get("image") or "", ASSET_DIRS)
    if not p:
        warn.append(f"Texture image not found: {tex.get('image')}")
        return None
    sc = max(0.01, float(tex.get("scale", 1) or 1))
    x0, y0 = round(float(tex.get("x", 0) or 0)), round(float(tex.get("y", 0) or 0))
    st = os.stat(p)  # once, before the picture is read: the keys below are about what was there at this moment
    if centre is not None:
        centre = (round(centre[0], 1), round(centre[1], 1))
    key = (p, st.st_mtime, size, sc, x0, y0, centre)
    if key in _TEX:
        return _TEX[key]
    img = _tile_read(p, sc, st)
    if img is None:
        img = Image.open(p).convert("RGBA")
        src_px = img.width * img.height
        if sc != 1:
            img = img.resize((max(1, round(img.width * sc)), max(1, round(img.height * sc))), Image.LANCZOS)
        _tile_write(p, sc, img, src_px, st)
    full = Image.new("RGBA", size, (0, 0, 0, 0))
    tw, th = img.size
    if centre is not None:
        x0, y0 = round(centre[0] - tw / 2 + x0), round(centre[1] - th / 2 + y0)
    for y in range(y0 % th - th if y0 % th else 0, size[1], th):
        for x in range(x0 % tw - tw if x0 % tw else 0, size[0], tw):
            full.paste(img, (x, y))
    if len(_TEX) > 8:
        _TEX.clear()
    _TEX[key] = full
    return full


def paint_texture(canvas: Image.Image, mask: Image.Image, tex: dict, opacity: float, warn: list):
    box = mask.getbbox() if tex.get("center") else None  # the letters' own box: the texture is centred on it
    layer = texture_layer(tex, canvas.size, warn, ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2) if box else None)
    if layer is None:
        return
    base = np.asarray(canvas, dtype=np.float64)
    arr = np.asarray(layer, dtype=np.float64)
    k = float(tex.get("tint_strength", 0) or 0)
    if k > 0 and tex.get("tint"):  # tint: towards one colour, keeping the texture's light and dark (white -> the colour)
        rgb = arr[..., :3]
        light = (rgb @ np.array([0.299, 0.587, 0.114]))[..., None] / 255.0
        tinted = light * np.array(hex_rgb(tex["tint"]), dtype=np.float64)
        arr = np.concatenate([rgb * (1 - k) + tinted * k, arr[..., 3:4]], axis=2)
    mixed = blend(base, arr[..., :3], tex.get("blend", "normal"))
    a = (arr[..., 3:4] / 255.0) * (np.asarray(mask, dtype=np.float64)[..., None] / 255.0) * float(tex.get("opacity", 1)) * opacity
    out = base * (1 - a) + mixed * a
    canvas.paste(Image.fromarray(np.clip(out + 0.5, 0, 255).astype("uint8"), "RGB"))


def black_to_clear(im: Image.Image) -> Image.Image:
    """A picture on black (broken glass, sparks, light leaks) with the black made see-through: each pixel's
    brightest channel becomes how solid it is, and its colour is brightened back to match, so the picture
    looks the same over black but shows the card through its dark parts."""
    a = np.asarray(im.convert("RGBA"), dtype=np.float32)
    rgb, alpha = a[..., :3], a[..., 3:4] / 255
    k = rgb.max(axis=2, keepdims=True) / 255  # 0 for pure black, 1 where any channel is at full
    out_rgb = np.where(k > 0, rgb / np.maximum(k, 1e-6), 0)
    out = np.concatenate([out_rgb, k * alpha * 255], axis=2)
    return Image.fromarray(np.clip(out + 0.5, 0, 255).astype("uint8"), "RGBA")


_TOPS: "OrderedDict[tuple, Image.Image]" = OrderedDict()  # decoded overlay pictures, as the editor redraws the card again and again
_TOPS_LOCK = threading.Lock()
_TOPS_MAX = 6
_TOPS_CAP = 4_000_000  # a picture (or window) bigger than this many pixels is not kept
_SIZES: "OrderedDict[tuple, tuple]" = OrderedDict()  # picture file -> its size, so a draw only stats the file


def _overlay_picture(p: str, black_clear: bool, sc: float, flip: bool) -> Image.Image:
    """An overlay's picture ready to lay over the card (black made see-through, resized, mirrored), kept for the same file, so a
    redraw doesn't decode it again. apply_overlay only reads it (crop, getchannel); nothing may draw on the one returned."""
    try:
        st = os.stat(p)
        key = (p, st.st_mtime_ns, st.st_size, black_clear, sc, flip)
    except OSError:
        key = None
    if key is not None:
        with _TOPS_LOCK:
            hit = _TOPS.get(key)
            if hit is not None:
                _TOPS.move_to_end(key)
                return hit
    top = Image.open(p).convert("RGBA")
    if black_clear:
        top = black_to_clear(top)
    if sc != 1:
        top = top.resize((max(1, round(top.width * sc)), max(1, round(top.height * sc))), Image.LANCZOS)
    if flip:  # mirrored, for a card whose text is on the other side
        top = top.transpose(Image.FLIP_LEFT_RIGHT)
    if key is not None and top.width * top.height <= _TOPS_CAP:
        with _TOPS_LOCK:
            _TOPS[key] = top
            _TOPS.move_to_end(key)
            while len(_TOPS) > _TOPS_MAX:
                _TOPS.popitem(last=False)
    return top


def _picture_size(p: str) -> tuple | None:
    """A picture's (width, height) from its file header, remembered for the same file (path, mtime, size)."""
    try:
        st = os.stat(p)
        key = (p, st.st_mtime_ns, st.st_size)
    except OSError:
        return None
    with _TOPS_LOCK:
        hit = _SIZES.get(key)
        if hit is not None:
            _SIZES.move_to_end(key)
            return hit
    try:
        with Image.open(p) as im:
            size = im.size
    except OSError:
        return None
    with _TOPS_LOCK:
        _SIZES[key] = size
        while len(_SIZES) > 32:
            _SIZES.popitem(last=False)
    return size


def _overlay_window(p: str, black_clear: bool, flip: bool, box: tuple) -> Image.Image | None:
    """Only the part of an unscaled overlay picture inside box (picture pixels, after mirroring), made ready like _overlay_picture
    makes the whole one. Cutting first gives the same pixels (black_to_clear works pixel by pixel) and is far less to process and
    hold for a big picture (the file is still decoded once per window). The window is kept (key as _overlay_picture's, plus the box)
    only when it is no bigger than _TOPS_CAP; a card over that size does not keep a full-card window."""
    try:
        st = os.stat(p)
        key = (p, st.st_mtime_ns, st.st_size, black_clear, flip, box)
    except OSError:
        key = None
    if key is not None:
        with _TOPS_LOCK:
            hit = _TOPS.get(key)
            if hit is not None:
                _TOPS.move_to_end(key)
                return hit
    with Image.open(p) as im:
        src = box
        if flip:  # mirrored picture's box -> the same pixels in the file, mirrored back after the cut
            src = (im.width - box[2], box[1], im.width - box[0], box[3])
        top = im.crop(src).convert("RGBA")
    if black_clear:
        top = black_to_clear(top)
    if flip:
        top = top.transpose(Image.FLIP_LEFT_RIGHT)
    if key is not None and top.width * top.height <= _TOPS_CAP:
        with _TOPS_LOCK:
            _TOPS[key] = top
            _TOPS.move_to_end(key)
            while len(_TOPS) > _TOPS_MAX:
                _TOPS.popitem(last=False)
    return top


def apply_overlay(canvas: Image.Image, ov: dict, warn: list) -> Image.Image:
    ox = oy = 0  # where the picture's top-left sits relative to its (x, y): non-zero when only a window of it is held
    if ov.get("image"):
        p = find_file(ov["image"], ASSET_DIRS)
        if not p:
            warn.append(f"Overlay image not found: {ov['image']}")
            return canvas
        sc = float(ov.get("scale", 1) or 1)  # pictures added in the editor can be resized (e.g. a big texture)
        top = None
        if sc == 1:
            pw, ph = _picture_size(p) or (0, 0)
            # a picture small enough to be kept whole stays on the whole-picture path (a drag in the editor hits its cache)
            if pw * ph > _TOPS_CAP:
                px, py = round(ov.get("x", 0)), round(ov.get("y", 0))
                box = (max(0, -px), max(0, -py), min(pw, canvas.width - px), min(ph, canvas.height - py))
                if box[0] >= box[2] or box[1] >= box[3]:
                    return canvas  # the picture is wholly off the card
                top = _overlay_window(p, bool(ov.get("black_clear")), bool(ov.get("flip")), box)
                ox, oy = box[0], box[1]
        if top is None:
            top = _overlay_picture(p, bool(ov.get("black_clear")), sc, bool(ov.get("flip")))
    else:  # parametric vertical gradient
        h = int(ov.get("height", canvas.height - ov.get("y", 0)))
        a0, a1 = ov.get("alpha_top", 0.0), ov.get("alpha_bottom", 1.0)
        ramp = np.linspace(a0, a1, h) ** ov.get("curve", 1.0)
        top = Image.new("RGBA", (canvas.width, h), hex_rgb(ov.get("color", "#000000")) + (0,))
        top.putalpha(Image.fromarray((np.tile(ramp[:, None], (1, canvas.width)) * 255).astype("uint8")))
    x, y = round(ov.get("x", 0)) + ox, round(ov.get("y", 0)) + oy
    # only the part of the card the picture's visible pixels cover is worked on (elsewhere nothing changes)
    ink = top.getchannel("A").getbbox()
    if not ink:
        return canvas
    x0, y0 = max(0, x + ink[0]), max(0, y + ink[1])
    x1, y1 = min(canvas.width, x + ink[2]), min(canvas.height, y + ink[3])
    if x0 >= x1 or y0 >= y1:
        return canvas
    base = np.asarray(canvas.crop((x0, y0, x1, y1)).convert("RGB"), dtype=np.float32)
    arr = np.asarray(top.crop((x0 - x, y0 - y, x1 - x, y1 - y)), dtype=np.float32)
    mixed = blend(base, arr[..., :3], ov.get("blend", "normal"))
    a = arr[..., 3:4] / 255.0 * float(ov.get("opacity", 1.0))
    out = base * (1 - a) + mixed * a
    canvas = canvas.convert("RGB")  # a new picture: the one passed in is left as it was
    canvas.paste(Image.fromarray(np.clip(out + 0.5, 0, 255).astype("uint8"), "RGB"), (x0, y0))
    return canvas


def gradient_band(ov: dict, w: int, h: int) -> tuple | None:
    """Where a drawn (parametric) gradient covers the card: its whole band, full width, from y down by height, kept on the card
    (x0, y0, x1, y1). Only for the editor's handle; apply_overlay draws the gradient itself."""
    y = round(ov.get("y", 0))
    x = round(ov.get("x", 0))
    hh = int(ov.get("height", h - ov.get("y", 0)))
    box = (max(0, x), max(0, y), min(w, x + w), min(h, y + hh))
    return box if box[0] < box[2] and box[1] < box[3] else None


_INK: dict = {}


def overlay_ink(ov: dict) -> tuple | None:
    """Where an image overlay's visible pixels sit on the card (x0, y0, x1, y1)."""
    p = find_file(ov.get("image") or "", ASSET_DIRS) if ov.get("image") else None
    if not p:
        return None
    key = (p, os.path.getmtime(p), bool(ov.get("black_clear")))
    if key not in _INK:
        with Image.open(p) as im:
            im = black_to_clear(im) if ov.get("black_clear") else im.convert("RGBA")
            _INK[key] = im.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
    bb = _INK[key]
    if not bb:
        return None
    x, y, sc = round(ov.get("x", 0)), round(ov.get("y", 0)), float(ov.get("scale", 1) or 1)
    return x + round(bb[0] * sc), y + round(bb[1] * sc), x + round(bb[2] * sc), y + round(bb[3] * sc)


# ------------------------------------------------------------------ main
_BASES: "OrderedDict[tuple, tuple]" = OrderedDict()
_BASES_LOCK = threading.Lock()
_BASES_MAX = 3


def _overlay_stamps(recipe: dict) -> tuple:
    """Each shown picture overlay's file and when it was last changed, so a replaced file is never served from the kept background."""
    out = []
    for ov in recipe.get("overlays") or []:
        if isinstance(ov, dict) and not ov.get("hidden") and ov.get("image"):
            p = find_file(ov["image"], ASSET_DIRS)
            try:
                st = os.stat(p) if p else None
            except OSError:
                st = None
            out.append((p, st.st_mtime_ns, st.st_size) if st else None)
    return tuple(out)


_ROW_DOTS = {".", "\u00b7", "\u2022", "-", "\u2013", "\u2014", "|"}


def _placed_size(ov: dict) -> tuple | None:
    """An image overlay's size on the card (file size times scale), read from the file's header only."""
    p = find_file(ov.get("image") or "", ASSET_DIRS) if ov.get("image") else None
    if not p:
        return None
    sz = _picture_size(p)
    if not sz:
        return None
    sc = float(ov.get("scale", 1) or 1)
    return sz[0] * sc, sz[1] * sc


def _specials_row(recipe: dict, w: float, h: float = 720) -> tuple[set, dict, set]:
    """For a Special (season 0) card: which text layers to leave out (the episode number and the dot between season and
    episode), where the label goes (index -> centre x, None = stays exactly as the template has it) and which picture
    overlays to leave out (a picture standing in for the dot). The recipe itself is not changed.
    A centre-aligned title: the label is centred on the title's x. Otherwise the label keeps its own align and x."""
    texts = recipe.get("texts", [])
    seas = lambda t: bool(re.search(r"\{season2?\}", t.get("text", "")))
    epis = lambda t: bool(re.search(r"\{episode2?\}", t.get("text", "")))
    live = [(i, t) for i, t in enumerate(texts) if not t.get("hidden") and not t.get("subline")]  # a sub-line is typed text: never part of the row
    skip = {i for i, t in live if epis(t) and not seas(t)}
    dots = [(i, t) for i, t in live if not seas(t) and not epis(t) and t.get("text", "").strip() in _ROW_DOTS]
    skip |= {i for i, _ in dots}
    spec = recipe.get("title") or {}
    on_title = spec.get("align", "center") == "center" and bool(spec)
    tx = float(spec.get("x", w / 2))
    centre: dict = {i: (tx if on_title else None) for i, t in live if seas(t)}
    # a picture standing in for the dot: small, between the season and episode layers, on their baseline band
    hide: set = set()
    sl = [t for _, t in live if seas(t) and not epis(t)]
    el = [t for _, t in live if epis(t) and not seas(t)]
    if sl and el:
        xs = [float(t.get("x", w / 2)) for t in sl + el]
        lo, hi = min(xs), max(xs)
        size = max(float(t.get("size", 30)) for t in sl + el)
        bls = [float(t.get("baseline", h * 0.9)) for t in sl + el]
        top, bot = min(bls) - 1.5 * size, max(bls) + 0.5 * size
        for i, ov in enumerate(recipe.get("overlays", [])):
            if ov.get("hidden") or not ov.get("image"):
                continue
            pw = _placed_size(ov)  # cheap size check first: a background or texture is never opened for its pixels
            if pw is None or pw[0] > hi - lo + 8 or pw[1] > 2.5 * size:
                continue
            ink = overlay_ink(ov)
            if (ink and ink[0] >= lo - 4 and ink[2] <= hi + 4 and ink[1] >= top and ink[3] <= bot
                    and (ink[3] - ink[1]) <= 2.5 * size):
                hide.add(i)
    return skip, centre, hide


def render(recipe: dict, still: Image.Image | None, ctx: dict, crop: dict | None = None,
           boxes: list | None = None, base_key: str | None = None) -> tuple[Image.Image, list]:
    """Draws a card. A template an enabled plugin has a special layout for (api.card_profile) is drawn by that plugin; every other template,
    and a plugin that is off or fails, by the normal layout below."""
    from . import plugins
    if not plugins.has_card_profiles() and not (isinstance(recipe, dict) and recipe.get("profile")) and not plugins.down_plugins():
        return _render_plain(recipe, still, ctx, crop, boxes, base_key)
    return plugins.render_card(recipe, still, ctx, crop, boxes, lambda: _render_plain(recipe, still, ctx, crop, boxes, base_key))


def _render_plain(recipe: dict, still: Image.Image | None, ctx: dict, crop: dict | None = None,
                  boxes: list | None = None, base_key: str | None = None) -> tuple[Image.Image, list]:
    warn: list[str] = []
    w, h = int(recipe.get("width", 1280)), int(recipe.get("height", 720))
    if recipe.get("char_map") and ctx.get("title"):  # Check font: replacements the template was told to make, before anything is drawn
        from .fontcheck import apply_char_map
        ctx = dict(ctx, title=apply_char_map(ctx["title"], recipe["char_map"]))
    hide_ov: set = set()
    if ctx.get("special"):  # decided on the template as it is, before any move to the other side (a moved picture would miss the row)
        hide_ov = _specials_row(recipe, w, h)[2]
    if ctx.get("gradient") in ("left", "right", "none"):  # this card's gradient, apart from its text
        recipe = to_gradient(recipe, ctx, w)
    if ctx.get("side") in ("left", "right", "center"):  # this card's text on the other side of the picture, or in the middle
        recipe = to_side(recipe, ctx, w, h)
    spec = recipe.get("title")

    # the texts, filled in. Each stays where the template puts it: "Season 5" right-aligned and
    # "Episode 22" left-aligned either side of a fixed centre dot (or a picture standing in for it).
    items = []
    skip, centre = _specials_row(recipe, w, h)[:2] if ctx.get("special") else (set(), {})
    for i, t in enumerate(recipe.get("texts", [])):
        if t.get("hidden") or i in skip:
            continue
        tpl = t.get("text", "")
        whole = False  # the label replaced this whole layer (so "Bonus Episode" is not pluralised)
        if i in centre:  # a Special has no episode number: its label stands alone, under the title
            t = dict(t, align="center", x=centre[i]) if centre[i] is not None else t
            if re.search(r"\{episode2?\}", tpl):
                tpl = "{season}"
                whole = True
        if ctx.get("special"):  # Season 0: "Season {season}" -> "Special"
            lab = (ctx.get("season_label") or "Special").replace("{", "{{").replace("}", "}}")
            tpl = re.sub(r"(?i)\bseason\s*\{season2?\}", lambda m: lab, tpl).replace("{season}", lab).replace("{season2}", lab)
        if ctx.get("series") and re.search(r"\{season2?\}", tpl):  # a show whose seasons are called series: "Season {season}" -> "Series {season}"
            tpl = reword_season(tpl, ctx["series"])  # True = Series, "mini" = Miniseries (no number)
        s = fill_template(tpl, ctx)
        if ctx.get("plural") and not whole and "{episode}" in t.get("text", ""):  # "Episode 1-2" -> "Episodes 1-2"
            s = re.sub(r"(?i)\b(episode)\b(?!s)", lambda m: m.group(1) + ("S" if m.group(1).isupper() else "s"), s)
        s = recase(s, t)
        if s:
            items.append((i, t, s))

    # The card as it stands before any text is drawn (the picture, its effects and the overlays) is kept when the caller names the
    # picture (base_key): the template editor redraws the card for every text change, and the background hasn't changed.
    cached, base = None, None
    if base_key is not None and not ctx.get("side") and not ctx.get("gradient"):
        base = (base_key, w, h, still is None, boxes is not None, json.dumps(crop, sort_keys=True, default=str),
                json.dumps(recipe.get("image"), sort_keys=True, default=str), json.dumps(recipe.get("overlays"), sort_keys=True, default=str),
                _overlay_stamps(recipe), tuple(sorted(hide_ov)))
        with _BASES_LOCK:
            cached = _BASES.get(base)
            if cached is not None:
                _BASES.move_to_end(base)
    if cached is not None:
        canvas = cached[0].copy()
        warn.extend(cached[2])
        if boxes is not None:
            boxes.extend(copy.deepcopy(cached[1]))
    else:
        w0, b0 = len(warn), len(boxes) if boxes is not None else 0
        if still is None:
            canvas = Image.new("RGB", (w, h), (40, 40, 40))
            warn.append("No still chosen.")
        else:
            canvas = cover(still.convert("RGB"), w, h, crop)
            fx = recipe.get("image", {})
            if fx.get("blur"):
                canvas = canvas.filter(ImageFilter.GaussianBlur(fx["blur"]))
            if fx.get("brightness", 1) != 1:
                from PIL import ImageEnhance
                canvas = ImageEnhance.Brightness(canvas).enhance(fx["brightness"])
        for i, ov in enumerate(recipe.get("overlays", [])):
            if not ov.get("hidden") and i not in hide_ov:
                canvas = apply_overlay(canvas, ov, warn)
                ink = overlay_ink(ov) if boxes is not None else None
                if ink:  # where the picture's visible part sits, for the editor; "big" ones (gradients) aren't draggable
                    boxes.append({"id": f"ov{i}", "bbox": list(ink),
                                  "big": (ink[2] - ink[0]) * (ink[3] - ink[1]) > 0.5 * w * h})
                elif not ov.get("image") and boxes is not None:  # a drawn gradient: its band across the card, so the editor can resize it (no pixels change)
                    band = gradient_band(ov, w, h)
                    if band:
                        boxes.append({"id": f"ov{i}", "bbox": list(band), "big": (band[2] - band[0]) * (band[3] - band[1]) > 0.5 * w * h})
        if base is not None:
            with _BASES_LOCK:
                _BASES[base] = (canvas.copy(), copy.deepcopy(boxes[b0:]) if boxes is not None else [], list(warn[w0:]))
                _BASES.move_to_end(base)
                while len(_BASES) > _BASES_MAX:
                    _BASES.popitem(last=False)

    if spec and ctx.get("title"):
        tlines, scale = layout_title(spec, ctx["title"], warn, w, int(ctx.get("max_lines", 2)))
        if len(tlines) == 1:
            bls = [spec.get("one_line", {}).get("baseline", h * 0.84)]
        else:
            tl = spec.get("two_lines", {})
            first = tl.get("baseline", h * 0.75)
            lead = tl.get("leading", spec["size"] * 1.07) * scale
            last = first + tl.get("leading", spec["size"] * 1.07)
            one = spec.get("one_line", {}).get("baseline")
            if one is not None and abs(first - one) < 1:
                # the later lines hang below (season line above the title, e.g. Fallout): line 1 stays exactly
                # where a one-line title sits, even when the title is shrunk to fit
                bls = [first + lead * i for i in range(len(tlines))]
            elif len(tlines) == 3:  # three lines (a show that allows them): the bottom line stays put, the others grow upwards
                bls = [last - 2 * lead, last - lead, last]
            else:  # the second line grows upwards from the season line: the bottom line stays put
                bls = [last - lead, last] if scale < 1 else [first, last]
        under = [u for u in spec.get("under", []) if not u.get("hidden")]
        for k, u in enumerate(under):  # stacked layers beneath the title (the shadow goes under the lowest)
            layer = dict(spec, font=u.get("font", spec.get("font")), color=u.get("color", spec.get("color")),
                         x=spec.get("x", w / 2) + u.get("dx", 0) * scale, stroke=u.get("stroke"), texture=u.get("texture"),
                         shadows=spec.get("shadows", []) if k == 0 else [], bevel=None,
                         _boost=False)  # stacked layers are the template's own outline: no extra glow
            text_block(canvas, layer, tlines, [b + u.get("dy", 0) * scale for b in bls], scale, warn)
        boost = recipe.get("boost_contrast", True)
        text_block(canvas, dict(spec, shadows=[], _boost=False) if under else dict(spec, _boost=boost), tlines, bls, scale, warn, boxes, "title")

    boost = recipe.get("boost_contrast", True)
    for i, t, s in items:
        t = dict(t, _boost=boost)
        text_block(canvas, t, [s], [t.get("baseline", h * 0.9)], 1.0, warn, boxes, f"text{i}")
    return canvas, warn


# ------------------------------------------------------------------ smaller drawing (thumbnails)
SCALED_UNKNOWN: list = [None]  # the last key scaled_recipe did not know (the scaled-render test reads it); only ever read by the caller that just got None

_S_TOP = {"name", "notes", "imported_from", "label", "boost_contrast", "char_map", "width", "height", "overlays", "texts", "title", "image"}
_S_OVERLAY_PLAIN = {"image", "label", "blend", "opacity", "hidden", "flip", "black_clear", "alpha_top", "alpha_bottom", "curve", "color", "name", "kind"}
_S_OVERLAY_PX = {"x", "y", "height"}
_S_TEXT_PLAIN = {"text", "label", "font", "tracking", "word_spacing", "color", "caps", "case", "align", "opacity", "kerning", "width",
                 "hidden", "min_scale", "name", "subline"}
_S_TEXT_PX = {"size", "x", "baseline", "leading", "max_width"}
_S_SHADOW_PLAIN = {"color", "opacity", "blend", "spread"}
_S_SHADOW_PX = {"dx", "dy", "blur"}
_S_STROKE_PLAIN = {"position", "color", "opacity"}
_S_GRADIENT_PLAIN = {"type", "angle", "stops", "scale", "reversed", "aligned", "opacity", "blend", "name"}
_S_BEVEL_PLAIN = {"style", "technique", "depth", "direction", "angle", "altitude", "highlight", "shadow"}
_S_TEXTURE_PLAIN = {"image", "blend", "opacity", "tint", "tint_strength", "name", "center"}


def scaled_recipe(recipe: dict, f: float) -> dict | None:
    """The template with everything that is a size or a place on the card multiplied by f (0 < f < 1), so a small preview can be drawn
    directly at its own size instead of at full size and then shrunk (a card takes much longer to draw the larger it is).
    Strict: a key it doesn't know how to scale (something a later version of CardForge added, a plugin's own layout) gives None
    and the caller draws at full size, so a template is never drawn wrongly because of it. SCALED_UNKNOWN[0] says which key."""
    SCALED_UNKNOWN[0] = None

    def no(why):
        SCALED_UNKNOWN[0] = why
        raise ValueError(why)

    def px(v):
        return v * f if isinstance(v, (int, float)) and not isinstance(v, bool) else v

    def only(d, plain, pxs, where, extra=()):
        for k in d:
            if k not in plain and k not in pxs and k not in extra:
                no(f"{where}.{k}")
        return {k: (px(v) if k in pxs else v) for k, v in d.items() if k not in extra}

    def shadow(sh, where):
        return only(sh, _S_SHADOW_PLAIN, _S_SHADOW_PX, where)

    def stroke(st, where):
        d = only(st, _S_STROKE_PLAIN, {"width"}, where)
        # a missing width means 2 px (text_block), so it is scaled too; and an outline is never thinner than one pixel (an outside stroke of 0.5 px
        # would draw nothing: the grow is whole pixels), a "center" one two (half of it lies each side)
        w = d["width"] if "width" in d else 2 * f
        d["width"] = w if float(st.get("width", 2) or 0) <= 0 else max(w, 2.0 if st.get("position") == "center" else 1.0)
        return d

    def texture(t, where):
        d = only(t, _S_TEXTURE_PLAIN, {"x", "y", "scale"}, where)
        d["scale"] = float(t.get("scale", 1) or 1) * f  # a missing scale is 1 (texture_layer)
        return d

    def text(t, where, title=False):
        keys_dict = {"shadows", "stroke", "gradient", "texture", "bevel", "one_line", "two_lines", "under"}
        d = only(t, _S_TEXT_PLAIN, _S_TEXT_PX, where, extra=keys_dict)
        if "shadows" in t:
            d["shadows"] = [shadow(x, where + ".shadows") for x in t["shadows"]]
        if "stroke" in t:
            d["stroke"] = stroke(t["stroke"], where + ".stroke") if t["stroke"] else t["stroke"]
        if "gradient" in t:
            d["gradient"] = only(t["gradient"], _S_GRADIENT_PLAIN, set(), where + ".gradient") if t["gradient"] else t["gradient"]
        if "texture" in t:
            d["texture"] = texture(t["texture"], where + ".texture") if t["texture"] else t["texture"]
        if "bevel" in t:
            bv = t["bevel"]
            if bv and not isinstance(bv, dict):
                no(where + ".bevel")
            if bv:
                d["bevel"] = only(bv, _S_BEVEL_PLAIN, {"size", "soften"}, where + ".bevel")
                for k in ("highlight", "shadow"):
                    if isinstance(bv.get(k), dict):
                        d["bevel"][k] = only(bv[k], {"color", "blend", "opacity"}, set(), where + ".bevel." + k)
            else:
                d["bevel"] = bv
        for k in ("one_line", "two_lines"):
            if k in t:
                d[k] = only(t[k], set(), {"baseline", "leading"}, where + "." + k)
        if "under" in t:
            d["under"] = []
            for u in t["under"]:
                uu = only(u, {"font", "color", "hidden", "name"}, {"dx", "dy"}, where + ".under", extra={"stroke", "texture"})
                if "stroke" in u:
                    uu["stroke"] = stroke(u["stroke"], where + ".under.stroke") if u["stroke"] else u["stroke"]
                if "texture" in u:
                    uu["texture"] = texture(u["texture"], where + ".under.texture") if u["texture"] else u["texture"]
                d["under"].append(uu)
        return d

    try:
        if not isinstance(recipe, dict) or not 0 < f < 1:
            return None
        for k in recipe:
            if k not in _S_TOP:
                no(k)
        out = {k: v for k, v in recipe.items() if k not in ("width", "height", "overlays", "texts", "title", "image")}
        out["width"] = max(1, round(int(recipe.get("width", 1280)) * f))
        out["height"] = max(1, round(int(recipe.get("height", 720)) * f))
        out["overlays"] = []
        for i, ov in enumerate(recipe.get("overlays") or []):
            d = only(ov, _S_OVERLAY_PLAIN, _S_OVERLAY_PX | {"scale"}, f"overlays[{i}]")
            if ov.get("image"):
                d["scale"] = float(ov.get("scale", 1) or 1) * f  # a picture is drawn smaller by its own scale
            elif "scale" in ov:
                no(f"overlays[{i}].scale")
            out["overlays"].append(d)
        out["texts"] = [text(t, f"texts[{i}]") for i, t in enumerate(recipe.get("texts") or [])]
        if "title" in recipe:
            out["title"] = text(recipe["title"], "title", True) if recipe["title"] else recipe["title"]
        if "image" in recipe:
            out["image"] = only(recipe["image"] or {}, {"brightness"}, {"blur"}, "image")
        return out
    except ValueError:
        return None


def recipe_fonts(r: dict) -> set:
    """Every font a template uses (title, stacked title layers, other texts)."""
    t = r.get("title") or {}
    out = {t.get("font")} | {u.get("font") for u in t.get("under", [])} | {x.get("font") for x in r.get("texts", []) if not x.get("hidden")}
    return {f for f in out if f}


def text_box(recipe: dict, ctx: dict) -> tuple | None:
    """Where the card's text (title and season/episode line) ends up, from a quick text-only render."""
    boxes: list = []
    render(dict(recipe, overlays=[]), None, {k: v for k, v in ctx.items() if k not in ("side", "gradient")}, None, boxes)
    bbs = [b["bbox"] for b in boxes if not str(b["id"]).startswith("ov")]
    if not bbs:
        return None
    return min(b[0] for b in bbs), min(b[1] for b in bbs), max(b[2] for b in bbs), max(b[3] for b in bbs)


def _mirror_overlay(ov: dict, w: int) -> None:
    p = find_file(ov.get("image") or "", ASSET_DIRS) if ov.get("image") else None
    if not p:
        return  # drawn gradients span the card
    with Image.open(p) as im:
        iw = im.width * float(ov.get("scale", 1) or 1)
    ov["flip"] = not ov.get("flip")
    ov["x"] = w - ov.get("x", 0) - iw


def _edge_overlays(recipe: dict, ctx: dict, w: int) -> list:
    """The overlays that hug one side of the card (a gradient darkening the text's side): not inside the text block, not across the
    whole card (scanlines). [(overlay, "left" | "right")]."""
    box = text_box(recipe, ctx)
    out = []
    for ov in recipe.get("overlays", []):
        ink = overlay_ink(ov) if ov.get("image") and not ov.get("hidden") else None
        if not ink or ink[2] - ink[0] >= w * 0.9:
            continue
        if box and ink[0] >= box[0] - 4 and ink[2] <= box[2] + 4 and ink[1] >= box[1] - 4 and ink[3] <= box[3] + 4:
            continue
        out.append((ov, "right" if (ink[0] + ink[2]) / 2 > w / 2 else "left"))
    return out


def natural_gradient(recipe: dict, ctx: dict) -> str | None:
    """Which side the template's gradient is on ("left" / "right"), or None when it has none."""
    sides = {sd for _, sd in _edge_overlays(recipe, ctx, int(recipe.get("width", 1280)))}
    return sides.pop() if len(sides) == 1 else None


def to_gradient(recipe: dict, ctx: dict, w: int) -> dict:
    """The template with its gradient on ctx["gradient"] ("left", "right" or "none"), whatever side the text is on."""
    import json
    edge = _edge_overlays(recipe, ctx, w)
    if not edge or all(sd == ctx["gradient"] for _, sd in edge):
        return recipe
    r = json.loads(json.dumps(recipe))
    for ov, sd in _edge_overlays(r, ctx, w):
        if ctx["gradient"] == "none":
            ov["hidden"] = True
        elif sd != ctx["gradient"]:
            _mirror_overlay(ov, w)
    return r


def natural_side(recipe: dict, ctx: dict) -> str | None:
    """Which side the template puts the text: "left", "right", or None when it's centred."""
    from . import plugins
    claimed, side = plugins.card_natural_side(recipe, ctx)
    if claimed:  # a plugin's own layout says where its text sits
        return side
    w = int(recipe.get("width", 1280))
    box = text_box(recipe, ctx)
    if not box:
        return None
    cx = (box[0] + box[2]) / 2
    return None if abs(cx - w / 2) < w * 0.08 else ("right" if cx > w / 2 else "left")


def to_side(recipe: dict, ctx: dict, w: int, h: int) -> dict:
    """The template with its text block moved to ctx["side"]: the block lands in the mirror-image spot, keeping its
    own alignment; pictures that sit inside the block (a centre dot) move with it, and the others (a gradient
    darkening the text's side) are mirrored. "center": the block moves to the middle and those others are left out."""
    import json
    box = text_box(recipe, ctx)
    if not box:
        return recipe
    cx = (box[0] + box[2]) / 2
    centre = ctx["side"] == "center"
    if abs(cx - w / 2) < w * 0.08 or (not centre and ("right" if cx > w / 2 else "left") == ctx["side"]):
        return recipe
    dx = w / 2 - cx if centre else (w - box[2]) - box[0]
    r = json.loads(json.dumps(recipe))
    if r.get("title"):
        r["title"]["x"] = r["title"].get("x", w / 2) + dx
    for t in r.get("texts", []):
        t["x"] = t.get("x", w / 2) + dx
    for ov in r.get("overlays", []):
        ink = overlay_ink(ov) if ov.get("image") else None
        if ink and ink[0] >= box[0] - 4 and ink[2] <= box[2] + 4 and ink[1] >= box[1] - 4 and ink[3] <= box[3] + 4:
            ov["x"] = ov.get("x", 0) + dx  # part of the text block
            continue
        if ctx.get("gradient") in ("left", "right", "none"):
            continue  # this card says where its gradient goes: to_gradient decides, not the text
        if not (ink and ink[2] - ink[0] < w * 0.9) and centre:
            continue  # a picture across the whole card (scanlines) stays
        if centre:
            ov["hidden"] = True  # a picture that darkens the text's own side has no side to darken in the middle
            continue
        _mirror_overlay(ov, w)
    return r


def context(show: str, season: int, episode: int, title: str, episode_label: str | None = None) -> dict:
    return {"show": show, "season": season, "episode": episode_label or episode,
            "season2": f"{season:02d}", "episode2": f"{episode:02d}", "title": title}


SAVE_QUALITY = 95  # the default JPEG quality of saved cards and posters; Settings → Folders → Saved picture quality can change it (settings.save_quality())


def jpg_bytes(img: Image.Image) -> bytes:
    """A saved card's or poster's JPEG: quality from Settings (settings.save_quality(), default 95 = SAVE_QUALITY, Tristan's choice 2 Dec 2026: about 40-50% of the size of quality 100), full colour
    detail (no 4:2:0, which smears coloured edges), marked as made by CardForge."""
    from . import settings
    buf = io.BytesIO()
    ex = Image.Exif()
    ex[0x0131] = "CardForge"  # EXIF Software
    img.save(buf, "JPEG", quality=settings.save_quality(), subsampling=0, optimize=True,
             exif=ex.tobytes(), comment=b"Made with CardForge")
    return buf.getvalue()


def save_bytes(data: bytes, path: str):
    """Write a file in one go (a half-written card is never left behind)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def contact_sheet(items: list[tuple[str, Image.Image]], cols: int = 4, tw: int = 480) -> Image.Image:
    th = round(tw * 9 / 16)
    rows = (len(items) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * (tw + 10) + 10, rows * (th + 34) + 10), (24, 24, 24))
    d = ImageDraw.Draw(sheet)
    lab = ImageFont.truetype(FALLBACK_FONT, 16) if os.path.exists(FALLBACK_FONT) else ImageFont.load_default()
    for i, (label, im) in enumerate(items):
        x, y = 10 + (i % cols) * (tw + 10), 10 + (i // cols) * (th + 34)
        sheet.paste(im.resize((tw, th), Image.LANCZOS), (x, y))
        d.text((x, y + th + 6), label[:60], font=lab, fill=(220, 220, 220))
    return sheet
