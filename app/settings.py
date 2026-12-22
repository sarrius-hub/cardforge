"""Settings come from environment variables (docker-compose) and can be overridden
in the app's Settings page (saved to /data/settings.json)."""
import json
import os
import tempfile
import threading
import shutil
import time

DATA = os.environ.get("DATA_DIR", "/data")

# The folders (Settings → Folders), as the container sees them (docker-compose mounts them):
#   TV_DIR      TV Shows, required: the videos, where Plex reads each card and poster (usually /tv)
#   BACKUP_DIR  Backup, optional: a folder per show with its Template, Fonts, Posters, Cards, Stills and Art
#               (usually /covers)
#   MEDIUX_DIR  Mediux Upload, optional: copies of cards and posters waiting for Mediux
#               (usually /mediux)
#   MOVIES_BACKUP_DIR       Movies backup, optional: a copy of every movie poster, <letter>/<title>/poster.jpg
#   COLLECTIONS_BACKUP_DIR  Collections backup, optional: a copy of every collection poster, <letter>/<title>/poster.jpg
#               (both used to be one "Film posters" folder, FILM_DIR / /film: that old value is still read, only as
#               the starting value of both, so posters already saved there are still found)
#   MOVIES_DIR  Movies, optional: Radarr's movie folders; each movie poster is also saved beside its movie (usually /movies)
# The starting value is the environment variable's (the old names COVERS_DIR / TV_DIR / MEDIUX_DIR still work), then
# Settings' own, saved in settings.json. "none" in settings.json means "deliberately not set" (an empty value means
# "use the starting value"). The rest of the code reads them as settings.TV, settings.COVERS (Backup) and
# settings.MEDIUX, settings.MOVIES, settings.MOVIES_BACKUP and settings.COLLECTIONS_BACKUP: an unset optional location is UNSET, a path that can never be created,
# so a write site that forgets to check it fails instead of writing into the working directory.
UNSET = "/dev/null/not-set"
# An optional read-only folder of shared fonts (mounted at /mediacovers in the compose file; MEDIA_COVERS_DIR overrides): its
# "00 Template…" folders are searched by Design → Fonts → Find missing fonts. Nothing happens when it isn't mounted.
MEDIA_COVERS = os.environ.get("MEDIA_COVERS_DIR", "/mediacovers")
LOCATION_KEYS = ("TV_DIR", "BACKUP_DIR", "MEDIUX_DIR", "MOVIES_BACKUP_DIR", "COLLECTIONS_BACKUP_DIR", "MOVIES_DIR")
# The old single Film posters folder: only the starting value of the two backup folders above (see load())
_LEGACY_FILM = "FILM_DIR"

_KEYS = {
    "TV_DIR": os.environ.get("TV_DIR", "/tv"),
    "BACKUP_DIR": os.environ.get("BACKUP_DIR") or os.environ.get("COVERS_DIR", "/covers"),
    "MEDIUX_DIR": os.environ.get("MEDIUX_DIR", ""),
    "MOVIES_BACKUP_DIR": "",  # starting value: see load()
    "COLLECTIONS_BACKUP_DIR": "",
    "FILM_DIR": os.environ.get("FILM_DIR", "/film"),  # legacy: kept so a saved value isn't dropped
    "MOVIES_DIR": os.environ.get("MOVIES_DIR", "/movies"),
    "SONARR_URL": "", "SONARR_API_KEY": "",
    # How Sonarr's paths map onto this container, e.g. "D:\TV Shows=/tv" (empty: Sonarr and CardForge see the same paths)
    "SONARR_PATH_MAP": "",
    "RADARR_URL": "", "RADARR_API_KEY": "",  # movies and collections for posters (Radarr runs on the PC too)
    # How Radarr's paths map onto this container, e.g. "D:\Movies=/movies" (empty: the same paths)
    "RADARR_PATH_MAP": "",
    "TMDB_KEY": "",
    "PLEX_URL": "", "PLEX_TOKEN": "",
    # The media server told about new cards and posters (mediaserver.py), one at a time: "plex" (the default, so an install that
    # only has Plex settings is unchanged), "jellyfin" or "emby"; Jellyfin and Emby each have an address and an API key
    "MEDIA_SERVER": "plex",
    "JELLYFIN_URL": "", "JELLYFIN_KEY": "", "EMBY_URL": "", "EMBY_KEY": "",
    "WHATFONTIS_API_KEY": "",  # Find font (fontfind.py): from his WhatFontIs account
    "FANART_API_KEY": "",  # Find font's clear logo when TMDB has none: his fanart.tv personal key
    # automatic cards (shows with it turned on): "ask" = make the card and ask before saving, "save" = save it too
    "AUTO_MODE": "ask",
    "AUTO_SCOPE": "",  # which shows get automatic cards: "continuing" (every continuing or upcoming show with its own template), "manual" (shows switched on one by one) or "off"; empty = read AUTO_PAUSED (see auto_scope)
    "AUTO_PAUSED": "",  # "1": automatic cards paused for every show
    "LOGO_AUTO": "",  # "on": a network logo is removed from a video frame he picks (logodetect.py); empty or anything else = off
    "PLEX_PICK_CARD": "",  # after a save, Plex's local picture for each saved episode is chosen in Plex (mediaserver.Plex.pick_local_cards): on unless this is "off" (empty = on, the default)
    "VERBOSE_LOGS": "",  # "on": Settings → Logs also records details (file paths, requests): activitylog.add(detail=...); empty = off
    "SAVE_QUALITY": "",  # Settings → Folders: JPEG quality of saved cards and posters, 60 to 100; empty = 95 (render.SAVE_QUALITY)
    "CACHE_ALERT_MB": "",  # Settings → Image cache: notify when the image cache passes this many MB (empty: use the old GB value below)
    "CACHE_ALERT_GB": "1",  # the old setting, in GB: still read (as 1024 MB per GB) until a size is saved in MB
    "SETUP_DONE": "",  # "1" once first-run setup has been finished (setup.py)
    # Settings → File names (naming.py): templates for names; empty = the standard name
    "NAME_POSTER": "", "NAME_SEASON_POSTER": "", "NAME_SPECIALS_POSTER": "", "NAME_TITLECARD": "",
    "FOLDER_BACKUP": "", "FOLDER_MEDIUX": "", "FOLDER_SEASON": "",
}

# The three locations are read often (every show listing), so the saved file is read again only when it changes
_cache: dict = {"stamp": None, "vals": None}


def _file():
    return os.path.join(DATA, "settings.json")


def _stamp():
    try:
        st = os.stat(_file())
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


_problem = {"text": ""}


def _read_saved() -> dict | None:
    """What settings.json holds: None when there is no file; the last good copy (settings.json.bak) when the file can't be read.
    An update, a crash or a full disk must never cost a user their settings, so a damaged file is never just ignored."""
    for path, label in ((_file(), ""), (_file() + ".bak", "settings.json couldn't be read, so its last good copy is being used. ")):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("not an object")
            _problem["text"] = label
            return data
        except FileNotFoundError:
            if path == _file():
                _problem["text"] = ""
                if not os.path.exists(_file() + ".bak"):
                    return None
        except (OSError, ValueError):
            continue
    _problem["text"] = "settings.json couldn't be read, and there is no good copy of it."
    return None


def problem() -> str:
    """A sentence about a damaged settings file ("" when all is well)."""
    load()
    return _problem["text"]


def load() -> dict:
    stamp = _stamp()
    if _cache["vals"] is not None and _cache["stamp"] == stamp:
        return dict(_cache["vals"])
    vals = {k: os.environ.get(k, v) for k, v in _KEYS.items()}
    for k in LOCATION_KEYS:  # their starting values (above) already include the old environment names
        vals[k] = _KEYS[k]
    saved = {k: v for k, v in (_read_saved() or {}).items() if k in _KEYS and v != ""}  # the file, or its last good copy
    vals.update(saved)
    # Movies backup and Collections backup, each: its saved value, else the saved old Film posters folder (a saved
    # "none" carries over as "none"), else its own environment variable, else the old FILM_DIR environment variable, else /film
    for k in ("MOVIES_BACKUP_DIR", "COLLECTIONS_BACKUP_DIR"):
        if k in saved:
            continue
        if saved.get(_LEGACY_FILM):
            vals[k] = saved[_LEGACY_FILM]
        elif k in os.environ:  # set but empty means "not set", as it always has
            vals[k] = os.environ[k]
        else:
            vals[k] = os.environ.get(_LEGACY_FILM, "/film")
    vals["MEDIA_SERVER"] = str(vals.get("MEDIA_SERVER") or "plex").strip().lower()  # "Jellyfin" typed in an environment variable works
    _cache["stamp"], _cache["vals"] = stamp, dict(vals)
    return vals


QUALITY_MIN, QUALITY_MAX, QUALITY_DEFAULT = 60, 100, 95


def save_quality() -> int:
    """JPEG quality for saved cards and posters: the saved setting when it is a whole number from 60 to 100, else 95."""
    try:
        q = int(str(load().get("SAVE_QUALITY") or "").strip())
    except ValueError:
        return QUALITY_DEFAULT
    return q if QUALITY_MIN <= q <= QUALITY_MAX else QUALITY_DEFAULT


_SAVE_LOCK = threading.Lock()


def save(new: dict):
    with _SAVE_LOCK:  # read, change, write: two saves at once can't lose each other's keys
        cur = _read_saved() or {}
        cur.update({k: v for k, v in new.items() if k in _KEYS})
        os.makedirs(DATA, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=DATA, prefix="settings.", suffix=".tmp")  # written beside it, then swapped in whole
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(cur, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            try:
                os.chmod(tmp, 0o600)  # it holds keys and tokens
            except OSError:
                pass
            if os.path.exists(_file()):
                try:
                    with open(_file(), encoding="utf-8") as fh:
                        json.load(fh)
                except (OSError, ValueError):  # the file being replaced is damaged: keep it for whoever wants to look
                    try:
                        shutil.copyfile(_file(), _file() + ".damaged-" + time.strftime("%Y%m%d-%H%M%S"))
                    except OSError:
                        pass
            os.replace(tmp, _file())
            try:
                shutil.copyfile(_file(), _file() + ".bak")  # the last good copy, used if the file is ever damaged
            except OSError:
                pass
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
        _cache["vals"] = None


AUTO_SCOPES = ("continuing", "manual", "off")


def auto_scope(vals: dict | None = None) -> str:
    """Which shows get automatic cards: AUTO_SCOPE when it is one of the three, else "off" when the older AUTO_PAUSED is "1", else
    "manual" (shows switched on one by one, as before). The only reader of both keys: ask this, never AUTO_PAUSED directly."""
    v = load() if vals is None else vals
    sc = v.get("AUTO_SCOPE")
    if sc in AUTO_SCOPES:
        return sc
    return "off" if v.get("AUTO_PAUSED") == "1" else "manual"


def _location(key: str) -> str:
    v = str(load().get(key) or "").strip()
    return "" if v.lower() == "none" else v


def tv_dir() -> str:
    """The TV Shows folder ("" when not set; it's required, so the page says so)."""
    return _location("TV_DIR")


def backup_dir() -> str:
    """The Backup folder ("" when not set)."""
    return _location("BACKUP_DIR")


def mediux_dir() -> str:
    """The Mediux Upload folder ("" when not set)."""
    return _location("MEDIUX_DIR")


def movies_backup_dir() -> str:
    """The Movies backup folder ("" when not set)."""
    return _location("MOVIES_BACKUP_DIR")


def collections_backup_dir() -> str:
    """The Collections backup folder ("" when not set)."""
    return _location("COLLECTIONS_BACKUP_DIR")


def movies_dir() -> str:
    """The Movies folder ("" when not set)."""
    return _location("MOVIES_DIR")


def backup_on() -> bool:
    return bool(backup_dir())


def mediux_on() -> bool:
    return bool(mediux_dir())


def __getattr__(name):  # settings.TMDB_KEY etc. always reflect the latest values
    if name == "TV":
        return tv_dir() or UNSET
    if name == "COVERS":  # the Backup folder 
        return backup_dir() or UNSET
    if name == "MEDIUX":
        return mediux_dir() or UNSET
    if name == "MOVIES_BACKUP":
        return movies_backup_dir() or UNSET
    if name == "COLLECTIONS_BACKUP":
        return collections_backup_dir() or UNSET
    if name == "MOVIES":
        return movies_dir() or UNSET
    vals = load()
    if name == "TMDB_KEY":
        return vals["TMDB_KEY"]
    if name in vals:
        return vals[name]
    raise AttributeError(name)


def map_path(p: str, key: str = "SONARR_PATH_MAP") -> str:
    """Translate a Sonarr (or, with key RADARR_PATH_MAP, a Radarr) Windows path to the container path."""
    if not p:
        return p
    for pair in load()[key].split(";"):
        if "=" not in pair:
            continue
        src, dst = pair.split("=", 1)
        s = src.replace("\\", "/").rstrip("/").lower()
        q = p.replace("\\", "/")
        ql = q.lower()
        # a whole folder only: the path is the source itself or goes on with "/" right after it
        # (so "TV Shows Extras" is not read as "TV Shows"); a later pair is still tried otherwise
        if ql == s or ql.startswith(s + "/"):
            return dst.rstrip("/") + q[len(s):]
    return p.replace("\\", "/")
