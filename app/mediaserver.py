"""The media server CardForge tells about new cards and posters: Plex, Jellyfin or Emby, one at a time (Settings → Connections).

Every server answers the same few questions, so the rest of the app doesn't care which one is in use:
    test()                              -> {name, version, libraries: {tv: [...], movies: [...]}}
    find_show(ref)                      -> the show's item, or None   (ref: {"tmdb", "tvdb", "title", "title_set"})
    find_season(show, number)           -> the season's item (0 = Specials; raises ItemNotFound if there is none)
    find_movie(tmdb_id) / find_collection(name) -> an item, or None
    refresh_season(season) / refresh_item(item)  -> asks the server to look at the files again
    upload_poster(item, data)           -> sets the item's poster from JPEG (or PNG) bytes
    explain(ex, ctx, sub)               -> a plain-English sentence for what went wrong ("refresh" or "poster")
MEDIA_SERVER in settings picks the server ("plex" unless changed, so an install that only has Plex settings is unchanged).
The Plex class is the code that used to sit in main.py and posters.py, moved here with the same wording.
Jellyfin and Emby are one class (they speak the same API); the key is sent as `Authorization: MediaBrowser Token="<key>"`,
which both accept. A key is never put in an error sentence.
"""
from __future__ import annotations

import base64
import os
import re
import tempfile

import httpx
from fastapi import APIRouter, Body

from . import settings

router = APIRouter()

KINDS = ("plex", "jellyfin", "emby")
NAMES = {"plex": "Plex", "jellyfin": "Jellyfin", "emby": "Emby"}


# where an API key is made (checked on the running servers: Jellyfin 12.4.0 and Emby 4.10.2)
KEY_PATH = {"jellyfin": "Dashboard → Advanced → API Keys", "emby": "Emby Server → Advanced → Api Keys", "plex": ""}


class ServerError(Exception):
    """A Jellyfin or Emby answer that isn't a success. `status` is the HTTP status; the text never holds the key."""
    def __init__(self, status: int, text: str = ""):
        super().__init__(f"HTTP {status}" + (f": {text}" if text else ""))
        self.status = status


class ItemNotFound(Exception):
    """The server has no such season (or item)."""


def kind_of(values: dict | None = None) -> str:
    v = str((values if values is not None else settings.load()).get("MEDIA_SERVER") or "plex").strip().lower()
    return v if v in KINDS else "plex"


def server_name(values: dict | None = None) -> str:
    """"Plex", "Jellyfin" or "Emby": the server in use, for the words on the page."""
    return NAMES[kind_of(values)]


def _scrub(text: str, *secrets: str) -> str:
    """Error text with any key or token taken out."""
    for s in secrets:
        if s and len(s) >= 4:
            text = text.replace(s, "…")
    return re.sub(r"(?i)((?:x-plex-token|x-emby-token|api[_-]?key|apikey|token)=)[^&\s'\"]+", r"\1…", text)


def _docker_hint(url: str) -> str:
    if re.search(r"//(localhost|127\.0\.0\.1|\[::1\])([:/]|$)", url.strip().lower()):
        return " Inside Docker, localhost means CardForge’s own container: use the server’s network address (for example http://192.168.1.10:8096)."
    return ""


def active(values: dict | None = None):
    """The adapter for the chosen server, or None when that server's address and key are not filled in."""
    v = values if values is not None else settings.load()
    k = kind_of(v)
    if k == "plex":
        url, key = str(v.get("PLEX_URL") or "").strip(), str(v.get("PLEX_TOKEN") or "").strip()
    else:
        url, key = str(v.get(k.upper() + "_URL") or "").strip(), str(v.get(k.upper() + "_KEY") or "").strip()
    if not url or not key:
        return None
    return Plex(url, key) if k == "plex" else Jellyfin(k, url, key)


# ================================================================ Plex
class Plex:
    kind = "plex"
    name = "Plex"

    def __init__(self, url: str, token: str, timeout: float = 30):
        self.url, self.key, self.timeout = url, token, timeout
        self._plex = None

    def _server(self):
        if self._plex is None:
            from plexapi.server import PlexServer
            self._plex = PlexServer(self.url, self.key, timeout=self.timeout)
        return self._plex

    def test(self) -> dict:
        h = {"X-Plex-Token": self.key, "Accept": "application/json"}
        base = self.url.rstrip("/")
        r = httpx.get(base + "/library/sections", headers=h, timeout=10, follow_redirects=True)
        if r.status_code in (401, 403):
            raise ServerError(r.status_code)
        r.raise_for_status()
        secs = (r.json().get("MediaContainer") or {}).get("Directory") or []
        name = version = ""
        try:
            ri = httpx.get(base + "/", headers=h, timeout=10, follow_redirects=True).json().get("MediaContainer") or {}
            name, version = ri.get("friendlyName") or "", ri.get("version") or ""
        except (httpx.HTTPError, ValueError):
            pass
        return {"name": name, "version": version, "libraries": {
            "tv": [x.get("title") for x in secs if x.get("type") == "show"], "movies": [x.get("title") for x in secs if x.get("type") == "movie"]}}

    def find_show(self, ref: dict):
        title = ref["title"]
        shows = [sh for sec in self._server().library.sections() if sec.type == "show"
                 for sh in sec.search(title=title, libtype="show") if sh.title.lower() == title.lower()]
        return shows[0] if shows else None

    def find_season(self, show, number: int):
        return show.season(season=number)

    def find_movie(self, tmdb_id):
        for sec in (s for s in self._server().library.sections() if s.type == "movie"):
            try:
                return sec.getGuid(f"tmdb://{tmdb_id}")
            except Exception:
                continue
        return None

    def find_collection(self, name: str):
        for sec in (s for s in self._server().library.sections() if s.type == "movie"):
            hit = [c for c in sec.collections() if c.title.lower() == name.lower()]
            if hit:
                return hit[0]
        return None

    def refresh_season(self, season):
        season.refresh()

    refresh_item = refresh_season

    def pick_local_cards(self, season, numbers: list[int], wait: float = 20.0) -> list[str]:
        """Chooses, in Plex, the picture Plex already holds from the episode's local file (provider "local") for each episode number.
        Nothing is sent to Plex. Plex refreshes in the background, so each episode is asked again for up to `wait` seconds in all until
        a local picture is listed. Returns one plain line per episode: chosen, already chosen, none found, or why it failed."""
        import time
        end, out = time.time() + wait, []
        for n in numbers:
            try:
                ep = season.episode(episode=n)
            except Exception as ex:
                from plexapi.exceptions import NotFound
                out.append(f"episode {n}: " + ("Plex has no such episode" if isinstance(ex, NotFound) else self.explain(ex, "poster", {"label": f"episode {n}", "title": ""})))
                continue
            local = []
            while True:
                try:
                    local = [p for p in ep.posters() if p.provider == "local"]
                except Exception as ex:
                    out.append(f"episode {n}: {self.explain(ex, 'poster', {'label': f'episode {n}', 'title': ''})}")
                    local = None
                    break
                if local or time.time() >= end:
                    break
                time.sleep(1.5)
            if local is None:
                continue
            if not local:
                out.append(f"episode {n}: Plex lists no local picture")
            elif len(local) > 1:
                out.append(f"episode {n}: Plex lists {len(local)} local pictures, none chosen")
            elif local[0].selected:
                out.append(f"episode {n}: already chosen")
            else:
                try:
                    local[0].select()
                    out.append(f"episode {n}: chosen")
                except Exception as ex:
                    out.append(f"episode {n}: {self.explain(ex, 'poster', {'label': f'episode {n}', 'title': ''})}")
        return out

    def upload_poster(self, item, data: bytes):
        fd, tmp = tempfile.mkstemp(suffix=".jpg")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            item.uploadPoster(filepath=tmp)
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass

    def explain(self, ex: Exception, ctx: str, sub: dict | None = None) -> str:
        if ctx == "refresh":
            from plexapi.exceptions import NotFound
            if isinstance(ex, NotFound):  # Plex doesn't list this season (a show with no Specials folder scanned yet)
                sub = sub or {}
                return f"Plex refresh skipped: Plex has no {sub.get('label') or 'season'} for this show yet."
            msg = str(ex)
            if "timed out" in msg.lower() or "timeout" in msg.lower():
                return (f"Plex refresh skipped: couldn't reach Plex at {self.url} (timed out). "
                        "If Plex runs on the same machine as CardForge, allow Docker's network (172.17.0.0/16) in its firewall.")
            if "refused" in msg.lower():
                return f"Plex refresh skipped: Plex refused the connection at {self.url}."
            if "401" in msg or "unauthorized" in msg.lower():
                return "Plex refresh skipped: Plex rejected the token (check it in Settings)."
            return "Plex refresh failed: " + re.sub(r"X-Plex-Token=[^&\s'\"]+", "X-Plex-Token=…", msg)[:200]
        import requests
        from plexapi.exceptions import NotFound, Unauthorized
        sub = sub or {}
        if isinstance(ex, NotFound):  # e.g. Plex has no Specials (season 0) for the show
            return f"Plex has no {sub.get('label') or 'item'} for “{sub.get('title')}”."
        if isinstance(ex, Unauthorized):
            return "Plex refused the token. Check it in Settings → Connections."
        if isinstance(ex, requests.exceptions.Timeout):
            return f"Plex didn't answer in time at {self.url}. Is it running?"
        if isinstance(ex, requests.exceptions.ConnectionError):
            return f"Couldn't reach Plex at {self.url}. Is it running, and is the address right (Settings → Connections)?"
        return "Plex: " + re.sub(r"X-Plex-Token=[^&\s'\"]+", "X-Plex-Token=…", str(ex))[:200]


# ================================================================ Jellyfin and Emby
class Jellyfin:
    """Jellyfin and Emby: one class, `kind` says which. Tested on Jellyfin 12.4.0 and Emby 4.10.2."""

    def __init__(self, kind: str, url: str, key: str, timeout: float = 30):
        self.kind, self.name = kind, NAMES[kind]
        self.url = url.strip().rstrip("/")  # Emby answers with or without its /emby prefix: the address is used as given
        self.key = key
        self.timeout = timeout

    # --- requests
    def _call(self, method: str, path: str, params: dict | None = None, content: bytes | None = None,
              headers: dict | None = None, timeout: float | None = None, auth: bool = True) -> httpx.Response:
        h = {"Accept": "application/json"}
        if auth:
            h["Authorization"] = f'MediaBrowser Token="{self.key}"'
        h.update(headers or {})
        r = httpx.request(method, self.url + path, params=params, content=content, headers=h,
                          timeout=timeout or self.timeout, follow_redirects=True)
        if r.status_code >= 400:
            raise ServerError(r.status_code)
        return r

    def _items(self, **params) -> list[dict]:
        out, start = [], 0
        while True:
            q = {"Recursive": "true", "EnableImages": "false", "EnableUserData": "false", "StartIndex": start, "Limit": 1000, **params}
            d = self._call("GET", "/Items", q).json()
            got = d.get("Items") or []
            out += got
            start += len(got)
            if not got or start >= (d.get("TotalRecordCount") or 0):
                return out

    # --- the five questions
    def test(self) -> dict:
        info = self._call("GET", "/System/Info", timeout=10).json()
        if not isinstance(info, dict) or "Version" not in info:
            raise ValueError("not a Jellyfin or Emby answer")
        try:  # what kind of server it really is: Jellyfin says so in its public info, Emby doesn't
            pub = self._call("GET", "/System/Info/Public", timeout=10, auth=False).json()
        except (ServerError, ValueError):
            pub = {}
        is_jf = "jellyfin" in str(pub.get("ProductName") or info.get("ProductName") or "").lower()
        if self.kind == "jellyfin" and not is_jf:
            raise WrongKind("emby")
        if self.kind == "emby" and is_jf:
            raise WrongKind("jellyfin")
        if self.kind == "emby":  # Emby lets an ordinary user's token read /System/Info, but only an administrator's can send posters
            self._call("GET", "/Auth/Keys", timeout=10)
        libs = self._call("GET", "/Library/VirtualFolders", timeout=10).json()
        libs = libs if isinstance(libs, list) else []
        return {"name": info.get("ServerName") or "", "version": info.get("Version") or "", "libraries": {
            "tv": [x.get("Name") for x in libs if str(x.get("CollectionType") or "").lower() == "tvshows"],
            "movies": [x.get("Name") for x in libs if str(x.get("CollectionType") or "").lower() == "movies"]}}

    @staticmethod
    def _pid(item: dict, name: str) -> str:
        for k, v in (item.get("ProviderIds") or {}).items():
            if k.lower() == name:
                return str(v).strip()
        return ""

    def find_show(self, ref: dict):
        shows = self._items(IncludeItemTypes="Series", Fields="ProviderIds")
        title = (ref.get("title") or "").strip().lower()
        by_title = [s for s in shows if (s.get("Name") or "").strip().lower() == title] if title else []
        if ref.get("title_set") and by_title:  # a name typed into the show settings beats the ids
            return by_title[0]
        for name, val in (("tvdb", ref.get("tvdb")), ("tmdb", ref.get("tmdb"))):  # TVDB first: it is Sonarr's own id, and TMDB's can be stale
            if val:
                hit = [s for s in shows if self._pid(s, name) == str(val)]
                if hit:
                    return hit[0]
        # by name, but not a same-named show that the ids say is another one (US and UK "Ghosts")
        def contradicts(s):
            return any(val and self._pid(s, name) and self._pid(s, name) != str(val) for name, val in (("tvdb", ref.get("tvdb")), ("tmdb", ref.get("tmdb"))))
        by_title = [s for s in by_title if not contradicts(s)]
        return by_title[0] if by_title else None

    def find_season(self, show, number: int):
        for s in self._items(IncludeItemTypes="Season", ParentId=show["Id"]):
            if s.get("IndexNumber") == number:
                return s
        raise ItemNotFound("Specials" if number == 0 else f"season {number}")

    def find_movie(self, tmdb_id):
        for m in self._items(IncludeItemTypes="Movie", Fields="ProviderIds", CollapseBoxSetItems="false"):  # Jellyfin otherwise shows a collection in place of its movies
            if self._pid(m, "tmdb") == str(tmdb_id):
                return m
        return None

    def find_collection(self, name: str):
        for c in self._items(IncludeItemTypes="BoxSet"):
            if (c.get("Name") or "").strip().lower() == name.strip().lower():
                return c
        return None

    def refresh_item(self, item):
        """Asks the server to read the item's files again. Found by trying them on Jellyfin 12.4.0 and Emby 4.10.2: a new or changed
        <episode>.jpg (or -thumb.jpg) shows up after this request, on both. ValidationOnly is the lightest mode both accept (Emby
        answers 400 to "None"); ReplaceAllImages stays false so a poster uploaded through the API is kept."""
        self._call("POST", f"/Items/{item['Id']}/Refresh", {"Recursive": "true", "ImageRefreshMode": "ValidationOnly",
                   "MetadataRefreshMode": "ValidationOnly", "ReplaceAllImages": "false", "ReplaceAllMetadata": "false"})

    refresh_season = refresh_item

    def upload_poster(self, item, data: bytes):
        """POST /Items/<id>/Images/Primary: an administrator's key, and the picture as BASE64 TEXT (raw bytes give HTTP 500)."""
        ctype = "image/png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
        self._call("POST", f"/Items/{item['Id']}/Images/Primary", content=base64.b64encode(data), headers={"Content-Type": ctype})

    # --- words
    def _phrase(self, ex: Exception) -> str:
        n = self.name
        if isinstance(ex, httpx.TimeoutException):
            return f"{n} didn't answer in time at {self.url}. Is it running?" + _docker_hint(self.url)
        if isinstance(ex, httpx.ConnectError):
            return f"Couldn't reach {n} at {self.url}. Is it running, and is the address right (Settings → Connections)?" + _docker_hint(self.url)
        if isinstance(ex, ServerError):
            if ex.status == 401:
                return f"{n} refused the API key. Check it in Settings → Connections."
            if ex.status == 403:
                return f"{n} says this API key isn't allowed to do that. Use an administrator's API key ({KEY_PATH[self.kind]})."
            if ex.status == 404:
                return f"{n} answered “not found” at {self.url}. Check the address: it should be the server's own, for example http://192.168.1.10:8096."
            if ex.status == 500 and self.kind == "emby":  # seen on Emby 4.10.2 when its user can't delete the old poster file in the media folder
                return f"{n} answered with a problem (HTTP 500). {n} may not be allowed to change files in the media folder, where it replaces the old poster file."
            return f"{n} answered with a problem (HTTP {ex.status})."
        if isinstance(ex, WrongKind):
            return str(ex)
        return f"{n}: " + _scrub(str(ex), self.key)[:200]

    def explain(self, ex: Exception, ctx: str, sub: dict | None = None) -> str:
        sub = sub or {}
        if isinstance(ex, ItemNotFound):
            if ctx == "refresh":
                return f"{self.name} refresh skipped: {self.name} has no {sub.get('label') or str(ex)}."
            return f"{self.name} has no {sub.get('label') or 'item'} for “{sub.get('title')}”."
        phrase = self._phrase(ex)
        return f"{self.name} refresh skipped: {phrase}" if ctx == "refresh" else phrase


class WrongKind(Exception):
    def __init__(self, found: str):
        super().__init__(f"That address is {NAMES[found]}, not the kind of server you chose. Pick {NAMES[found]} above, or check the address.")


# ================================================================ Settings → Connections: Test connection
def check(kind: str, url: str, key: str) -> dict:
    """What the Test connection button shows: {ok, message, name, version, libraries} or {ok: False, message: a plain sentence}."""
    kind = kind if kind in KINDS else "plex"
    name = NAMES[kind]
    url = (url or "").strip().rstrip("/")
    if not re.match(r"^https?://[^\s/]+", url):
        return {"ok": False, "message": f"Enter {name}'s address with http:// or https://, for example http://192.168.1.10:{32400 if kind == 'plex' else 8096}."}
    key = (key or "").strip()
    if not key:
        return {"ok": False, "message": f"Enter {name}'s {'token' if kind == 'plex' else 'API key'}."}
    srv = Plex(url, key) if kind == "plex" else Jellyfin(kind, url, key)
    try:
        info = srv.test()
    except WrongKind as ex:
        return {"ok": False, "message": str(ex)}
    except ServerError as ex:
        if ex.status == 404 and kind != "plex":  # no /System/Info: some other kind of server
            return {"ok": False, "message": f"That address answered, but it isn't {name}. Check the address and port."}
        if ex.status in (401, 403) and kind == "plex":
            return {"ok": False, "message": "Plex refused the token. Copy it again (see Plex's help: “Finding an authentication token”)."}
        if ex.status == 401:  # this check is also used by setup, where there is no Settings page yet
            return {"ok": False, "message": f"{name} refused the API key. Copy it again from {name}'s dashboard."}
        return {"ok": False, "message": srv.explain(ex, "poster")}
    except httpx.TimeoutException:
        return {"ok": False, "message": f"{name} didn't answer in time at {url}." + _docker_hint(url)}
    except httpx.ConnectError:
        return {"ok": False, "message": f"Couldn't reach {name} at {url}. Check the address and that {name} is running." + _docker_hint(url)}
    except (httpx.HTTPError, ValueError) as ex:
        if isinstance(ex, ValueError) or isinstance(ex, httpx.DecodingError):
            return {"ok": False, "message": f"That address answered, but it doesn't look like {name}. Check the address and port."}
        return {"ok": False, "message": f"{name} answered with a problem: " + _scrub(str(ex), key)[:200]}
    tv, mv = info["libraries"]["tv"], info["libraries"]["movies"]
    msg = f"Connected to {name} “{info['name']}”" if info["name"] else f"Connected to {name}"
    msg += f" {info['version']}." if info["version"] else "."
    msg += f" TV libraries: {', '.join(tv) if tv else 'none'}. Movie libraries: {', '.join(mv) if mv else 'none'}."
    return {"ok": True, "message": msg, **info}


PLACEHOLDER = "••••"
CHANGED_URL = "That key is saved for another address. Type the key again to test it at this address."


def saved_secret(value, url: str, url_setting: str, secret_setting: str) -> str:
    """A key typed on a page. The "••••1234" placeholder for a key that's already saved means the saved key, but only for the
    address it was saved with (the same rule as settingsio.URL_SECRET): at any other address it raises ValueError, so the saved
    key is never sent to an address somebody typed in."""
    value = str(value or "").strip()
    if not value.startswith(PLACEHOLDER):
        return value
    cur = settings.load()
    if (url or "").strip().rstrip("/") != str(cur.get(url_setting) or "").strip().rstrip("/"):
        raise ValueError(CHANGED_URL)
    return str(cur.get(secret_setting) or "")


def real_key(kind: str, key: str, url: str = "") -> str:
    """A key typed on a page, for the media server `kind` at `url` (see saved_secret)."""
    k = {"plex": ("PLEX_URL", "PLEX_TOKEN"), "jellyfin": ("JELLYFIN_URL", "JELLYFIN_KEY"), "emby": ("EMBY_URL", "EMBY_KEY")}.get(kind)
    if not k:
        return "" if str(key or "").strip().startswith(PLACEHOLDER) else str(key or "").strip()
    return saved_secret(key, url, *k)


@router.post("/api/mediaserver/test")
def api_mediaserver_test(body: dict = Body(...)):
    """Takes what is typed on the page (nothing is saved). A key shown as "••••1234" means the saved one."""
    kind = str(body.get("kind") or "plex").lower()
    url = str(body.get("url") or "")
    try:
        key = real_key(kind, body.get("key"), url)
    except ValueError as ex:
        return {"ok": False, "message": str(ex)}
    return check(kind, url, key)
