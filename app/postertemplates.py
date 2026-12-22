"""Poster templates: a Photoshop poster template (PSD) turned into a reusable poster style, applied in the poster editor.

From the PSD (or, when it has artboards, its first artboard), scaled to the poster's 1000 × 1500:
  - visible pictures (pixel, smart object and shape layers: a gradient, a colour band) -> overlay pictures, drawn over
    the poster's art and under its title and label
  - a group of hidden pictures (e.g. "Turn only ONE on": network logos in a corner) -> corner logos; a poster gets the
    one matching its show's network in Sonarr, and can pick another in the editor
  - text: the biggest text layer is the title's style (font, size, letter spacing, colour, capitals, place) when there
    are two or more; the other (or the only one, when it reads like "season" or "collection") is the label's style.
    A season label reads SEASON TEN (the number in words); other labels keep the PSD's wording
  - a solid colour fill across the page -> the poster's background colour
Each template is DATA_DIR/postertemplates/<name>.json, its pictures in DATA_DIR/postertemplates/<name>/."""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import tempfile
import threading
import time

from fastapi import APIRouter, Body, File, Form, HTTPException, UploadFile
from PIL import Image

from . import activitylog, cutout, plugins, render, settings, templatestore

router = APIRouter()
W, H = 1000, 1500  # posters.W, posters.H
MAX_LAYERS = 150  # picture layers kept from one PSD
LABEL_WORDS = re.compile(r"(?i)\b(season|series|collection|specials?|complete|volume|part|chapter)\b")


def tdir() -> str:
    d = os.path.join(settings.DATA, "postertemplates")
    os.makedirs(d, exist_ok=True)
    return d


def safe_name(n: str) -> str:
    n = re.sub(r'[\\/:*?"<>|]+', " ", str(n or "")).strip().strip(".")
    return re.sub(r"\s+", " ", n)[:80]


def tpath(name: str) -> str:
    n = safe_name(name)
    if not n:
        raise HTTPException(400, "No template name")
    return os.path.join(tdir(), n + ".json")


def load_template(name: str) -> dict:
    p = tpath(name)
    if not os.path.isfile(p):
        raise HTTPException(404, f"There's no poster template called “{name}”.")
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def picture_ok(path: str | None) -> bool:
    """Overlay and corner pictures may only come from the poster templates' folder."""
    if not path:
        return False
    root = os.path.realpath(tdir()) + os.sep
    return os.path.realpath(path).startswith(root) and os.path.isfile(path)


# ---------------------------------------------------------------- numbers in words (SEASON TEN)
_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen " \
        "seventeen eighteen nineteen".split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def words(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("-" + _ONES[n % 10] if n % 10 else "")
    if n < 1000:
        return _ONES[n // 100] + " hundred" + (" and " + words(n % 100) if n % 100 else "")
    return str(n)


def season_label(sn: int | None, series=False) -> str:
    """SEASON TEN, or SERIES TEN for a show whose seasons are called series (Show settings); always just MINISERIES (no number) for a
    Miniseries show."""
    if sn is None:
        return ""
    if sn == 0:
        return "SPECIALS"
    if series == render.MINI:
        return "MINISERIES"
    return render.reword_season("SEASON", series).upper() + " " + words(int(sn)).upper()


# ---------------------------------------------------------------- reading a PSD
def _frame(psd):
    """(left, top, width, height) of the page: the first artboard, or the whole document."""
    for l in psd:
        if l.kind == "artboard":
            x0, y0, x1, y1 = l.bbox
            return x0, y0, x1 - x0, y1 - y0, l
    return 0, 0, psd.width, psd.height, psd


def _cap_height(font: str, size: float) -> float:
    try:
        f = render.get_font(font, size, [])
        return -f.getbbox("H", anchor="ls")[1]
    except Exception:
        return size * 0.72


def _text(layer, fx: float, fy: float, s: float) -> dict:
    from .psdimport import _text_spec
    t = _text_spec(layer)
    size = t["size"] * s
    font = t["font"]
    base_y = (t["baseline"] - fy) * s
    cy = base_y - _cap_height(font, size) / 2  # the poster places text by the middle of its capitals
    x0, _, x1, _ = layer.bbox
    try:
        text = str(layer.text).replace("\r", " ").strip()
    except Exception:
        text = layer.name.strip()
    return {"font": font, "size": round(size, 1), "spacing": round(t["tracking"] / 1000 * size, 1), "color": t["color"],
            "upper": bool(t["caps"]), "x": round(((x0 + x1) / 2 - fx) * s / W * 100, 1), "y": round(cy / H * 100, 1),
            "text": text, "_px": size}


def _picture(layer, fx: float, fy: float, s: float, force: bool = False) -> tuple[Image.Image, list] | None:
    """A layer as a see-through picture in poster pixels, with its place [x, y, w, h]."""
    try:
        im = layer.composite(layer_filter=(lambda l: True) if force else None)
    except Exception:
        im = None
    if im is None:
        return None
    im = im.convert("RGBA")
    bb = im.getchannel("A").getbbox()
    if not bb:
        return None
    x0, y0 = layer.bbox[0], layer.bbox[1]
    im = im.crop(bb)
    x, y = (x0 + bb[0] - fx) * s, (y0 + bb[1] - fy) * s
    w, h = max(1, round(im.width * s)), max(1, round(im.height * s))
    if (w, h) != im.size:
        im = im.resize((w, h), Image.LANCZOS)
    return im, [round(x, 1), round(y, 1), w, h]


def import_poster_psd(src: str, name: str) -> dict:
    from psd_tools import PSDImage
    psd = PSDImage.open(src)
    kd = plugins.psd_kind_for(psd)  # a plugin's complete design: it reads the whole file
    if kd:
        out_dir = os.path.join(tdir(), safe_name(name))
        if os.path.isdir(out_dir):
            shutil.rmtree(out_dir)
        os.makedirs(out_dir)
        tpl = {"name": safe_name(name), "source": os.path.basename(src), "size": [psd.width, psd.height],
               "overlays": [], "logos": [], "title": None, "label": None, "canvas": None, "notes": []}
        try:
            more = kd["import_psd"](psd, out_dir, tpl)
        except BaseException:
            shutil.rmtree(out_dir, ignore_errors=True)
            raise
        if isinstance(more, (list, tuple)):
            tpl["notes"] += [str(x) for x in more]
        tpl["kind"] = kd["id"]
        tpl["missing_fonts"] = missing_now(tpl)
        templatestore.write(POSTER, name, tpl)
        return tpl
    fx, fy, fw, fh, page = _frame(psd)
    s = W / fw
    notes = []
    if abs(fh * s - H) > 3:
        notes.append(f"The PSD is {fw} × {fh}, not 2:3: it was fitted to the poster's width.")
    out_dir = os.path.join(tdir(), safe_name(name))
    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir)
    os.makedirs(out_dir)
    tpl = {"name": safe_name(name), "source": os.path.basename(src), "size": [fw, fh], "overlays": [], "logos": [],
           "title": None, "label": None, "canvas": None, "notes": notes}
    texts = []
    n = 0

    def save(im) -> str:
        nonlocal n
        n += 1
        f = os.path.join(out_dir, f"{n:03d}.png")
        im.save(f)
        return f

    def walk(layers, hide=False):
        """Every picture layer becomes one of the template's pictures, in the PSD's order; the ones the PSD has switched off
        (or that sit in a switched-off group) are kept too, hidden, so the editor can show them."""
        for l in layers:
            if l.is_group():
                kids = list(l)
                hidden = [k for k in kids if not k.is_group() and not k.is_visible()]
                if l.is_visible() and not hide and len(kids) >= 3 and len(hidden) == len(kids):  # pick-one pictures: corner logos
                    for k in kids:
                        got = _picture(k, fx, fy, s, force=True)
                        if got:
                            tpl["logos"].append({"name": k.name.strip(), "image": save(got[0]), "box": got[1]})
                    continue
                walk(l, hide or not l.is_visible())
                continue
            off = hide or not l.is_visible()
            if len(tpl["overlays"]) >= MAX_LAYERS and l.kind != "type":
                if not any("layers were kept" in x for x in notes):
                    notes.append(f"Only the first {MAX_LAYERS} picture layers were kept.")
                continue
            if l.kind == "type":
                if not off:
                    texts.append(l)
            elif l.kind == "solidcolorfill" and l.bbox[2] - l.bbox[0] >= fw * 0.95:
                if off:
                    continue
                try:
                    c = l.data
                    tpl["canvas"] = "#%02X%02X%02X" % tuple(round(float(c[k]) * (1 if float(c[k]) > 1 else 255)) for k in (b"Rd  ", b"Grn ", b"Bl  "))
                except Exception:
                    notes.append(f"“{l.name}”: its colour couldn't be read.")
            elif l.kind in ("pixel", "smartobject", "shape", "gradientfill", "patternfill", "solidcolorfill"):
                got = _picture(l, fx, fy, s, force=off)
                if got:
                    tpl["overlays"].append({"name": l.name.strip(), "image": save(got[0]), "box": got[1], "hidden": off})
            elif not off:
                notes.append(f"“{l.name}” ({l.kind}) was left out.")

    walk(page)
    specs = [_text(t, fx, fy, s) for t in texts]
    specs.sort(key=lambda t: -t["_px"])
    if len(specs) >= 2:
        tpl["title"], tpl["label"] = specs[0], specs[1]
        extra = [x for x in (_text_item(s) for s in specs[2:20]) if x]
        if extra:  # any more text layers come in as extra texts (their wording stays as the PSD has it)
            tpl["texts"] = extra
            notes.append(f"{len(extra)} more text layer(s) came in as extra texts.")
    elif specs:
        if LABEL_WORDS.search(specs[0]["text"]):
            tpl["label"] = specs[0]
        else:
            tpl["title"] = specs[0]
    for t in (tpl["title"], tpl["label"]):
        if t:
            t.pop("_px", None)
    known = render.font_index(refresh=True)
    tpl["missing_fonts"] = sorted({t["font"] for t in (tpl["title"], tpl["label"], *(tpl.get("texts") or [])) if t and t["font"] and t["font"].lower() not in known})
    templatestore.write(POSTER, name, tpl)
    return tpl


# ---------------------------------------------------------------- applying one to a poster
def match_logo(logos: list[dict], network: str) -> dict | None:
    """The corner logo for a network: its name (before " - ") matches the network, white versions first, then ones
    with text."""
    norm = lambda x: re.sub(r"[^a-z0-9]", "", (x or "").lower())  # noqa: E731
    net = norm({"max": "hbo max"}.get((network or "").strip().lower(), network))
    if not net:
        return None
    hits = []
    for lg in logos:
        base = norm(lg["name"].split(" - ")[0])
        if base and (base == net or base.startswith(net) or net.startswith(base)):
            n = lg["name"].lower()
            hits.append(((base != net, "white" not in n, "no text" in n), lg))
    return min(hits, key=lambda h: h[0])[1] if hits else None


def poster_kind(sub: dict) -> str:
    """show, season, specials (season 0), movie or collection."""
    k = sub.get("kind")
    return "specials" if k == "season" and sub.get("season") == 0 else k if k in KINDS else "show"


def _template_pictures(tpl: dict, kind: str | None = None) -> list[dict]:
    """The template's pictures (Layers tab) as a poster design lists them. With a kind (show, season ...), only the pictures for
    that kind (a picture with no kinds is for all), and without their kinds."""
    out = []
    for o in tpl.get("overlays") or []:
        pic = {"name": o.get("name") or "", "image": o["image"], "box": o["box"], "hidden": bool(o.get("hidden")), **_angle(o), **_look(o), **_lock(o)}
        if kind:
            if pic.get("kinds") and kind not in pic["kinds"]:
                continue
            pic.pop("kinds", None)
        out.append(pic)
    return out


def fixed_meta(tpl: dict) -> dict:
    """What the core adds to a complete design's `fixed` (names starting with _): the plugin that draws the template's kind (None when no plugin
    has it), that plugin's name (the kind's id when nobody is known), the kind, and whether "Save as template" is allowed. Without the plugin on, the
    design is only these, and draw() answers with a placeholder and a warning. A plugin that is off is still named (the editor says which one to turn on)."""
    kind = tpl["kind"]
    dec = plugins.poster_kind_on(kind)
    known = dec or plugins.poster_kind_decl(kind)
    return {"_plugin": known["plugin"] if known else None, "_name": (plugins.poster_plugin(tpl) or {}).get("name") or kind, "_kind": kind,
            "_save": bool(dec and dec["can_save_as_template"])}


def apply(d: dict, tpl: dict, sub: dict, network: str = "") -> dict:
    """The design d with the template's look: overlays, corner logo, background, title and label styles. The poster's
    own art, title wording and framing stay."""
    d = json.loads(json.dumps(d))
    d["template"] = tpl["name"]
    if plugins.is_plugin_kind(tpl.get("kind")):  # a complete design: the plugin's kind draws the whole poster (see draw)
        kind = tpl["kind"]
        dec = plugins.poster_kind_on(kind)
        fixed: dict = {}
        if dec:
            try:
                fixed = dict(dec["apply"](tpl, sub, network) or {})
            except HTTPException:
                raise
            except Exception as ex:
                raise HTTPException(400, f"The {dec['plugin_name']} plugin couldn't apply “{tpl['name']}”: {ex.__class__.__name__}: {ex}")
        # names starting with _ are the core's: which plugin (None when no plugin has the kind) and kind, and whether "Save as template" is
        # allowed. Without the plugin on, the design is only these, and draw() answers with a placeholder and a warning
        fixed.update(fixed_meta(tpl))
        d["fixed"] = fixed
        d["overlays"], d["corner"] = _template_pictures(tpl), None  # its own pictures (Layers tab), over the finished poster
        return d
    d["fixed"] = None
    d["overlays"] = _template_pictures(tpl, poster_kind(sub))
    if any(not o["hidden"] for o in d["overlays"]):
        d.setdefault("gradient", {})["on"] = False  # the template brings its own gradient or band
    lg = match_logo([x for x in tpl.get("logos") or [] if not x.get("hidden")], network) if tpl.get("logos") else None
    d["corner"] = {"name": lg["name"], "image": lg["image"], "box": lg["box"], **_angle(lg), **_look(lg)} if lg else None
    if tpl.get("canvas"):
        d["canvas"] = tpl["canvas"]
    t = tpl.get("title")
    if t:
        d["logo"] = {**d.get("logo", {}), "style": "text", "font": t["font"], "size": t["size"], "spacing": t["spacing"],
                     "color": t["color"], "upper": t["upper"], "x": t["x"], "y": t["y"], "width": t.get("width", 90), "line": t.get("line", 92), "align": None}
    if tpl.get("texts"):  # extra texts the template brings (a poster's own extra texts are replaced by them)
        d["texts"] = [x for x in (_text_item(o) for o in tpl["texts"]) if x]
    for k in ("gradient", "shadow", "glow"):  # finishing touches set in the template editor (a PSD import has none)
        if tpl.get(k):
            d[k] = {**d.get(k, {}), **tpl[k]}
    lb = tpl.get("label")
    if lb:
        seasonish = re.search(r"(?i)\bseason", lb["text"] or "")
        text = season_label(sub.get("season"), sub.get("series") or False) if seasonish else (lb["text"] or "").upper()
        on = bool(text) and (not seasonish or sub.get("kind") == "season")
        d["label"] = {**d.get("label", {}), "on": on, "text": text, "font": lb["font"], "size": lb["size"],
                      "spacing": lb["spacing"], "color": lb["color"], "y": lb["y"], "shadow": bool(lb.get("shadow")),
                      "shadow_set": _shadow(lb["shadow_set"]) if isinstance(lb.get("shadow_set"), dict) else None,
                      "align": lb.get("align") if lb.get("align") in ("left", "right") else None}
    return d


# ---------------------------------------------------------------- editing a template on a sample poster
SAMPLE = {"kind": "season", "season": 1, "title": "Sample Show", "year": None, "label": "SEASON ONE"}
KINDS = ("show", "season", "specials", "movie", "collection")  # what a poster is; a picture can be for some of them only
SAMPLE_KINDS = KINDS  # what the editor can preview a template as (Design tab: Preview as)


def tpl_key(name: str) -> str:
    """The poster editor's key for a template: tpl- and the name in URL-safe base64."""
    import base64
    return "tpl-" + base64.urlsafe_b64encode(name.encode("utf-8")).decode("ascii").rstrip("=")


def sample_art() -> str:
    """A plain stand-in picture for the sample poster (made once)."""
    p = os.path.join(settings.DATA, "template-sample.jpg")
    if not os.path.isfile(p):
        im = Image.new("RGB", (W, H))
        px = im.load()
        for y in range(H):
            t = y / H
            c = (int(44 + 40 * t), int(52 + 30 * t), int(70 + 10 * t))
            for x in range(W):
                px[x, y] = c
        tmp = f"{p}.{os.getpid()}.{threading.get_ident()}.part"  # written aside, then put in place: a poster drawn at the same moment never reads half a picture
        im.save(tmp, "JPEG", quality=90)
        os.replace(tmp, p)
    return p


def sample_design(name: str) -> dict:
    """The template applied to a sample poster, for the editor: its title and label styles, pictures and finishing touches."""
    from . import posters as P
    tpl = load_template(name)
    d = P.default_design(SAMPLE)
    d["art"] = {"path": sample_art(), "source": "sample"}
    d = apply(d, tpl, SAMPLE)
    if plugins.is_plugin_kind(tpl.get("kind")):  # a complete design: the plugin adds what its editor panels need
        dec = plugins.poster_kind_on(tpl["kind"])
        if dec:
            try:
                d = dec["sample_design"](tpl, d) or d
            except Exception as ex:
                raise HTTPException(400, f"The {dec['plugin_name']} plugin couldn't open “{name}”: {ex.__class__.__name__}: {ex}")
        d["gradient"] = {**d.get("gradient", {}), "on": False}  # the design has its own gradient; the Layers tab has no gradient line
        d["logos"] = []
        return d
    d["overlays"] = _template_pictures(tpl)  # all of them, with the kinds of poster each is for: the editor previews one kind at a time
    # a template with no title style shows no title; one with a style shows it, on the sample's wording
    d["logo"] = {**d["logo"], "style": "text" if tpl.get("title") else "none", "text": d["logo"].get("text") or "Sample Show"}
    if not tpl.get("label"):
        d["label"] = {**d["label"], "on": False}
    # for Preview as: the template's own label wording and whether it has a label, so the editor can show it for a show or a movie too
    d["sample"] = {"kind": "season", "label_raw": (tpl.get("label") or {}).get("text") or "", "has_label": bool(tpl.get("label")), "plain": sample_art()}
    d["logos"] = [{"name": x.get("name") or "", "image": x["image"], "box": x["box"], "hidden": bool(x.get("hidden")), **_angle(x), **_look(x), **_lock(x)} for x in tpl.get("logos") or []]
    shown = next((x for x in d["logos"] if not x["hidden"]), None)  # one of its network logos, so its place shows
    d["corner"] = {"name": shown["name"], "image": shown["image"], "box": shown["box"], **_angle(shown), **_look(shown)} if shown else None
    return d


def _box_ok(o) -> list | None:
    """A picture's box ([x, y, width, height]) as numbers, or None when it isn't one."""
    try:
        box = [round(float(v), 1) for v in o["box"]]
    except (KeyError, TypeError, ValueError):
        return None
    return box if len(box) == 4 and box[2] >= 1 and box[3] >= 1 else None


def _keep_pictures(tpl: dict, d: dict, keys: tuple) -> list[str]:
    """Writes the pictures the editor sent (Layers tab: shown or hidden, moved, resized, turned, reordered, added, removed)
    into the template, for each list in `keys`. Returns the names of pictures whose file can't be found now: they stay in the
    template. A damaged picture stops with a message, and nothing is written."""
    missing: list[str] = []
    damaged: list[str] = []
    for key in keys:  # the pictures: shown or hidden, moved, resized, reordered, added, removed
        if not isinstance(d.get(key), list):
            continue
        had = {x.get("image") for x in tpl.get(key) or [] if isinstance(x, dict)}
        kept = []
        for o in d[key]:
            pic = _clean_picture(o)
            label = (str(o.get("name") or "") if isinstance(o, dict) else "") or "(no name)"
            if pic:
                kept.append(pic)
            elif isinstance(o, dict) and o.get("image") in had and _box_ok(o):
                # a picture the template already had whose file can't be found now: keep it, and say so
                kept.append({"name": str(o.get("name") or "")[:80], "image": o["image"], "box": _box_ok(o), "hidden": bool(o.get("hidden")), **_angle(o), **_look(o), **_lock(o)})
                missing.append(label)
            else:
                damaged.append(label)
        tpl[key] = kept
    if damaged:
        raise HTTPException(400, "Not saved: these pictures can't be used (no place on the poster, or a file that isn't "
                                 "in the template): " + ", ".join(damaged) + ". Remove them or add them again.")
    return missing


def save_from_design(name: str, d: dict) -> list[str]:
    """Writes what the editor changed back to the template: the title and label styles, the finishing touches
    (gradient, shadow, glow) and its pictures. Returns the names of pictures whose file can't be found now: they stay in
    the template (the poster skips them when it draws). A picture with a damaged box stops the save with a message, and
    nothing is written."""
    tpl = load_template(name)
    if plugins.is_plugin_kind(tpl.get("kind")):  # a complete design: what the editor changes is the plugin's settings
        kind = tpl["kind"]
        dec = plugins.poster_kind_on(kind)
        if not dec:
            raise HTTPException(400, "Not saved. " + needs_kind(kind))
        try:
            dec["save_design"](tpl, d)
        except HTTPException:
            raise
        except Exception as ex:
            raise HTTPException(400, f"Not saved: the {dec['plugin_name']} plugin couldn't keep its settings ({ex.__class__.__name__}: {ex}).")
        tpl["kind"] = kind
        missing = _keep_pictures(tpl, d, ("overlays",))  # its own pictures (Layers tab)
        tpl["missing_fonts"] = missing_now(tpl)
        templatestore.write(POSTER, name, tpl)
        return missing
    lg, lb = d.get("logo") or {}, d.get("label") or {}
    old = tpl.get("title") or {}
    # a text title is the template's title style; None, or a logo picture (a template can't hold one), leaves it without
    tpl["title"] = ({**old, **{k: lg[k] for k in ("font", "size", "spacing", "color", "x", "y", "width", "line") if k in lg},
                     "upper": bool(lg.get("upper")), "text": old.get("text") or ""} if lg.get("style") == "text" else None)
    oldlb = tpl.get("label") or {}
    text = lb.get("text") or ""
    # what the sample poster (a season, a show or a movie: "Preview as") shows for the template's own label: if the editor's label is
    # just that, its wording and its on/off were not changed by hand, so the template keeps its own wording
    kind = (d.get("sample") or {}).get("kind")
    kind = kind if kind in SAMPLE_KINDS else "season"
    seasonish = bool(re.search(r"(?i)\bseason", oldlb.get("text") or ""))
    exp_on = bool(oldlb) and (not seasonish or kind in ("season", "specials"))
    exp_text = (season_label(1) if kind == "season" else season_label(0) if kind == "specials" else "") if seasonish else (oldlb.get("text") or "").upper()
    untouched = bool(oldlb) and bool(lb.get("on")) == exp_on and (not exp_on or text == exp_text)
    if untouched:
        text = oldlb.get("text") or ""
    # off only because this sample doesn't show it (a season label on a show): the template keeps its label
    keep = bool(lb.get("on")) or untouched
    tpl["label"] = ({**oldlb, **{k: lb[k] for k in ("font", "size", "spacing", "color", "y") if k in lb},
                                "shadow": bool(lb.get("shadow")), "text": text} if keep else None)
    if tpl["label"]:  # the label's alignment (Left or Right; centre stores nothing)
        tpl["label"].pop("shadow_set", None)  # the label's own drop shadow settings, when it has them
        if isinstance(lb.get("shadow_set"), dict):
            tpl["label"]["shadow_set"] = _shadow(lb["shadow_set"])
        tpl["label"].pop("align", None)
        if lb.get("align") in ("left", "right"):
            tpl["label"]["align"] = lb["align"]
    if isinstance(d.get("texts"), list):  # the extra texts (Design tab)
        tpl["texts"] = [x for x in (_text_item(o) for o in d["texts"][:20]) if x]
    for k in ("gradient", "shadow", "glow"):
        if d.get(k):
            tpl[k] = d[k]
    if isinstance(d.get("canvas"), str) and _HEX.match(d["canvas"]):  # the background colour
        tpl["canvas"] = d["canvas"]
    missing = _keep_pictures(tpl, d, ("overlays", "logos"))
    tpl["missing_fonts"] = missing_now(tpl)
    templatestore.write(POSTER, name, tpl)
    return missing


def _lock(o) -> dict:
    """{"locked": True} for a picture locked against moving and resizing in the editor, else {}, so others are stored as before."""
    return {"locked": True} if isinstance(o, dict) and o.get("locked") else {}


def _angle(o) -> dict:
    """A picture's turn as {"angle": degrees clockwise, -180 to 180, to a tenth} - or {} for none, so a picture that doesn't
    turn is stored exactly as before."""
    try:
        a = round(((float(o.get("angle") or 0) + 180) % 360) - 180, 1)
    except (AttributeError, TypeError, ValueError):
        return {}
    return {"angle": a} if a else {}


def _look(o) -> dict:
    """A picture's opacity (0 to 1) and blend as {"opacity": .., "blend": ..}, only the parts that differ from the plain look,
    so a picture that has neither is stored exactly as before."""
    from .posters import BLENDS, _opacity
    out = {}
    if isinstance(o, dict):
        if o.get("opacity") is not None and _opacity(o) < 1:
            out["opacity"] = round(_opacity(o), 2)
        if o.get("blend") in BLENDS and o["blend"] != "normal":
            out["blend"] = o["blend"]
        if isinstance(o.get("shadow"), dict):
            out["shadow"] = _shadow(o["shadow"])
        kinds = [k for k in KINDS if isinstance(o.get("kinds"), list) and k in o["kinds"]]
        if kinds and len(kinds) < len(KINDS):  # the kinds of poster it's for; none, or all of them, stores nothing
            out["kinds"] = kinds
    return out


def _shadow(s) -> dict:
    """A drop shadow's settings as the poster draws them: colour, opacity (%), blur and distance (px), angle (° , 90 = straight below)."""
    def num(k, lo, hi, dflt):
        try:
            return round(min(hi, max(lo, float(s.get(k)))), 1)
        except (TypeError, ValueError):
            return dflt
    col = s.get("color")
    return {"color": col if isinstance(col, str) and _HEX.match(col) else "#000000", "opacity": num("opacity", 0, 100, 70),
            "blur": num("blur", 0, 200, 20), "distance": num("distance", 0, 200, 10), "angle": num("angle", 0, 360, 90)}


def _text_item(o) -> dict | None:
    """One extra text as the template keeps it (None when it isn't one): wording, font, size, letter spacing, colour, capitals,
    place (x, y in %), the most width it may take (%), alignment, shadow."""
    if not isinstance(o, dict):
        return None
    def num(k, lo, hi, dflt):
        try:
            return round(min(hi, max(lo, float(o.get(k)))), 1)
        except (TypeError, ValueError):
            return dflt
    col = o.get("color")
    out = {"text": str(o.get("text") or "")[:300], "font": str(o.get("font") or "")[:120], "size": num("size", 4, 600, 40), "spacing": num("spacing", -50, 200, 0),
           "color": col if isinstance(col, str) and _HEX.match(col) else "#FFFFFF", "upper": bool(o.get("upper")), "x": num("x", 0, 100, 50), "y": num("y", 0, 100, 50),
           "width": num("width", 5, 100, 80), "shadow": bool(o.get("shadow")), "hidden": bool(o.get("hidden"))}
    if o.get("align") in ("left", "right"):
        out["align"] = o["align"]
    if isinstance(o.get("shadow_set"), dict):
        out["shadow_set"] = _shadow(o["shadow_set"])
    return out


def _clean_picture(o) -> dict | None:
    """One picture as the editor sent it, checked: a file inside the poster templates folder and a place for it."""
    try:
        box = [round(float(v), 1) for v in o["box"]]
        if len(box) != 4 or box[2] < 1 or box[3] < 1 or not picture_ok(o["image"]):
            return None
        pic = {"name": str(o.get("name") or "")[:80], "image": o["image"], "box": box, "hidden": bool(o.get("hidden")), **_angle(o), **_look(o), **_lock(o)}
        for k in ("original", "mask"):  # after Remove background: the picture as it was, and the cut-out's mask (for Refine)
            if o.get(k) and picture_ok(o[k]):
                pic[k] = o[k]
        return pic
    except (KeyError, TypeError, ValueError):
        return None


# ---------------------------------------------------------------- fonts after importing
def template_fonts(t: dict) -> list[dict]:
    """The text styles of a template that name a font: its title, label and extra texts, and what a plugin's kind adds (api.poster_kind, fonts)."""
    return [x for x in (t.get("title"), t.get("label"), *[x for x in t.get("texts") or [] if isinstance(x, dict)], *plugins.kind_fonts(t)) if x and x.get("font")]


def missing_now(t: dict) -> list[str]:
    """The fonts the template names that CardForge doesn't have now (checked each time, so a font added since the import counts)."""
    return sorted({x["font"] for x in template_fonts(t) if not render.resolve_font(x["font"])})


def needs_kind(kind: str) -> str:
    """The plain sentence for a poster template of a kind whose plugin is off or isn't installed."""
    return plugins.needs_text("poster template", plugins.poster_plugin({"kind": kind}) or {"state": "missing", "name": kind})


# ---------------------------------------------------------------- the API
@router.get("/api/poster-templates")
def api_list():
    out = []
    for f in sorted(os.listdir(tdir()), key=str.lower):
        if f.endswith(".json"):
            try:
                with open(os.path.join(tdir(), f), encoding="utf-8") as fh:
                    t = json.load(fh)
            except (OSError, ValueError):
                continue
            out.append({"name": t["name"], "source": t.get("source"), "kind": t.get("kind") or "style", "overlays": len(t.get("overlays") or []),
                        "logos": [l["name"] for l in t.get("logos") or []], "title": bool(t.get("title")),
                        "label": (t.get("label") or {}).get("text"), "missing_fonts": missing_now(t), "plugin": plugins.poster_plugin(t),
                        "auto_posters": bool(t.get("auto_posters")), "can_create": plugins.is_plugin_kind(t.get("kind"))})
    return out


# ---------------------------------------------------------------- pictures for the Templates list
# The thumbnail shows each template as a SEASON poster on the editor's sample picture (what sample_design draws), ~200 px wide.
def _template_files() -> list[tuple[str, str, bytes]]:
    """(name, file name without .json, the file's bytes) of every template whose file reads as JSON."""
    out = []
    for f in sorted(os.listdir(tdir()), key=str.lower):
        if f.endswith(".json"):
            try:
                with open(os.path.join(tdir(), f), "rb") as fh:
                    raw = fh.read()
                t = json.loads(raw)
                out.append((str(t["name"]) if isinstance(t, dict) and t.get("name") else f[:-5], f[:-5], raw))
            except (OSError, ValueError):
                continue
    return out


def _template_names() -> list[tuple[str, str]]:
    """(name, file name without .json) of every template whose file reads as JSON."""
    return [(n, stem) for n, stem, _raw in _template_files()]


def thumb_context() -> dict:
    """What every poster template's picture key shares: worked out once per call, not once per template."""
    from . import designroutes as D
    from . import main as M
    sample_art()  # made now if it isn't there yet, so the key doesn't change when the first picture is drawn
    here = os.path.dirname(__file__)
    return {"fonts": D.font_stamps(), "code": [M._mtime(os.path.join(here, f)) for f in ("posters.py", "postertemplates.py", "render.py")],
            "sample": M._mtime(os.path.join(settings.DATA, "template-sample.jpg"))}


def thumb_key(name: str, ctx: dict | None = None, raw: bytes | None = None):
    """(key, template) for a poster template; 404 when there's none. The template is None when its file isn't readable JSON.
    `ctx` (thumb_context()) and `raw` (the file's bytes, already read) are given when many keys are worked out."""
    from . import designroutes as D
    from . import main as M
    if not safe_name(name):
        raise HTTPException(404, "No such template")
    if raw is None:
        try:
            with open(tpath(name), "rb") as f:
                raw = f.read()
        except (OSError, ValueError):  # ValueError: a null byte in the name
            raise HTTPException(404, f"There's no poster template called “{name}”.")
    try:
        tpl = json.loads(raw)
    except ValueError:
        tpl = None
    ctx = ctx or thumb_context()
    parts = [M.hashlib.sha1(raw).hexdigest(), "pt1", M.tree_stamp(os.path.join(tdir(), safe_name(name))),
             D._picture_stamps(tpl) if tpl is not None else [], ctx["fonts"], ctx["code"], ctx["sample"]]
    stamp = plugins.kind_stamp(tpl.get("kind")) if isinstance(tpl, dict) else ""
    if stamp:  # a plugin's kind: its picture follows the plugin (or is the placeholder while it is off); other templates' keys are as they were
        parts.append("plugin:" + stamp)
    return M._hash(parts), tpl


def thumb_keys() -> dict:
    out = {}
    ctx = thumb_context()
    for name, stem, raw in _template_files():
        try:
            key, tpl = thumb_key(name, ctx, raw if safe_name(name) == stem else None)  # (the file thumb_key would open is this one)
        except HTTPException:
            continue
        if isinstance(tpl, dict):
            out[name] = key
    return out


def usage() -> dict:
    """How many saved posters use each poster template: one pass over DATA_DIR/posters/*.json, design["template"] compared
    through safe_name() on both sides. A file that can't be read is skipped."""
    used: dict = {}
    d = os.path.join(settings.DATA, "posters")
    if os.path.isdir(d):
        for f in os.listdir(d):
            if not f.endswith(".json"):
                continue
            try:
                with open(os.path.join(d, f), encoding="utf-8") as fh:
                    n = ((json.load(fh).get("design") or {}).get("template"))
                if n:
                    n = safe_name(n)
                    used[n] = used.get(n, 0) + 1
            except Exception:
                continue
    return {name: used.get(safe_name(name), 0) for name, _ in _template_names()}


_THUMB_SEM_P = {"loop": None, "sem": None}


@router.get("/api/poster-templates/{name}/thumb.jpg")
async def api_tpl_thumb(name: str, v: str = ""):
    """The template as a season poster on the sample picture, ~200 px wide. Kept for good only when ?v is the current key."""
    from . import designroutes as D
    import asyncio
    from fastapi.responses import FileResponse, Response
    from . import main as M, posters as P
    key, tpl = await asyncio.to_thread(thumb_key, name)
    cache = M.THUMB_CACHE if v == key else "no-cache"
    out = D.thumb_file("posters", safe_name(name), key)
    if os.path.exists(out):
        return FileResponse(out, media_type="image/jpeg", headers={"Cache-Control": cache})
    if not isinstance(tpl, dict):
        return Response(status_code=404, headers={"Cache-Control": "no-store"})
    if _THUMB_SEM_P["loop"] is not asyncio.get_running_loop():
        _THUMB_SEM_P["loop"], _THUMB_SEM_P["sem"] = asyncio.get_running_loop(), asyncio.Semaphore(2)
    async with _THUMB_SEM_P["sem"]:
        if os.path.exists(out):  # made while this one waited
            return FileResponse(out, media_type="image/jpeg", headers={"Cache-Control": cache})

        def draw():
            design = sample_design(name)
            with P._RENDERS:  # the same two-at-a-time limit as the poster previews
                img, warn, _ = P.draw(design)
            img = img.resize((200, round(H * 200 / W)), Image.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=88)
            return buf.getvalue(), warn
        try:
            data, warn = await asyncio.to_thread(draw)
        except Exception as e:  # damaged template, a missing picture...: no picture, the page keeps its placeholder
            print(f"poster template picture for {name!r} failed: {e!r}", flush=True)
            return Response(status_code=404, headers={"Cache-Control": "no-store"})
        if any(str(x).startswith("Font not found") for x in warn):  # a stand-in font drawn: a font uploaded later must show
            return Response(data, media_type="image/jpeg", headers={"Cache-Control": "no-store"})
        await asyncio.to_thread(D.thumb_store, "posters", safe_name(name), key, data)  # inside the wait: the next one finds the file
        return Response(data, media_type="image/jpeg", headers={"Cache-Control": cache})


@router.get("/api/poster-templates/export-all")
def api_export_all(fonts: int = 0):
    """Every poster template as one bundle of template zips (what Download template makes for each); Import takes it back."""
    from . import designroutes as D
    names = sorted((os.path.splitext(f)[0] for f in os.listdir(tdir()) if f.endswith(".json")), key=str.casefold)
    if not names:
        raise HTTPException(404, "There are no poster templates to export.")
    os.makedirs(os.path.join(settings.DATA, "tmp"), exist_ok=True)
    return D.bundle_response(names, lambda z, n: _poster_zip(z, n, bool(fonts)), "(poster template)", "Poster templates.zip")


@router.get("/api/poster-templates/{name}")
def api_get(name: str):
    t = load_template(name)
    return {**t, "logos": [{"name": l["name"], "image": l["image"], "box": l["box"], **_angle(l), **_look(l)} for l in t.get("logos") or []]}


@router.post("/api/poster-templates")
async def api_import(file: UploadFile = File(...), name: str = Form("")):
    """Import: a PSD (named by `name`, as always) or the zip that Download template makes (the template's own name unless `name` is
    sent; 409 with `exists` when that name is taken, never replaced). A zip is told by what is in it, not by its name."""
    import asyncio
    from fastapi.responses import JSONResponse
    from . import templatezip
    fd, tmp = tempfile.mkstemp(suffix=".psd")
    os.close(fd)
    try:
        is_zip = await templatezip.spool_upload(file, tmp)  # streamed to disk in 1 MB pieces, as a PSD always was
    except templatezip.Refused as ex:
        raise HTTPException(ex.status, str(ex))
    if is_zip and not name and templatezip.bundle_members(tmp):  # an Export all bundle: every template in it
        try:
            result = await asyncio.to_thread(templatezip.import_bundle, tmp, templatezip.import_posters)
        except templatezip.Refused as ex:
            raise HTTPException(ex.status, str(ex))
        finally:
            os.remove(tmp)
        return {"bundle": result, "zip": True}
    if is_zip:
        try:
            tpl, notes = await asyncio.to_thread(templatezip.import_posters, tmp, name)
        except templatezip.Taken as ex:
            return JSONResponse({"error": str(ex), "exists": ex.exists}, status_code=409)
        except templatezip.Refused as ex:
            raise HTTPException(ex.status, str(ex))
        finally:
            os.remove(tmp)
        return {"name": tpl["name"], "overlays": len(tpl.get("overlays") or []), "logos": len(tpl.get("logos") or []), "title": bool(tpl.get("title")),
                "label": bool(tpl.get("label")), "missing_fonts": tpl.get("missing_fonts") or [], "notes": notes, "zip": True}
    try:
        if not (file.filename or "").lower().endswith(".psd"):
            raise HTTPException(400, "Choose a Photoshop file (.psd) or a template zip.")
        name = safe_name(name or os.path.splitext(file.filename)[0])
        if not name:
            raise HTTPException(400, "No template name")
        import asyncio
        try:
            tpl = await asyncio.to_thread(import_poster_psd, tmp, name)
            from . import main as M
            M.keep_psd("posters", tpl["name"], tmp, tpl.get("notes"))
        except HTTPException:
            raise
        except Exception as ex:
            raise HTTPException(400, f"Couldn't read {file.filename}: {ex}")
    finally:
        os.remove(tmp)
    return {"name": tpl["name"], "overlays": len(tpl["overlays"]), "logos": len(tpl["logos"]), "title": bool(tpl["title"]),
            "label": bool(tpl["label"]), "missing_fonts": tpl["missing_fonts"], "notes": tpl["notes"]}


def _poster_zip(z, name: str, fonts: bool = False) -> None:
    """What Download template puts in a poster template's zip (also what its Backup copy holds, without fonts)."""
    t = load_template(name)

    def pictures(z):
        d = os.path.join(tdir(), safe_name(name))
        if os.path.isdir(d):
            for root, _, files in os.walk(d):
                for f in sorted(files):
                    full = os.path.join(root, f)
                    z.write(full, os.path.join(safe_name(name), os.path.relpath(full, d)))
    templatestore.zip_into(POSTER, z, name, t, [x["font"] for x in template_fonts(t)], pictures,
                           (lambda f: templatestore.font_file_in(f, render.resolve_font, render.FONT_DIRS)) if fonts else None)


@router.get("/api/poster-templates/{name}/download")
def api_download(name: str, fonts: int = 0):
    """A poster template as a zip: the PSD it was imported from (when CardForge kept a copy), its template file as it is
    now and the pictures CardForge made from the PSD (a folder named like it). fonts.txt lists the fonts; the font files
    (fonts/) are included only with ?fonts=1 (they may be licensed, so he is asked first)."""
    from . import designroutes as D
    load_template(name)
    return D.zip_response(lambda z: _poster_zip(z, name, bool(fonts)), safe_name(name) + " (poster template).zip")


# ---------------------------------------------------------------- editing the template's JSON by hand
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def check_template(name: str, t, kind: str | None = None, held: bool = False) -> list[str]:
    """What's wrong with a template's JSON, in plain words (empty when it's fine). Checks what CardForge reads; other keys are left alone.
    `kind` (importing a zip: the template isn't on disk yet) is the kind to hold it to; `held` = a plugin kind whose plugin isn't on is
    accepted as it is (nothing of the plugin's own can be checked then)."""
    out: list[str] = []
    if not isinstance(t, dict):
        return ["The JSON must be one object { ... }."]
    if safe_name(t.get("name")) != safe_name(name):
        out.append(f"\"name\" must stay “{name}” (it's the template's file name).")
    if kind is None:
        try:
            kind = load_template(name).get("kind") or "style"
        except HTTPException:
            kind = "style"
    if (t.get("kind") or "style") != kind:
        out.append(f"\"kind\" must be \"{kind}\".")
    if plugins.is_plugin_kind(kind):
        dec = plugins.poster_kind_on(kind)
        if not dec and not held:
            return [needs_kind(kind)]
        if dec and dec["check"]:
            try:
                out += [str(x) for x in dec["check"](t) or []]
            except Exception as ex:
                out.append(f"The {dec['plugin_name']} plugin couldn't check this template ({ex.__class__.__name__}: {ex}).")
    if t.get("canvas") is not None and not (isinstance(t["canvas"], str) and _HEX.match(t["canvas"])):
        out.append("\"canvas\" must be a colour like \"#000000\" or null.")
    for key in ("overlays", "logos"):
        items = t.get(key)
        if not isinstance(items, list):
            out.append(f"\"{key}\" must be a list ([] for none).")
            continue
        for i, o in enumerate(items, 1):
            at = f"{key}[{i}]"
            if not isinstance(o, dict):
                out.append(f"{at} must be an object.")
                continue
            if _clean_picture(o) is None:
                out.append(f"{at}: needs \"image\" (a file inside the poster templates folder) and \"box\": [x, y, width, height].")
            if o.get("kinds") is not None and not (isinstance(o["kinds"], list) and all(k in KINDS for k in o["kinds"])):
                out.append(f"{at}: \"kinds\" must be a list of {', '.join(KINDS)}, or left out.")
            if o.get("shadow") is not None and not isinstance(o["shadow"], dict):
                out.append(f"{at}: \"shadow\" must be an object {{ color, opacity, blur, distance, angle }} or left out.")
            if o.get("angle") is not None and not _num(o["angle"]):
                out.append(f"{at}: \"angle\" must be a number (degrees, clockwise) or left out.")
            if o.get("opacity") is not None and not (_num(o["opacity"]) and 0 <= o["opacity"] <= 1):
                out.append(f"{at}: \"opacity\" must be a number from 0 to 1 or left out.")
            if o.get("blend") is not None and o["blend"] not in ("normal", "multiply", "screen", "overlay", "hard_light"):
                out.append(f"{at}: \"blend\" must be normal, multiply, screen, overlay or hard_light, or left out.")
            if key == "logos" and not str(o.get("name") or "").strip():
                out.append(f"{at}: needs a \"name\" (the network, e.g. \"BBC - white\").")
    for key, need in (("title", ("font", "size", "spacing", "color", "x", "y")), ("label", ("font", "size", "spacing", "color", "y"))):
        o = t.get(key)
        if o is None:
            continue
        if not isinstance(o, dict):
            out.append(f"\"{key}\" must be an object or null.")
            continue
        for f in need:
            v = o.get(f)
            ok = (isinstance(v, str) and bool(v.strip())) if f == "font" else (isinstance(v, str) and _HEX.match(v)) if f == "color" else _num(v)
            if not ok:
                out.append(f"{key}.{f}: " + ("a font name." if f == "font" else "a colour like \"#FFFFFF\"." if f == "color" else "a number."))
        for f in (("width", "line") if key == "title" else ()):
            if f in o and not _num(o[f]):
                out.append(f"{key}.{f}: a number (or leave it out).")
        if key == "label" and "shadow" in o and not isinstance(o["shadow"], bool):
            out.append("label.shadow: true or false.")
        if key == "label" and o.get("shadow_set") is not None and not isinstance(o["shadow_set"], dict):
            out.append("label.shadow_set: an object { color, opacity, blur, distance, angle } or leave it out.")
        if key == "label" and o.get("align") not in (None, "left", "centre", "right"):
            out.append("label.align: \"left\", \"centre\" or \"right\", or leave it out.")
        if "upper" in o and not isinstance(o["upper"], bool):
            out.append(f"{key}.upper: true or false.")
    if t.get("texts") is not None:
        if not isinstance(t["texts"], list):
            out.append("\"texts\" must be a list ([] for none).")
        else:
            for i, o in enumerate(t["texts"], 1):
                if _text_item(o) is None:
                    out.append(f"texts[{i}] must be an object.")
                    continue
                for f in ("size", "spacing", "x", "y", "width"):
                    if f in o and not _num(o[f]):
                        out.append(f"texts[{i}].{f}: a number.")
                if "color" in o and not (isinstance(o["color"], str) and _HEX.match(o["color"])):
                    out.append(f"texts[{i}].color: a colour like \"#FFFFFF\".")
                if o.get("align") not in (None, "left", "centre", "right"):
                    out.append(f"texts[{i}].align: \"left\", \"centre\" or \"right\", or leave it out.")
    for key, nums, extra in (("gradient", ("opacity", "height", "angle", "opacity_end"), "from"), ("shadow", ("opacity", "blur", "distance", "angle"), None), ("glow", ("size", "intensity"), None)):
        o = t.get(key)
        if o is None:
            continue
        if not isinstance(o, dict):
            out.append(f"\"{key}\" must be an object or null.")
            continue
        if "on" in o and not isinstance(o["on"], bool):
            out.append(f"{key}.on: true or false.")
        if key == "gradient" and o.get("at") is not None and not (isinstance(o["at"], int) and not isinstance(o["at"], bool) and o["at"] >= 0):
            out.append("gradient.at: how many of the pictures sit under the gradient (0 or more), or leave it out for all of them.")
        if "color" in o and not (isinstance(o["color"], str) and _HEX.match(o["color"])):
            out.append(f"{key}.color: a colour like \"#000000\".")
        for f in nums:
            if f in o and not _num(o[f]):
                out.append(f"{key}.{f}: a number.")
        if extra and o.get(extra) not in (None, "top", "bottom", "left", "right"):
            out.append(f"{key}.{extra}: \"top\", \"bottom\", \"left\" or \"right\".")
        if key == "gradient" and "color_end" in o and not (o["color_end"] is None or (isinstance(o["color_end"], str) and _HEX.match(o["color_end"]))):
            out.append("gradient.color_end: a colour like \"#000000\", or leave it out.")
    return out


@router.get("/api/poster-templates/{name}/json")
def api_get_json(name: str):
    """The template as it is saved, for editing by hand (a plugin's kind may write out all its settings)."""
    t = load_template(name)
    dec = plugins.poster_kind_on(t.get("kind"))
    if dec and dec["json_view"]:
        try:
            t = dec["json_view"](json.loads(json.dumps(t))) or t
        except Exception as ex:
            plugins.hook_failed(dec["plugin_name"], "showing a template's JSON", ex)
    return t


@router.put("/api/poster-templates/{name}/json")
def api_put_json(name: str, body: dict = Body(...)):
    """body: {text: the JSON}. Checked first; a template with problems isn't saved, and the answer lists them."""
    t0 = load_template(name)
    try:
        t = json.loads(str(body.get("text") or ""))
    except json.JSONDecodeError as ex:
        raise HTTPException(400, f"That isn't valid JSON: {ex.msg} (line {ex.lineno}, column {ex.colno}).")
    problems = check_template(name, t)
    if problems:
        raise HTTPException(400, "Not saved:\n" + "\n".join("• " + x for x in problems[:12]) + (f"\n…and {len(problems) - 12} more." if len(problems) > 12 else ""))
    t["name"] = t0["name"]
    t["missing_fonts"] = missing_now(t)
    templatestore.write(POSTER, name, t)
    return {"ok": True, "missing_fonts": t["missing_fonts"]}


# ---------------------------------------------------------------- remove background (cutout.py)
@router.get("/api/cutout/status")
def api_cutout_status():
    return cutout.status()


@router.post("/api/cutout/prepare")
def api_cutout_prepare():
    """Starts the one-time download of the background-removal model."""
    return cutout.prepare()


def _next_name(folder: str, stem: str) -> str:
    n = 1
    while os.path.exists(os.path.join(folder, f"{stem}-{n:03d}.png")):
        n += 1
    return os.path.join(folder, f"{stem}-{n:03d}.png")


@router.post("/api/poster-templates/{name}/cutout")
async def api_cutout(name: str, body: dict = Body(...)):
    """body: {image}: a picture of this template. Removes its background (the original file is kept; the result and the
    mask are new files in the template's folder). Answers {image: the cut-out, original, mask}."""
    import asyncio
    load_template(name)
    src = body.get("image")
    if not picture_ok(src):
        raise HTTPException(400, "That picture isn't one of this template's.")
    if not cutout.status()["ready"]:
        raise HTTPException(409, "The background-removal model isn't downloaded yet.")
    folder = os.path.join(tdir(), safe_name(name))
    os.makedirs(folder, exist_ok=True)

    def work():
        with Image.open(src) as im:
            im = im.convert("RGBA")
        mask = cutout.mask_for(im)
        out_path, mask_path = _next_name(folder, "cutout"), _next_name(folder, "mask")
        cutout.apply_mask(im, mask).save(out_path)
        mask.save(mask_path)
        return out_path, mask_path
    try:
        out_path, mask_path = await asyncio.to_thread(work)
    except Exception as ex:
        raise HTTPException(500, f"Couldn't remove the background: {ex}")
    return {"image": out_path, "original": src, "mask": mask_path}


@router.post("/api/poster-templates/{name}/cutout/mask")
async def api_cutout_mask(name: str, file: UploadFile = File(...), original: str = Form(...)):
    """The cut-out touched up by hand: `file` is the mask as the editor painted it (a PNG whose opacity is the mask), `original`
    the picture before its background was removed. Answers the new cut-out and its mask."""
    import asyncio
    import io
    load_template(name)
    if not picture_ok(original):
        raise HTTPException(400, "That picture isn't one of this template's.")
    data = await file.read()
    folder = os.path.join(tdir(), safe_name(name))

    def work():
        with Image.open(original) as im:
            im = im.convert("RGBA")
        with Image.open(io.BytesIO(data)) as mk:
            mask = mk.convert("RGBA").getchannel("A") if "A" in mk.getbands() else mk.convert("L")
        if mask.size != im.size:
            mask = mask.resize(im.size, Image.Resampling.LANCZOS)
        out_path, mask_path = _next_name(folder, "cutout"), _next_name(folder, "mask")
        cutout.apply_mask(im, mask).save(out_path)
        mask.save(mask_path)
        return out_path, mask_path
    try:
        out_path, mask_path = await asyncio.to_thread(work)
    except Exception as ex:
        raise HTTPException(400, f"Couldn't use that mask: {ex}")
    return {"image": out_path, "mask": mask_path}


def _blank(name: str) -> dict:
    """A new, empty poster template (title and label styles and finishing touches as a new poster starts), written to disk."""
    from . import posters as P
    if os.path.isfile(tpath(name)):
        raise HTTPException(409, f"There's already a poster template called “{name}”.")
    d = P.default_design(SAMPLE)
    lg, lb = d["logo"], d["label"]
    tpl = {"name": name, "source": None, "kind": "style", "overlays": [], "logos": [], "notes": [], "missing_fonts": [],
           "title": {k: lg[k] for k in ("font", "size", "spacing", "color", "x", "y", "upper")} | {"text": ""},
           "label": {k: lb[k] for k in ("font", "size", "spacing", "color", "y")} | {"text": "SEASON ONE"},
           "gradient": d["gradient"], "shadow": d["shadow"], "glow": d["glow"]}
    tpl["missing_fonts"] = missing_now(tpl)
    templatestore.write(POSTER, name, tpl)
    return tpl


@router.post("/api/poster-templates/new")
def api_new(body: dict = Body(...)):
    """A new, empty poster template, ready to open in the editor. Answers its name and the editor's key."""
    name = safe_name(body.get("name"))
    if not name:
        raise HTTPException(400, "Give the template a name.")
    _blank(name)
    return {"name": name, "key": tpl_key(name)}


def create_from_poster(name: str, design: dict) -> dict:
    """A new poster template from a poster's own design: its title and label styles, extra texts, finishing touches,
    background and pictures (each picture file copied into the new template's folder, so the template stands alone). The
    poster's picture and wording are not part of it. Answers {"name", "notes": what could not be kept, "images": copies made}."""
    import copy
    name = safe_name(name)
    if not name:
        raise HTTPException(400, "Give the template a name.")
    if os.path.isfile(tpath(name)):
        raise HTTPException(409, f"There's already a poster template called “{name}”.")
    d = copy.deepcopy(design or {})
    if d.get("fixed"):
        dec = plugins.poster_kind_on((d["fixed"] or {}).get("_kind")) if isinstance(d["fixed"], dict) else None
        if not (dec and dec["can_save_as_template"]):
            who = f" (the {dec['plugin_name']} plugin)" if dec else ""
            raise HTTPException(400, f"This poster's design comes whole from a template{who}: change that template instead.")
        d["fixed"] = None
    notes: list[str] = []
    folder = os.path.join(tdir(), name)
    made: dict[str, str] = {}  # picture file in another template's folder -> its copy in this one

    def keep(path):
        if not picture_ok(path):
            return path
        if path not in made:
            os.makedirs(folder, exist_ok=True)
            base = os.path.basename(path)
            to, n = os.path.join(folder, base), 1
            while os.path.exists(to):
                n += 1
                to = os.path.join(folder, f"{n}-{base}")
            shutil.copyfile(path, to)
            made[path] = to
        return made[path]

    def own(o):
        o = dict(o)
        for k in ("image", "original", "mask"):
            if o.get(k):
                o[k] = keep(o[k])
        return o

    try:
        d["overlays"] = [own(o) for o in d.get("overlays") or [] if isinstance(o, dict)]
        # network logos: all of the poster's template's own (the one on this poster as it is now), else just the one on the poster
        logos = []
        src = d.get("template")
        if src and os.path.isfile(tpath(src)):
            logos = [dict(x) for x in load_template(src).get("logos") or [] if isinstance(x, dict)]
        cn = d.get("corner")
        if isinstance(cn, dict) and cn.get("image"):
            hit = next((x for x in logos if x.get("name") == cn.get("name")), None)
            if hit is not None:
                hit.update({k: cn[k] for k in ("box", "angle", "opacity", "blend", "shadow") if k in cn})
                hit["hidden"] = bool(cn.get("hidden"))
            else:
                logos.append({k: cn[k] for k in ("name", "image", "box", "angle", "opacity", "blend", "shadow") if k in cn} | {"hidden": bool(cn.get("hidden"))})
        d["logos"] = [own(x) for x in logos]
        # a label that is off only because this poster is a show's: keep its style, with no wording, so it stays off
        lb = d.setdefault("label", {})
        if not lb.get("on"):
            lb["on"], lb["text"] = True, ""
        else:  # the season's own wording (SEASON FOUR, SERIES FOUR, SPECIALS) is the poster's, not the template's: the template says it for each season
            t = (lb.get("text") or "").strip().upper()
            if t == "SPECIALS":
                notes.append("The label said SPECIALS, which is only for that poster: the template's label is written for each season instead.")
            if t == "SPECIALS" or t in {season_label(n, sr) for n in range(1, 100) for sr in (False, True, render.MINI)}:
                lb["text"] = season_label(1)
        if (d.get("logo") or {}).get("style") == "image":
            notes.append("The title is a logo picture, which a template can't hold, so the new template has no title style.")
        d["sample"] = {"kind": "season"}
        _blank(name)
        missing = save_from_design(name, d)
    except Exception:
        if os.path.isdir(folder) and not os.path.isfile(tpath(name)):
            shutil.rmtree(folder, ignore_errors=True)
        if os.path.isfile(tpath(name)):
            try:
                templatestore.delete(POSTER, name)
            except Exception as ex:  # the original error is re-raised below; this one is only the clean-up failing
                activitylog.add_once("errors", f"Half-made poster template '{name}' could not be removed: {ex.__class__.__name__}", "warn")
        raise
    if missing:
        notes.append("Picture files missing and kept in the template: " + ", ".join(missing) + ".")
    return {"name": name, "notes": notes, "images": made}  # images: each picture file used here -> its copy in the new template


@router.post("/api/poster-templates/{name}/picture")
async def api_add_picture(name: str, file: UploadFile = File(...)):
    """Adds a picture to a template (kept in its folder as a PNG): answers the picture as the editor lists it, at the top
    left, scaled down to fit the poster's width when it's bigger."""
    import io
    load_template(name)
    data = await file.read()
    try:
        with Image.open(io.BytesIO(data)) as im:
            im = im.convert("RGBA")
    except Exception:
        raise HTTPException(400, "That file isn't a picture CardForge can read.")
    d = os.path.join(tdir(), safe_name(name))
    os.makedirs(d, exist_ok=True)
    n = 1
    while os.path.exists(os.path.join(d, f"added-{n:03d}.png")):
        n += 1
    path = os.path.join(d, f"added-{n:03d}.png")
    im.save(path)
    w, h = im.size
    k = min(1.0, W / w)
    return {"name": os.path.splitext(os.path.basename(file.filename or "picture"))[0][:80], "image": path,
            "box": [0, 0, round(w * k, 1), round(h * k, 1)], "hidden": False}


@router.post("/api/poster-templates/{name}/font")
def api_use_font(name: str, body: dict = Body(...)):
    """body: {from: a font the template names, to: a font CardForge has (its file name or its name)}. The template then
    uses `to` wherever it named `from`. Nothing else in it changes."""
    old, new = str(body.get("from") or ""), str(body.get("to") or "")
    if not render.resolve_font(new):
        raise HTTPException(400, f"CardForge doesn't have a font called “{new}”. Upload it under Design → Fonts first.")
    t = load_template(name)
    hit = [x for x in template_fonts(t) if x["font"] == old]
    if not hit:
        raise HTTPException(400, f"“{name}” doesn't use a font called “{old}”.")
    for x in hit:
        x["font"] = new
    t["missing_fonts"] = missing_now(t)
    templatestore.write(POSTER, name, t)
    return {"missing_fonts": t["missing_fonts"]}


@router.delete("/api/poster-templates/{name}")
def api_delete(name: str):
    """Removes the template and its pictures (CardForge's own copies, made when it was imported). Posters that used it
    keep its look until they're given another template, and lose its pictures."""
    from . import designroutes as D
    if not os.path.isfile(tpath(name)):
        raise HTTPException(404, "No such template")
    templatestore.delete(POSTER, name)
    D.thumb_forget("posters", safe_name(name))
    return {"ok": True}


# ---------------------------------------------------------------- copying, renaming and updating posters
def _retarget(v, old: str, new: str):
    """v (JSON) with every file path under the folder `old` moved under `new`."""
    if isinstance(v, str):
        return new + v[len(old):] if v == old or v.startswith(old + os.sep) else v
    if isinstance(v, list):
        return [_retarget(x, old, new) for x in v]
    if isinstance(v, dict):
        return {k: _retarget(x, old, new) for k, x in v.items()}
    return v


def _new_name(body: dict, old: str) -> str:
    name = safe_name(body.get("name"))
    if not name:
        raise HTTPException(400, "Give the template a name.")
    if os.path.isfile(tpath(name)) and name != safe_name(old):
        raise HTTPException(409, f"There's already a poster template called “{name}”.")
    return name


def _poster_renamed(old: str, new: str | None) -> None:
    """Posters that use a template follow it to its new name: their template name and picture files are pointed at it.
    (A deleted template leaves its posters as they are: they keep its look and lose its pictures.)"""
    if new is None:
        return
    from . import main as M
    old_dir, new_dir = os.path.join(tdir(), safe_name(old)), os.path.join(tdir(), safe_name(new))
    for key, saved in _posters_using(old):
        saved["design"] = _retarget(saved["design"], old_dir, new_dir)
        saved["design"]["template"] = new
        M.write_json(M.dpath("posters", key + ".json"), saved)


def _psd_copy(n: str) -> str:
    from . import main as M
    return M.psd_copy("posters", n)


def _backup_dirs(name: str) -> list[str]:
    from . import main as M
    return M._backup_template_dirs(name, True)


POSTER = templatestore.Kind(
    "poster template", tdir, safe_name, _psd_copy, pictures_dir=lambda n: os.path.join(tdir(), safe_name(n)),
    retarget=_poster_renamed, not_found=lambda n: HTTPException(404, f"There's no poster template called “{n}”."),
    taken=lambda n: HTTPException(409, f"There's already a poster template called “{n}”."),
    forget_on_copy=(), indent=1, ensure_ascii=True, build_zip=_poster_zip, backup_suffix=" (poster template)",
    backup_dirs=_backup_dirs, backup_fonts=True, builtin_font=lambda f: os.path.exists(os.path.join(render.FONT_DIRS[1], f)))


def _posters_using(name: str) -> list[tuple[str, dict]]:
    """(poster key, its saved file's contents) for every poster whose design uses the template `name`: compared through
    safe_name() on both sides, the same rule as the "Used by" count."""
    from . import main as M
    folder = os.path.dirname(M.dpath("posters", "x.json"))
    out = []
    for f in sorted(os.listdir(folder)):
        if not f.endswith(".json"):
            continue
        saved = M.read_json(os.path.join(folder, f), {})
        if isinstance(saved, dict) and safe_name((saved.get("design") or {}).get("template")) == safe_name(name) != "":
            out.append((f[:-5], saved))
    return out


@router.post("/api/poster-templates/{name}/duplicate")
def api_duplicate(name: str, body: dict = Body(...)):
    """A copy of the template under another name (body: name). Answers its name and the editor's key."""
    new = _new_name(body, name)
    if new == safe_name(name):
        raise HTTPException(409, f"There's already a poster template called “{new}”.")
    templatestore.copy(POSTER, name, new)
    return {"name": new, "key": tpl_key(new)}


@router.post("/api/poster-templates/{name}/rename")
def api_rename(name: str, body: dict = Body(...)):
    """Gives the template another name (body: name). Posters that use it follow: their template name and picture files are
    pointed at the new one. Answers the new name."""
    from . import designroutes as D
    new = _new_name(body, name)
    if new == safe_name(name):
        return {"name": new, "key": tpl_key(new), "posters": 0}
    users = len(_posters_using(name))
    templatestore.rename(POSTER, name, new)  # its posters follow: see _poster_renamed
    D.thumb_forget("posters", safe_name(name))
    return {"name": new, "key": tpl_key(new), "posters": users}


@router.post("/api/poster-templates/{name}/create-missing")
def api_create_missing(name: str):
    """Makes the designs the template's shows are missing: the show's poster and a poster for each season Sonarr lists (see autoposters.py)."""
    from . import autoposters
    return autoposters.create(name)


@router.post("/api/poster-templates/{name}/auto-posters")
def api_auto_posters(name: str, body: dict = Body(...)):
    """body: on. A complete design (a plugin's) with this on makes its shows' missing posters by itself (see autoposters.py); starts a pass now."""
    import threading
    from . import autoposters
    tpl = load_template(name)
    on = bool(body.get("on"))
    if on and not autoposters.can_create(tpl):
        raise HTTPException(400, "This poster template needs a picture on each poster, so it can't make posters by itself. Only a complete design (a plugin's) can.")
    tpl["auto_posters"] = on
    templatestore.write(POSTER, name, tpl)
    if on:
        threading.Thread(target=autoposters.run, daemon=True).start()
    return {"on": on}


@router.post("/api/poster-templates/{name}/update-posters")
def api_update_posters(name: str):
    """Applies the template again to every poster that uses it, each keeping its own art and wording. A poster that can't be
    reached (its show is gone from Sonarr, say) is skipped and named."""
    from . import posters as P
    load_template(name)
    done, skipped = 0, []
    stamp = time.strftime("%Y-%m-%d %H:%M")
    for key, saved in _posters_using(name):
        try:
            sub = P.subject(key)
            P.store(key, design=P._with_template(P.load(key, sub)["design"], name, sub), edited_at=stamp)
            done += 1
        except HTTPException as e:
            skipped.append(f"{key}: {e.detail}")
    return {"updated": done, "skipped": skipped}
