"""Turn a PSD card template into a CardForge style.

- Text layers become the title (layers named like title / title_1_line / title_2_lines)
  or info text (everything else). "Season 1" / "Episode 3" become {season} / {episode}.
- A text layer whose name contains "shadow" becomes a shadow of the matching text
  (offset = its position difference, colour = its colour).
- Visible pixel layers above the bottom image become overlay images with their blend
  mode and opacity. The bottom-most pixel/smart layer (or one named image / still /
  background / photo / screenshot) is treated as the episode still and skipped.
- Layer effects (drop shadow, outer glow, stroke) are carried over where possible.
"""
from __future__ import annotations

import math
import os

import numpy as np
import re

from PIL import Image
from psd_tools import PSDImage

from . import activitylog

BLENDS = {"NORMAL": "normal", "MULTIPLY": "multiply", "SCREEN": "screen", "HARD_LIGHT": "hard_light",
          "OVERLAY": "overlay", "LINEAR_LIGHT": "linear_light", "PASS_THROUGH": "normal"}
IMAGE_NAMES = re.compile(r"image|still|background|photo|screenshot|thumb|frame", re.I)


def _hex(vals) -> str:
    v = list(vals)
    if len(v) == 4:  # ARGB 0..1
        v = v[1:]
    return "#" + "".join(f"{max(0, min(255, round(c * 255))):02X}" for c in v)


def _color_from_desc(c) -> str:
    try:
        return "#%02X%02X%02X" % tuple(int(round(float(c[k]))) for k in (b"Rd  ", b"Grn ", b"Bl  "))
    except Exception:
        return "#000000"


def _text_spec(layer) -> dict:
    ed, rs = layer.engine_dict, layer.resource_dict
    ss = ed["StyleRun"]["RunArray"][0]["StyleSheet"]["StyleSheetData"]
    fonts = [str(f["Name"]).strip("'\"") for f in rs["FontSet"]]
    xx, xy, yx, yy, tx, ty = layer.transform
    scale = math.hypot(yx, yy) or 1.0
    size = float(ss.get("FontSize", 30)) * scale * float(ss.get("VerticalScale", 1) or 1)  # Vertical Scale: shorter letters
    try:
        just = int(ed["ParagraphRun"]["RunArray"][0]["ParagraphSheet"]["Properties"].get("Justification", 0))
    except Exception:
        just = 0
    align = {0: "left", 1: "right", 2: "center"}.get(just, "left")
    color = "#FFFFFF"
    fc = ss.get("FillColor")
    if fc is not None:
        try:
            color = _hex([float(v) for v in fc["Values"]])
        except Exception as ex:  # keeps white when the layer's colour can't be read
            activitylog.add_once("errors", f"PSD text colour not read, white used: {ex.__class__.__name__}", "warn")
    spec = {
        "font": fonts[int(ss.get("Font", 0))] if fonts else "",
        "size": round(size, 2),
        "tracking": int(ss.get("Tracking", 0) or 0),
        # Horizontal Scale in the Character panel, times any sideways stretch of the layer (Free Transform)
        "width": round(float(ss.get("HorizontalScale", 1) or 1) / float(ss.get("VerticalScale", 1) or 1)
                       * (math.hypot(xx, xy) / scale) * 100, 1),
        "color": color,
        "caps": int(ss.get("FontCaps", 0) or 0) == 2,
        "align": align,
        "x": round(float(tx), 2),
        "baseline": round(float(ty) - float(ss.get("BaselineShift", 0) or 0) * scale, 2),
    }
    # the gap down to line 2 is set by line 2's own leading (each line can carry a different one)
    try:
        text, runs, lens = str(ed["Editor"]["Text"]).strip("'"), ed["StyleRun"]["RunArray"], list(ed["StyleRun"]["RunLengthArray"])
        brk, pos, s2 = text.replace("\\r", "\r").find("\r") + 1, 0, ss
        for run, n in zip(runs, lens):
            if 0 < brk < pos + n:
                s2 = run["StyleSheet"]["StyleSheetData"]
                break
            pos += n
    except Exception:
        s2 = ss
    leading = s2.get("Leading") or ss.get("Leading")
    if leading and not s2.get("AutoLeading", ss.get("AutoLeading", True)):
        spec["leading"] = round(float(leading) * scale, 2)
    # box (paragraph) text: transform origin is the box's top-left, not the baseline
    try:
        if ed["Rendered"]["Shapes"]["Children"][0]["ShapeType"] == 1:
            spec["baseline"] = round(float(layer.bbox[3]), 2)
            box = ed["Rendered"]["Shapes"]["Children"][0]["Cookie"]["Photoshop"]["BoxBounds"]
            if align == "center":
                spec["x"] = round(float(tx) + (float(box[0]) + float(box[2])) / 2 * scale, 2)
            elif align == "right":
                spec["x"] = round(float(tx) + float(box[2]) * scale, 2)
    except Exception as ex:  # keeps the point-text position when the box details can't be read
        activitylog.add_once("errors", f"PSD text box position not read: {ex.__class__.__name__}", "warn")
    return spec


STILL_NAMES = re.compile(r"(?i)\bS\d{1,2}E\d{1,3}\b|snapshot|screenshot|\.(mkv|mp4|avi|m4v|jpe?g|png|webp)\b|\bstill\b|\bframe\b")


EFFECT_NAMES = re.compile(r"(?i)scan|line|texture|grain|noise|pattern|gradient|vignette|overlay|dust|film|glow|light")


def _optical_kerning(psd, layer) -> bool:
    """True when the text is set to Optical kerning in Photoshop. EngineData says "AutoKerning" for both Metrics
    and Optical; the mode itself is only in the document's Txt2 block (style key 11: 0 none, 1 Metrics, 2 Optical),
    found through the layer's TextIndex."""
    from psd_tools.constants import Tag
    try:
        txt2 = psd._record.layer_and_mask_information.tagged_blocks.get_data(Tag.TEXT_ENGINE_DATA)
        idx = int(layer._record.tagged_blocks.get_data(Tag.TYPE_TOOL_OBJECT_SETTING).text_data[b"TextIndex"])
        default = txt2["1"]["2"].get("11", 1)
        runs = txt2["1"]["1"][idx]["0"]["6"]["0"]
        return int(runs[0]["0"]["0"]["6"].get("11", default)) == 2
    except Exception:
        return False


def _optical_matches(layer, spec: dict, w: int, h: int) -> bool:
    """Whether CardForge's Optical kerning comes closer to Photoshop's own render of this text than plain spacing.
    CardForge's version is fitted to Photoshop on one font, so each template is checked against its PSD."""
    from . import render
    text = str(layer.text or "").strip()
    if not text or "\r" in text or "\n" in text or not render.resolve_font(spec.get("font", "")):
        return False
    if spec.get("caps"):
        text = text.upper()
    try:
        im = layer.topil()
        ox, oy = layer.bbox[:2]
        alpha = np.asarray(im.getchannel("A")) > 127
    except Exception:
        return False
    ps = np.zeros((h, w), bool)
    part = alpha[max(0, -oy):h - oy, max(0, -ox):w - ox]
    ps[max(0, oy):max(0, oy) + part.shape[0], max(0, ox):max(0, ox) + part.shape[1]] = part
    plain = {k: v for k, v in spec.items() if k not in ("shadows", "stroke", "texture", "gradient", "kerning", "bevel")}
    miss = []
    for kern in ({}, {"kerning": "optical"}):
        canvas = Image.new("RGB", (w, h), "black")
        warn: list = []
        render.text_block(canvas, dict(plain, color="#FFFFFF", _boost=False, **kern), [text], [spec["baseline"]], 1.0, warn)
        if warn:
            return False
        miss.append(np.logical_xor(np.asarray(canvas.convert("L")) > 127, ps).sum())
    return miss[1] < miss[0] * 0.9  # clearly closer, not just as close


def _wants_shading(layer_name: str, extra: dict, notes_added: bool) -> bool:
    """Whether a title with effects we couldn't draw gets the look sampled from Photoshop's render. Not with a bevel carried over:
    the sampled colours hold Photoshop's own bevel, which would then be drawn twice."""
    return notes_added and "title" in layer_name.lower() and "bevel" not in extra


def _pick_bevel(t: dict, t2: dict | None, one_shaded: bool):
    """The title's bevel: from the one-line layer, else the two-line layer's, but not when the one-line layer's look was sampled."""
    return t.get("bevel") or (t2.get("bevel") if t2 and not one_shaded else None)


def _typed_caps(text) -> bool:
    """Text typed in capitals (two letters or more, every letter upper case): the card keeps it in capitals
    whatever the title is. Only the card import uses this (poster import and plugins read _text_spec as it is)."""
    letters = [c for c in str(text or "") if c.isalpha()]
    return len(letters) >= 2 and all(c.isupper() for c in letters)


def _stand_in_still(layer, img, w: int, h: int) -> bool:
    """A sample episode picture left in the PSD above the image layer (e.g. 'S01E03', a video snapshot):
    named like one, or an opaque picture covering (nearly) the whole card."""
    big = layer.width * layer.height >= w * h * 0.8
    if big and STILL_NAMES.search(layer.name or ""):
        return True
    if getattr(getattr(layer, "blend_mode", None), "name", "NORMAL") != "NORMAL":
        return False  # blended (e.g. a Screen "sparks" layer over the whole card): part of the design, not a sample still
    if layer.opacity < 255 or layer.has_effects() or EFFECT_NAMES.search(layer.name or ""):
        return False  # see-through, styled or named like an effect (e.g. Scanlines at 25%): part of the design
    if big:
        a = np.asarray(img.convert("RGBA").getchannel("A"))
        return float((a >= 250).mean()) > 0.97
    return False


def _rendered_shading(psd, layer, notes: list) -> dict | None:
    """For title effects CardForge can't draw (bevel, pattern, blended overlays): read the title's colour
    row by row from Photoshop's own render of the PSD and turn it into a top-to-bottom gradient."""
    try:
        merged = psd.topil()
        own = layer.topil()
        if merged is None or own is None:
            return None
        m = np.asarray(merged.convert("RGB").crop(layer.bbox)).astype(float)
        a = np.asarray(own.convert("RGBA").getchannel("A")) >= 200
        rows = [(y, m[y][a[y]].mean(axis=0)) for y in range(a.shape[0]) if a[y].sum() >= 3]
        if len(rows) < 4:
            return None
        top, bottom = rows[0][0], rows[-1][0]
        stops, seen = [], set()
        for k in range(9):  # nine evenly spaced samples from the bottom (0) to the top (1)
            y = bottom - (bottom - top) * k / 8
            yy, col = min(rows, key=lambda r: abs(r[0] - y))
            if yy in seen:
                continue
            seen.add(yy)
            stops.append([round(k / 8, 3), "#%02X%02X%02X" % tuple(int(round(v)) for v in col)])
        return {"type": "linear", "angle": 90, "scale": 100, "reversed": False, "aligned": True, "opacity": 1,
                "stops": stops}
    except Exception:
        return None


_OVERLAY_BLENDS = {
    "NORMAL": lambda p, c: c + 0 * p,
    "DARKEN": np.minimum, "LIGHTEN": np.maximum,
    "MULTIPLY": lambda p, c: p * c / 255, "SCREEN": lambda p, c: 255 - (255 - p) * (255 - c) / 255,
}


def _with_color_overlay(layer, img):
    """A picture layer with a Colour Overlay effect (normal, darken, lighten, multiply or screen): the effect baked
    into its pixels, see-through as before. E.g. Fallout's black-and-white scanlines with a green Darken overlay
    become black and green lines."""
    if not layer.has_effects():
        return img
    for e in layer.effects:
        mode = getattr(getattr(e, "blend_mode", None), "name", "NORMAL")
        if type(e).__name__ == "ColorOverlay" and getattr(e, "enabled", True) and mode in _OVERLAY_BLENDS:
            col = np.array([int(_color_from_desc(e.color).lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)], float)
            op = float(getattr(e, "opacity", 100)) / 100
            a = np.asarray(img).astype(float)
            a[..., :3] = a[..., :3] * (1 - op) + _OVERLAY_BLENDS[mode](a[..., :3], col) * op
            return Image.fromarray(a.clip(0, 255).round().astype("uint8"), "RGBA")
    return img


def _overlay_colour(base: str, co: dict) -> str:
    """The colour a Color Overlay effect gives flat text (normal or luminosity blend, at its opacity)."""
    b = [int(base.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
    o = [int(co["color"].lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
    if co["blend"] == "luminosity":  # the base's hue and saturation with the overlay's lightness (W3C SetLum)
        lum = lambda c: 0.3 * c[0] + 0.59 * c[1] + 0.11 * c[2]
        d = lum(o) - lum(b)
        c = [v + d for v in b]
        l, n, x = lum(c), min(c), max(c)
        if n < 0:
            c = [l + (v - l) * l / (l - n) for v in c]
        if x > 255:
            c = [l + (v - l) * (255 - l) / (x - l) for v in c]
        o = c
    a = co.get("opacity", 1)
    return "#%02X%02X%02X" % tuple(int(round(bv * (1 - a) + ov * a)) for bv, ov in zip(b, o))


def _gradient(e) -> dict | None:
    """Gradient Overlay effect -> {"type", "angle", "scale", "reversed", "aligned", "opacity", "stops"}."""
    g = e.gradient
    stops = []
    for c in g.get(b"Clrs") or []:
        col = c.get(b"Clr ")
        try:
            rgb = "#%02X%02X%02X" % tuple(int(round(float(col.get(k)))) for k in (b"Rd  ", b"Grn ", b"Bl  "))
        except Exception:
            rgb = _color_from_desc(col)
        stops.append([round(int(c.get(b"Lctn")) / 4096, 4), rgb])
    if not stops:
        return None
    kind = getattr(getattr(e, "type", None), "name", "LINEAR").lower()
    return {"type": "reflected" if kind == "reflected" else "linear", "angle": float(getattr(e, "angle", 90) or 0),
            "scale": float(getattr(e, "scale", 100) or 100), "reversed": bool(getattr(e, "reversed", False)),
            "aligned": bool(getattr(e, "aligned", True)), "opacity": round(float(getattr(e, "opacity", 100)) / 100, 2),
            "stops": stops}


_BEVEL_TECHNIQUES = {"SOFT_MATTE": "smooth", "PRECISE_MATTE": "chisel_hard", "SLOPE_LIMIT_MATTE": "chisel_soft"}
_BEVEL_BLENDS = {"SCREEN": "screen", "MULTIPLY": "multiply", "NORMAL": "normal"}


def _bevel(e, layer, notes: list | None) -> dict | None:
    """Bevel & Emboss effect -> the template's "bevel" (render.paint_bevel), or None when it isn't an inner bevel
    (outer, emboss, pillow emboss and stroke emboss are not drawn)."""
    style = getattr(getattr(e, "bevel_style", None), "name", "INNER_BEVEL")
    if style != "INNER_BEVEL":
        return None
    tech = _BEVEL_TECHNIQUES.get(getattr(getattr(e, "bevel_type", None), "name", ""), "smooth")
    down = getattr(getattr(e, "direction", None), "name", "STAMP_IN") == "STAMP_OUT"
    angle = float(getattr(e, "angle", 120) or 0)  # already the document's global angle when the effect uses global light
    alt = float(getattr(e, "altitude", 30) or 0)
    if getattr(e, "use_global_light", False):
        try:
            from psd_tools.constants import Resource
            g = e._image_resources.get_data(Resource.GLOBAL_ALTITUDE, None)
            if g is not None:
                alt = float(g)
        except Exception:
            pass

    def side(color, mode, opacity, default_color, default_blend):
        name = getattr(mode, "name", "")
        blend = _BEVEL_BLENDS.get(name)
        if blend is None:
            blend = default_blend
            if notes is not None and name:
                notes.append(f"'{layer.name}': its bevel's {name.lower().replace('_', ' ')} blend is drawn as normal")
        try:
            col = _color_from_desc(color) if color is not None else default_color
        except Exception:
            col = default_color
        return {"color": col, "blend": blend, "opacity": round(float(opacity) / 100, 3)}

    out = {"style": "inner", "technique": tech, "depth": float(getattr(e, "depth", 100) or 100),
           "direction": "down" if down else "up", "size": float(getattr(e, "size", 0) or 0),
           "soften": float(getattr(e, "soften", 0) or 0), "angle": angle, "altitude": alt,
           "highlight": side(getattr(e, "highlight_color", None), getattr(e, "highlight_mode", None),
                             getattr(e, "highlight_opacity", 50), "#FFFFFF", "normal"),
           "shadow": side(getattr(e, "shadow_color", None), getattr(e, "shadow_mode", None),
                          getattr(e, "shadow_opacity", 50), "#000000", "normal")}
    if notes is not None:
        try:
            contour = getattr(e, "contour", None)
            cname = str((contour or {}).get(b"Nm  ", "Linear")).strip("'\"")  # may arrive quoted, and ends in a NUL (sometimes spelt out)
            cname = re.sub(r"(\\x00|\x00)+$", "", cname).strip()
        except Exception:
            cname = "Linear"
        if cname and cname.lower() != "linear":
            notes.append(f"'{layer.name}': its bevel's gloss contour ({cname}) isn't reproduced (a straight slope is drawn)")
        if getattr(e, "use_shape", False):
            notes.append(f"'{layer.name}': its bevel's Contour (shape) isn't reproduced")
        if getattr(e, "use_texture", False):
            notes.append(f"'{layer.name}': its bevel's Texture isn't reproduced")
    return out


def _effects(layer, notes: list | None = None, pattern=None) -> tuple[list, dict | None, dict]:
    """(shadows, stroke, extra) where extra may hold "gradient" or "color" from overlay effects, or "texture"
    from a Pattern Overlay (pattern(effect, layer) turns one into a texture, or None if it can't)."""
    shadows, stroke, extra = [], None, {}
    if not layer.has_effects():
        return shadows, stroke, extra
    for e in layer.effects:
        if not getattr(e, "enabled", True):
            continue
        name = type(e).__name__
        try:
            if name in ("DropShadow", "OuterGlow"):
                dist = float(getattr(e, "distance", 0) or 0)
                ang = math.radians(float(getattr(e, "angle", 120) or 120))
                shadows.append({
                    "dx": round(-dist * math.cos(ang), 1) if name == "DropShadow" else 0,
                    "dy": round(dist * math.sin(ang), 1) if name == "DropShadow" else 0,
                    "blur": round(float(getattr(e, "size", 0) or 0) / 2, 1),
                    "color": _color_from_desc(e.color) if hasattr(e, "color") else "#000000",
                    "opacity": round(float(getattr(e, "opacity", 100)) / 100, 2),
                    **({"blend": "color_burn"} if getattr(getattr(e, "blend_mode", None), "name", "") == "COLOR_BURN" else {}),
                    # an Outer Glow's Spread (stored as "choke") thickens it before the soften; Screen lightens only
                    **({"spread": round(float(e.choke) / 100, 2)} if name == "OuterGlow" and float(getattr(e, "choke", 0) or 0) > 0 else {}),
                    **({"blend": "screen"} if name == "OuterGlow" and getattr(getattr(e, "blend_mode", None), "name", "") == "SCREEN" else {})})
            elif name == "Stroke":
                pos = getattr(getattr(e, "position", None), "name", "OUTSIDE").lower()  # outside / inside / center
                stroke = {"width": float(getattr(e, "size", 2) or 2),
                          "color": _color_from_desc(e.color) if hasattr(e, "color") else "#000000",
                          "opacity": round(float(getattr(e, "opacity", 100) or 0) / 100, 2),
                          **({"position": pos} if pos in ("inside", "center") else {})}
            elif name == "GradientOverlay":
                g = _gradient(e)
                if g:
                    extra["gradient"] = g
            elif name == "BevelEmboss" and (bv := _bevel(e, layer, notes)):
                extra["bevel"] = bv
            elif name == "PatternOverlay" and pattern and (tex := pattern(e, layer)):
                extra["texture"] = tex
            elif name == "ColorOverlay":
                blend = getattr(getattr(e, "blend_mode", None), "name", "NORMAL")
                if blend in ("NORMAL", "LUMINOSITY"):  # flat colour on flat text: works out to one colour
                    extra["color_overlay"] = {"color": _color_from_desc(e.color), "blend": blend.lower(),
                                              "opacity": float(getattr(e, "opacity", 100)) / 100}
                elif notes is not None:
                    notes.append(f"'{layer.name}': its {blend.lower()} Color Overlay isn't reproduced")
            elif notes is not None:
                notes.append(f"'{layer.name}': its {re.sub(r'(?<!^)(?=[A-Z])', ' ', name)} effect isn't reproduced")
        except Exception:
            if name == "BevelEmboss" and notes is not None:  # say so, so the sampled shading can stand in for it
                notes.append(f"'{layer.name}': its Bevel & Emboss couldn't be read")
            continue
    return shadows, stroke, extra


def _placeholders(text: str) -> str:
    t = text.replace("\r", " ").strip()
    if t.lower() in ("season", "episode", "episodes"):  # variable text layers hold just the word
        return t + (" {season}" if t.lower() == "season" else " {episode}")
    t = re.sub(r"(?i)\b(season)(\s+)\d+", r"\1\2{season}", t)
    t = re.sub(r"(?i)\b(episodes?)(\s+)\d+(\s*(?:&|-)\s*\d+)?", r"\1\2{episode}", t)
    t = re.sub(r"(?i)\bS\d{1,2}E\d{1,3}\b", "S{season2}E{episode2}", t)
    return t


_PIX: dict = {}


def pixel_key(path_or_img) -> str:
    """Same picture -> same key, however the PNG was encoded."""
    import hashlib
    if isinstance(path_or_img, str):
        k = (path_or_img, os.path.getmtime(path_or_img))
        if k not in _PIX:
            with Image.open(path_or_img) as im:
                _PIX[k] = pixel_key(im.convert("RGBA"))
        return _PIX[k]
    im = path_or_img
    return hashlib.sha1(f"{im.size}".encode() + im.tobytes()).hexdigest()


def asset_dirs(assets_dir: str) -> list[str]:
    from .render import ASSET_DIRS
    return [assets_dir] + [d for d in ASSET_DIRS if d != assets_dir]


BIG_PNG_BYTES = 1_000_000  # a picture whose lossless PNG is bigger than this is saved with 256 colours instead


def _compact(img):
    """A picture too big as a lossless PNG (a large texture) comes back as a 256-colour (palette), dithered copy
    (about a fifth of the size, colours off by 5 of 255 on average, 55 at most on the sample PSD). Smaller ones are returned as they are."""
    import io
    buf = io.BytesIO()
    img.save(buf, "PNG")
    if buf.tell() <= BIG_PNG_BYTES:
        return img
    q = img.convert("RGBA").quantize(256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.FLOYDSTEINBERG)
    return q


def store_asset(img, assets_dir: str, fname: str) -> str:
    """Save an overlay image, or reuse one that's already there with the same pixels
    (most templates share the same gradient). A very large picture is saved in a compacted form (`_compact`)."""
    img = _compact(img)
    key = pixel_key(img.convert("RGBA"))  # files are compared as RGBA too
    for d in asset_dirs(assets_dir):
        if not os.path.isdir(d):
            continue
        for f in sorted(os.listdir(d)):
            if f.lower().endswith(".png"):
                try:
                    if pixel_key(os.path.join(d, f)) == key:
                        return f
                except Exception:
                    continue
    img.save(os.path.join(assets_dir, fname))
    return fname


def alternative_groups(psd) -> list:
    """Sibling groups that are alternative layouts of the same text: two or more groups with the same parent, each holding text
    layers (switched on themselves; the group may be off), whose text layer names are the same set (e.g. "Left Titles", "Center
    Titles", "Right Titles", each with Title / season / episode). Photoshop shows one at a time: with all of them switched on every
    text is drawn over itself, and with one on the others are simply off. Either way each is a layout of its own."""
    def names(g):
        return frozenset(l.name.strip().lower() for l in g.descendants() if not l.is_group() and l.kind == "type" and l.visible)
    found = []
    for parent in [psd] + [g for g in psd.descendants() if g.is_group()]:
        groups = [g for g in parent if g.is_group() and len(names(g)) >= 2]
        for g in groups:
            same = [o for o in groups if names(o) == names(g)]
            if len(same) >= 2 and same[0] is g:
                found.append(same)
    return found[0][::-1] if found else []  # bottom to top: the order the PSD's panel lists them from the bottom (Left, Center, Right)


def _ancestors(l, psd):
    l = l.parent
    while l is not None and l is not psd:
        yield l
        l = l.parent


def layout_labels(path: str) -> list[str]:
    """The names of a PSD's alternative layouts (see alternative_groups), or [] when it has none."""
    return [_layout_label(g) for g in alternative_groups(PSDImage.open(path))]


def _layout_label(g) -> str:
    return re.sub(r"\s*\b(titles?|layout|text)\b\s*$", "", g.name.strip(), flags=re.I).strip() or g.name.strip()


def _is_sample_picture(l, w: int, h: int) -> bool:
    """The import's own test (_stand_in_still) for "a sample episode picture left in the PSD", which it would leave out even if on."""
    if l.kind not in ("pixel", "smartobject") or l.width * l.height < w * h * 0.8:
        return False
    try:
        img = l.topil()
        return img is not None and _stand_in_still(l, img, w, h)
    except Exception:
        return False


def switched_off(path: str) -> list[dict]:
    """The layers a PSD has switched off that the import would otherwise skip, for the question "which do you want switched on?":
    [{"ids": [layer numbers], "label", "hint", "off"}]. A group is one item (its layers can't be told apart once it is off). Left out:
    what is inside a switched-off group, alternative title layouts and the pictures named for them (each card moves its text and
    gradient to the other sides itself), and a title's other-line layout (read whether or not it is on). `off` is a reason the layer
    is left out even when switched on (a sample episode picture, the episode picture itself); a PSD whose switched-off layers
    are all like that is not asked about (the page shows no question when no item can be switched on)."""
    psd = PSDImage.open(path)
    w, h = psd.size
    flat = list(psd.descendants())
    number = {id(l): i for i, l in enumerate(flat)}
    alts = alternative_groups(psd)
    labels = [_layout_label(g).lower() for g in alts]
    items, samples = [], []
    for l in flat:
        anc = list(_ancestors(l, psd))
        if l.visible or not all(a.visible for a in anc) or any(any(a is g for g in alts) for a in anc + [l]):
            continue
        if alts and l.kind != "type" and not l.is_group() and any(re.search(rf"\b{re.escape(x)}\b", l.name, re.I) for x in labels):
            continue
        if l.kind == "type" and re.search(r"title.*(1|one|single|2|two|double)", l.name, re.I) and "shadow" not in l.name.lower():
            continue
        if l.is_group():
            n = sum(1 for d in l.descendants() if not d.is_group())
            items.append({"ids": [number[id(l)]], "label": l.name, "hint": f"A group of {n} layer{'s' if n != 1 else ''}. If off, none of them are imported."})
        elif l.kind == "type":
            items.append({"ids": [number[id(l)]], "label": l.name, "hint": "Text. If off, it is not imported."})
        elif _is_sample_picture(l, w, h):
            samples.append(l)
        elif l.kind in ("pixel", "smartobject", "shape"):
            still = IMAGE_NAMES.search(l.name) and l.width * l.height > w * h * 0.4
            items.append({"ids": [number[id(l)]], "label": l.name,
                          "hint": "If off, it is not imported." if not still else "",
                          **({"off": "Named like the episode picture, so it is never part of the template."} if still else {})})
    if samples:
        names = [l.name for l in samples]
        label = names[0] if len(names) == 1 else f"{len(names)} full-card pictures"
        items.append({"ids": [number[id(l)] for l in samples], "label": label, "hint": "",
                      "off": "Look like sample episode pictures, so they are left out even if switched on: each card uses its own picture."})
    return items


def import_psd(path: str, assets_dir: str, name: str, layout: int | None = None, on=()) -> tuple[dict, list[str]]:
    """A PSD with several alternative layouts (alternative_groups: Left / Center / Right Titles) makes ONE template: the layout that is
    switched on in the PSD (else the first), `layout` = another by its index. The other sides are chosen per card (Text side)."""
    psd = PSDImage.open(path)
    notes: list[str] = []
    w, h = psd.size
    flat = list(psd.descendants())
    for i in on or ():  # layers the person switched on at import (switched_off lists the choices)
        if isinstance(i, int) and 0 <= i < len(flat):
            flat[i].visible = True
    alts = alternative_groups(psd)
    skip = []
    if alts:
        keep = alts[layout if layout is not None else next((i for i, g in enumerate(alts) if g.visible), 0)]
        skip = [g for g in alts if g is not keep]
        notes.append(f"The PSD has {len(alts)} title layouts. The template uses '{_layout_label(keep)}'; each card can put its text on the other sides under Text side.")
    def inside_skipped(l):
        while l is not None and l is not psd:
            if any(l is g for g in skip):
                return True
            l = l.parent
        return False
    layers = [l for l in psd.descendants() if not l.is_group() and not inside_skipped(l)]
    if alts:
        keep.visible = True  # the layout being read is on, whatever the PSD's saved state
    label = _layout_label(keep).lower() if alts else ""

    def own_word(l):  # a picture named for a layout ("Left Gradient") belongs to that layout only
        return next((x for x in (_layout_label(g).lower() for g in alts) if re.search(rf"\b{re.escape(x)}\b", l.name, re.I)), None)

    def shown(l):
        mine = own_word(l) if alts and l.kind != "type" else None
        if mine:
            return mine == label and all(a.visible for a in _ancestors(l, psd))
        return l.is_visible()
    visible = [l for l in layers if shown(l)]

    # a hidden "title_1_line" / "title_2_lines" is the title's other layout (switched on in Photoshop when a
    # title needs it), so it's read too: it says where a one-line or two-line title sits
    def other_layout(l):
        return (l.kind == "type" and not l.visible and (l.parent is psd or l.parent.is_visible())
                and "shadow" not in l.name.lower() and re.search(r"title.*(1|one|single|2|two|double)", l.name, re.I))
    texts = [l for l in layers if l.kind == "type" and (l.is_visible() or other_layout(l))]
    pixels = [l for l in visible if l.kind in ("pixel", "smartobject", "shape")]

    # the episode still: a layer named like "image", else the bottom-most big pixel layer
    still = next((l for l in pixels if IMAGE_NAMES.search(l.name) and l.width * l.height > w * h * 0.4), None)
    if still is None:
        big = [l for l in pixels if l.width * l.height > w * h * 0.6]
        still = big[0] if big else None
    if still is not None:
        notes.append(f"'{still.name}' treated as the episode image")

    recipe = {"name": name, "width": w, "height": h, "imported_from": os.path.basename(path),
              "overlays": [], "texts": []}

    os.makedirs(assets_dir, exist_ok=True)
    base = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-").lower() or "style"
    asset_name = lambda label: f"{base}-{re.sub(r'[^A-Za-z0-9]+', '-', label).strip('-').lower() or 'layer'}.png"

    # a picture clipped to a text layer (Photoshop clipping mask) shows only inside the letters: it becomes that
    # text's texture, repeated so it also covers titles that sit higher or run longer than the PSD's sample
    textures, clipped = {}, set()
    for t in texts:
        for c in t.clip_layers:
            if not c.visible or c.kind not in ("pixel", "smartobject", "shape"):
                continue
            clipped.add(c)
            img = c.topil()
            if img is None or t in textures:
                continue
            textures[t] = {"image": store_asset(img.convert("RGBA"), assets_dir, asset_name(c.name)),
                           "x": c.left, "y": c.top, "scale": 1,
                           "blend": BLENDS.get(getattr(c.blend_mode, "name", "").upper(), "normal"),
                           "opacity": round(c.opacity / 255, 3)}
            notes.append(f"'{c.name}' is clipped to '{t.name}': drawn inside its letters")

    def pattern(e, layer):  # Pattern Overlay effect -> texture, from the pattern stored in the PSD
        try:
            pid = e.pattern.get(b"Idnt")
            pid = getattr(pid, "value", pid)
            pat = psd._get_pattern(pid)
            if pat is None:
                return None
            from psd_tools.api.pil_io import convert_pattern_to_pil
            img = convert_pattern_to_pil(pat)
            ph = e.phase
            px = float(getattr(ph.get(b"Hrzn"), "value", ph.get(b"Hrzn")) or 0) if ph else 0
            py = float(getattr(ph.get(b"Vrtc"), "value", ph.get(b"Vrtc")) or 0) if ph else 0
            if e.linked:  # "Link with Layer": the pattern starts at the layer, not the document
                px, py = px + layer.left, py + layer.top
            notes.append(f"'{layer.name}': its Pattern Overlay is drawn inside its letters")
            return {"image": store_asset(img.convert("RGBA"), assets_dir, asset_name(f"{layer.name} pattern")),
                    "x": round(px), "y": round(py), "scale": round(float(e.scale or 100) / 100, 4),
                    "blend": BLENDS.get(getattr(e.blend_mode, "name", "").upper(), "normal"),
                    "opacity": round(float(e.opacity or 100) / 100, 3)}
        except Exception:
            return None

    order = [l for l in visible if l in pixels]
    for l in order:
        if l is still or l in clipped:
            continue
        if still is not None and order.index(l) < order.index(still):
            continue  # below the image: hidden behind it
        img = l.topil()
        if img is None:
            continue
        if _stand_in_still(l, img, w, h):
            notes.append(f"'{l.name}' looks like a sample episode still, so it's left out (each card uses its own)")
            continue
        img = _with_color_overlay(l, img.convert("RGBA"))
        fname = store_asset(img, assets_dir, asset_name(l.name))
        bm = BLENDS.get(getattr(l.blend_mode, "name", str(l.blend_mode)).upper(), "normal")
        if getattr(l.blend_mode, "name", "").upper() not in BLENDS:
            notes.append(f"'{l.name}': blend mode {l.blend_mode} not supported, using normal")
        recipe["overlays"].append({"image": fname, "x": l.left, "y": l.top, "blend": bm,
                                   "opacity": round(l.opacity / 255, 3), "label": l.name})

    # text: title layers and their shadow copies
    specs = {}
    shaded = set()  # text layers whose look was sampled from Photoshop's render (it already holds any bevel)
    for l in texts:
        try:
            spec = _text_spec(l)
        except Exception as ex:
            notes.append(f"'{l.name}': couldn't read text ({ex})")
            continue
        if not spec.get("caps") and _typed_caps(l.text):
            spec["caps"] = True
        before = len(notes)
        sh, st, extra = _effects(l, notes if l.is_visible() else None, pattern)
        if l in textures:
            extra["texture"] = textures[l]
        if _wants_shading(l.name, extra, len(notes) > before):
            # effects we can't draw: copy Photoshop's look. Not with a bevel carried over: the sampled colours hold
            # Photoshop's own bevel, which would then be drawn twice
            g = _rendered_shading(psd, l, notes)
            if g:
                del notes[before:]
                notes.append(f"'{l.name}': bevel/pattern effects are matched from Photoshop's render (as shading)")
                extra.pop("color_overlay", None)
                extra["gradient"] = g
                shaded.add(l)
        if sh:
            spec["shadows"] = sh
        if st:
            spec["stroke"] = st
        co = extra.pop("color_overlay", None)
        if co:
            spec["color"] = _overlay_colour(spec.get("color", "#FFFFFF"), co)
        spec.update(extra)
        if _optical_kerning(psd, l) and _optical_matches(l, spec, w, h):
            spec["kerning"] = "optical"
        specs[l] = spec

    def is_title(l):
        return "title" in l.name.lower()

    title_layers = [l for l in specs if is_title(l) and "shadow" not in l.name.lower()]  # bottom to top
    ones = [l for l in title_layers if re.search(r"1|one|single", l.name, re.I)]
    twos = [l for l in title_layers if re.search(r"2|two|double", l.name, re.I)]
    if title_layers and not ones:
        ones = [l for l in title_layers if l not in twos] or title_layers[:1]
    # stacked title layers (e.g. Bob's Burgers: red "fill" font under black "ink" font): the top one is the
    # title, the ones beneath are drawn under it in their own font and colour
    one = ones[-1] if ones else None
    two = twos[-1] if twos else None
    if one:
        t = dict(specs[one])
        title = {k: t[k] for k in ("font", "size", "tracking", "color", "caps", "align", "x")}
        if abs(t.get("width", 100) - 100) >= 0.5:
            title["width"] = t["width"]
        if t.get("kerning"):
            title["kerning"] = t["kerning"]
        title["one_line"] = {"baseline": t["baseline"]}
        if two:
            t2 = specs[two]
            lead = t2.get("leading") or round(t2["size"] * 1.07, 2)
            title["two_lines"] = {"baseline": t2["baseline"], "leading": lead}
            # the standard: a one-line title sits just above the season/episode text and a second line grows
            # upwards from there. Where the PSD's two layouts don't line up like that, make them.
            last = t2["baseline"] + lead
            if abs(last - t["baseline"]) > 4:
                if lead < t["size"]:  # line 2 was set smaller in the PSD; both lines are drawn full size
                    lead = round(t["size"] * 1.07, 2)
                anchor = round(max(last, t["baseline"]), 2)
                title["one_line"] = {"baseline": anchor}
                title["two_lines"] = {"baseline": round(anchor - lead, 2), "leading": lead}
                notes.append("Title layouts didn't line up in the PSD: one-line titles now sit on the lower line and a second line grows upwards.")
        else:
            lead = t.get("leading") or round(t["size"] * 1.07, 2)  # the PSD's own line spacing, when it sets one
            above = [s for l, s in specs.items() if not is_title(l) and s.get("baseline", 1e9) < t["baseline"] - t["size"] * 0.5]
            below = [s for l, s in specs.items() if not is_title(l) and s.get("baseline", -1) > t["baseline"]]
            if above and not below:  # the season line sits above the title (Fallout): a second line goes underneath
                title["two_lines"] = {"baseline": t["baseline"], "leading": lead}
                notes.append("The season line is above the title, so a second title line goes below the first.")
            else:
                title["two_lines"] = {"baseline": round(t["baseline"] - lead, 2), "leading": lead}
        title["max_width"] = round(w * 0.875)
        title["min_scale"] = 0.6
        title["shadows"] = list(t.get("shadows", []))
        if t.get("stroke"):
            title["stroke"] = t["stroke"]
        if t.get("gradient"):
            title["gradient"] = t["gradient"]
        # the bevel comes from the layer the look came from: not from the other layout when this one was sampled (drawn twice)
        bv = _pick_bevel(t, specs[two] if two else None, one in shaded)
        if bv:
            title["bevel"] = bv
        tex = t.get("texture") or (specs[two].get("texture") if two else None)  # clipped to either layout
        if tex:
            title["texture"] = tex
        # shadow copies of the title (e.g. "title_1_line shadow")
        for l, s in specs.items():
            if is_title(l) and "shadow" in l.name.lower() and bool(re.search(r"1|one|single", l.name, re.I)) == bool(re.search(r"1|one|single", one.name, re.I)):
                title["shadows"].insert(0, {"dx": round(s["x"] - t["x"], 1), "dy": round(s["baseline"] - t["baseline"], 1),
                                            "blur": 0, "color": s["color"], "opacity": 1})
                break
        under = []
        for l in ones[:-1]:
            u = specs[l]
            under.append({"label": l.name, "font": u["font"], "color": u["color"],
                          "dx": round(u["x"] - t["x"], 1), "dy": round(u["baseline"] - t["baseline"], 1),
                          **({"stroke": u["stroke"]} if u.get("stroke") else {})})
        if under:
            title["under"] = under
            notes.append("Title is stacked: " + " under ".join([u["label"] for u in under] + [one.name]))
        recipe["title"] = title
    else:
        notes.append("No layer named 'title…' found: add a title in the style editor.")

    used = set(title_layers) | {l for l in specs if is_title(l)}
    for l, s in specs.items():
        if l in used or "shadow" in l.name.lower():
            continue
        text = _placeholders(l.text or "")
        recipe["texts"].append({"text": text, "label": l.name, **{k: v for k, v in s.items() if k != "leading"}})

    fonts = sorted({s["font"] for s in specs.values() if s.get("font")})
    notes.append("Fonts used: " + ", ".join(fonts))
    return recipe, notes
