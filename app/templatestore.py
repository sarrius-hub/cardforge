"""One place for what title card templates and poster templates both need to do to a template as a file: list, read, write,
copy, rename, delete and download it. Each family of templates is described by a `Kind` (where its files are, how names
become file names, which pictures belong to a template, what else names a template); the functions here do the work the
same way for every kind, so a fix made once is made for both. Nothing here knows about any one kind of template or about the web
API: the endpoints in main.py and postertemplates.py are thin callers."""
import json
import os
import shutil
import threading
import time
import zipfile
from dataclasses import dataclass
from typing import Callable

from fastapi import HTTPException


@dataclass
class Kind:
    label: str                                    # "template" / "poster template", for messages
    folder: Callable[[], str]                     # where the template files are (created when asked for)
    safe: Callable[[str], str]                    # a name as a file name
    psd_copy: Callable[[str], str]                # where CardForge keeps the PSD this template came from
    protected: tuple = ()                         # names that can't be renamed or deleted
    pictures_dir: Callable[[str], str] | None = None      # a folder of the template's own pictures (posters), else None
    retarget: Callable[[str, str | None], None] | None = None  # something else named the template: old -> new (None = deleted)
    not_found: Callable[[str], HTTPException] = lambda n: HTTPException(404, "Template not found")
    taken: Callable[[str], HTTPException] = lambda n: HTTPException(400, f"A template called '{n}' already exists")
    forbidden: Callable[[str, str], HTTPException] = lambda n, what: HTTPException(400, f"The {n} template can't be {what}")
    forget_on_copy: tuple = ("imported_from",)    # keys a copy doesn't carry over
    indent: int | None = 2
    ensure_ascii: bool = False                    # how the JSON file is written (poster templates have always used True)
    build_zip: Callable | None = None             # build_zip(z, name): puts what Download template gives (without fonts) into the zip z
    backup_fonts: bool = False                    # the Backup copy also puts the template's fonts in the show's Fonts folder
    builtin_font: Callable[[str], bool] | None = None  # a font file name that CardForge ships (never copied out)
    backup_suffix: str = ""                       # added to the template's name for its Backup folder (poster templates: " (poster template)")
    backup_dirs: Callable[[str], list[str]] | None = None  # the Backup Template folders (one per show using it) the zip is copied to
    backup_flat_dirs: Callable[[str], set[str]] | None = None  # those of them where the files go straight in, with no folder named after the template


def path(k: Kind, name: str) -> str:
    return os.path.join(k.folder(), k.safe(name) + ".json")


def exists(k: Kind, name: str) -> bool:
    return os.path.isfile(path(k, name))


def names(k: Kind) -> list[str]:
    d = k.folder()
    return sorted((os.path.splitext(f)[0] for f in os.listdir(d) if f.endswith(".json")), key=str.casefold)


def read(k: Kind, name: str) -> dict:
    p = path(k, name)
    if not os.path.isfile(p):
        raise k.not_found(name)
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def write(k: Kind, name: str, t: dict) -> None:
    p = path(k, name)
    with open(p + ".part", "w", encoding="utf-8") as f:
        json.dump(t, f, indent=k.indent, ensure_ascii=k.ensure_ascii)
    os.replace(p + ".part", p)
    backup_soon(k, name)


# ---- a copy of each template in the Backup folder, inside the Template folder of every show that uses it (when that show's
# Backup folder is there). Written in the background a moment after the template (or its PSD) changes, so a slow share never
# holds up a save. Nothing is ever deleted; only that template's own zip is replaced, and a failure never touches the template.
_BACKUP_DELAY = 2.0
_bk_lock = threading.Lock()
_bk_pending: dict = {}
_bk_running = False


def _safe_dirs(k: Kind, name: str) -> list[str]:
    try:
        return [d for d in (k.backup_dirs(name) if k.backup_dirs else []) if d]
    except Exception as ex:
        print(f"Backup folders for {k.label} {name!r} not worked out: {ex!r}", flush=True)
        return []


def _put_files(z: zipfile.ZipFile, folder: str, fonts_dir: str | None = None, builtin: Callable[[str], bool] | None = None,
               keep_psd: bool = False) -> list[str]:
    """Writes the zip's files into `folder`, each one replacing the file of the same name (never deleting any other file).
    The zip's fonts/ files go to `fonts_dir` instead (None: not written), and only when no file of that name is there yet.
    keep_psd: a .psd already in `folder` is left alone (the show's Template folder holds his own PSDs)."""
    out = []
    for info in z.infolist():
        rel = os.path.normpath(info.filename)
        if info.is_dir() or rel.startswith(("..", os.sep)) or os.path.isabs(rel):
            continue
        if rel.startswith("fonts" + os.sep):
            base = os.path.basename(rel)
            dst = os.path.join(fonts_dir, base) if fonts_dir else None
            if not dst or os.path.exists(dst) or (builtin and builtin(base)):
                continue
        else:
            dst = os.path.join(folder, rel)
            if keep_psd and rel.lower().endswith(".psd") and os.path.exists(dst):
                continue
            if rel == "fonts.txt" and fonts_dir:
                text = z.read(info).decode("utf-8")
                text = text.replace("(the files found are in the fonts folder of this zip)", "(the font files are in the show's Fonts folder)")
                lines = []
                for ln in text.split("\n"):
                    if " - included as fonts/" in ln:
                        base = ln.split(" - included as fonts/", 1)[1]
                        ln = ln.split(" - included as ", 1)[0] + (" - built into CardForge" if builtin and builtin(base) else f" - in the show's Fonts folder as {base}")
                    lines.append(ln)
                os.makedirs(folder, exist_ok=True)
                with open(dst + ".part", "w", encoding="utf-8") as f:
                    f.write("\n".join(lines))
                os.replace(dst + ".part", dst)
                out.append(dst)
                continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with z.open(info) as src, open(dst + ".part", "wb") as f:
            shutil.copyfileobj(src, f)
        os.replace(dst + ".part", dst)
        out.append(dst)
    return out


def backup_now(k: Kind, name: str) -> list[str]:
    """Writes the template's files (its PSD copy, JSON, pictures in assets/ and fonts.txt: what Download template gives)
    inside the Template folder of each show that uses it (the show's own template, not Default: straight in, never replacing a PSD already there), and (backup_fonts) its font files into that show's Fonts folder, the ones
    not already there and not built in. Answers the files written (none when no show has a Backup folder there). Files are
    replaced one by one (fonts: only added); none are deleted."""
    if not k.build_zip or not exists(k, name):
        return []
    dirs = _safe_dirs(k, name)
    if not dirs:
        return []
    out = []
    import tempfile
    fd, tmp = tempfile.mkstemp(suffix=".zip")  # built on local disk first, so a slow share only sees finished files
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            k.build_zip(z, name, k.backup_fonts)
        try:
            flat = set(k.backup_flat_dirs(name)) if k.backup_flat_dirs else set()
        except Exception as ex:
            print(f"Backup folders for {k.label} {name!r} not worked out: {ex!r}", flush=True)
            flat = set()
        for d in dirs:
            try:
                fonts_dir = os.path.join(os.path.dirname(d), "Fonts") if k.backup_fonts else None
                with zipfile.ZipFile(tmp) as z:
                    out += _put_files(z, d if d in flat else os.path.join(d, k.safe(name) + k.backup_suffix), fonts_dir, k.builtin_font,
                                      keep_psd=d in flat)
            except OSError as ex:
                print(f"Backup copy of {k.label} {name!r} into {d!r} failed: {ex!r}", flush=True)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return out


def _backup_worker() -> None:
    global _bk_running
    time.sleep(_BACKUP_DELAY)  # saves that come in a burst (import, then its PSD) become one copy
    while True:
        with _bk_lock:
            if not _bk_pending:
                _bk_running = False
                return
            _, (k, name) = _bk_pending.popitem()
        try:
            backup_now(k, name)
        except Exception as ex:
            print(f"Backup copy of {k.label} {name!r} failed: {ex!r}", flush=True)


def backup_soon(k: Kind, name: str) -> None:
    """Asks for the template's Backup copies to be (re)written shortly. Does nothing when the kind has none."""
    global _bk_running
    if not k.build_zip or not k.backup_dirs:
        return
    with _bk_lock:
        _bk_pending[(k.label, k.safe(name))] = (k, name)
        if _bk_running:
            return
        _bk_running = True
    threading.Thread(target=_backup_worker, name="template-backup", daemon=True).start()


def _move_psd(k: Kind, old: str, new: str, move: bool) -> None:
    src, dst = k.psd_copy(k.safe(old)), k.psd_copy(k.safe(new))
    if not os.path.isfile(src):
        return
    try:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        (os.replace if move else shutil.copyfile)(src, dst)
    except OSError:  # no PSD copy is not a failure of the copy or rename itself
        pass


def _repoint(node, old_dir: str, new_dir: str):
    """Every picture path in a template's JSON that sits in its own pictures folder, pointed at the new folder."""
    if isinstance(node, dict):
        return {key: _repoint(v, old_dir, new_dir) for key, v in node.items()}
    if isinstance(node, list):
        return [_repoint(v, old_dir, new_dir) for v in node]
    if isinstance(node, str) and node.startswith(old_dir + os.sep):
        return new_dir + node[len(old_dir):]
    return node


def _with_pictures(k: Kind, old: str, new: str, t: dict, move: bool) -> dict:
    """Copies (or moves) the template's pictures folder to the new name and returns the template with its paths repointed."""
    if not k.pictures_dir:
        return t
    src, dst = k.pictures_dir(old), k.pictures_dir(new)
    if not os.path.isdir(src):
        return t
    if os.path.exists(dst):  # an old, unused folder under that name: not ours to merge into
        shutil.rmtree(dst)
    (shutil.move if move else shutil.copytree)(src, dst)
    return _repoint(t, src, dst)


def copy(k: Kind, name: str, new: str) -> str:
    """A new template from an existing one, with its own copies of the pictures and the PSD. Answers the new name."""
    new = k.safe(new)
    if not exists(k, name):
        raise k.not_found(name)
    if exists(k, new):
        raise k.taken(new)
    t = read(k, name)
    t["name"] = new
    for key in k.forget_on_copy:
        t.pop(key, None)
    write(k, new, _with_pictures(k, name, new, t, move=False))
    _move_psd(k, name, new, move=False)
    return new


def rename(k: Kind, name: str, new: str) -> str:
    """Renames a template: its file, pictures and PSD copy move, and whatever else named it is pointed at the new name."""
    if k.safe(name) in k.protected:
        raise k.forbidden(name, "renamed")
    new = k.safe(new)
    if not exists(k, name):
        raise k.not_found(name)
    if exists(k, new):
        raise k.taken(new)
    t = read(k, name)
    t["name"] = new
    write(k, new, _with_pictures(k, name, new, t, move=True))
    os.remove(path(k, name))
    _move_psd(k, name, new, move=True)
    if k.retarget:
        k.retarget(k.safe(name), new)
    return new


def delete(k: Kind, name: str) -> None:
    """Removes a template with its pictures and PSD copy, and lets whatever else named it forget it."""
    if k.safe(name) in k.protected:
        raise k.forbidden(name, "deleted")
    p = path(k, name)
    if os.path.exists(p):
        os.remove(p)
    psd = k.psd_copy(k.safe(name))
    if os.path.isfile(psd):
        os.remove(psd)
    if k.pictures_dir and os.path.isdir(k.pictures_dir(name)):
        shutil.rmtree(k.pictures_dir(name))
    if k.retarget:
        k.retarget(k.safe(name), None)


def zip_into(k: Kind, z, name: str, t: dict, fonts: list[str], extra: Callable | None = None,
             font_path: Callable[[str], str | None] | None = None) -> None:
    """What Download template puts in its zip: the PSD (when CardForge kept it), the template's JSON as it is now, its
    pictures (`extra(z)` adds the kind's own) and fonts.txt naming the fonts it needs.
    Fonts are left out unless `font_path` is given (the choice "Include fonts"): it answers the file of a font name, or None
    when CardForge doesn't have that font. Each font file found goes into fonts/ in the zip (once, however many names point
    at it), and fonts.txt says for every name whether it was included. Fonts may be licensed: whether sharing the zip is
    allowed is for the person downloading it to decide, which the page asks about first."""
    n = k.safe(name)
    psd = k.psd_copy(n)
    if os.path.isfile(psd):
        z.write(psd, n + ".psd")
    z.writestr(n + ".json", json.dumps(t, indent=2, ensure_ascii=False))
    if extra:
        extra(z)
    names = sorted(set(fonts), key=str.casefold)
    if font_path is None:
        z.writestr("fonts.txt", "Fonts this template uses (not included):\n" + "\n".join(names) + "\n")
        return
    lines, added = [], {}  # added: name in the zip -> the file it holds
    for f in names:
        p = font_path(f)
        if not p or not os.path.isfile(p):
            lines.append(f"{f} - not included (CardForge doesn't have this font)")
            continue
        base, i = os.path.basename(p), 1
        while "fonts/" + base in added and added["fonts/" + base] != p:  # another file with the same name: its own name in the zip
            i += 1
            stem, ext = os.path.splitext(os.path.basename(p))
            base = f"{stem} ({i}){ext}"
        arc = "fonts/" + base
        if arc not in added:
            z.write(p, arc)
            added[arc] = p
        lines.append(f"{f} - included as {arc}")
    z.writestr("fonts.txt", "Fonts this template uses (the files found are in the fonts folder of this zip):\n" + "\n".join(lines) + "\n")


FONT_FILE_EXTS = (".ttf", ".otf", ".ttc", ".otc")


def font_file_in(name: str, resolve: Callable[[str], str | None], dirs: list[str]) -> str | None:
    """The font file for a template's font name, only when it really is a font file inside one of the fonts folders: a
    name such as "../x" or an absolute path in a template's JSON must never pull in some other file."""
    p = resolve(name)
    if not p or not p.lower().endswith(FONT_FILE_EXTS) or not os.path.isfile(p):
        return None
    real = os.path.realpath(p)
    for d in dirs:
        root = os.path.realpath(d)
        if real.startswith(root + os.sep):
            return p
    return None
