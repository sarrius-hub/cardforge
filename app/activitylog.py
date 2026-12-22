"""Settings → Logs: a short history of what CardForge did and what went wrong, kept in DATA_DIR/logs/events.jsonl.

One line per event: {at, cat, level, text, show}. Categories: "activity" (cards and posters saved, Sonarr events, setup
changes), "errors" (what failed, with the status), "plex" (Plex refresh results). The history of Automatic cards already
lives in its own file and is read from there (see settingsroutes.api_logs). The file is trimmed to the
newest events, and keys, tokens and passwords are blanked out before anything is written."""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import time

from . import settings

CATS = ("activity", "errors", "plex")
MAX_LINES = 2000      # kept after a trim
TRIM_BYTES = 1_000_000  # a trim is looked at only when the file is this big, so most writes never read it
_lock = threading.Lock()
_SECRET = re.compile(r"(?i)((?:x-plex-token|api[_-]?key|apikey|token|password|secret|key)=)[^&\s'\"]+")


def _path() -> str:
    return os.path.join(settings.DATA, "logs", "events.jsonl")


def clean(text: str) -> str:
    return _SECRET.sub(r"\1…", str(text))[:600]


MAX_DETAIL = 40  # lines of detail kept for one event


def verbose() -> bool:
    """Is Settings → Logs → Verbose logging on? Never raises."""
    try:
        return settings.load().get("VERBOSE_LOGS") == "on"
    except Exception:
        return False


def add(cat: str, text: str, level: str = "info", show: str = "", detail=None) -> None:
    """Records one event. Never raises: a log that can't be written must not break what it describes.
    `detail` (a list of plain lines, or a function that returns one, so nothing is worked out while verbose logging is off) is kept
    with the event only while Verbose logging is on; secrets are blanked in it like in the text."""
    try:
        if cat not in CATS:
            return
        row = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "cat": cat, "level": level if level in ("info", "warn", "error") else "info",
               "text": clean(text), "show": str(show or "")[:120]}
        if detail is not None and verbose():
            lines = detail() if callable(detail) else detail
            lines = [clean(x) for x in (lines or []) if str(x).strip()][:MAX_DETAIL]
            if lines:
                row["detail"] = lines
        with _lock:
            os.makedirs(os.path.dirname(_path()), exist_ok=True)
            with open(_path(), "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            _trim()
    except Exception as ex:
        # The log can't log its own failure (that would only fail the same way), so this one goes to the container's
        # output (Docker logs) instead, once, and never raises.
        global _warned
        if not _warned:
            _warned = True
            print(f"CardForge: the event log could not be written ({ex.__class__.__name__})", file=sys.stderr)


_seen: set = set()  # texts add_once has already written in this run
_warned = False


def add_once(cat: str, text: str, level: str = "info", show: str = "", detail=None) -> None:
    """Like add, but an identical line is written only once until CardForge restarts: for a problem that can repeat on
    every request or for every font (so it can't flood Settings → Logs). Never raises."""
    key = (cat, text)
    with _lock:
        if key in _seen or sum(1 for c, _t in _seen if c == cat) >= 200:  # 200 distinct lines per category
            return
        _seen.add(key)
    add(cat, text, level, show, detail)


def _lines() -> list[str]:
    try:
        with open(_path(), encoding="utf-8") as f:
            return f.read().splitlines()
    except OSError:
        return []


def _trim() -> None:
    p = _path()
    try:
        if os.path.getsize(p) < TRIM_BYTES:
            return
    except OSError:
        return
    lines = _lines()
    if len(lines) > MAX_LINES:
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("\n".join(lines[-MAX_LINES:]) + "\n")
        os.replace(tmp, p)


def read(cat: str, query: str = "", limit: int = 200) -> list[dict]:
    """The newest events first, of one category, optionally only those whose text or show holds `query`."""
    q = (query or "").strip().lower()
    out: list[dict] = []
    with _lock:
        lines = _lines()
    for ln in reversed(lines):
        try:
            r = json.loads(ln)
        except ValueError:
            continue
        if r.get("cat") != cat:
            continue
        if q and q not in (r.get("text", "") + " " + r.get("show", "")).lower():
            continue
        out.append(r)
        if len(out) >= limit:
            break
    return out


def counts(limit: int = 500) -> dict:
    """{category: how many events (up to `limit`)}, from one read of the file."""
    out = {c: 0 for c in CATS}
    with _lock:
        lines = _lines()
    for ln in lines:
        try:
            c = json.loads(ln).get("cat")
        except ValueError:
            continue
        if c in out and out[c] < limit:
            out[c] += 1
    return out


def clear(cat: str) -> int:
    """Removes one category's events; returns how many went."""
    with _lock:
        lines = _lines()
        keep, gone = [], 0
        for ln in lines:
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            if r.get("cat") == cat:
                gone += 1
            else:
                keep.append(ln)
        if gone:
            os.makedirs(os.path.dirname(_path()), exist_ok=True)
            tmp = _path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(("\n".join(keep) + "\n") if keep else "")
            os.replace(tmp, _path())
    return gone
