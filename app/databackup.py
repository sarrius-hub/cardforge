"""A copy of the show settings, templates and poster designs each time the app is updated.

When the app's version (APP_VERSION, the short commit the image was built from) is not the one that last started here,
`shows/`, `recipes/`, the poster designs (`posters/*.json`) and the poster templates (`postertemplates/`) in the data folder
are copied to `backups/before-<new version>-<date and time>/`, the newest KEEP of those are kept, and the version is noted in
`backups/.version`. That is all it does: it only adds copies, never changes the data folder's own files (the small files
`fonts_titles.json`, `fonts_first.json` and `posters-complete.json`, when they exist, are copied in too), and only removes its own
older backup folders (names it made itself), never anything else. Never `push/` (the keys) or `stills/` (pictures).
A `.part` file (a save in progress) is left out, and a file that vanishes while the copy runs is skipped, so a save during the copy can't make the backup fail.
It runs in a background thread (start): copying many posters on the NAS must not hold up the app starting. Two runs never overlap
(one lock; the second finds the version already noted and does nothing).
A local run (version "dev") makes none. Any trouble is one plain line in the log; the app starts regardless.
Each folder it makes holds a small marker file, and only folders with the marker (and its name) are ever pruned; a half-made `.making-…` copy left by
a crash is removed the next time. Names use UTC, so a change of time zone can't reorder them. Stills named in an old backup's show files may have
been tidied away since (the picture's copy stays in the Backup's Stills folder)."""
from __future__ import annotations

import os
import re
import shutil
import threading
import time

KEEP = 5
WHAT = ("shows", "recipes", "postertemplates")
POSTERS = "posters"  # only its .json designs are copied (not whatever else may be in the folder)
FILES = ("fonts_titles.json", "fonts_first.json", "posters-complete.json")  # a small file beside them, copied when present
_LOCK = threading.Lock()  # one backup at a time
OURS = re.compile(r"^before-[\w.\-]+-\d{8}-\d{6}$")  # the names this makes (and so the only folders it ever removes)
HALF = re.compile(r"^\.making-before-[\w.\-]+-\d{8}-\d{6}$")  # a copy that was being made when the app stopped
MARK = ".cardforge-backup"  # inside every folder made here


def _say(text: str):
    print(f"CardForge: backup before update: {text}", flush=True)


def _and(names: list) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _ignore(only_json: bool):
    """What copytree leaves out: a half-written `.part` file (write_json writes one, then renames it over the real file), and for the
    poster designs everything but the .json files (folders are kept)."""
    def ignore(d, names):
        return [x for x in names if x.lower().endswith(".part") or (only_json and not x.lower().endswith(".json") and not os.path.isdir(os.path.join(d, x)))]
    return ignore


def _copy(src, dst):
    """copy2, except a file that vanished while the copy ran (the app saving a design at the same moment replaces its file) is
    skipped rather than making the whole backup fail."""
    try:
        return shutil.copy2(src, dst)
    except FileNotFoundError:
        if os.path.exists(dst):  # the source went, a copy was begun: don't keep half of it
            try:
                os.remove(dst)
            except OSError:
                pass
        return dst


def start(data: str, version: str, keep: int = KEEP):
    """run() in a background thread, so the app starts at once. Answers the thread (tests join it), or None if it couldn't be started.
    Never raises: any trouble is one plain line in the log."""
    def job():
        with _LOCK:  # a second request for the same version waits, then finds the version noted and does nothing
            run(data, version, keep)
    try:
        t = threading.Thread(target=job, daemon=True, name="databackup")
        t.start()
        return t
    except Exception as ex:
        _say(f"skipped ({type(ex).__name__}: {ex})")
        return None


def run(data: str, version: str, keep: int = KEEP) -> str | None:
    """Back up if `version` is new here. Answers the new backup folder's name, or None (nothing to do, or it didn't work)."""
    try:
        if not version or version == "dev" or not re.fullmatch(r"[\w.\-]{1,64}", version):
            return None
        if not os.path.isdir(data):
            return None
        root = os.path.join(data, "backups")
        marker = os.path.join(root, ".version")
        if os.path.isdir(root):
            for d in os.listdir(root):  # its own unfinished copies from an earlier crash
                if HALF.match(d) and os.path.isdir(os.path.join(root, d)):
                    shutil.rmtree(os.path.join(root, d), ignore_errors=True)
        try:
            with open(marker, encoding="utf-8") as f:
                if f.read().strip() == version:
                    return None
        except OSError:
            pass
        sources = [n for n in WHAT + (POSTERS,) if os.path.isdir(os.path.join(data, n))]
        name = None
        if sources:
            os.makedirs(root, exist_ok=True)
            name = f"before-{version}-{time.strftime('%Y%m%d-%H%M%S', time.gmtime())}"
            tmp, final = os.path.join(root, ".making-" + name), os.path.join(root, name)
            try:
                for n in sources:
                    shutil.copytree(os.path.join(data, n), os.path.join(tmp, n), ignore=_ignore(n == POSTERS), copy_function=_copy)
                for f in FILES:
                    try:  # a small file that can't be copied must not lose the shows / recipes copy
                        if os.path.isfile(os.path.join(data, f)):
                            shutil.copy2(os.path.join(data, f), os.path.join(tmp, f))
                    except OSError:
                        pass
                with open(os.path.join(tmp, MARK), "w", encoding="utf-8") as f:
                    f.write(version)
                os.rename(tmp, final)
            except Exception:
                shutil.rmtree(tmp, ignore_errors=True)  # its own half-made copy
                raise
        else:
            os.makedirs(root, exist_ok=True)
        with open(marker, "w", encoding="utf-8") as f:
            f.write(version)
        mine = sorted((d for d in os.listdir(root) if OURS.match(d) and os.path.isfile(os.path.join(root, d, MARK))), key=lambda d: d[-15:])  # oldest first (by the date and time at the end of the name)
        for old in mine[:max(0, len(mine) - keep)]:
            shutil.rmtree(os.path.join(root, old), ignore_errors=True)
        if name:
            _say(f"copied {_and(sources)} to backups/{name}")
        return name
    except Exception as ex:
        _say(f"skipped ({type(ex).__name__}: {ex})")
        return None
