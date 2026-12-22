"""Tests for first-run setup (app/setup.py): the guard, updates never re-running setup, damaged settings, and the connection
checks. Needs no network or Sonarr: python3 scripts/test_setup.py"""
import json, time, os, shutil, sys, tempfile, io, contextlib
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
os.environ["SETUP_CODE"] = "ABC123"
for k in ("SONARR_URL", "SONARR_API_KEY"):
    os.environ.pop(k, None)
from starlette.testclient import TestClient

fails = []
def check(label, ok, extra=""):
    print(("ok    " if ok else "FAIL  ") + label + (f"  [{extra}]" if extra else ""))
    if not ok: fails.append(label)

def fresh_env(tag):
    d = tempfile.mkdtemp(prefix="cfsetup_" + tag + "_")
    os.environ["DATA_DIR"] = d
    return d

def boot():
    """a (re)start of the app on the current DATA_DIR; returns (client, log)"""
    for m in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
        del sys.modules[m]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        from app import main
        c = TestClient(main.app, headers={"X-CardForge": "1"}); c.__enter__()
    return c, buf.getvalue(), main

H = {"X-Setup-Code": "ABC123"}

# 1. a fresh install is in setup, guarded by the code
d = fresh_env("fresh"); tv = d + "/tv"; os.makedirs(tv)
c, log, main = boot()
st = c.get("/api/setup/status").json()
check("fresh install: setup is open", st["complete"] is False and st["needs_code"] is True)
check("fresh install: the code is printed in the log", "setup code: ABC123" in log, log.strip().splitlines()[1] if log else "")
check("guard refuses /api/settings without the code", c.get("/api/settings").status_code == 403)
check("guard refuses with a wrong code", c.get("/api/settings", headers={"X-Setup-Code": "NOPE"}).status_code == 403)
check("the right code is accepted", c.get("/api/settings", headers=H).status_code == 200)
check("health works without the code", c.get("/api/health").status_code == 200)
check("the page itself is served without the code", c.get("/").status_code == 200)
check("verify: wrong code -> 403", c.post("/api/setup/verify", json={"code": "x"}).status_code == 403)
check("verify: right code -> 200", c.post("/api/setup/verify", json={"code": "ABC123"}).status_code == 200)
check("finalize with nothing set up is refused", c.post("/api/setup/finalize", headers=H).status_code == 400)
# 2. do the setup by the same calls the settings tabs use, then finish
check("save Sonarr", c.put("/api/settings", headers=H, json={"SONARR_URL": "http://x:8989", "SONARR_API_KEY": "abcdef123456", "TMDB_KEY": "k"}).status_code == 200)
r = c.put("/api/locations", headers=H, json={"tv": tv, "backup": "", "mediux": "", "film": "", "movies": ""}); check("save the TV Shows folder", r.status_code == 200, r.text[:100])
import app.main as _m
_m.scan_all = lambda by: []  # no real Sonarr here
r = c.post("/api/setup/finalize", headers=H); check("finalize succeeds", r.status_code == 200, r.text[:100])
check("setup is complete, no code needed now", c.get("/api/settings").status_code == 200 and c.get("/api/setup/status").json()["complete"])
scans = []; _m.scan_all = lambda by: scans.append(by) or []
r = c.post("/api/setup/finalize", headers=H); check("finalize after setup is done does nothing (no new scan)", r.status_code == 200 and r.json() == {"ok": True} and not (time.sleep(0.3) or scans), str(scans))
c.__exit__(None, None, None)

# 3. an UPDATE: restart on the same data: no setup, no code, settings kept
c, log, main = boot()
st = c.get("/api/setup/status").json()
check("after an update: setup is NOT offered again", st["complete"] is True and "setup code" not in log, log.strip()[:80])
v = c.get("/api/settings").json()["values"]
check("after an update: settings are kept", v["SONARR_URL"] == "http://x:8989" and v["TMDB_KEY"].endswith("k") or v["TMDB_KEY"] != "", str(v["SONARR_URL"]))
c.__exit__(None, None, None)

# 4. a newer version that knows more settings: still no setup (simulate by removing the done mark but keeping Sonarr)
sj = json.load(open(d + "/settings.json")); sj.pop("SETUP_DONE"); json.dump(sj, open(d + "/settings.json", "w"))
c, log, main = boot()
check("done mark missing but Sonarr set: still no setup", c.get("/api/setup/status").json()["complete"] is True)
c.__exit__(None, None, None)

# 5. existing user data without Sonarr in settings (e.g. env-configured elsewhere): no setup
d2 = fresh_env("data"); os.makedirs(d2 + "/shows"); open(d2 + "/shows/1.json", "w").write("{}")
c, log, main = boot(); check("shows already in the data folder: no setup", c.get("/api/setup/status").json()["complete"] is True); c.__exit__(None, None, None)

# 6. environment-configured install (docker env vars)
d3 = fresh_env("env"); os.environ["SONARR_URL"] = "http://s:8989"; os.environ["SONARR_API_KEY"] = "k"
c, log, main = boot(); check("Sonarr set by environment: no setup", c.get("/api/setup/status").json()["complete"] is True); c.__exit__(None, None, None)
os.environ.pop("SONARR_URL"); os.environ.pop("SONARR_API_KEY")

# 7. damaged settings: the last good copy is used; with no copy setup is not offered and nothing is overwritten
d4 = fresh_env("dmg"); os.makedirs(d4 + "/tv")
c, log, main = boot()
c.put("/api/settings", headers=H, json={"TMDB_KEY": "first-key-1111"}); c.put("/api/settings", headers=H, json={"SONARR_URL": "http://a:1", "SONARR_API_KEY": "kkkkkkkk"})
c.post("/api/setup/finalize", headers=H); c.__exit__(None, None, None)
bak = os.path.exists(d4 + "/settings.json.bak"); check("saving keeps settings.json.bak", bak)
open(d4 + "/settings.json", "w").write("{ broken")
c, log, main = boot()
v = c.get("/api/settings").json()["values"]
check("damaged settings.json: the last good copy is used", v["SONARR_URL"] == "http://a:1", v["SONARR_URL"])
st = c.get("/api/setup/status").json(); check("...and it says so", "last good copy" in st["settings_problem"], st["settings_problem"][:60])
c.put("/api/settings", json={"TMDB_KEY": "second-key-2222"})
check("the damaged file is kept, not overwritten", any(n.startswith("settings.json.damaged-") for n in os.listdir(d4)))
c.__exit__(None, None, None)
os.remove(d4 + "/settings.json"); os.remove(d4 + "/settings.json.bak"); [os.remove(d4 + "/" + n) for n in os.listdir(d4) if n.startswith("settings.json.damaged")]
open(d4 + "/settings.json", "w").write("{ broken")
c, log, main = boot()
st = c.get("/api/setup/status").json()
check("damaged, no copy: setup is not offered (nothing gets overwritten)", st["complete"] is True and "WARNING" in log)
c.__exit__(None, None, None)

# 8. the connection checks, against small fake servers
import json as _json, threading, http.server
class Fake(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, obj):
        b = _json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.path.startswith("/api/v3/system/status"):
            return self._send(200, {"version": "4.0.1"}) if self.headers.get("X-Api-Key") == "goodkey" else self._send(401, {})
        if self.path.startswith("/api/v3/rootfolder"):
            return self._send(200, [{"path": "D:\\TV Shows"}])
        if self.path.startswith("/library/sections"):
            return self._send(200, {"MediaContainer": {"Directory": [{"type": "show", "title": "TV"}, {"type": "movie", "title": "Films"}]}}) if self.headers.get("X-Plex-Token") == "plextok" else self._send(401, {})
        if self.path.startswith("/System/Info/Public"):
            return self._send(200, {"ServerName": "x", "Version": "12.4.0", "ProductName": "Jellyfin Server"})
        if self.path.startswith("/System/Info"):
            return self._send(200, {"ServerName": "Fake Jelly", "Version": "12.4.0"}) if self.headers.get("Authorization") == 'MediaBrowser Token="jfkey-1234"' else self._send(401, {})
        if self.path.startswith("/Library/VirtualFolders"):
            return self._send(200, [{"Name": "TV Shows", "CollectionType": "tvshows"}, {"Name": "Movies", "CollectionType": "movies"}])
        self._send(200, {"hello": "world"})
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake); threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_address[1]}"
d5 = fresh_env("conn"); c, log, main = boot()
T = lambda svc, body: c.post(f"/api/setup/test/{svc}", headers=H, json=body).json()
r = T("sonarr", {"url": base, "key": "goodkey"}); check("Sonarr test: good key connects", r["ok"] and r["version"] == "4.0.1", r["message"]); check("Sonarr test: its root folders are returned", r["root_folders"] == ["D:\\TV Shows"])
r = T("sonarr", {"url": base, "key": "wrong"}); check("Sonarr test: a wrong key is explained", not r["ok"] and "refused the API key" in r["message"], r["message"])
r = T("sonarr", {"url": base + "/", "key": ""}); check("Sonarr test: no key is explained", not r["ok"] and "API key" in r["message"])
r = T("sonarr", {"url": "not a url", "key": "k"}); check("Sonarr test: a bad address is explained", not r["ok"] and "http://" in r["message"], r["message"])
r = T("sonarr", {"url": "http://127.0.0.1:9", "key": "k"}); check("Sonarr test: nothing there is explained", not r["ok"] and "Couldn't reach" in r["message"], r["message"][:60])
r = T("radarr", {"url": base, "key": "wrong"}); check("Radarr test: wrong key names Radarr", "Radarr refused" in r["message"], r["message"][:40])
r = T("plex", {"url": base, "token": "plextok"}); check("Plex test: connects and lists TV libraries", r["ok"] and r["tv_libraries"] == ["TV"], r["message"])
r = T("plex", {"url": base, "token": "bad"}); check("Plex test: a wrong token is explained", not r["ok"] and "refused the token" in r["message"])
r = T("media", {"kind": "jellyfin", "url": base, "key": "jfkey-1234"})
check("Media server test: Jellyfin connects, with name, version and library names", r["ok"] and r["name"] == "Fake Jelly" and r["version"] == "12.4.0" and r["libraries"] == {"tv": ["TV Shows"], "movies": ["Movies"]}, r["message"])
r = T("media", {"kind": "jellyfin", "url": base, "key": "wrong"}); check("Media server test: a wrong key is explained", not r["ok"] and "refused the API key" in r["message"] and "wrong" not in r["message"].replace("wrongly", ""), r["message"])
r = T("media", {"kind": "emby", "url": base, "key": "jfkey-1234"}); check("Media server test: a Jellyfin address with Emby chosen is explained", not r["ok"] and "not the kind of server" in r["message"], r["message"])
r = T("media", {"kind": "jellyfin", "url": "http://localhost:9", "key": "k"}); check("Media server test: localhost gets the Docker hint", not r["ok"] and "Inside Docker" in r["message"], r["message"][:60])
r = T("media", {"kind": "plex", "url": base, "token": "x", "key": "plextok"}); check("Media server test: Plex connects and lists libraries", r["ok"] and r["libraries"]["tv"] == ["TV"] and r["libraries"]["movies"] == ["Films"], r["message"])
r = T("media", {"kind": "jellyfin", "url": "", "key": ""}); check("Media server test: empty boxes are explained", not r["ok"])
check("Media server test needs the setup code too", c.post("/api/setup/test/media", json={"kind": "jellyfin", "url": base, "key": "jfkey-1234"}).status_code == 403)
# saved the way the page saves it (PUT /api/settings on Next); a masked key means the saved one, and is never saved over it
c.put("/api/settings", headers=H, json={"MEDIA_SERVER": "jellyfin", "JELLYFIN_URL": base, "JELLYFIN_KEY": "jfkey-1234"})
v = c.get("/api/settings", headers=H).json()["values"]
check("the chosen server and its address and key are saved; the key comes back masked", v["MEDIA_SERVER"] == "jellyfin" and v["JELLYFIN_URL"] == base and v["JELLYFIN_KEY"] == "••••1234", str(v["JELLYFIN_KEY"]))
c.put("/api/settings", headers=H, json={"JELLYFIN_KEY": v["JELLYFIN_KEY"]})
r = T("media", {"kind": "jellyfin", "url": base, "key": v["JELLYFIN_KEY"]}); check("Media server test: the masked saved key is used, as the Plex token is", r["ok"], r["message"])
# a masked key is the saved key only at the address it was saved with: never sent to a different address
seen = []
_orig_do_get = Fake.do_GET
def _spy(self):
    seen.append(self.headers.get("Authorization") or self.headers.get("X-Api-Key") or self.headers.get("X-Plex-Token") or ""); return _orig_do_get(self)
Fake.do_GET = _spy
other = base.replace("127.0.0.1", "localhost")  # a different address that reaches the same stand-in
for svc, body in (("media", {"kind": "jellyfin", "url": other, "key": v["JELLYFIN_KEY"]}), ("media", {"kind": "emby", "url": other, "key": "••••1234"}),
                  ("sonarr", {"url": other, "key": "••••1234"}), ("plex", {"url": other, "token": "••••1234"})):
    seen.clear(); r = T(svc, body)
    check(f"a masked key at a different address is refused ({svc})", not r["ok"] and "another address" in r["message"] and not seen, r["message"][:50])
r = c.post("/api/mediaserver/test", headers=H, json={"kind": "jellyfin", "url": other, "key": v["JELLYFIN_KEY"]}).json()
check("Settings' Test refuses a masked key at a different address", not r["ok"] and "another address" in r["message"] and not seen, r["message"][:50])
r = T("media", {"kind": "jellyfin", "url": base + "/", "key": v["JELLYFIN_KEY"]}); check("a masked key at the saved address (trailing slash) still works", r["ok"], r["message"])
Fake.do_GET = _orig_do_get
check("an install with only Plex settings is not changed by any of this", __import__("app.mediaserver", fromlist=["x"]).kind_of({"PLEX_URL": "http://p", "PLEX_TOKEN": "t"}) == "plex")
class R:
    def __init__(self, code): self.status_code = code
    def raise_for_status(self): pass
import app.setup as S
S.httpx.get = lambda *a, **k: R(401); r = T("tmdb", {"key": "abc"}); check("TMDB test: a refused key is explained", not r["ok"] and "refused" in r["message"])
S.httpx.get = lambda *a, **k: R(200); r = T("tmdb", {"key": "abc"}); check("TMDB test: an accepted key", r["ok"])
r = T("tmdb", {"key": ""}); check("TMDB test: no key is explained", not r["ok"])
r = T("folder", {"path": tv if False else d5}); check("folder test: a folder that exists and is writable", r["ok"] and r["writable"], r["message"])
r = T("folder", {"path": "/definitely/not/here"}); check("folder test: a missing folder is explained", not r["ok"] and "mounted" in r["message"])
r = T("folder", {"path": "C:\\TV"}); check("folder test: a Windows path is explained", not r["ok"] and "starting with /" in r["message"])
check("tests need the setup code too", c.post("/api/setup/test/sonarr", json={"url": base, "key": "goodkey"}).status_code == 403)
c.__exit__(None, None, None); srv.shutdown()
# 2b. a settings save can't mark setup done (only finishing setup does), and a failing mark at start-up doesn't stop the app
d6 = fresh_env("flag"); c, log, main = boot()
c.put("/api/settings", headers=H, json={"TMDB_KEY": "abcd1234", "SETUP_DONE": "1"})
check("PUT /api/settings ignores SETUP_DONE", not c.get("/api/setup/status").json()["complete"] and "SETUP_DONE" not in json.load(open(d6 + "/settings.json")))
c.__exit__(None, None, None)
d7 = fresh_env("nosave"); open(d7 + "/settings.json", "w").write(json.dumps({"SONARR_URL": "http://a:1", "SONARR_API_KEY": "kkkkkkkk"}))
import app.settings as _st
_real_save = _st.save
def _boom(new): raise OSError("read-only")
_st.save = _boom
try:
    c, log, main = boot(); check("start-up survives a settings file that can't be written", c.get("/api/health").status_code == 200)
    c.__exit__(None, None, None)
finally:
    _st.save = _real_save

print("\nFAILED: " + ", ".join(fails) if fails else "\nall passed")
sys.exit(1 if fails else 0)
