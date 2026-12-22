"""Tests for the media server layer (app/mediaserver.py): Plex, Jellyfin and Emby behind one interface. A stub HTTP server imitates
what was found on real servers (Jellyfin 12.4.0, Emby 4.10.2): the key goes in `Authorization: MediaBrowser Token="<key>"` (Jellyfin
refuses X-Emby-Token and api_key), a poster upload needs an administrator's key and a BASE64 text body (raw bytes give HTTP 500), a bad
key is 401. Needs no network or media server: python3 scripts/test_mediaserver.py"""
import base64, contextlib, io, json, os, sys, tempfile, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="cfms_")
for k in ("PLEX_URL", "PLEX_TOKEN", "MEDIA_SERVER", "JELLYFIN_URL", "JELLYFIN_KEY", "EMBY_URL", "EMBY_KEY"):
    os.environ.pop(k, None)
import httpx
from starlette.testclient import TestClient

fails = []
def check(label, ok, extra=""):
    print(("ok    " if ok else "FAIL  ") + label + (f"  [{extra}]" if extra else ""))
    if not ok: fails.append(label)

KEY, ADMIN, USER = "KEY-abcdef123456", "KEY-abcdef123456", "USERKEY-98765432"
JPEG = b"\xff\xd8\xff\xe0" + b"\x00\x10JFIF" + os.urandom(64)
SERIES_GHOSTS = [{"Id": "g-uk", "Name": "Ghosts", "Type": "Series", "ProviderIds": {"Tmdb": "70", "Tvdb": "7000"}},
                 {"Id": "g-us", "Name": "Ghosts", "Type": "Series", "ProviderIds": {"Tmdb": "71", "Tvdb": "7100"}},
                 {"Id": "g-none", "Name": "Plain", "Type": "Series", "ProviderIds": {}}]
SERIES = [{"Id": "s1", "Name": "Alpha Show", "Type": "Series", "ProviderIds": {"Tmdb": "111", "Tvdb": "222"}},
          {"Id": "s2", "Name": "Beta Show", "Type": "Series", "ProviderIds": {"tmdb": "333", "TVDB": "444"}},
          {"Id": "s3", "Name": "No Ids", "Type": "Series", "ProviderIds": {}}]
SEASONS = {"s1": [{"Id": "s1x0", "Name": "Specials", "IndexNumber": 0, "Type": "Season"}, {"Id": "s1x1", "Name": "Season 1", "IndexNumber": 1, "Type": "Season"}]}
MOVIES = [{"Id": "m1", "Name": "A Movie", "Type": "Movie", "ProviderIds": {"Tmdb": "555"}}]
BOXSETS = [{"Id": "c1", "Name": "The Collection", "Type": "BoxSet"}]


def make_stub(mode):
    """mode: "jellyfin" or "emby"."""
    log = {"requests": [], "uploads": [], "refreshes": []}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def _send(self, code, obj=None):
            body = b"" if obj is None else json.dumps(obj).encode()
            self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(body))); self.end_headers()
            self.wfile.write(body)

        def _auth(self):
            a = self.headers.get("Authorization", "")
            key = a[len('MediaBrowser Token="'):-1] if a.startswith('MediaBrowser Token="') and a.endswith('"') else None
            if mode == "emby" and key is None:  # Emby also takes the other forms; the stub only needs the one CardForge uses
                key = self.headers.get("X-Emby-Token")
            return key

        def _route(self, method):
            u = urlsplit(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}
            n = int(self.headers.get("Content-Length") or 0); body = self.rfile.read(n) if n else b""
            log["requests"].append((method, u.path, q, self.headers.get("Authorization")))
            if u.path == "/System/Info/Public":
                return self._send(200, {"ServerName": "stub", "Version": "x", **({"ProductName": "Jellyfin Server"} if mode == "jellyfin" else {})})
            key = self._auth()
            if key not in (ADMIN, USER):
                return self._send(401)
            if u.path == "/System/Info":
                return self._send(200, {"ServerName": "Stub Server", "Version": "12.4.0" if mode == "jellyfin" else "4.10.2.0"})
            if u.path == "/Auth/Keys":  # administrators only
                return self._send(200, {"Items": []}) if key == ADMIN else self._send(403)
            if u.path == "/Library/VirtualFolders":
                return self._send(200, [{"Name": "TV", "CollectionType": "tvshows"}, {"Name": "Films", "CollectionType": "movies"}, {"Name": "Music", "CollectionType": "music"}])
            if u.path == "/Items" and method == "GET":
                t = q.get("IncludeItemTypes")
                rows = {"Series": SERIES, "Movie": MOVIES, "BoxSet": BOXSETS}.get(t) or (SEASONS.get(q.get("ParentId"), []) if t == "Season" else [])
                return self._send(200, {"Items": rows, "TotalRecordCount": len(rows)})
            if u.path.startswith("/Items/") and u.path.endswith("/Refresh") and method == "POST":
                if mode == "emby" and "None" in (q.get("ImageRefreshMode"), q.get("MetadataRefreshMode")):
                    return self._send(400)
                log["refreshes"].append((u.path.split("/")[2], q)); return self._send(204)
            if u.path.startswith("/Items/") and u.path.endswith("/Images/Primary") and method == "POST":
                if key != ADMIN:
                    return self._send(403)
                try:
                    raw = base64.b64decode(body, validate=True)
                except Exception:
                    return self._send(500)  # raw bytes are not base64 text
                log["uploads"].append((u.path.split("/")[2], raw, self.headers.get("Content-Type"))); return self._send(204)
            return self._send(404)

        def do_GET(self): self._route("GET")
        def do_POST(self): self._route("POST")

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, log, f"http://127.0.0.1:{srv.server_address[1]}"


# make USER a non-admin key: it passes login but may not upload
ADMIN = "KEY-abcdef123456"
from app import mediaserver as ms
from app import settings

jf_srv, jf_log, JF = make_stub("jellyfin")
em_srv, em_log, EM = make_stub("emby")

# ---- test()
jf = ms.Jellyfin("jellyfin", JF + "/", KEY)
r = ms.check("jellyfin", JF + "/", KEY)
check("jellyfin test: name, version, libraries", r["ok"] and r["name"] == "Stub Server" and r["version"] == "12.4.0" and r["libraries"] == {"tv": ["TV"], "movies": ["Films"]}, r["message"])
check("jellyfin test: the message names server, version and libraries", "Stub Server" in r["message"] and "12.4.0" in r["message"] and "TV" in r["message"] and "Films" in r["message"])
check("a trailing / on the address is stripped (no // in the request)", all(not q[1].startswith("//") for q in jf_log["requests"]))
check("the key is sent as Authorization: MediaBrowser Token=\"<key>\"", any(q[3] == f'MediaBrowser Token="{KEY}"' for q in jf_log["requests"] if q[1] == "/System/Info"))
check("the public info is asked for without a key", any(q[1] == "/System/Info/Public" and q[3] is None for q in jf_log["requests"]))
r = ms.check("emby", EM, KEY)
check("emby test: name, version, libraries", r["ok"] and r["version"] == "4.10.2.0" and r["libraries"]["tv"] == ["TV"], r["message"])
r = ms.check("emby", EM, USER)
check("Emby: a key that isn't an administrator's fails the test, with the menu path", not r["ok"] and "administrator" in r["message"] and "Advanced → Api Keys" in r["message"], r["message"])
r = ms.check("jellyfin", JF, "wrong-key-0000")
check("bad key: plain words, no key in them", not r["ok"] and "refused the API key" in r["message"] and "wrong-key-0000" not in r["message"], r["message"])
r = ms.check("emby", JF, KEY)
check("wrong kind (Jellyfin address, Emby chosen)", not r["ok"] and "Jellyfin" in r["message"] and "not the kind" in r["message"], r["message"])
r = ms.check("jellyfin", EM, KEY)
check("wrong kind (Emby address, Jellyfin chosen)", not r["ok"] and "Emby" in r["message"] and "not the kind" in r["message"], r["message"])
r = ms.check("jellyfin", "http://localhost:9", KEY)
check("cannot reach, localhost: says to use the server's network address inside Docker", not r["ok"] and "Couldn't reach Jellyfin" in r["message"] and "Inside Docker" in r["message"], r["message"])
r = ms.check("emby", "http://127.0.0.1:9", KEY)
check("cannot reach, 127.0.0.1: same hint", not r["ok"] and "Inside Docker" in r["message"], r["message"])
r = ms.check("jellyfin", "http://192.0.2.1:8096", "")
check("no key: asks for it", not r["ok"] and "API key" in r["message"], r["message"])
r = ms.check("jellyfin", "not-an-address", KEY)
check("an address without http:// is explained", not r["ok"] and "http://" in r["message"], r["message"])
r = ms.check("jellyfin", f"http://127.0.0.1:{jf_srv.server_address[1]}/nothing-here", KEY)
check("a path that isn't a server answers 'not found' in words", not r["ok"] and "isn't Jellyfin" in r["message"], r["message"])
check("a timeout is worded", "didn't answer in time" in jf.explain(httpx.ReadTimeout("x"), "poster") and "skipped" in jf.explain(httpx.ReadTimeout("x"), "refresh"))
check("an error that holds the key has it taken out", KEY not in jf.explain(RuntimeError(f"boom {KEY} api_key={KEY}"), "poster"), jf.explain(RuntimeError(f"boom {KEY}"), "poster"))

# ---- find
for name, srv_ in (("jellyfin", ms.Jellyfin("jellyfin", JF, KEY)), ("emby", ms.Jellyfin("emby", EM, KEY))):
    f = lambda **kw: srv_.find_show({"tmdb": None, "tvdb": None, "title": "", **kw})
    check(f"{name}: find show by TMDB id", (f(tmdb=111) or {}).get("Id") == "s1")
    check(f"{name}: find show by TVDB id", (f(tvdb=222) or {}).get("Id") == "s1")
    check(f"{name}: ProviderIds are matched whatever the case of the key (tmdb / TVDB)", (f(tmdb=333) or {}).get("Id") == "s2" and (f(tvdb=444) or {}).get("Id") == "s2")
    check(f"{name}: falls back to the exact title (any case)", (f(tmdb=999, title="no ids") or {}).get("Id") == "s3")
    check(f"{name}: a similar title is not a match", f(title="Alpha") is None)
    check(f"{name}: a name typed in the show settings beats the ids", (f(tmdb=111, title="Beta Show", title_set=True) or {}).get("Id") == "s2")
    check(f"{name}: nothing found is None", f(tmdb=1, tvdb=2, title="Zed") is None)
    show = f(tmdb=111)
    check(f"{name}: find season 1 and Specials (0)", srv_.find_season(show, 1)["Id"] == "s1x1" and srv_.find_season(show, 0)["Id"] == "s1x0")
    try:
        srv_.find_season(show, 7); ok = False
    except ms.ItemNotFound:
        ok = True
    check(f"{name}: a season the server lacks raises ItemNotFound", ok)
    check(f"{name}: find movie by TMDB id", (srv_.find_movie(555) or {}).get("Id") == "m1" and srv_.find_movie(1) is None)
    check(f"{name}: find collection by name", (srv_.find_collection("the collection") or {}).get("Id") == "c1" and srv_.find_collection("x") is None)

# ---- find_show: US and UK "Ghosts" (same name, different ids)
class _G(ms.Jellyfin):
    def _items(self, **p): return SERIES_GHOSTS
g = _G("jellyfin", JF, KEY)
fg = lambda **kw: (g.find_show({"tmdb": None, "tvdb": None, "title": "Ghosts", **kw}) or {}).get("Id")
check("two shows with one name: the TVDB id picks the right one", fg(tvdb=7100) == "g-us" and fg(tvdb=7000) == "g-uk")
check("TVDB is tried before TMDB (when they disagree, TVDB wins)", fg(tvdb=7100, tmdb=70) == "g-us")
check("TMDB id picks it when there is no TVDB id", fg(tmdb=70) == "g-uk")
check("the name alone never picks a show the ids say is another one", fg(tvdb=9999) is None and fg(tmdb=1, tvdb=2) is None)
check("a same-named show with no ids is still found by name", (g.find_show({"tmdb": 5, "tvdb": 6, "title": "Plain"}) or {}).get("Id") == "g-none" and fg() in ("g-uk", "g-us"))
check("a name typed in the show settings still wins", fg(tvdb=7100, title_set=True) in ("g-uk", "g-us"))

# ---- MEDIA_SERVER is lowercased where it is loaded
os.environ["MEDIA_SERVER"] = " Jellyfin "
settings.save({})
check("an environment value like Jellyfin works (lowercased on load)", settings.load()["MEDIA_SERVER"] == "jellyfin" and ms.kind_of() == "jellyfin")
_plan = __import__("app.settingsio", fromlist=["x"]).plan({"cardforge_settings": 1, "kind": "full", "settings": {"MEDIA_SERVER": "Emby"}})
check("import accepts a capitalised server name and saves it lowercase", not _plan["errors"] and _plan["writes"]["MEDIA_SERVER"] == "emby", str(_plan["errors"]))
del os.environ["MEDIA_SERVER"]; settings.save({})

# ---- refresh: the request that was found to work on both servers; Emby refuses "None"
for name, srv_, lg in (("jellyfin", ms.Jellyfin("jellyfin", JF, KEY), jf_log), ("emby", ms.Jellyfin("emby", EM, KEY), em_log)):
    lg["refreshes"].clear()
    srv_.refresh_season({"Id": "s1x1"})
    got = lg["refreshes"]
    q = got[0][1] if got else {}
    check(f"{name}: refresh asks for the season (one request)", len(got) == 1 and got[0][0] == "s1x1")
    check(f"{name}: refresh never replaces images (a poster sent through the API is kept)", q.get("ReplaceAllImages") == "false" and q.get("ReplaceAllMetadata") == "false", str(q))
    check(f"{name}: refresh uses modes both servers accept", "None" not in (q.get("ImageRefreshMode"), q.get("MetadataRefreshMode")) and q.get("ImageRefreshMode") and q.get("MetadataRefreshMode"), str(q))

# ---- upload
for name, srv_, lg in (("jellyfin", ms.Jellyfin("jellyfin", JF, KEY), jf_log), ("emby", ms.Jellyfin("emby", EM, KEY), em_log)):
    lg["uploads"].clear()
    srv_.upload_poster({"Id": "s1"}, JPEG)
    up = lg["uploads"]
    check(f"{name}: poster sent as base64 text, decodes to the same JPEG, image/jpeg", len(up) == 1 and up[0][1] == JPEG and up[0][2] == "image/jpeg")
    srv_.upload_poster({"Id": "s1"}, b"\x89PNG\r\n\x1a\n" + b"1234")
    check(f"{name}: a PNG is sent as image/png", lg["uploads"][-1][2] == "image/png")
    bad = ms.Jellyfin(name, JF if name == "jellyfin" else EM, "wrong")
    try:
        bad.upload_poster({"Id": "s1"}, JPEG); msg = ""
    except Exception as ex:
        msg = bad.explain(ex, "poster", {"title": "T", "label": "Season 1"})
    check(f"{name}: a bad key on upload is worded", "refused the API key" in msg and "wrong" not in msg.replace("refused", ""), msg)
    # a key that logs in but is not an administrator's: HTTP 403
    user = ms.Jellyfin(name, JF if name == "jellyfin" else EM, USER)
    try:
        user.upload_poster({"Id": "s1"}, JPEG); msg = ""
    except Exception as ex:
        msg = user.explain(ex, "poster")
    check(f"{name}: a key that isn't an administrator's: 'use an administrator's API key'", "administrator" in msg and USER not in msg, msg)
    try:
        srv_.find_season({"Id": "nobody"}, 1)
    except ms.ItemNotFound as ex:
        m = srv_.explain(ex, "poster", {"title": "Alpha Show", "label": "Season 1"})
        check(f"{name}: a missing season is worded", m == f"{srv_.name} has no Season 1 for “Alpha Show”.", m)

check("Emby HTTP 500 on a poster: says it may not be allowed to change files", "not be allowed to change files" in ms.Jellyfin("emby", EM, KEY).explain(ms.ServerError(500), "poster") and "not be allowed" not in ms.Jellyfin("jellyfin", JF, KEY).explain(ms.ServerError(500), "poster"))

# ---- the raw-bytes behaviour the stub imitates (what makes base64 necessary)
r = httpx.post(JF + "/Items/s1/Images/Primary", content=JPEG, headers={"Authorization": f'MediaBrowser Token="{KEY}"', "Content-Type": "image/jpeg"})
check("stub: raw bytes would be HTTP 500 (so the adapter must send base64)", r.status_code == 500)
r = httpx.get(JF + "/System/Info", headers={"X-Emby-Token": KEY})
check("stub: Jellyfin refuses X-Emby-Token (so the adapter must use Authorization)", r.status_code == 401)

# ---- Settings: the default is Plex, keys are secrets
settings.save({})
v = settings.load()
check("MEDIA_SERVER defaults to plex", v["MEDIA_SERVER"] == "plex" and ms.kind_of(v) == "plex" and ms.server_name(v) == "Plex")
check("with nothing set, no server is active", ms.active(v) is None)
check("an install that only has Plex settings is unchanged: Plex is active", isinstance(ms.active({"PLEX_URL": "http://p:32400", "PLEX_TOKEN": "tok"}), ms.Plex))
check("Jellyfin chosen but not filled in: not active, even with Plex filled in", ms.active({"MEDIA_SERVER": "jellyfin", "PLEX_URL": "http://p", "PLEX_TOKEN": "t"}) is None)
a = ms.active({"MEDIA_SERVER": "emby", "EMBY_URL": EM, "EMBY_KEY": KEY})
check("Emby chosen and filled in: the Emby adapter", isinstance(a, ms.Jellyfin) and a.kind == "emby" and a.name == "Emby")
check("a made-up MEDIA_SERVER falls back to Plex", ms.kind_of({"MEDIA_SERVER": "kodi"}) == "plex")

from app import main, settingsio, settingsroutes
with contextlib.redirect_stdout(io.StringIO()):
    c = TestClient(main.app, headers={"X-CardForge": "1"}); c.__enter__()
settings.save({"SETUP_DONE": "1", "MEDIA_SERVER": "jellyfin", "JELLYFIN_URL": JF, "JELLYFIN_KEY": KEY, "EMBY_KEY": "EMBYSECRET-abcd1234"})
vals = c.get("/api/settings").json()["values"]
check("the settings answer masks the Jellyfin and Emby keys", vals["JELLYFIN_KEY"] == "••••" + KEY[-4:] and KEY not in json.dumps(vals) and "EMBYSECRET" not in json.dumps(vals), vals["JELLYFIN_KEY"])
check("the server name is in the settings answer", c.get("/api/settings").json()["media_server"] == "Jellyfin")
red = json.dumps(settingsio.export("redacted")); full = json.dumps(settingsio.export("full"))
check("redacted export hides the keys and keeps the server choice", KEY not in red and "EMBYSECRET" not in red and '"MEDIA_SERVER": "jellyfin"' in red)
check("full export keeps the keys, as PLEX_TOKEN is", KEY in full and "EMBYSECRET" in full)
check("every new key is classed for export and import", all(k in settingsio.CLASS for k in ("MEDIA_SERVER", "JELLYFIN_URL", "JELLYFIN_KEY", "EMBY_URL", "EMBY_KEY")) and {"JELLYFIN_KEY", "EMBY_KEY"} <= set(settingsio.SECRETS))
bad = settingsio.plan({"cardforge_settings": 1, "kind": "full", "settings": {"MEDIA_SERVER": "kodi"}})
check("import refuses an unknown server type", any("Media server" in e for e in bad["errors"]), str(bad["errors"]))
r = c.post("/api/mediaserver/test", json={"kind": "jellyfin", "url": JF, "key": "••••" + KEY[-4:]}).json()
check("the Test endpoint takes the saved key when the box shows ••••1234", r["ok"] and r["version"] == "12.4.0", r.get("message"))
r = c.post("/api/mediaserver/test", json={"kind": "jellyfin", "url": JF, "key": "nope-nope"}).json()
check("the Test endpoint says a bad key in words", not r["ok"] and "refused" in r["message"])

# ---- plex_refresh and the poster upload go to the chosen server
def show_ref(sid):
    return {"tmdb": 111, "tvdb": None, "title": "Alpha Show", "title_set": False}
main.media_show_ref = show_ref
jf_log["refreshes"].clear()
msg = main.plex_refresh(1, 1, ["S01E01"])
check("refresh goes to Jellyfin when chosen", msg == "Jellyfin refreshed season 1." and jf_log["refreshes"][-1][0] == "s1x1", msg)
msg = main.plex_refresh(1, 0, [])
check("refresh of Specials (season 0) finds the Specials season", msg == "Jellyfin refreshed Specials." and jf_log["refreshes"][-1][0] == "s1x0", msg)
msg = main.plex_refresh(1, 9, [])
check("a missing season is a warning in words, not a crash", msg.startswith("Jellyfin refresh skipped: Jellyfin has no season 9"), msg)
main.media_show_ref = lambda sid: {"tmdb": 1, "tvdb": 2, "title": "Nothing Here", "title_set": True}
msg = main.plex_refresh(1, 1, [])
check("no such show: the same wording as Plex, with the server's name", msg == "Jellyfin: no show called 'Nothing Here' (set the Jellyfin title in the show settings).", msg)
settings.save({"JELLYFIN_KEY": "wrongwrongwrong"})
msg = main.plex_refresh(1, 1, [])
check("a bad key on refresh: in words, key not shown", ("rejected" in msg or "refused the API key" in msg) and "wrongwrongwrong" not in msg, msg)
settings.save({"JELLYFIN_KEY": KEY, "JELLYFIN_URL": ""})
msg = main.plex_refresh(1, 1, [])
check("Jellyfin not filled in: 'not set up', skipped", msg == "Jellyfin not set up (Settings) - refresh skipped.", msg)
logrows = main.activitylog.read("plex", "", 20)
check("refresh results are logged under the same 'plex' category", any("Jellyfin refresh requested" in r["text"] for r in logrows))
check("the log tab is named for the server in use", ("plex", "Jellyfin") == tuple(x[:2] for x in settingsroutes.log_cats() if x[0] == "plex")[0])

# poster upload route
main.media_show_ref = show_ref
from app import posters
settings.save({"JELLYFIN_URL": JF})
posters._render_full = lambda key: (JPEG, None)
posters.subject = lambda key: {"kind": "season", "sid": 1, "season": 1, "title": "Alpha Show", "label": "Season 1"}
posters.store = lambda *a, **k: None
jf_log["uploads"].clear()
r = c.post("/api/poster/season-1-1/plex")
check("the poster route uploads to Jellyfin and says so", r.status_code == 200 and r.json()["plex"] == "Sent to Jellyfin: Alpha Show · Season 1" and jf_log["uploads"][-1][:2] == ("s1x1", JPEG), r.text)
posters.subject = lambda key: {"kind": "show", "sid": 1, "title": "Alpha Show", "label": ""}
r = c.post("/api/poster/show-1/plex")
check("a show poster goes to the show", r.status_code == 200 and jf_log["uploads"][-1][0] == "s1")
# Emby deletes the item's local image file when a poster is sent: the saved files must be put back (Emby only)
folder = tempfile.mkdtemp(prefix="cfshow_"); os.makedirs(folder + "/Season 01")
def mk(rel, data=b"MINE"): open(folder + "/" + rel, "wb").write(data)
mk("poster.jpg", b"MY-POSTER"); mk("folder.jpg", b"MY-FOLDER"); mk("Season 01/poster.jpg", b"MY-SEASON"); mk("Season 01/Ep 1.jpg", b"EPISODE-CARD")
calls = []
posters.tv_beside_target = lambda sub: calls.append(1) or {"path": folder + "/poster.jpg", "exists": True}
_orig_upload = ms.Jellyfin.upload_poster
def _deleting_upload(self, item, data):
    _orig_upload(self, item, data)
    for rel in ("poster.jpg", "folder.jpg", "Season 01/Ep 1.jpg"):
        if os.path.exists(folder + "/" + rel): os.remove(folder + "/" + rel)
    mk("Season 01/poster.jpg", b"SOMEONE-ELSE-JUST-WROTE-THIS")  # a file that appeared meanwhile must never be overwritten
ms.Jellyfin.upload_poster = _deleting_upload
posters.subject = lambda key: {"kind": "show", "sid": 1, "title": "Alpha Show", "label": ""}
settings.save({"MEDIA_SERVER": "jellyfin", "JELLYFIN_URL": JF, "JELLYFIN_KEY": KEY})
calls.clear(); r = c.post("/api/poster/show-1/plex")
check("Jellyfin: the guard does nothing (no folder lookup, no file read)", r.status_code == 200 and not calls and not os.path.exists(folder + "/poster.jpg"), r.text)
mk("poster.jpg", b"MY-POSTER"); mk("folder.jpg", b"MY-FOLDER"); mk("Season 01/poster.jpg", b"MY-SEASON"); mk("Season 01/Ep 1.jpg", b"EPISODE-CARD")
settings.save({"MEDIA_SERVER": "emby", "EMBY_URL": EM, "EMBY_KEY": KEY})
calls.clear(); r = c.post("/api/poster/show-1/plex")
rd = lambda rel: open(folder + "/" + rel, "rb").read() if os.path.exists(folder + "/" + rel) else None
check("Emby: every artwork file it removed is put back, unchanged (poster.jpg and folder.jpg)", r.status_code == 200 and rd("poster.jpg") == b"MY-POSTER" and rd("folder.jpg") == b"MY-FOLDER", r.text)
check("Emby: a file that was written meanwhile is never overwritten", rd("Season 01/poster.jpg") == b"SOMEONE-ELSE-JUST-WROTE-THIS")
check("Emby: an episode card is not artwork, so it isn't touched", rd("Season 01/Ep 1.jpg") is None)
check("Emby: a good restore says nothing is wrong", r.json().get("warnings") == [], str(r.json()))
check("Emby: the restore is in the activity log", any("put it back" in x["text"] for x in main.activitylog.read("plex", "", 20)))
mk("poster.jpg", b"MY-POSTER"); mk("folder.jpg", b"MY-FOLDER")
_orig_save = posters.render.save_bytes
def _failing_save(data, path): raise PermissionError("read-only")
posters.render.save_bytes = _failing_save
r = c.post("/api/poster/show-1/plex")
posters.render.save_bytes = _orig_save
check("Emby: a restore that fails is reported in the answer, not hidden", r.status_code == 200 and any("Couldn't put back poster.jpg" in w for w in r.json()["warnings"]), str(r.json()))
check("Emby: a failed restore is a warning in the activity log", any(x["level"] == "warn" and "couldn't put it back" in x["text"] for x in main.activitylog.read("plex", "", 20)))
def _boom(sub): raise RuntimeError("Sonarr down")
posters.tv_beside_target = _boom
r = c.post("/api/poster/show-1/plex")
check("Emby: if the folder can't be looked up, the answer says so", r.status_code == 200 and any("CardForge couldn't look up" in w for w in r.json()["warnings"]), str(r.json()))
ms.Jellyfin.upload_poster = _orig_upload
settings.save({"MEDIA_SERVER": "jellyfin", "JELLYFIN_URL": JF, "JELLYFIN_KEY": KEY, "EMBY_URL": "", "EMBY_KEY": ""})
posters.subject = lambda key: {"kind": "movie", "tmdb": 555, "title": "A Movie", "label": ""}
r = c.post("/api/poster/movie-555/plex")
check("a movie poster goes to the movie matched by TMDB id", r.status_code == 200 and jf_log["uploads"][-1][0] == "m1")
posters.subject = lambda key: {"kind": "collection", "tmdb": 1, "title": "The Collection", "label": ""}
r = c.post("/api/poster/collection-1/plex")
check("a collection poster goes to the collection by name", r.status_code == 200 and jf_log["uploads"][-1][0] == "c1")
posters.subject = lambda key: {"kind": "movie", "tmdb": 1, "title": "Not There", "label": ""}
r = c.post("/api/poster/movie-1/plex")
check("a movie the server lacks is a 404 in words", r.status_code == 404 and "Jellyfin has no movie matched to TMDB 1" in r.text, r.text)
settings.save({"JELLYFIN_KEY": "wrongwrongwrong"})
r = c.post("/api/poster/movie-555/plex")
check("a bad key on upload is a 502-style answer in words, key not shown", r.status_code == main.UPSTREAM and "refused the API key" in r.text and "wrongwrongwrong" not in r.text, r.text)
settings.save({"MEDIA_SERVER": "jellyfin", "JELLYFIN_URL": "", "JELLYFIN_KEY": ""})
r = c.post("/api/poster/movie-555/plex")
check("not set up: 400 with the server's name", r.status_code == 400 and "Jellyfin isn't set up" in r.text, r.text)

# ---- Plex keeps its code and its words (a fake PlexServer stands in for plexapi's)
class FakeSeason:
    refreshed = 0
    def refresh(self): FakeSeason.refreshed += 1
class FakeShow:
    title = "Alpha Show"
    def season(self, season): return FakeSeason()
class FakeSection:
    type = "show"
    def search(self, title, libtype): return [FakeShow()]
class FakePlex:
    class library:
        @staticmethod
        def sections(): return [FakeSection()]
settings.save({"MEDIA_SERVER": "plex", "PLEX_URL": "http://plex.invalid:32400", "PLEX_TOKEN": "PLEXTOKEN-0001"})
ms.Plex._server = lambda self: FakePlex()
main.media_show_ref = show_ref
msg = main.plex_refresh(1, 1, [])
check("Plex (unchanged setup): refresh wording is the same", msg == "Plex refreshed season 1." and FakeSeason.refreshed == 1, msg)
main.media_show_ref = lambda sid: {"tmdb": 1, "tvdb": 2, "title": "Zed", "title_set": False}
check("Plex: no such show wording is the same", main.plex_refresh(1, 1, []) == "Plex: no show called 'Zed' (set the Plex title in the show settings).")
p = ms.Plex("http://plex.invalid:32400", "PLEXTOKEN-0001")
check("Plex refresh errors: timeout, refused, 401, other", "(timed out)" in p.explain(Exception("Read timed out"), "refresh") and "Plex refused the connection at http://plex.invalid:32400." == p.explain(Exception("Connection refused"), "refresh").split("skipped: ")[1]
      and p.explain(Exception("401 unauthorized"), "refresh") == "Plex refresh skipped: Plex rejected the token (check it in Settings)."
      and p.explain(Exception("boom X-Plex-Token=SECRET"), "refresh") == "Plex refresh failed: boom X-Plex-Token=…")
import requests
from plexapi.exceptions import NotFound, Unauthorized
check("Plex poster errors: not found, unauthorized, timeout, unreachable, other",
      p.explain(NotFound("x"), "poster", {"title": "T", "label": "Specials"}) == "Plex has no Specials for “T”."
      and p.explain(Unauthorized("x"), "poster") == "Plex refused the token. Check it in Settings → Connections."
      and p.explain(requests.exceptions.Timeout(), "poster") == "Plex didn't answer in time at http://plex.invalid:32400. Is it running?"
      and p.explain(requests.exceptions.ConnectionError(), "poster").startswith("Couldn't reach Plex at http://plex.invalid:32400. Is it running")
      and p.explain(Exception("bad X-Plex-Token=SECRET"), "poster") == "Plex: bad X-Plex-Token=…")
sent = []
class FakeItem:
    def uploadPoster(self, filepath): sent.append(open(filepath, "rb").read())
p.upload_poster(FakeItem(), JPEG)
check("Plex poster upload hands plexapi a file with the same bytes", sent == [JPEG])

# --- choose the new card in Plex (PLEX_PICK_CARD): only a local picture is chosen; nothing is sent
class FakePoster:
    def __init__(self, provider, selected=False): self.provider, self.selected, self.did = provider, selected, False
    def select(self): self.did = True
class FakeEp:
    def __init__(self, posters): self._p = posters
    def posters(self): return self._p
class FakePickSeason:
    def __init__(self, eps): self.eps = eps
    def episode(self, episode): return self.eps[episode]
mine, plexpic, chosen = FakePoster("local"), FakePoster(None, True), FakePoster("local", True)
two = [FakePoster("local"), FakePoster("local")]
season = FakePickSeason({1: FakeEp([plexpic, mine]), 2: FakeEp([chosen]), 3: FakeEp([plexpic]), 4: FakeEp(two)})
res = p.pick_local_cards(season, [1, 2, 3, 4, 9], wait=0)
check("Plex pick: chooses only the local picture, leaves chosen/none/two alone, says why", mine.did and not plexpic.did and not chosen.did and not any(x.did for x in two)
      and res[0] == "episode 1: chosen" and res[1] == "episode 2: already chosen" and res[2] == "episode 3: Plex lists no local picture"
      and "2 local pictures" in res[3] and res[4].startswith("episode 9:"), str(res))
import re as _re
class FakeSrvPick:
    def find_show(self, ref): return object()
    def find_season(self, show, n): return season
    def refresh_season(self, se): pass
    def pick_local_cards(self, se, nums, wait=20.0): return [f"episode {n}: seen" for n in nums]
main.mediaserver.active = lambda: FakeSrvPick()
for state, want in (("off", False), ("", True), ("on", True)):
    main.settings.load = (lambda st: (lambda: {"PLEX_PICK_CARD": st}))(state)
    m1 = main._media_refresh(1, 1, ["S01E02", "S01E03-E04"])
    check(f"Plex pick: setting '{state or 'empty (default)'}' {'adds' if want else 'adds nothing'} to the refresh line", ("Choosing the new card: episode 2: seen; episode 3: seen." in m1) == want, m1)
check("Plex popup text is short: chosen counted, already chosen left out, others counted as not found, failures untouched",
      main._short_refresh("Plex refresh requested for season 1. Choosing the new card: episode 1: chosen; episode 2: already chosen; episode 3: chosen.") == "Plex refreshed season 1. 2 new cards selected."
      and main._short_refresh("Plex refresh requested for Specials. Choosing the new card: episode 1: chosen; episode 2: Plex lists no local picture.") == "Plex refreshed Specials. 1 new card selected, 1 not found."
      and main._short_refresh("Plex refresh requested for season 4. Choosing the new card: episode 1: already chosen.") == "Plex refreshed season 4."
      and main._short_refresh("Plex refresh skipped: Plex has no Specials for this show yet.") == "Plex refresh skipped: Plex has no Specials for this show yet.")
main.settings.load = lambda: {}
check("Plex pick: a whole-season refresh (no codes) never chooses", "Choosing" not in main._media_refresh(1, 1, []))

jf_srv.shutdown(); em_srv.shutdown()
print()
print("ALL OK" if not fails else f"{len(fails)} FAILED: " + "; ".join(fails))
sys.exit(1 if fails else 0)
