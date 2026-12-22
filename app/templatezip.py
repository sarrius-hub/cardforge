"""Importing a card template or a poster template from the zip that Download template makes (Design → Card templates / Poster
templates → Import). Plain code, not endpoints: the routes are `api_import_psd` in designroutes.py and `api_import` in postertemplates.py,
which send a zip here and a PSD down their own way. `import_cards` and `import_posters` share everything but what is particular to
each kind (where its pictures go and how its JSON points at them).

The zip is UNTRUSTED (it may come from anyone), so it is held to the same kind of rules as plugininstall.py: everything is read and
checked in memory (counted as it is read) first, and only when all has passed is anything put in CardForge's own folders. A refusal
leaves nothing behind. Nothing of his is ever overwritten: a template with that name is not replaced (Taken, the page asks for another name), a picture
that has the same name but other contents is added under a new name (and the template's JSON follows it), a font that is already there is
kept. Nothing in the zip is ever run; the PSD in it (if any) is only kept as a copy, never read.
"""
from __future__ import annotations

import io
import json
import os
import re
import stat
import math
import tempfile
import threading
import unicodedata
import zipfile

from PIL import Image, ImageFont

from . import render, settings, templatestore

MAX_ZIP = 100 * 1024 * 1024        # the uploaded zip
MAX_UNPACKED = 300 * 1024 * 1024   # everything in it once unpacked (counted as it is read, not as the zip says)
MAX_FILES = 500                    # entries in the zip, folders included
MAX_JSON = 2 * 1024 * 1024         # the template's own file
MAX_PIXELS = 89_000_000            # one picture, read from its header (just under Pillow's own bomb limit, so opening it never warns; his largest real texture is 42 MP)
MAX_PICTURE_BUDGET = 250_000_000   # all the pictures of one zip together
MAX_SIDE = 8000                    # a card template's width or height, and
MAX_CARD_PIXELS = 40_000_000       # its width times its height (his are 1280 x 720; the largest real ones far below)
MAX_NAME_CHARS, MAX_NAME_BYTES = 120, 200
PICTURE_EXTS = (".png", ".jpg", ".jpeg", ".webp")
FONT_EXTS = (".ttf", ".otf", ".ttc")  # what CardForge's font list reads (render.font_index)
STAGE_PREFIX = ".template-import-"
_lock = threading.Lock()


class Refused(Exception):
    """A zip that is not imported: the message is in plain words for the page."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class Taken(Refused):
    """The template's name is already used: `exists` is that name, so the page can ask for another."""

    def __init__(self, name: str, label: str = "template"):
        super().__init__(f"A {label} called “{name}” already exists. Nothing was changed.", 409)
        self.exists = name


def looks_like_zip(path: str) -> bool:
    """A real zip by what is in it (not by the file's name): it starts like one and has a zip's end record."""
    try:
        with open(path, "rb") as f:
            if f.read(2) != b"PK":
                return False
        return zipfile.is_zipfile(path)
    except OSError:
        return False


async def spool_upload(file, tmp: str) -> bool:
    """Streams the upload to the file `tmp` in 1 MB pieces (never all in memory) and says whether it is a zip. A file that starts like a zip
    and is over MAX_ZIP is refused as soon as that is seen (tmp is removed then); anything else, as ever, is as long as it is."""
    total, zipish = 0, None
    try:
        with open(tmp, "wb") as out:
            while chunk := await file.read(1 << 20):
                if zipish is None:
                    zipish = chunk[:2] == b"PK"
                total += len(chunk)
                if zipish and total > MAX_ZIP:
                    raise Refused(f"That file is over {_mb(MAX_ZIP)}; a template zip may be at most that.", 413)
                out.write(chunk)
    except BaseException:
        remove_quietly(tmp)
        raise
    return bool(zipish) and looks_like_zip(tmp)


def remove_quietly(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def _declared_entries(path: str) -> int:
    """How many entries the zip's end record says it has, read before zipfile builds the whole list (65535 = "too many to say here" counts as many)."""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        f.seek(max(0, size - 65557))
        tail = f.read()
    i = tail.rfind(b"PK\x05\x06")
    if i < 0 or len(tail) < i + 22:
        return 0
    return int.from_bytes(tail[i + 10:i + 12], "little")


def _mb(n: int) -> str:
    return f"{n // (1024 * 1024)} MB"


def _show(name: str) -> str:
    t = "".join(c if c.isprintable() else "?" for c in name)
    return repr(t if len(t) <= 60 else t[:57] + "...")


def _parts(info: zipfile.ZipInfo) -> list[str]:
    raw = info.orig_filename  # zipfile cuts info.filename at a NUL, so the original is the one to look at
    shown = _show(raw)
    if "\x00" in raw:
        raise Refused(f"The zip holds a file with a hidden character in its name ({shown}), so nothing was imported.")
    if "\\" in raw:
        raise Refused(f"The zip holds a path with a backslash ({shown}), so nothing was imported. Paths in the zip must use forward slashes.")
    if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        raise Refused(f"The zip holds a path that starts at the top of a drive ({shown}), so nothing was imported.")
    parts = raw.split("/")
    if parts[-1] == "":  # a folder entry
        parts = parts[:-1]
    if not parts or any(p in ("", ".", "..") for p in parts):
        raise Refused(f"The zip holds a path that goes up or out of its own folder ({shown}), so nothing was imported.")
    return parts


def _junk(parts: list[str]) -> bool:
    """What Finder adds to a zip and nobody wants: skipped, not an error."""
    return parts[0] == "__MACOSX" or parts[-1] == ".DS_Store" or parts[-1].startswith("._")


def _entries(zf: zipfile.ZipFile) -> list[tuple[zipfile.ZipInfo, list[str]]]:
    """Every file entry that matters with its path (the one folder everything may sit in taken off). Refused for anything unsafe or too big."""
    infos = zf.infolist()
    if len(infos) > MAX_FILES:
        raise Refused(f"The zip holds {len(infos)} files and folders; a template zip has at most {MAX_FILES}.")
    seen, rows, total = set(), [], 0
    for i in infos:
        parts = _parts(i)
        if i.flag_bits & 0x1:
            raise Refused(f"The zip is password protected ({_show(i.orig_filename)}). Import one that isn't.")
        kind = stat.S_IFMT(i.external_attr >> 16) if i.create_system == 3 else 0  # the file type a Unix zip keeps in its attributes (0: none given)
        if kind == stat.S_IFLNK:
            raise Refused(f"The zip holds a link ({_show(i.orig_filename)}), so nothing was imported. Links are not allowed.")
        if kind and kind not in (stat.S_IFREG, stat.S_IFDIR):
            raise Refused(f"The zip holds something that is not a plain file ({_show(i.orig_filename)}), so nothing was imported.")
        key = tuple(p.casefold() for p in parts)
        if key in seen:
            raise Refused(f"The zip holds {_show(i.orig_filename)} twice, so nothing was imported.")
        seen.add(key)
        total += i.file_size
        if _junk(parts) or i.is_dir():
            continue
        rows.append((i, parts))
    if total > MAX_UNPACKED:
        raise Refused(f"The zip unpacks to {_mb(total)}; a template zip may take at most {_mb(MAX_UNPACKED)}.", 413)
    if not rows:
        raise Refused("The zip is empty.")
    if not any(len(p) == 1 for _, p in rows) and len({p[0] for _, p in rows}) == 1:  # everything inside one folder (its name is ignored)
        rows = [(i, p[1:]) for i, p in rows if len(p) > 1]
    return rows


def _read(zf: zipfile.ZipFile, info: zipfile.ZipInfo, budget: list, limit: int | None = None) -> bytearray:
    """One file's bytes, counted as they are read against what the whole zip may unpack to (budget[0] is what is left)."""
    out = bytearray()
    try:
        with zf.open(info) as src:
            while True:
                chunk = src.read(1 << 20)
                if not chunk:
                    break
                out += chunk
                budget[0] -= len(chunk)
                if budget[0] < 0:
                    raise Refused(f"The zip unpacks to more than {_mb(MAX_UNPACKED)}; a template zip may take at most that.", 413)
                if limit is not None and len(out) > limit:
                    raise Refused(f"{_show(info.orig_filename)} is far too large, so nothing was imported.", 413)
    except Refused:
        raise
    except (OSError, NotImplementedError, RuntimeError, zipfile.BadZipFile, ValueError, EOFError) as ex:
        raise Refused(f"The zip could not be unpacked ({ex.__class__.__name__}). It may be damaged.")
    return out


# ---------------------------------------------------------------- the template's JSON
def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_card(r: dict) -> bool:
    """A card template file: psdimport.import_psd always writes a numeric "width" and "height" at the top (so does the Default template), and
    a poster template never has them (it has "size")."""
    return _num(r.get("width")) and _num(r.get("height"))


def _is_poster(r: dict) -> bool:
    """A poster template file: it always has a "logos" list (import_poster_psd and a new template write one, and the poster editor's JSON
    check, postertemplates.check_template, requires it); a card template never has the key."""
    return isinstance(r.get("logos"), list)


WRONG_CARD_PAGE = "This is a card template. Use Import on Design → Card templates."
WRONG_POSTER_PAGE = "This is a poster template. Use Import on Design → Poster templates."
NOT_A_TEMPLATE = "That isn't a CardForge template zip. Import a zip that Download template made."


def size_problem(recipe) -> str | None:
    """Why a card template's size is too big to draw (None when fine): 8000 pixels at most each way and 40 megapixels in all. Used by the import
    and wherever a template is drawn or saved, so no template (imported, edited or copied in by hand) can ask for a canvas beyond that."""
    if not isinstance(recipe, dict):
        return None
    try:
        w, h = float(recipe.get("width", 1280)), float(recipe.get("height", 720))
    except (TypeError, ValueError):
        return "This template's width and height must be numbers."
    if not (math.isfinite(w) and math.isfinite(h)) or w < 1 or h < 1:
        return "This template's width and height must be sizes in pixels."
    if w > MAX_SIDE or h > MAX_SIDE or w * h > MAX_CARD_PIXELS:
        return f"This template is {w:g} × {h:g} pixels, which is too big: a card may be at most {MAX_SIDE} pixels each way and {MAX_CARD_PIXELS // 1_000_000} megapixels."
    return None


# numbers CardForge reads from a template, with the range each may have; other keys (and keys of another shape) are left alone
_RANGES = {"size": (0.1, 5000), "tracking": (-5000, 5000), "blur": (0, 1000), "opacity": (0, 1), "x": (-50000, 50000), "y": (-50000, 50000),
           "baseline": (-50000, 50000), "leading": (-5000, 5000), "dx": (-5000, 5000), "dy": (-5000, 5000), "scale": (0.001, 100),
           "max_width": (1, 50000), "min_scale": (0.01, 1000)}


def _numbers_problem(node, path="") -> str | None:
    if isinstance(node, dict):
        for k, v in node.items():
            if k in _RANGES and v is not None:
                lo, hi = _RANGES[k]
                if not _num(v) or not math.isfinite(v) or not lo <= v <= hi:
                    return f"'{path}{k}' should be a number from {lo:g} to {hi:g}."
            else:
                bad = _numbers_problem(v, f"{path}{k}.")
                if bad:
                    return bad
    elif isinstance(node, list):
        for i, v in enumerate(node):
            bad = _numbers_problem(v, f"{path}{i}.")
            if bad:
                return bad
    return None


def _check_recipe(r) -> dict:
    """What a card template file must be to be used at all (the same kind of file the PSD import makes). A poster template is told so."""
    if not isinstance(r, dict):
        raise Refused(NOT_A_TEMPLATE)
    if not _is_card(r):
        raise Refused(WRONG_POSTER_PAGE if _is_poster(r) else NOT_A_TEMPLATE)
    for key in ("overlays", "texts"):
        if key in r and not (isinstance(r[key], list) and all(isinstance(x, dict) for x in r[key])):
            raise Refused(f"The template file in the zip isn't a card template ('{key}' should be a list).")
    if "title" in r and r["title"] is not None and not isinstance(r["title"], dict):
        raise Refused("The template file in the zip isn't a card template ('title' should be an object).")
    bad = size_problem(r)
    if bad:
        raise Refused(bad + " Nothing was imported.")
    bad = _numbers_problem({k: v for k, v in r.items() if k not in ("width", "height")})
    if bad:
        raise Refused(f"The template file in the zip has a value that can't be right: {bad} Nothing was imported.")
    return r


def _picture_name_ok(name: str) -> bool:
    """A picture a template names must be a bare file name: it is only ever looked up in the template picture folders."""
    return bool(name) and name not in (".", "..") and not any(c in name for c in "/\\\x00") and not os.path.isabs(name) \
        and not re.match(r"^[A-Za-z]:", name) and ".." not in name and _clean_name(name) == name


def _rename_images(node, mapping: dict):
    """The template with every "image" value that is a key of `mapping` replaced (the same places main._images_in lists)."""
    if isinstance(node, dict):
        return {k: (mapping.get(v, v) if k == "image" and isinstance(v, str) else _rename_images(v, mapping)) for k, v in node.items()}
    if isinstance(node, list):
        return [_rename_images(v, mapping) for v in node]
    return node


# ---------------------------------------------------------------- pictures and fonts
def _header_size(data) -> tuple[int, int] | None:
    """A PNG, JPEG or WebP picture's width and height from its header alone (nothing is decoded, and Pillow is not asked, so it never warns
    about a huge one); None when it is none of those or the header is cut."""
    try:
        if data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
            return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
        if data[:2] == b"\xff\xd8":
            i = 2
            while i + 9 < len(data):
                if data[i] != 0xFF:
                    i += 1
                    continue
                m = data[i + 1]
                if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7 or m == 0xFF:
                    i += 1 if m == 0xFF else 2
                    continue
                if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
                    return int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
                i += 2 + int.from_bytes(data[i + 2:i + 4], "big")
            return None
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            kind = bytes(data[12:16])
            if kind == b"VP8 " and data[23:26] == b"\x9d\x01\x2a":
                return int.from_bytes(data[26:28], "little") & 0x3FFF, int.from_bytes(data[28:30], "little") & 0x3FFF
            if kind == b"VP8L" and data[20] == 0x2F:
                bits = int.from_bytes(data[21:25], "little")
                return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
            if kind == b"VP8X":
                return 1 + int.from_bytes(data[24:27], "little"), 1 + int.from_bytes(data[27:30], "little")
    except (IndexError, ValueError):
        pass
    return None


def _check_picture(name: str, data, spent: list) -> None:
    """The picture must be a PNG, JPEG or WebP that opens, no bigger than MAX_PIXELS by its header; `spent[0]` adds up the pixels of every
    picture of the zip (MAX_PICTURE_BUDGET together)."""
    size = _header_size(data)
    if not size or size[0] < 1 or size[1] < 1:
        raise Refused(f"{_show(name)} in the zip isn't a picture that can be opened, so nothing was imported.")
    if size[0] * size[1] > MAX_PIXELS:
        raise Refused(f"The picture {_show(name)} is {size[0]} × {size[1]} pixels, which is too big to import.")
    spent[0] += size[0] * size[1]
    if spent[0] > MAX_PICTURE_BUDGET:
        raise Refused(f"The pictures in the zip are too big together ({spent[0] // 1_000_000} megapixels; at most {MAX_PICTURE_BUDGET // 1_000_000}), so nothing was imported.")
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.size != size:
                raise ValueError("header")
            im.verify()
    except Exception:
        raise Refused(f"{_show(name)} in the zip isn't a picture that can be opened, so nothing was imported.")


def _check_font(name: str, data: bytes) -> None:
    from fontTools.ttLib import TTCollection, TTFont
    try:
        if name.lower().endswith(".ttc"):
            fonts = TTCollection(io.BytesIO(data)).fonts
            if not fonts:
                raise ValueError("empty")
            fonts[0]["name"]
        else:
            TTFont(io.BytesIO(data), lazy=True)["name"]
        ImageFont.truetype(io.BytesIO(data), 20)
    except Exception:
        raise Refused(f"{_show(name)} in the zip isn't a font that can be read, so nothing was imported.")


def _same_bytes(path: str, data: bytes) -> bool:
    try:
        if os.path.getsize(path) != len(data):
            return False
        with open(path, "rb") as f:
            return f.read() == data
    except OSError:
        return False


def _asset_home(name: str):
    """(the file CardForge already has under this name in the picture folders, or None)."""
    for d in render.ASSET_DIRS:
        p = os.path.join(d, name)
        if os.path.exists(p):
            return p
    return None


def _font_home(name: str):
    for d in render.FONT_DIRS:
        p = os.path.join(d, name)
        if os.path.exists(p):
            return p
    return None


def _free_name(name: str, taken: set) -> str:
    stem, ext = os.path.splitext(name)
    n = 2
    while True:
        cand = f"{stem} ({n}){ext}"
        if cand.casefold() not in taken and not _asset_home(cand):
            return cand
        n += 1


def _put(dst: str, data: bytes, created: list) -> None:
    """Writes a new file; never replaces one (an existing file makes this fail before anything is written)."""
    try:
        with open(dst, "xb") as f:
            created.append(dst)
            f.write(data)
    except FileExistsError:
        raise Refused(f"{os.path.basename(dst)} appeared in CardForge's folder while importing, so nothing was imported. Try again.", 409)


# ---------------------------------------------------------------- the parts both kinds share
def _open(path: str):
    """(the opened zip, its file entries) or Refused."""
    size = os.path.getsize(path)
    if not size:
        raise Refused("The file is empty.")
    if size > MAX_ZIP:
        raise Refused(f"That file is {_mb(size)}; a template zip may be at most {_mb(MAX_ZIP)}.", 413)
    if _declared_entries(path) > MAX_FILES:
        raise Refused(f"The zip holds more than {MAX_FILES} files and folders; a template zip has at most {MAX_FILES}.")
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError):
        raise Refused("That isn't a zip file that can be opened.")
    try:
        return zf, _entries(zf)
    except BaseException:
        zf.close()
        raise


def _template_json(zf, rows, budget, check) -> tuple[dict, list[str]]:
    """The one template file at the top of the zip, parsed and checked by `check`; with its path parts."""
    jsons = [(i, p) for i, p in rows if len(p) == 1 and p[0].lower().endswith(".json")]
    if not jsons:
        raise Refused("There is no template file (a .json) in the zip. A template zip is what Download template gives.")
    if len(jsons) > 1:
        raise Refused(f"The zip holds {len(jsons)} template files ({', '.join(_show(p[0]) for _, p in jsons)}); a template zip has one.")
    info, parts = jsons[0]
    try:
        return check(json.loads(_read(zf, info, budget, MAX_JSON).decode("utf-8-sig"))), parts
    except (ValueError, RecursionError):  # UnicodeDecodeError is a ValueError
        raise Refused("The template file in the zip can't be read (it is not valid JSON).")


def _clean_name(raw) -> str:
    """A name with every control and invisible character (NUL, newlines, tabs, format marks...) taken out, spaces tidied."""
    t = "".join(ch for ch in str(raw or "") if unicodedata.category(ch)[0] != "C")
    return t.strip()


def _cap_name(name: str) -> str:
    name = name[:MAX_NAME_CHARS]
    while len(name.encode("utf-8")) > MAX_NAME_BYTES:
        name = name[:-1]
    return name.strip().lstrip(". ").rstrip(". ")


def _pick_name(want: str, recipe: dict, stem: str, safe) -> str:
    """The name the template is imported as: the one the page chose, else the template's own, else its file's; made safe as a file name,
    free of control characters and at most 120 characters and 200 bytes. Refused when nothing usable is left (never an error)."""
    for raw in (want, recipe.get("name") if isinstance(recipe.get("name"), str) else "", stem):
        c = _clean_name(raw)
        if c:
            name = _cap_name(_clean_name(safe(c)))
            if name:
                return name
            break
    raise Refused(NOT_A_TEMPLATE + " (It has no name that can be used.)")


def _fonts_in(zf, rows, budget, notes) -> dict:
    """The zip's fonts/ files that are fonts CardForge can read ({file name: bytes}); a file that isn't a font refuses the zip."""
    fonts: dict = {}
    for base, info in sorted((p[1], i) for i, p in rows if len(p) == 2 and p[0] == "fonts"):
        if base.startswith(".") or not base.lower().endswith(FONT_EXTS):
            if not base.startswith(".") and not base.lower().endswith(".txt"):
                notes.append(f"Skipped {base} in the zip's fonts: only {', '.join(FONT_EXTS)} fonts are imported.")
            continue
        body = _read(zf, info, budget)
        _check_font(base, body)
        fonts[base] = body
    return fonts


def _psd_in(zf, rows, budget, notes):
    """The PSD copy in the zip (bytes), or None. Only kept as a copy, never read."""
    psds = [(i, p) for i, p in rows if len(p) == 1 and p[0].lower().endswith(".psd")]
    if not psds:
        return None
    info, parts = psds[0]
    if len(psds) > 1:
        notes.append("The zip holds more than one PSD; only " + parts[0] + " was kept.")
    psd = _read(zf, info, budget)
    if psd[:4] != b"8BPS":
        notes.append(f"{parts[0]} isn't a PSD file, so no copy of it was kept.")
        return None
    return psd


def _font_names(name: str, data) -> set:
    """Every name a font file can be found by (the keys render.font_index would give it): its file name and stem, nameID 4 and 6, all in lower case,
    and the same names with spaces / dashes ignored ("~" + squash, exactly as font_index writes them)."""
    from fontTools.ttLib import TTCollection, TTFont
    keys = {name.lower(), os.path.splitext(name)[0].lower()}
    try:
        fonts = TTCollection(io.BytesIO(data)).fonts if name.lower().endswith(".ttc") else [TTFont(io.BytesIO(data), lazy=True)]
        for tt in fonts:
            for rec in tt["name"].names:
                if rec.nameID in (4, 6):
                    keys.add(rec.toUnicode().strip().lower())
    except Exception:
        pass
    for k in list(keys):
        keys.add("~" + render.squash(os.path.splitext(k)[0] if k.endswith(FONT_EXTS) else k))
    return keys


def _wanted(font_name: str, keys: set) -> bool:
    """Would render.resolve_font find a font with these keys for this name (the same tries, in the same words)?"""
    n = (font_name or "").lower()
    return n in keys or n.replace(" ", "-") in keys or "~" + render.squash(font_name) in keys


def _install_fonts(fonts: dict, used: set, created: list, notes: list) -> None:
    """Puts the zip's fonts in the uploaded fonts folder, but only the ones the template uses, and never one that would change what a font name
    CardForge already has finds: a font with any name (file name, PostScript or full name) that is already in the font list is left out, and so
    is one with the name of a font added before it in this import. Nothing is replaced."""
    taken = set(render.font_index())
    added, skipped, unused = [], [], []
    if fonts:
        os.makedirs(render.FONT_DIRS[0], exist_ok=True)
    for base, body in fonts.items():
        keys = _font_names(base, body)
        if not any(_wanted(u, keys) for u in used):
            unused.append(base)
        elif _font_home(base) or keys & taken:
            skipped.append(base)
        else:
            _put(os.path.join(render.FONT_DIRS[0], base), body, created)
            taken |= keys
            added.append(base)
    if added:
        notes.append("Added the fonts " + ", ".join(added) + ".")
    if skipped:
        notes.append("CardForge already has a font with the name of " + ", ".join(skipped) + ", so " + ("it was" if len(skipped) == 1 else "they were") + " not added (the fonts you have are used as they are).")
    if unused:
        notes.append("Not added, the template doesn't use " + ("it: " if len(unused) == 1 else "them: ") + ", ".join(unused) + ".")


def _rollback(created: list, made_dirs: list = ()) -> None:
    """Takes away what this import itself made (only those files, then the folders it made, if empty, deepest first). Never anything else."""
    for p in created:
        try:
            os.remove(p)
        except OSError:
            pass
    for d in sorted(made_dirs, key=len, reverse=True):
        try:
            os.rmdir(d)
        except OSError:
            pass
    if created:
        render._font.cache_clear()
        render.font_index(refresh=True)  # a font that was added is gone again


def _write_new(path: str, obj, indent=2, ensure_ascii=False) -> None:
    """Writes the template's JSON as a file that must not exist yet: written whole beside it, then linked to its name (the link fails if the name is
    there, so a template made meanwhile is never replaced); where links can't be made, by creating the name exclusively. Taken is raised as
    ('exists', name) through FileExistsError."""
    text = json.dumps(obj, indent=indent, ensure_ascii=ensure_ascii).encode("utf-8")
    fd, tmp = tempfile.mkstemp(prefix=".import-", suffix=".part", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(text)
        try:
            os.link(tmp, path)
        except FileExistsError:
            raise
        except OSError:  # no hard links here (some network shares)
            with open(path, "xb") as f:
                f.write(text)
    finally:
        remove_quietly(tmp)


def _keep_psd(M, kind: str, name: str, psd: bytes | None, notes: list) -> None:
    if psd is None:
        return
    if os.path.exists(M.psd_copy(kind, name)):
        notes.append("A PSD copy is already kept under that name, so the one in the zip wasn't kept.")
        return
    tmp_dir = os.path.join(settings.DATA, "tmp")
    os.makedirs(tmp_dir, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=STAGE_PREFIX, suffix=".psd", dir=tmp_dir)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(psd)
        M.keep_psd(kind, name, tmp, notes)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


# ---------------------------------------------------------------- Export all (a bundle of template zips)
def bundle_members(path: str) -> list[str] | None:
    """The names of the template zips inside the zip at `path` when it is an Export all bundle (every file in it is a .zip at its
    top, at least one), else None. An unsafe or damaged zip answers None here: the normal import then refuses it in its own words."""
    try:
        zf, rows = _open(path)
    except Refused:
        return None
    with zf:
        if rows and all(len(p) == 1 and p[0].lower().endswith(".zip") for _, p in rows):
            return [p[0] for _, p in rows]
    return None


def import_bundle(path: str, importer) -> dict:
    """Imports every template zip in the Export all bundle at `path` with `importer(zip_path, "")` (import_cards or import_posters).
    Nothing is replaced: a template whose name is taken is listed under `skipped`, one that is refused under `failed` (with the reason);
    the others are in `imported`. The nested zips are unpacked one at a time into a temporary file and held to every rule of a single zip."""
    zf, rows = _open(path)
    done = {"imported": [], "skipped": [], "failed": []}
    budget = [MAX_UNPACKED]
    with zf:
        for info, parts in rows:
            tmp = None
            try:
                body = _read(zf, info, budget, MAX_ZIP)
                fd, tmp = tempfile.mkstemp(prefix=STAGE_PREFIX, suffix=".zip")
                with os.fdopen(fd, "wb") as f:
                    f.write(body)
                del body
                got = importer(tmp, "")
                done["imported"].append(got[0] if isinstance(got[0], str) else got[0].get("name", parts[0]))
            except Taken as ex:
                done["skipped"].append(ex.exists)
            except Refused as ex:
                done["failed"].append(f"{os.path.splitext(parts[0])[0]}: {ex}")
            finally:
                if tmp:
                    remove_quietly(tmp)
    return done


# ---------------------------------------------------------------- card templates
def import_cards(path: str, want_name: str = "") -> tuple[str, list[str]]:
    """Imports the card template zip at `path`. `want_name` is the name chosen by the page after a Taken; empty = the template's own.
    Answers (name, notes) or raises Refused (or Taken); on any refusal nothing was added anywhere."""
    from . import main as M
    notes: list[str] = []
    zf, rows = _open(path)
    with zf:
        budget, spent = [MAX_UNPACKED], [0]
        recipe, jparts = _template_json(zf, rows, budget, _check_recipe)
        name = _pick_name(want_name, recipe, os.path.splitext(jparts[0])[0], M.safe)
        if templatestore.exists(M.CARDS, name):
            raise Taken(name)
        # the pictures the template names: only bare file names; each is in the zip, or already in CardForge
        refs: set = set()
        M._images_in(recipe, refs)
        for ref in sorted(refs):
            if not _picture_name_ok(ref):
                raise Refused(f"The template names a picture as {_show(ref)}, which isn't a plain file name, so nothing was imported.")
        in_zip = {p[1]: i for i, p in rows if len(p) == 2 and p[0] == "assets"}
        pictures: dict = {}  # the name it gets here -> bytes to write (a picture CardForge already has is not in it)
        mapping: dict = {}   # name in the template -> the name it gets here (only the ones that change)
        taken = {n.casefold() for n in in_zip} | {r.casefold() for r in refs}
        for ref in sorted(refs):
            info = in_zip.get(ref)
            if info is None:
                if not _asset_home(ref):
                    notes.append(f"The picture {ref} isn't in the zip and CardForge doesn't have it: the template will draw without it.")
                continue
            if os.path.splitext(ref)[1].lower() not in PICTURE_EXTS:
                notes.append(f"Skipped the picture {ref}: only {', '.join(PICTURE_EXTS)} pictures are imported.")
                continue
            body = _read(zf, info, budget)
            _check_picture(ref, body, spent)
            have = _asset_home(ref)
            if have and _same_bytes(have, body):
                notes.append(f"Picture {ref}: CardForge already has this one.")
            elif have:
                new = _free_name(ref, taken)
                taken.add(new.casefold())
                mapping[ref] = new
                pictures[new] = body
                notes.append(f"Picture {ref}: CardForge has a different picture with that name, so this one was added as {new} (yours is untouched).")
            else:
                pictures[ref] = body
        unused = [n for n in in_zip if n not in refs]
        if unused:
            notes.append(f"Left out {len(unused)} picture{'s' if len(unused) != 1 else ''} in the zip that the template doesn't use.")
        fonts = _fonts_in(zf, rows, budget, notes)
        psd = _psd_in(zf, rows, budget, notes)
        skipped = [p for i, p in rows if not (p == jparts or (len(p) == 2 and p[0] in ("assets", "fonts")) or (len(p) == 1 and p[0].lower().endswith((".psd", ".txt"))))]
        if skipped:
            notes.append(f"Left out {len(skipped)} other file{'s' if len(skipped) != 1 else ''} in the zip that CardForge doesn't use.")
    # everything has passed: now (and only now) CardForge's folders are touched
    recipe = _rename_images(recipe, mapping) if mapping else recipe
    recipe["name"] = name
    created: list = []
    with _lock:  # only our own imports wait for each other; the template's name is claimed by creating its file, which fails if it exists
        try:
            os.makedirs(render.ASSET_DIRS[0], exist_ok=True)
            for pic, body in pictures.items():
                _put(os.path.join(render.ASSET_DIRS[0], pic), body, created)
            if pictures:
                notes.append("Added " + ", ".join(sorted(pictures)) + " to the template pictures.")
            _install_fonts(fonts, render.recipe_fonts(recipe), created, notes)
            known = render.font_index(refresh=True)
            missing = sorted(f for f in render.recipe_fonts(recipe) if f.lower() not in known)
            if missing:
                notes.append("Upload these fonts on the Fonts page: " + ", ".join(missing))
            _write_new(os.path.join(M.recipe_dir(), name + ".json"), recipe)
        except FileExistsError:  # a PSD import, New template or a save made this name meanwhile
            _rollback(created)
            raise Taken(name)
        except BaseException:
            _rollback(created)
            raise
    _keep_psd(M, "cards", name, psd, notes)
    templatestore.backup_soon(M.CARDS, name)
    return name, notes


# ---------------------------------------------------------------- poster templates
def _check_poster(r) -> dict:
    """A poster template file, as far as the zip can tell before its pictures are in place (postertemplates.check_template, the poster
    editor's own check, is run on it once they are). A card template is told so."""
    if not isinstance(r, dict):
        raise Refused(NOT_A_TEMPLATE)
    if not _is_poster(r):
        raise Refused(WRONG_CARD_PAGE if _is_card(r) else NOT_A_TEMPLATE)
    for key in ("overlays", "logos", "texts"):
        if key in r and not (isinstance(r[key], list) and all(isinstance(x, dict) for x in r[key])):
            raise Refused(f"The template file in the zip isn't a poster template ('{key}' should be a list).")
    if r.get("kind") is not None and not isinstance(r["kind"], str):
        raise Refused("The template file in the zip isn't a poster template ('kind' should be text).")
    return r


def _repoint_pictures(node, stem: str, rels: list, new_dir: str):
    """Every text in the template that ends in <the exporting folder's name>/<one of the zip's pictures> now points at the picture's new
    place (the paths the export wrote are those of the machine it came from). Found by the end of the text, so any key holding one works."""
    if isinstance(node, dict):
        return {k: _repoint_pictures(v, stem, rels, new_dir) for k, v in node.items()}
    if isinstance(node, list):
        return [_repoint_pictures(v, stem, rels, new_dir) for v in node]
    if isinstance(node, str) and stem in node:
        t = node.replace("\\", "/")
        for rel in rels:  # longest first
            tail = stem + "/" + rel
            if t == tail or t.endswith("/" + tail):
                return os.path.join(new_dir, *rel.split("/"))
    return node


def import_posters(path: str, want_name: str = "") -> tuple[dict, list[str]]:
    """Imports the poster template zip at `path` (what Download template makes: <name>.json, <name>.psd, a folder <name>/ of pictures, fonts/).
    Answers (the template as saved, notes); same rules and refusals as import_cards. The pictures go into the template's own folder in
    the poster templates folder, a folder that must not exist yet. A plugin's "kind" in the JSON is kept as it is."""
    from . import main as M
    from . import postertemplates as PT
    notes: list[str] = []
    zf, rows = _open(path)
    with zf:
        budget, spent = [MAX_UNPACKED], [0]
        tpl, jparts = _template_json(zf, rows, budget, _check_poster)
        stem = os.path.splitext(jparts[0])[0]
        name = _pick_name(want_name, tpl, stem, PT.safe_name)
        new_dir = os.path.join(PT.tdir(), name)
        if templatestore.exists(PT.POSTER, name) or os.path.lexists(new_dir):
            raise Taken(name, "poster template")
        pics: dict = {}  # path inside the template's folder (with /) -> bytes
        for info, p in [(i, p) for i, p in rows if len(p) >= 2 and p[0] == stem]:
            rel = "/".join(p[1:])
            if any(x.startswith(".") or _clean_name(x) != x for x in p[1:]) or os.path.splitext(rel)[1].lower() not in PICTURE_EXTS:
                notes.append(f"Skipped {rel} in the zip's pictures: only {', '.join(PICTURE_EXTS)} pictures are imported.")
                continue
            body = _read(zf, info, budget)
            _check_picture(rel, body, spent)
            pics[rel] = body
        rels = sorted(pics, key=len, reverse=True)
        fonts = _fonts_in(zf, rows, budget, notes)
        psd = _psd_in(zf, rows, budget, notes)
        other = [p for i, p in rows if not (p == jparts or (len(p) >= 2 and p[0] == stem) or (len(p) == 2 and p[0] == "fonts") or (len(p) == 1 and p[0].lower().endswith((".psd", ".txt"))))]
        if other:
            notes.append(f"Left out {len(other)} other file{'s' if len(other) != 1 else ''} in the zip that CardForge doesn't use.")
    tpl = _repoint_pictures(tpl, stem, rels, new_dir)
    names: set = set()
    M._images_in(tpl, names)
    root = new_dir + os.sep
    for ref in sorted(names):
        if not ref.startswith(root) or ref[len(root):].replace("\\", "/") not in pics:
            raise Refused(f"The template names a picture ({_show(ref)}) that isn't in the zip's pictures folder, so nothing was imported.")
    tpl["name"] = name
    created: list = []
    made: list = []  # folders this import made
    with _lock:
        try:
            if pics:
                for d in (new_dir, *sorted({os.path.join(new_dir, *rel.split("/")[:k]) for rel in pics for k in range(1, rel.count("/") + 1)}, key=len)):
                    os.mkdir(d)  # new_dir must not exist (FileExistsError = taken); the folders inside it are ours
                    made.append(d)
                for rel, body in pics.items():
                    _put(os.path.join(new_dir, *rel.split("/")), body, created)
                notes.append(f"Added {len(pics)} picture{'s' if len(pics) != 1 else ''} to the template's folder.")
            _install_fonts(fonts, {x["font"] for x in PT.template_fonts(tpl)}, created, notes)
            problems = PT.check_template(name, tpl, kind=tpl.get("kind") or "style", held=True)  # the poster editor's own check; the pictures are in place now
            if problems:
                raise Refused("The poster template in the zip isn't valid, so nothing was imported: " + " ".join(problems[:4]))
            render.font_index(refresh=True)
            tpl["missing_fonts"] = PT.missing_now(tpl)
            if tpl["missing_fonts"]:
                notes.append("Fonts to add (Design → Fonts): " + ", ".join(tpl["missing_fonts"]))
            _write_new(PT.tpath(name), tpl, PT.POSTER.indent, PT.POSTER.ensure_ascii)
        except FileExistsError:
            _rollback(created, made)
            raise Taken(name, "poster template")
        except BaseException:
            _rollback(created, made)
            raise
    templatestore.backup_soon(PT.POSTER, name)
    _keep_psd(M, "posters", name, psd, notes)
    return tpl, notes
