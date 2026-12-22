"""Settings export and import (Settings → Backup and restore).

Export: every key in settings._KEYS as a JSON file, "full" (with keys and tokens) or "redacted" (secrets and addresses
replaced, for sharing; can't be imported). Import: a full file replaces the settings after it has been checked.
Nothing here ever puts a secret's value in an error, a warning or a changes row.
"""
from __future__ import annotations

import math
import os
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

from . import naming, settings

# Every key in settings._KEYS is listed here (a test fails if one is missing): what kind of value it holds.
CLASS = {
    "SONARR_API_KEY": "secret", "RADARR_API_KEY": "secret", "TMDB_KEY": "secret", "PLEX_TOKEN": "secret",
    "JELLYFIN_KEY": "secret", "EMBY_KEY": "secret",
    "WHATFONTIS_API_KEY": "secret", "FANART_API_KEY": "secret",
    "SONARR_URL": "url", "RADARR_URL": "url", "PLEX_URL": "url", "JELLYFIN_URL": "url", "EMBY_URL": "url",
    "SONARR_PATH_MAP": "pathmap", "RADARR_PATH_MAP": "pathmap",
    "TV_DIR": "folder", "BACKUP_DIR": "folder", "MEDIUX_DIR": "folder", "FILM_DIR": "folder", "MOVIES_DIR": "folder",
    "MOVIES_BACKUP_DIR": "folder", "COLLECTIONS_BACKUP_DIR": "folder",
    "AUTO_SCOPE": "plain",
    "NAME_POSTER": "name", "NAME_SEASON_POSTER": "name", "NAME_SPECIALS_POSTER": "name", "NAME_TITLECARD": "name",
    "FOLDER_BACKUP": "name", "FOLDER_MEDIUX": "name", "FOLDER_SEASON": "name",
    "MEDIA_SERVER": "plain", "AUTO_MODE": "plain", "AUTO_PAUSED": "plain", "LOGO_AUTO": "plain", "PLEX_PICK_CARD": "plain", "VERBOSE_LOGS": "plain", "CACHE_ALERT_MB": "plain", "CACHE_ALERT_GB": "plain", "SAVE_QUALITY": "plain",
    "SETUP_DONE": "internal",  # whether first-run setup is finished: this install's own state, never exported or imported
}
SECRETS = tuple(k for k, c in CLASS.items() if c == "secret")
REDACTED = "<redacted>"
MAX_BYTES = 1_000_000  # the biggest file or request accepted
MAX_VALUE = 2000

LABELS = {
    "TV_DIR": "TV Shows folder", "BACKUP_DIR": "TV Shows backup folder", "MEDIUX_DIR": "Mediux Upload folder",
    "FILM_DIR": "Film posters folder (old)", "MOVIES_DIR": "Movies folder",
    "MOVIES_BACKUP_DIR": "Movies backup folder", "COLLECTIONS_BACKUP_DIR": "Collections backup folder",
    "SONARR_URL": "Sonarr URL", "SONARR_API_KEY": "Sonarr API key", "SONARR_PATH_MAP": "Sonarr path map",
    "RADARR_URL": "Radarr URL", "RADARR_API_KEY": "Radarr API key", "RADARR_PATH_MAP": "Radarr path map",
    "TMDB_KEY": "TMDB key", "PLEX_URL": "Plex URL", "PLEX_TOKEN": "Plex token",
    "MEDIA_SERVER": "Media server", "JELLYFIN_URL": "Jellyfin URL", "JELLYFIN_KEY": "Jellyfin API key", "EMBY_URL": "Emby URL", "EMBY_KEY": "Emby API key",
    "WHATFONTIS_API_KEY": "WhatFontIs key", "FANART_API_KEY": "fanart.tv key",
    "AUTO_MODE": "Automatic cards mode", "AUTO_PAUSED": "Automatic cards paused", "LOGO_AUTO": "Remove network logos from video frames", "PLEX_PICK_CARD": "Use new cards in Plex", "VERBOSE_LOGS": "Verbose logging",
    "SAVE_QUALITY": "Saved picture quality", "CACHE_ALERT_MB": "Cache alert (MB)", "CACHE_ALERT_GB": "Cache alert (GB)",
    "AUTO_SCOPE": "Automatic cards for",
    "NAME_POSTER": "Show poster name", "NAME_SEASON_POSTER": "Season poster name",
    "NAME_SPECIALS_POSTER": "Specials poster name", "NAME_TITLECARD": "Title card name",
    "FOLDER_BACKUP": "Backup folder name", "FOLDER_MEDIUX": "Mediux Upload folder name", "FOLDER_SEASON": "Season folder name",
}
FOLDER_NAMES = {"tv": "TV Shows", "backup": "TV Shows backup", "mediux": "Mediux Upload", "movies_backup": "Movies backup",
                "collections_backup": "Collections backup", "movies": "Movies"}
FOLDER_KEYS = {"tv": "TV_DIR", "backup": "BACKUP_DIR", "mediux": "MEDIUX_DIR", "movies_backup": "MOVIES_BACKUP_DIR",
               "collections_backup": "COLLECTIONS_BACKUP_DIR", "movies": "MOVIES_DIR"}
REQUIRED = {"tv": "Sonarr", "movies": "Radarr"}  # required only while this app is connected
# a URL changing while its secret is kept sends the stored secret to the new address
URL_SECRET = {"SONARR_URL": "SONARR_API_KEY", "RADARR_URL": "RADARR_API_KEY", "PLEX_URL": "PLEX_TOKEN",
              "JELLYFIN_URL": "JELLYFIN_KEY", "EMBY_URL": "EMBY_KEY"}
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_UNC = re.compile(r"^(\\\\|//)([^\\/]+)")


def label(k: str) -> str:
    return LABELS.get(k, k)


# ---------------------------------------------------------------- folders (shared with PUT /api/locations)
def _under(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip("/") + "/")


def check_folders(given: dict, current: dict, connected: dict | None = None) -> tuple[list[str], dict]:
    """given: field (tv, backup, mediux, movies_backup, collections_backup, movies) -> the path asked for ("" = not set; a
    field left out is unchanged). current: field -> the path in use now ("" = not set). connected: tv / movies -> whether
    Sonarr / Radarr is connected (they can't be emptied then). -> (errors, {settings key: value to save}); "none" = not set."""
    connected = connected or {}
    errors, new, chosen = [], {}, {}
    for field, key in FOLDER_KEYS.items():
        if field not in given:
            continue
        name = FOLDER_NAMES[field]
        path = str(given[field] or "").strip()
        if not path:
            if field in REQUIRED and connected.get(field):
                errors.append(f"{name} is required while {REQUIRED[field]} is connected: choose its folder.")
            else:
                new[key], chosen[field] = "none", ""
            continue
        if not path.startswith("/"):
            errors.append(f"{name}: choose the folder with Choose…, as CardForge sees it (it starts with /).")
            continue
        path = os.path.normpath(path)
        if not os.path.isdir(path):
            errors.append(f"{name}: “{path}” isn't a folder CardForge can see. Check that docker-compose.yml mounts it.")
            continue
        new[key], chosen[field] = path, os.path.realpath(path)
    fields = {f: current.get(f) or "" for f in FOLDER_KEYS}
    fields.update(chosen)
    seen = {}
    for f, p in fields.items():
        if not p:
            continue
        real = os.path.realpath(p)
        if real in seen:
            if {f, seen[real][0]} == {"movies_backup", "collections_backup"}:
                continue  # Movies backup and Collections backup may be the same folder (movies and collections don't clash there)
            errors.append(f"{FOLDER_NAMES[f]} and {seen[real][1]} are the same folder: choose a different one.")
        else:
            seen[real] = (f, FOLDER_NAMES[f])
    # TV Shows backup is read as one folder per show, so it can't hold (or sit inside) a movie or collection backup:
    # its letter folders would be listed as shows
    for a in ("movies_backup", "collections_backup"):
        if fields["backup"] and fields[a]:
            x, y = os.path.realpath(fields["backup"]), os.path.realpath(fields[a])
            if x != y and (_under(x, y) or _under(y, x)):
                errors.append(f"{FOLDER_NAMES[a]} and TV Shows backup can't be inside each other: choose a different folder.")
    return errors, new


# ---------------------------------------------------------------- export
class _Hosts:
    """host-1, host-2 …: the same host always gets the same name."""
    def __init__(self):
        self.names: dict[str, str] = {}

    def name(self, host: str) -> str:
        return self.names.setdefault(host.lower(), f"host-{len(self.names) + 1}")


def redact_url(u: str, hosts: _Hosts) -> str:
    """Scheme, port and path stay; user:password@, the host, the query and the fragment go."""
    if not u:
        return u
    try:
        p = urlsplit(u)
        port = p.port
        host = p.hostname
    except ValueError:
        return REDACTED
    if not p.scheme or not host:
        return REDACTED
    return f"{p.scheme}://{hosts.name(host)}" + (f":{port}" if port else "") + p.path


def redact_pathmap(m: str, hosts: _Hosts) -> str:
    out = []
    for pair in m.split(";"):
        src, eq, dst = pair.partition("=")
        mt = _UNC.match(src)
        if mt:
            src = mt.group(1) + hosts.name(mt.group(2)) + src[mt.end():]
        out.append(src + eq + dst)
    return ";".join(out)


def display_url(u: str) -> str:
    """A URL for the changes list: no user:password@, no query."""
    try:
        p = urlsplit(u)
        host = p.hostname
        if not p.scheme or not host:
            return u if len(u) < 60 and "@" not in u and "?" not in u else "(address)"
        return f"{p.scheme}://{host}" + (f":{p.port}" if p.port else "") + p.path
    except ValueError:
        return "(address)"


def export(kind: str) -> dict:
    if kind not in ("full", "redacted"):
        raise ValueError("kind must be full or redacted")
    cur = settings.load()
    hosts = _Hosts()
    out = {}
    for k in settings._KEYS:
        v = str(cur.get(k) or "")
        c = CLASS[k]
        if c == "internal":
            continue
        if c == "folder" and v.strip().lower() == "none":
            v = ""
        if kind == "redacted":
            if c == "secret" and v:
                v = REDACTED
            elif c == "url":
                v = redact_url(v, hosts)
            elif c == "pathmap":
                v = redact_pathmap(v, hosts)
        out[k] = v
    note = ("Redacted: secrets and addresses are replaced, so this file can't be imported. " if kind == "redacted" else
            "Full: this file contains API keys and tokens. Keep it private. ")
    note += ("Values that come from environment variables are included, so importing writes them into settings.json.")
    return {"cardforge_settings": 1, "kind": kind, "exported": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "app_version": os.environ.get("APP_VERSION", "dev"), "note": note, "settings": out}


# ---------------------------------------------------------------- import
def _default(k: str) -> str:
    return settings._KEYS[k] if CLASS[k] == "folder" else os.environ.get(k, settings._KEYS[k])


def plan(data) -> dict:
    """Checks a parsed file. -> {errors, warnings, changes, writes}: `writes` is what import saves (only when no errors).
    Saves nothing."""
    errors, warnings, changes, writes = [], [], [], {}
    if not isinstance(data, dict) or data.get("cardforge_settings") != 1:
        return {"errors": ["This isn't a CardForge settings file."], "warnings": [], "changes": [], "writes": {}}
    if data.get("kind") != "full":
        msg = ("This is a redacted export: its keys and addresses are replaced, so it can't be imported. Export again with “full”."
               if data.get("kind") == "redacted" else "This file doesn't say whether it is a full export, so it can't be imported.")
        return {"errors": [msg], "warnings": [], "changes": [], "writes": {}}
    given = data.get("settings")
    if not isinstance(given, dict):
        return {"errors": ["The file has no settings in it."], "warnings": [], "changes": [], "writes": {}}
    for k in given:
        if k not in settings._KEYS:
            warnings.append(f"Ignored “{str(k)[:40]}”: CardForge has no such setting.")
    cur = settings.load()
    vals: dict[str, str] = {}  # what each key will be: "" = the default
    kept, skipped = set(), set()
    for k in settings._KEYS:
        if CLASS[k] == "internal":
            continue
        raw = given.get(k, "")
        if not isinstance(raw, str):
            errors.append(f"{label(k)}: must be text.")
            continue
        if len(raw) > MAX_VALUE:
            errors.append(f"{label(k)}: too long.")
            continue
        if _CONTROL.search(raw):
            errors.append(f"{label(k)}: contains line breaks or other control characters.")
            continue
        v = raw.strip()
        c = CLASS[k]
        if c == "secret":
            if v in ("", REDACTED) or v.startswith("••••"):
                kept.add(k)
            else:
                vals[k] = v
            continue
        if c == "url" and v:
            try:
                p = urlsplit(v)
                ok = p.scheme in ("http", "https") and bool(p.hostname)
            except ValueError:
                ok = False
            if not ok:
                errors.append(f"{label(k)}: must start with http:// or https:// and have an address.")
                continue
        elif k == "MEDIA_SERVER" and v.lower() not in ("", "plex", "jellyfin", "emby"):
            errors.append(f"{label(k)}: must be plex, jellyfin or emby.")
            continue
        elif k == "AUTO_SCOPE" and v not in ("", "continuing", "manual", "off"):
            errors.append(f"{label(k)}: must be continuing, manual or off.")
            continue
        elif k == "AUTO_MODE" and v not in ("ask", "save"):
            if v:
                errors.append(f"{label(k)}: must be ask or save.")
                continue
        elif k == "VERBOSE_LOGS" and v not in ("", "on"):
            errors.append(f"{label(k)}: must be empty or on.")
            continue
        elif k == "SAVE_QUALITY" and v and not (v.isdigit() and settings.QUALITY_MIN <= int(v) <= settings.QUALITY_MAX):
            errors.append(f"{label(k)}: must be empty or a whole number from {settings.QUALITY_MIN} to {settings.QUALITY_MAX}.")
            continue
        elif k == "PLEX_PICK_CARD" and v not in ("", "on", "off"):
            errors.append(f"{label(k)}: must be empty, on or off.")
            continue
        elif k == "LOGO_AUTO" and v not in ("", "on"):
            errors.append(f"{label(k)}: must be empty or on.")
            continue
        elif k == "AUTO_PAUSED" and v not in ("", "1"):
            errors.append(f"{label(k)}: must be empty or 1.")
            continue
        elif k in ("CACHE_ALERT_MB", "CACHE_ALERT_GB") and v:
            try:
                n = float(v)
            except ValueError:
                n = 0
            if not (math.isfinite(n) and n > 0):
                errors.append(f"{label(k)}: must be empty or a number above 0.")
                continue
        elif c == "name":
            v = v[:200]
            kind = next(kd for kd, key in naming.SETTING_KEYS.items() if key == k)
            why = naming.problem(v, kind)
            if why:
                errors.append(f"{label(k)}: {why}.")
                continue
        elif c == "pathmap" and v and not all("=" in p for p in v.split(";") if p.strip()):
            errors.append(f"{label(k)}: must be pairs like Windows path=/folder, separated by ;")
            continue
        vals[k] = v.lower() if k == "MEDIA_SERVER" else v
    # folders: the same checks as Settings → Folders
    cur_f = {f: settings._location(key) for f, key in FOLDER_KEYS.items()}
    conn = {f: bool(vals.get(app + "_URL") and (vals.get(app + "_API_KEY") or (app + "_API_KEY" in kept and cur.get(app + "_API_KEY"))))
            for f, app in (("tv", "SONARR"), ("movies", "RADARR"))}
    ferr, fnew = check_folders({f: vals.get(key, "") for f, key in FOLDER_KEYS.items() if key in vals or f == "tv"}, cur_f, conn)
    errors += ferr
    # the path maps' container side follows the folder (as Settings → Folders forces)
    for field, key in (("tv", "SONARR_PATH_MAP"), ("movies", "RADARR_PATH_MAP")):
        pairs = [p for p in vals.get(key, "").split(";") if p.strip()]
        folder = fnew.get(FOLDER_KEYS[field])
        if pairs and "=" in pairs[0] and folder and folder != "none":
            dst = pairs[0].split("=", 1)[1].strip().rstrip("/") or "/"
            if dst != folder:
                errors.append(f"{label(key)}: its CardForge side ({dst}) must be the same as the {FOLDER_NAMES[field]} folder ({folder}).")
    if errors:
        return {"errors": errors, "warnings": warnings, "changes": [], "writes": {}}
    for k in settings._KEYS:
        if CLASS[k] == "internal" or k in kept or k in skipped:
            continue
        v = vals.get(k, "")
        if CLASS[k] == "folder":
            v = fnew.get(k, v) if v else ("none" if k != "TV_DIR" else v)
        writes[k] = v
    # the changes list
    for k in settings._KEYS:
        c, name = CLASS[k], label(k)
        if c == "internal":
            continue
        if k in skipped:
            changes.append({"key": k, "label": name, "status": "skipped", "note": "skipped: uploads are off"})
            continue
        if k in kept:
            if cur.get(k):
                changes.append({"key": k, "label": name, "status": "kept"})
            continue
        want = writes[k] or _default(k)
        have = str(cur.get(k) or "")
        if c == "folder":
            want, have = ("" if want == "none" else want), ("" if have.strip().lower() == "none" else have)
        if want == have:
            continue
        reset = writes[k] == "" and c != "folder"
        row = {"key": k, "label": name, "status": "reset" if reset else "changed"}
        if reset:
            row["note"] = "reset to default"
        if c != "secret":
            show = lambda s: "(not set)" if s in ("", "none") else (display_url(s) if c == "url" else s)  # noqa: E731
            row["from"], row["to"] = show(have), show(want)
        if k in ("AUTO_MODE", "AUTO_PAUSED", "AUTO_SCOPE"):
            row["highlight"] = "Automatic cards will behave differently."
        sec = URL_SECRET.get(k)
        if sec in kept and cur.get(sec) and not reset:
            row["highlight"] = f"The stored {label(sec)} will be sent to the new address."
        changes.append(row)
    if not any(r["status"] in ("changed", "reset") for r in changes):
        warnings.append("Nothing would change.")
    return {"errors": [], "warnings": warnings, "changes": changes, "writes": writes}


def apply(p: dict):
    """Saves a plan with no errors."""
    settings.save(p["writes"])
