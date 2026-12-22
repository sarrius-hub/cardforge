"""Tests for the plugin loader and its routes (app/plugins.py, app/pluginroutes.py): python3 scripts/test_plugins.py
Uses a temporary DATA_DIR and plugin folders written here; runs from the repo, or from anywhere with PYTHONPATH=/srv in the image."""
import json
import os
import sys
import tempfile

here = os.path.dirname(os.path.abspath(__file__))
if os.path.isdir(os.path.join(here, "..", "app")):
    sys.path.insert(0, os.path.join(here, ".."))
tmp = tempfile.mkdtemp(prefix="cfplug_")
os.environ["DATA_DIR"] = os.path.join(tmp, "data")
os.makedirs(os.environ["DATA_DIR"])

from fastapi import APIRouter, FastAPI  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from app import activitylog, plugins, pluginroutes  # noqa: E402

fails = []
OWN = {"X-CardForge": "1"}  # what the page's api() sends with every change


def check(label, ok, extra=""):
    print(("ok    " if ok else "FAIL  ") + label + (f"  [{extra}]" if extra else ""))
    if not ok:
        fails.append(label)


def make(base, pid, manifest=None, py=None, files=None):
    d = os.path.join(base, pid)
    os.makedirs(os.path.join(d, "static"), exist_ok=True)
    if manifest is not None:
        m = {"id": pid, "name": pid.title(), "version": "1.0", "api": 1, "scripts": ["a.js"], "provides": ["an image source: Test"]}
        m.update(manifest)
        m = {k: v for k, v in m.items() if v is not None}
        open(os.path.join(d, "plugin.json"), "w").write(json.dumps(m))
    open(os.path.join(d, "plugin.py"), "w").write(py if py is not None else "def register(api):\n    pass\n")
    for name, text in (files or {"a.js": "window.hello = 1;\n"}).items():
        open(os.path.join(d, "static", name), "w").write(text)
    return d


GOOD = '''from fastapi import APIRouter
def register(api):
    r = APIRouter()
    @r.get("/ping")
    def ping():
        return {"id": api.id, "data_dir": api.data_dir, "assets": api.assets_dir}
    api.router(r)
    api.image_source("t" + api.id.replace("-", ""), "Test", lambda ctx, season, episode, title: [], networks=("X",))
'''
built, added = os.path.join(tmp, "builtin"), os.path.join(tmp, "added")
os.makedirs(built)
os.makedirs(added)
make(built, "good", {}, GOOD)
make(built, "boom", {}, "def register(api):\n    raise RuntimeError('nope')\n")
make(built, "newer", {"api": 2})
make(built, "wrongid", {"id": "other"})
make(built, "nomanifest-fields", {"name": None, "version": None})
make(built, "missingjs", {"scripts": ["gone.js"]})
make(built, "syntax", {}, "def register(api:\n")
make(built, "quitter", {}, "def register(api):\n    raise SystemExit(3)\n")
make(built, "quitter-import", {}, "import sys\nsys.exit('bye')\n")
make(built, "gen-exit", {}, "def register(api):\n    raise GeneratorExit('x')\n")
make(built, "zzlast", {}, GOOD)  # loads after the ones that quit: start-up must carry on to it
outside = os.path.join(tmp, "outside")  # a plugin folder somewhere else, reached through a link in the plugins folder
make(outside, "linked", {}, GOOD)
os.symlink(os.path.join(outside, "linked"), os.path.join(built, "linked"))
make(added, "mine", {}, GOOD)
make(built, "perm-ok", {"permissions": ["network", "page", "network"]})
make(built, "perm-unknown", {"permissions": ["network", "teleport"]})
make(built, "perm-notlist", {"permissions": "network"})
make(added, "good", {})  # same id as a built-in one: skipped
os.makedirs(os.path.join(added, "notaplugin"))  # no plugin.json: ignored
os.makedirs(os.path.join(built, "badjson"))
open(os.path.join(built, "badjson", "plugin.json"), "w").write("{not json")

# an added plugin is off until it is trusted and switched on (scripts/test_pluginsafety.py tests that); here "mine" is both, so the rest of
# this file's checks (a plugin in the data folder loads, its source is offered...) still see it
from app import pluginsafety  # noqa: E402
plugins.trust("mine", pluginsafety.fingerprint(os.path.join(added, "mine")))
plugins.set_enabled("mine", True)

app = FastAPI()
app.include_router(pluginroutes.router)
plugins.load_all(app, [(built, "built in"), (added, "added")])  # must not raise whatever is in there
c = TestClient(app)
rows = {p["id"]: p for p in c.get("/api/plugins").json()}

check("valid manifest loads", "good" in rows and not rows["good"]["failed"] and rows["good"]["error"] == "")
check("a plugin in the data folder loads too", "mine" in rows and not rows["mine"]["failed"])
check("a duplicate id is skipped, the first stays", rows["good"]["provides"] == ["an image source: Test"] and list(rows).count("good") == 1)
check("a folder without plugin.json is ignored", "notaplugin" not in rows)
check("manifest id not matching folder is reported", rows["wrongid"]["failed"] and "folder" in rows["wrongid"]["error"], rows["wrongid"]["error"])
check("missing name and version are reported", rows["nomanifest-fields"]["failed"] and '"name"' in rows["nomanifest-fields"]["error"] and '"version"' in rows["nomanifest-fields"]["error"])
check("a script that is not there is reported", rows["missingjs"]["failed"] and "gone.js" in rows["missingjs"]["error"])
check("unreadable plugin.json is reported", rows["badjson"]["failed"] and "plugin.json" in rows["badjson"]["error"])
check("newer api refused in plain words", rows["newer"]["failed"] and "needs plugin version 2" in rows["newer"]["error"] and "offers 1" in rows["newer"]["error"], rows["newer"]["error"])
check("register() raising marks only that plugin failed", rows["boom"]["failed"] and "nope" in rows["boom"]["error"] and not rows["good"]["failed"])
check("a syntax error in the python file is caught", rows["syntax"]["failed"] and "SyntaxError" in rows["syntax"]["error"])
check("a plugin that raises SystemExit in register() is marked failed, not fatal", rows["quitter"]["failed"] and "SystemExit" in rows["quitter"]["error"], rows["quitter"]["error"])
check("a plugin that calls sys.exit() when imported is marked failed", rows["quitter-import"]["failed"] and "SystemExit" in rows["quitter-import"]["error"], rows["quitter-import"]["error"])
check("any other BaseException from a plugin is caught too", rows["gen-exit"]["failed"] and "GeneratorExit" in rows["gen-exit"]["error"], rows["gen-exit"]["error"])
check("start-up goes on to the plugins after one that quit", "zzlast" in rows and not rows["zzlast"]["failed"])
check("a quitting plugin is written to the Logs", any("Plugin Quitter" in r["text"] and "SystemExit" in r["text"] for r in activitylog.read("errors")))
check("a plugin folder that is a link leading outside the plugins folder is not loaded", "linked" not in rows and "cardforge_plugins.linked" not in sys.modules)
check("and the Logs say why", any("linked" in r["text"] and "link" in r["text"] and "outside" in r["text"] for r in activitylog.read("errors")))
check("a failed plugin is not left in sys.modules", "cardforge_plugins.boom" not in sys.modules and "cardforge_plugins.good" in sys.modules)
check("problems are written to the Logs", sum("is not working" in r["text"] for r in activitylog.read("errors")) >= 9)
check("/api/plugins shape", set(rows["good"]) == {"id", "name", "version", "enabled", "failed", "error", "provides", "changes", "permissions", "permission_lines", "scripts", "styles", "installed_pending", "removable", "used_by", "has_card_layout",
                                                  "where", "status", "wanted", "fingerprint", "trusted", "trusted_at", "ever_enabled", "hints"}
      and rows["good"]["enabled"] is True and rows["good"]["scripts"] == ["a.js"] and rows["good"]["version"] == "1.0")
check("image_source declaration is stored", sorted(s["id"] for s in plugins.image_sources()) == ["tgood", "tmine", "tzzlast"])

check("permissions are read (a repeat is dropped) and a plugin that doesn't say has none listed",
      rows["perm-ok"]["permissions"] == ["network", "page"] and rows["good"]["permissions"] is None and not rows["perm-ok"]["failed"], str(rows["perm-ok"]["permissions"]))
check("an unknown permission is a manifest problem in plain words", rows["perm-unknown"]["failed"] and "'teleport'" in rows["perm-unknown"]["error"] and "does not know" in rows["perm-unknown"]["error"], rows["perm-unknown"]["error"])
check("permissions that is not a list is refused", rows["perm-notlist"]["failed"] and "list of text" in rows["perm-notlist"]["error"], rows["perm-notlist"]["error"])

# the plugin's own router and its static files, on and off
r = c.get("/api/plugins/good/ping")
check("plugin router answers while on", r.status_code == 200 and r.json()["id"] == "good", r.text[:80])
check("api.data_dir is made on use, under DATA_DIR/plugins/<id>", os.path.isdir(r.json()["data_dir"]) and r.json()["data_dir"] == os.path.join(os.environ["DATA_DIR"], "plugins", "good"))
r = c.get("/api/plugins/good/static/a.js")
check("static file served as javascript, no-store", r.status_code == 200 and "javascript" in r.headers["content-type"] and r.headers["cache-control"] == "no-store" and "hello" in r.text)
check("a failed plugin's router is not mounted", c.get("/api/plugins/boom/ping").status_code == 404)

check("switching off answers", c.post("/api/plugins/good/enabled", json={"enabled": False}, headers=OWN).json() == {"id": "good", "enabled": False})
check("disabled plugin's router answers 404", c.get("/api/plugins/good/ping").status_code == 404)
check("disabled plugin's static answers 404", c.get("/api/plugins/good/static/a.js").status_code == 404)
check("disabled plugin lists as off", {p["id"]: p for p in c.get("/api/plugins").json()}["good"]["enabled"] is False)
check("disabled plugin's image sources are not offered", [s["plugin"] for s in plugins.image_sources()] == ["mine", "zzlast"])
saved = json.load(open(os.path.join(os.environ["DATA_DIR"], "plugins.json")))
check("enabled state persists in plugins.json (his entry for a built-in is just the flag)", saved["good"] == {"enabled": False} and saved["mine"]["enabled"] is True and set(saved) == {"good", "mine"}, str(saved))
check("no temp file left beside plugins.json", [n for n in os.listdir(os.environ["DATA_DIR"]) if n.endswith(".tmp")] == [])
# a fresh load (a restart) keeps the state
app2 = FastAPI()
app2.include_router(pluginroutes.router)
plugins.load_all(app2, [(built, "built in"), (added, "added")])
c2 = TestClient(app2)
check("state survives a restart", {p["id"]: p for p in c2.get("/api/plugins").json()}["good"]["enabled"] is False and c2.get("/api/plugins/good/ping").status_code == 404)
c2.post("/api/plugins/good/enabled", json={"enabled": True}, headers=OWN)
check("switching back on works at once", c2.get("/api/plugins/good/ping").status_code == 200 and c2.get("/api/plugins/good/static/a.js").status_code == 200)
check("no entry means on", plugins.is_enabled("mine") and plugins.is_enabled("never-heard-of"))

# unknown ids and bad bodies
check("unknown id: enabled 404", c.post("/api/plugins/nope/enabled", json={"enabled": True}, headers=OWN).status_code == 404)
check("unknown id: static 404", c.get("/api/plugins/nope/static/a.js").status_code == 404)
check("enabled must be true or false", c.post("/api/plugins/good/enabled", json={"enabled": "yes"}, headers=OWN).status_code == 400)

# path traversal
open(os.path.join(built, "good", "secret.txt"), "w").write("secret")
open(os.path.join(built, "good", "plugin.py.bak"), "w").write("x")
os.symlink(os.path.join(built, "good", "secret.txt"), os.path.join(built, "good", "static", "link.txt"))
bad = ["../secret.txt", "..%2Fsecret.txt", "%2e%2e/secret.txt", "../plugin.json", "..\\secret.txt", "/etc/passwd", "%2Fetc%2Fpasswd", "link.txt", "a.js%00.txt", "", "."]
leaks = []
for p in bad:
    r = c2.get("/api/plugins/good/static/" + p)
    if r.status_code == 200 and ("secret" in r.text or "root:" in r.text or '"id"' in r.text):
        leaks.append(p)
check("static path traversal refused (dotdot, encoded, absolute, symlink, NUL)", not leaks, str(leaks))
check("a folder is not served", c2.get("/api/plugins/good/static/").status_code == 404)

# a plugin's settings may not take a name the core uses, or one another source already has
def declares(pid, fields, url_field=None, second=None):
    extra = ""
    if second:
        extra = "    api.image_source('%sb', 'B', lambda *a: [], fields=%r)\n" % (pid.replace("-", ""), second)
    uf = ", url_field=%r" % (url_field,) if url_field else ""
    make(built, pid, {}, "def register(api):\n    api.image_source(%r, 'A', lambda *a: [], fields=%r%s)\n%s" % (pid.replace("-", ""), fields, uf, extra))


declares("fclash-core", {"recipe": ""})
declares("fclash-core2", {"episodes": 1})
declares("fclash-url", {}, {"key": "tmdb_id", "label": "A", "host": "a", "ok": "b", "example": "a.b/c"})
declares("fclash-ok", {"fclash_url": ""})
declares("fclash-other", {"fclash_url": ""})
declares("fclash-two", {"fclash_two": ""}, second={"fclash_two": ""})
app3 = FastAPI()
app3.include_router(pluginroutes.router)
plugins.load_all(app3, [(built, "built in")])
rows3 = {p["id"]: p for p in TestClient(app3).get("/api/plugins").json()}
for pid, word in (("fclash-core", "recipe"), ("fclash-core2", "episodes"), ("fclash-url", "tmdb_id")):
    check(f"a setting named like a core one ({word}) is refused in plain words", rows3[pid]["failed"] and repr(word) in rows3[pid]["error"] and "CardForge uses itself" in rows3[pid]["error"], rows3[pid]["error"])
check("a setting name nobody has is accepted", not rows3["fclash-ok"]["failed"])
check("the same name in a second plugin is refused", rows3["fclash-other"]["failed"] and "already used by the A image source" in rows3["fclash-other"]["error"], rows3["fclash-other"]["error"])
check("the same name twice in one plugin is refused", rows3["fclash-two"]["failed"] and "already used" in rows3["fclash-two"]["error"], rows3["fclash-two"]["error"])
check("a refused source is not offered and the others stay", [s["id"] for s in plugins.image_sources() if s["id"].startswith("fclash")] == ["fclashok"])

# the loader never raises, even with a missing folder or junk in it
try:
    plugins.load_all(FastAPI(), [(os.path.join(tmp, "does-not-exist"), "added")])
    check("a missing plugin folder is fine", True)
except Exception as ex:
    check("a missing plugin folder is fine", False, str(ex))

# an id with a newline on the end passes a "$" check but is not a valid id; the loader's own check must refuse it
for pid in ("cbs\n", "appletv\n"):
    d = make(added, pid, {"id": pid})
    rec = plugins._record(pid, d, "added")
    plugins._read_manifest(rec)
    check(f"an id with a newline on the end ({pid!r}) is refused by the loader", bool(rec["error"]) and "lower-case words" in rec["error"], str(rec["error"]))

# a very deeply nested plugin.json is a plain "can't be read", not a crash
d = make(added, "deep-json", {})
open(os.path.join(d, "plugin.json"), "w").write("[" * 100000 + "]" * 100000)
rec = plugins._record("deep-json", d, "added")
try:
    plugins._read_manifest(rec)
    check("a deeply nested plugin.json is refused in plain words", "plugin.json can't be read" in (rec["error"] or ""), str(rec["error"]))
except BaseException as ex:
    check("a deeply nested plugin.json is refused in plain words", False, repr(ex))

# routes under a name the core keeps for itself are refused, others are fine
from fastapi import APIRouter  # noqa: E402


def route_trial(path):
    r = APIRouter()
    r.get(path)(lambda: {})
    try:
        plugins.PluginAPI(plugins._record("rt", tmp, "built in")).router(r)
    except ValueError as ex:
        return str(ex)
    return ""


for word in plugins.RESERVED:
    msg = route_trial("/" + word)
    check(f"a plugin route starting with /{word} is refused in plain words", word in msg and "keeps for itself" in msg, msg)
check("the reserved names are enabled, static, review, trust, mark-templates and replace", set(plugins.RESERVED) == {"enabled", "static", "review", "trust", "mark-templates", "replace"})
check("a reserved name deeper down is fine", route_trial("/x/review") == "" and route_trial("/ping") == "" and route_trial("/reviews") == "")
check("a router with a prefix is checked by its full path", "review" in route_trial("/review/x"))
rb = APIRouter(prefix="/trust")
rb.get("/y")(lambda: {})
try:
    plugins.PluginAPI(plugins._record("rt", tmp, "built in")).router(rb)
    check("a router whose prefix is reserved is refused", False)
except ValueError:
    check("a router whose prefix is reserved is refused", True)
rp = make(built, "route-clash", {}, "from fastapi import APIRouter\ndef register(api):\n    r = APIRouter()\n    r.get('/trust')(lambda: {})\n    api.router(r)\n")
# folders whose name is one of the core's own web addresses are skipped at start-up, with a line in Logs
for bad in plugins.NOT_AN_ID:
    make(added, bad, {})
from app import activitylog  # noqa: E402
plugins.load_all(FastAPI(), [(built, "built in"), (added, "added")])
check("a hand-copied folder named like a core address is not loaded", not any(plugins.get(b) for b in plugins.NOT_AN_ID), str([b for b in plugins.NOT_AN_ID if plugins.get(b)]))
check("a plugin whose route is reserved fails with a plain message", plugins.get("route-clash")["error"] and "trust" in plugins.get("route-clash")["error"] and "keeps for itself" in plugins.get("route-clash")["error"], plugins.get("route-clash")["error"])
check("plugininstall uses the same list", __import__("app.plugininstall", fromlist=["x"]).NOT_AN_ID is plugins.NOT_AN_ID)

print("\nplugins:", "FAILED " + ", ".join(fails) if fails else "all passed")
sys.exit(1 if fails else 0)
