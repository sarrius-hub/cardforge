"""Tests for the optional password (app/auth.py): python3 scripts/test_auth.py"""
import os, sys, tempfile, io, contextlib
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
os.environ["SETUP_CODE"] = "ABC123"
for k in ("SONARR_URL", "SONARR_API_KEY", "RESET_PASSWORD"):
    os.environ.pop(k, None)
from starlette.testclient import TestClient

fails = []
def check(label, ok, extra=""):
    print(("ok    " if ok else "FAIL  ") + label + (f"  [{extra}]" if extra else ""))
    if not ok: fails.append(label)

def boot():
    for m in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
        del sys.modules[m]
    with contextlib.redirect_stdout(io.StringIO()):
        from app import main
        import extplugins  # a built-in plugin is needed for the switch tests; the ten live in external-plugins/ and load as built in
        extplugins.load(main.app)
        c = TestClient(main.app, headers={"X-CardForge": "1"}); c.__enter__()
    return c, main

d = tempfile.mkdtemp(prefix="cfauth_"); os.environ["DATA_DIR"] = d
c, main = boot()
c.post("/api/setup/verify", json={"code": "ABC123"})
# mark setup complete so only the password guard is under test
main.settings.save({"SETUP_DONE": "1"})
check("no password: /api/settings is open", c.get("/api/settings").status_code == 200)
check("status: not enabled", c.get("/api/auth/status").json()["enabled"] is False and c.get("/api/auth/status").json()["logged_in"] is True)
check("short password refused", c.put("/api/auth/password", json={"password": "short"}).status_code == 400)
r = c.put("/api/auth/password", json={"password": "correct horse"})
check("password set", r.status_code == 200 and "cf_session" in r.headers.get("set-cookie", ""))
check("setting it logs this browser in", c.get("/api/settings").status_code == 200)
other = TestClient(main.app, headers={"X-CardForge": "1"})
r = other.get("/api/settings")
check("another browser gets 401 login_required", r.status_code == 401 and r.json().get("login_required") is True)
plug = [other.get("/api/plugins"), other.get("/api/plugins/sources"), other.get("/api/plugins/cbs/static/x.js"), other.post("/api/plugins/cbs/enabled", json={"enabled": False})]
check("plugin routes (list, sources, static files, on/off) need the login too", [r.status_code for r in plug] == [401, 401, 401, 401], str([r.status_code for r in plug]))
check("and answer once logged in", c.get("/api/plugins").status_code == 200 and c.get("/api/plugins/sources").status_code == 200)
check("health stays public", other.get("/api/health").status_code == 200)
check("auth status stays public", other.get("/api/auth/status").json()["logged_in"] is False)
check("webhook is not behind the login", other.post("/api/hooks/sonarr").status_code != 401 and other.post("/api/hooks/radarr").status_code != 401)
check("page itself loads without login", other.get("/").status_code == 200)
check("wrong password refused", other.post("/api/auth/login", json={"password": "nope"}).status_code == 401)
check("right password logs in", other.post("/api/auth/login", json={"password": "correct horse"}).status_code == 200 and other.get("/api/settings").status_code == 200)
check("forged cookie refused", TestClient(main.app, cookies={"cf_session": "9999999999.aa.bb"}, headers={"X-CardForge": "1"}).get("/api/settings").status_code == 401)
check("changing needs the current password", c.put("/api/auth/password", json={"password": "another one 1"}).status_code == 403)
check("password changed", c.put("/api/auth/password", json={"password": "another one 1", "current": "correct horse"}).status_code == 200)
check("change logs other devices out", other.get("/api/settings").status_code == 401)
check("this browser stays logged in", c.get("/api/settings").status_code == 200)
c.post("/api/auth/logout")
check("logout", c.get("/api/settings").status_code == 401)
# rate limit
t = TestClient(main.app, headers={"X-CardForge": "1"}); codes = [t.post("/api/auth/login", json={"password": "x"}).status_code for _ in range(12)]
check("wrong passwords are rate-limited", 429 in codes, str(codes[-3:]))
# persistence across restart, then removal
c2, main = boot()
check("password survives a restart", c2.get("/api/settings").status_code == 401)
c2.post("/api/auth/login", json={"password": "another one 1"})
check("remove needs the password", c2.request("DELETE", "/api/auth/password", json={"current": "bad"}).status_code == 403)
os.environ["RESET_PASSWORD"] = "1"
c3, main = boot()
check("RESET_PASSWORD removes it at start", c3.get("/api/settings").status_code == 200 and not c3.get("/api/auth/status").json()["enabled"])
os.environ.pop("RESET_PASSWORD")
c3.put("/api/auth/password", json={"password": "again again"})
check("remove with the right password", c3.request("DELETE", "/api/auth/password", json={"current": "again again"}).status_code == 200 and TestClient(main.app, headers={"X-CardForge": "1"}).get("/api/settings").status_code == 200)

# ---- No password on my home network (Settings → Access switch)
d4 = tempfile.mkdtemp(prefix="cfauth_home_"); os.environ["DATA_DIR"] = d4
h1, main = boot()
h1.post("/api/setup/verify", json={"code": "ABC123"}); main.settings.save({"SETUP_DONE": "1"})
check("switch needs a password first", h1.put("/api/auth/home", json={"on": True}).status_code == 400)
h1.put("/api/auth/password", json={"password": "correct horse"})
check("switch is off by default", h1.get("/api/auth/status").json()["home_network"] is False)
def at(host, headers=None):
    async def app(scope, receive, send):  # this starlette's TestClient can't set the peer address, so set it here
        if scope["type"] == "http": scope = {**scope, "client": (host, 5555)}
        await main.app(scope, receive, send)
    return TestClient(app, headers={"X-CardForge": "1", **(headers or {})})
check("off: a home address still needs the password", at("192.168.1.20").get("/api/settings").status_code == 401)
check("turning it on works when logged in", h1.put("/api/auth/home", json={"on": True}).json()["home_network"] is True)
check("on: 192.168.x.x is let in", at("192.168.1.20").get("/api/settings").status_code == 200)
check("on: 10.x and 172.17.0.1 (direct, no headers) are let in", at("10.0.0.5").get("/api/settings").status_code == 200 and at("172.17.0.1").get("/api/settings").status_code == 200)
check("on: loopback and IPv6 loopback are let in", at("127.0.0.1").get("/api/settings").status_code == 200 and at("::1").get("/api/settings").status_code == 200)
check("on: a public address needs the password", at("8.8.8.8").get("/api/settings").status_code == 401)
check("on: a host that isn't an address (testclient) needs the password", TestClient(main.app, headers={"X-CardForge": "1"}).get("/api/settings").status_code == 401)
for hd in ("CF-Connecting-IP", "X-Forwarded-For", "Forwarded", "X-Real-IP", "CF-Ray", "True-Client-IP"):
    check(f"on: tunnel traffic from 172.17.0.1 with {hd} needs the password", at("172.17.0.1", {hd: "1.2.3.4"}).get("/api/settings").status_code == 401)
check("on: header with an empty value still counts as a proxy", at("192.168.1.20", {"X-Forwarded-For": ""}).get("/api/settings").status_code == 401)
check("on: status says logged in at home, not from outside", at("192.168.1.20").get("/api/auth/status").json()["logged_in"] is True and at("172.17.0.1", {"CF-Connecting-IP": "9.9.9.9"}).get("/api/auth/status").json()["logged_in"] is False)
check("on: sonarr webhook and health stay open from outside", at("172.17.0.1", {"CF-Connecting-IP": "9.9.9.9"}).get("/api/health").status_code == 200)
check("on: plugin install from outside needs the password", at("172.17.0.1", {"CF-Connecting-IP": "9.9.9.9"}).post("/api/plugins/install").status_code == 401)
check("on: the switch can't be changed from outside", at("172.17.0.1", {"CF-Connecting-IP": "9.9.9.9"}).put("/api/auth/home", json={"on": False}).status_code == 401)
check("switch survives a restart", boot()[0].get("/api/auth/status").json()["home_network"] is True)
h1.put("/api/auth/home", json={"on": False})
check("off again: home address needs the password", at("192.168.1.20").get("/api/settings").status_code == 401)
h1.put("/api/auth/home", json={"on": True}); h1.request("DELETE", "/api/auth/password", json={"current": "correct horse"})
check("no password: everything open as before", at("8.8.8.8").get("/api/settings").status_code == 200)

# ---- Plugin code needs a real login: install, switch ON an added plugin, trust, safe mode off (app/pluginroutes.py _real_login)
import json, zipfile
def plug_zip(pid):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("plugin.json", json.dumps({"id": pid, "name": "Name " + pid, "version": "1.0", "api": 1}))
        z.writestr("plugin.py", "def register(api):\n    pass\n")
    return b.getvalue()
ZIP = {"Content-Type": "application/zip"}
def tree(root):
    return sorted(os.path.join(a, f) for a, _, fs in os.walk(root) for f in fs)
def plug_state():
    pj = os.path.join(d5, "plugins.json")
    return (tree(os.path.join(d5, "plugins")), open(pj).read() if os.path.isfile(pj) else "")
d5 = tempfile.mkdtemp(prefix="cfauth_plug_"); os.environ["DATA_DIR"] = d5
p1, main = boot()
p1.post("/api/setup/verify", json={"code": "ABC123"})
main.settings.save({"SETUP_DONE": "1"})
NOPW = "Adding or switching on a plugin needs a password. Set one in Settings → Access, then log in."
before = plug_state()
r = p1.post("/api/plugins/install", content=plug_zip("auth-one"), headers=ZIP)
check("no password: install refused with the message, nothing written", r.status_code == 403 and r.json().get("error") == NOPW and plug_state() == before, r.text[:120])
r = p1.post("/api/plugins/cbs/enabled", json={"enabled": True})
check("no password: a built-in plugin switch still works (on and off)", r.status_code == 200 and p1.post("/api/plugins/cbs/enabled", json={"enabled": False}).status_code == 200)
r = p1.post("/api/plugins/safe-mode", json={"on": True})
check("no password: safe mode ON is allowed (it only makes things safer)", r.status_code == 200 and r.json()["switch"] is True)
r = p1.post("/api/plugins/safe-mode", json={"on": False})
check("no password: safe mode OFF refused, still on", r.status_code == 403 and r.json().get("error") == NOPW and p1.get("/api/plugins/safe-mode").json()["switch"] is True, r.text[:100])
r = p1.post("/api/plugins/cbs/trust", json={"sha256": "x"})
check("no password: trust refused with the message", r.status_code == 403 and r.json().get("error") == NOPW, r.text[:100])
# a plugin that was added by hand: switching on is refused, off is fine
os.makedirs(os.path.join(d5, "plugins", "byhand"), exist_ok=True)
open(os.path.join(d5, "plugins", "byhand", "plugin.json"), "w").write(json.dumps({"id": "byhand", "name": "By hand", "version": "1", "api": 1}))
open(os.path.join(d5, "plugins", "byhand", "plugin.py"), "w").write("def register(api):\n    pass\n")
p1, main = boot()
before = plug_state()
r = p1.post("/api/plugins/byhand/enabled", json={"enabled": True})
check("no password: switching an added plugin ON refused, nothing written", r.status_code == 403 and r.json().get("error") == NOPW and plug_state() == before, r.text[:100])
check("no password: switching an added plugin OFF is allowed", p1.post("/api/plugins/byhand/enabled", json={"enabled": False}).status_code == 200)
check("no password: reading the list still works", p1.get("/api/plugins").status_code == 200 and p1.get("/api/plugins/byhand/review").status_code == 200)
# a password, the home-network switch on, no session cookie
p1.put("/api/auth/password", json={"password": "correct horse"})
p1.put("/api/auth/home", json={"on": True})
home = at("192.168.1.20")
check("home network: the exemption lets ordinary calls through", home.get("/api/settings").status_code == 200 and home.get("/api/auth/status").json()["session"] is False)
before = plug_state()
r = home.post("/api/plugins/install", content=plug_zip("auth-two"), headers=ZIP)
check("home network, no session: install refused 'Log in first.'", r.status_code == 403 and r.json().get("error") == "Log in first." and plug_state() == before, r.text[:100])
r = home.post("/api/plugins/byhand/enabled", json={"enabled": True})
check("home network, no session: switching an added plugin on refused", r.status_code == 403 and r.json().get("error") == "Log in first." and plug_state() == before)
check("home network, no session: trust refused", home.post("/api/plugins/byhand/trust", json={"sha256": "x"}).json().get("error") == "Log in first.")
check("home network, no session: safe mode off refused", home.post("/api/plugins/safe-mode", json={"on": False}).json().get("error") == "Log in first.")
check("home network, no session: built-in switch and switching off still work", home.post("/api/plugins/cbs/enabled", json={"enabled": True}).status_code == 200 and home.post("/api/plugins/byhand/enabled", json={"enabled": False}).status_code == 200)
check("a forged cookie is no session either", at("192.168.1.20").post("/api/plugins/install", content=plug_zip("auth-two"), headers={**ZIP, "Cookie": "cf_session=9999999999.aa.bb"}).status_code == 403)
# logged in
check("logged in: status says session", p1.get("/api/auth/status").json()["session"] is True)
r = p1.post("/api/plugins/install", content=plug_zip("auth-three"), headers=ZIP)
check("logged in: install works", r.status_code == 200 and r.json().get("id") == "auth-three", r.text[:100])
fp = p1.get("/api/plugins/auth-three/review").json()["fingerprint"]
check("logged in: trust works", p1.post("/api/plugins/auth-three/trust", json={"sha256": fp}).status_code == 200)
check("logged in: switching an added plugin on works", p1.post("/api/plugins/auth-three/enabled", json={"enabled": True}).status_code == 200)
check("logged in: safe mode off works", p1.post("/api/plugins/safe-mode", json={"on": False}).json()["switch"] is False)
# setup still open: the wizard's install route works on the setup code alone, no password
d6 = tempfile.mkdtemp(prefix="cfauth_wiz_"); os.environ["DATA_DIR"] = d6
w, main = boot()
r = w.post("/api/plugins/install", content=plug_zip("wiz-a"), headers=ZIP)
check("setup open, no code: refused as before", r.status_code == 403 and r.json().get("setup_code_required") is True)
r = w.post("/api/plugins/install", content=plug_zip("wiz-a"), headers={**ZIP, "X-Setup-Code": "ABC123"})
check("setup open, setup code, no password: install works (wizard step)", r.status_code == 200, r.text[:100])
r = w.post("/api/plugins/wiz-a/enabled", json={"enabled": True}, headers={"X-Setup-Code": "ABC123"})
check("setup open: switching on is still not part of the wizard (needs a login)", r.status_code == 403 and r.json().get("error") == NOPW)
print("\n%d failed" % len(fails) if fails else "\nall passed")
sys.exit(1 if fails else 0)
