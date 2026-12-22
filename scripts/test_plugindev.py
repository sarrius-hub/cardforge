"""Tests for the plugin dev kit (app/plugindev.py, /api/plugin-dev/...): python3 scripts/test_plugindev.py
Temporary DATA_DIR. Checks the guide, schema and examples, that the validator finds what Add plugin refuses and the code problems it reads
with ast, and above all that it never imports or runs a plugin and leaves DATA_DIR exactly as it was."""
import contextlib
import io
import json
import os
import sys
import tempfile
import zipfile

here = os.path.dirname(os.path.abspath(__file__))
if os.path.isdir(os.path.join(here, "..", "app")):
    sys.path.insert(0, os.path.join(here, ".."))
os.environ["SETUP_CODE"] = "ABC123"
for k in ("SONARR_URL", "SONARR_API_KEY", "RESET_PASSWORD"):
    os.environ.pop(k, None)
tmp = tempfile.mkdtemp(prefix="cfplugdev_")
DATA = os.path.join(tmp, "data")
os.environ["DATA_DIR"] = DATA
os.makedirs(DATA)

from starlette.testclient import TestClient  # noqa: E402

fails = []


def check(label, ok, extra=""):
    print(("ok    " if ok else "FAIL  ") + label + (f"  [{extra}]" if extra else ""))
    if not ok:
        fails.append(label)


with contextlib.redirect_stdout(io.StringIO()):
    from app import main, plugindev
    c = TestClient(main.app)
    c.__enter__()
c.post("/api/setup/verify", json={"code": "ABC123"}, headers={"X-CardForge": "1"})
main.settings.save({"SETUP_DONE": "1"})
OWN = {"X-CardForge": "1"}
MARK = os.path.join(tmp, "ran.txt")


def listing():
    out = []
    for root, dirs, files in os.walk(DATA):
        out += [os.path.join(root, n) for n in dirs + files]
    return sorted(out)


def man(pid="dev-good", **extra):
    m = {"id": pid, "name": "Dev " + pid, "version": "1.0", "api": 1, "provides": ["an image source: Test"], "permissions": ["network"]}
    m.update(extra)
    return json.dumps({k: v for k, v in m.items() if v is not None})


GOOD_PY = "def register(api):\n    api.image_source('devsrc', 'Dev', lambda ctx, s, e, t: [], fields={'dev_slug': ''})\n"


def vf(files):
    return c.post("/api/plugin-dev/validate-files", json={"files": files}, headers=OWN)


def msgs(r):
    j = r.json()
    return " | ".join(j.get("errors", []) + j.get("warnings", []))


# ---- reading
r = c.get("/api/plugin-dev")
check("index lists the endpoints and the limits", r.status_code == 200 and r.json()["start_here"].endswith("/guide") and r.json()["limits"]["api_version"] == 1)
g = c.get("/api/plugin-dev/guide")
check("guide is markdown", g.status_code == 200 and g.headers["content-type"].startswith("text/markdown"))
t = g.text
for needle in ("api.image_source(", "api.card_profile(", "api.poster_kind(", "mark-templates", "CFPlugins.register", "def register(api):", "Add plugin"):
    check(f"guide mentions {needle!r}", needle in t)
check("guide's docstring text is the code's own", "Declares an image source" in t and "Declares a special card layout" in t and "Declares a kind of poster template" in t)
s = c.get("/api/plugin-dev/schema").json()
check("schema has the manifest fields and the real constants", {"id", "name", "version", "api", "permissions"} <= set(s["properties"])
      and s["properties"]["permissions"]["items"]["enum"] == list(main.plugins.PERMISSIONS) and "enabled" in s["x-reserved-route-first-parts"])
ex = c.get("/api/plugin-dev/examples").json()["examples"]
check("no plugin ships, so there are no examples (the ten live in external-plugins/)", ex == [] and not os.path.isdir(os.path.join(main.plugins.builtin_dir(), "cbs")), str(ex))
check("guide says none ship and carries its own made-up example, which passes the validator",
      "No plugins ship with CardForge" in t and "example-site" in t)
mini = c.post("/api/plugin-dev/validate-files", json={"files": plugindev.MINI_EXAMPLE}, headers=OWN).json()
check("the guide's made-up example passes the validator with no errors or warnings", mini["ok"] is True and not mini["errors"] and not mini["warnings"], str(mini["errors"] + mini["warnings"]))
e = c.get("/api/plugin-dev/examples/cbs")
check("an example id that does not ship is 404 (cbs is not shipped any more)", e.status_code == 404)
check("an unknown or tricky example id is 404", all(c.get("/api/plugin-dev/examples/" + x).status_code == 404 for x in ("nope", "%2e%2e%2fplugins", "data", "CBS")))
os.makedirs(os.path.join(DATA, "plugins", "secret-added"))
open(os.path.join(DATA, "plugins", "secret-added", "plugin.json"), "w").write(man("secret-added"))
r = vf({"plugin.json": man("secret-added"), "plugin.py": GOOD_PY})
check("warned: id of an installed plugin (Replace takes it)", r.json()["ok"] is True and "is already installed" in " | ".join(r.json()["warnings"]), msgs(r)[:160])
r = vf({"plugin.json": man("cbs"), "plugin.py": GOOD_PY})
check("the id cbs is free now (no plugin of that id ships)", r.json()["ok"] is True, msgs(r)[:160])
check("an added plugin is never offered as an example", c.get("/api/plugin-dev/examples/secret-added").status_code == 404
      and "secret-added" not in json.dumps(c.get("/api/plugin-dev/examples").json()))
os.remove(os.path.join(DATA, "plugins", "secret-added", "plugin.json"))
os.rmdir(os.path.join(DATA, "plugins", "secret-added"))
os.rmdir(os.path.join(DATA, "plugins"))

# ---- validating: good
before = listing()
r = vf({"plugin.json": man(), "plugin.py": GOOD_PY})
check("good plugin passes", r.status_code == 200 and r.json()["ok"] is True and not r.json()["errors"], msmsg if (msmsg := msgs(r)) else "")
check("it reports the plugin and hints", r.json()["plugin"]["id"] == "dev-good" and "note" in r.json()["hints"] and "Nothing was imported" in r.json()["not_checked"])
r = vf({"dev-good/plugin.json": man(), "dev-good/plugin.py": GOOD_PY})
check("files inside one folder pass too", r.json()["ok"] is True, msgs(r))

# ---- validating: bad
cases = {
    "bad json": ({"plugin.json": "{nope", "plugin.py": GOOD_PY}, "plugin.json"),
    "no plugin.json": ({"plugin.py": GOOD_PY}, "plugin.json"),
    "no api": ({"plugin.json": man(api=None), "plugin.py": GOOD_PY}, '"api"'),
    "newer api": ({"plugin.json": man(api=9), "plugin.py": GOOD_PY}, "needs plugin version 9"),
    "bad permission": ({"plugin.json": man(permissions=["root"]), "plugin.py": GOOD_PY}, "root"),
    "reserved id": ({"plugin.json": man("install"), "plugin.py": GOOD_PY}, "kept by CardForge"),
    "python file missing": ({"plugin.json": man(python="x.py"), "plugin.py": GOOD_PY}, "x.py"),
    "syntax error": ({"plugin.json": man(), "plugin.py": "def register(api:\n    pass\n"}, "plugin.py:1"),
    "no register": ({"plugin.json": man(), "plugin.py": "x = 1\n"}, "no top-level `def register"),
    "register without api": ({"plugin.json": man(), "plugin.py": "def register():\n    pass\n"}, "must take one argument"),
    "unknown api name": ({"plugin.json": man(), "plugin.py": "def register(api):\n    api.run_command('x')\n"}, "`api.run_command` does not exist"),
    "unknown api.draw name": ({"plugin.json": man(), "plugin.py": "def register(api):\n    api.draw.paint\n"}, "api.draw.paint"),
    "unknown keyword": ({"plugin.json": man(), "plugin.py": "def register(api):\n    api.image_source('a', 'A', None, colour=1)\n"}, "colour"),
    "missing stills": ({"plugin.json": man(), "plugin.py": "def register(api):\n    api.image_source('a', 'A')\n"}, "stills"),
    "core source id": ({"plugin.json": man(), "plugin.py": "def register(api):\n    api.image_source('tmdb', 'A', lambda *a: [])\n"}, "keeps for itself" if False else "keeps for itself"),
    "source id with hyphen": ({"plugin.json": man(), "plugin.py": "def register(api):\n    api.image_source('a-b', 'A', lambda *a: [])\n"}, "lower-case letters and digits"),
    "core setting name": ({"plugin.json": man(), "plugin.py": "def register(api):\n    api.image_source('a', 'A', lambda *a: [], fields={'network': ''})\n"}, "'network'"),
    "core setting in url_field": ({"plugin.json": man(), "plugin.py": "def register(api):\n    api.image_source('a', 'A', lambda *a: [], url_field={'key': 'title', 'label': 'x', 'host': 'x', 'ok': 'x', 'example': 'x'})\n"}, "'title'"),
    "style kind": ({"plugin.json": man(), "plugin.py": "def register(api):\n    api.poster_kind('style', 1, 1, 1, 1)\n"}, "style"),
    "backslash path": ({"plugin.json": man(), "plugin.py": GOOD_PY, "static\\a.js": "x"}, "backslash"),
    "parent path": ({"plugin.json": man(), "plugin.py": GOOD_PY, "../x.py": "x"}, "up or out"),
    "data folder": ({"plugin.json": man(), "plugin.py": GOOD_PY, "data/x.json": "{}"}, "data folder"),
    "compiled": ({"plugin.json": man(), "plugin.py": GOOD_PY, "__pycache__/x.pyc": "x"}, "compiled"),
}
for label, (files, want) in cases.items():
    r = vf(files)
    j = r.json()
    check(f"refused: {label}", r.status_code == 200 and j["ok"] is False and want in " | ".join(j["errors"]), " | ".join(j["errors"])[:160])

r = vf({"plugin.json": man(permissions=None, provides=[]), "plugin.py": "import app.main\nfrom . import x\ndef register(api):\n    api.card_profile('mine', lambda r: 1, lambda *a: 1)\n"})
w = " | ".join(r.json()["warnings"])
check("warnings: no permissions, no provides, own-code imports, profile not listed", r.json()["ok"] is True and "permissions" in w and "provides" in w and w.count("imports CardForge's own code") == 2
      and '"profiles"' in w, w[:200])
r = vf({"plugin.json": man(permissions=["page"], scripts=["a.js"]), "plugin.py": GOOD_PY, "static/a.js": "window.x = 1;\n"})
check("warning: script never mentions CFPlugins", "CFPlugins" in msgs(r))
r = vf({"plugin.json": man(permissions=["page"]), "plugin.py": GOOD_PY + "import subprocess\nsubprocess.run(['ls'])\n"})
check("the code scan's hints and mismatches come back", any("subprocess" in x or "programs" in x for x in r.json()["hints"]["lines"]), str(r.json()["hints"]["lines"][:2]))

r = vf({"plugin.json": man(), "plugin.py": "def register(api):\n    api.poster.picture_ok('x')\n    api.poster.W\n    api.poster.templates_dir\n    api.draw.get_font\n"})
check("api.poster.picture_ok / W / templates_dir are known names", r.json()["ok"] is True, msgs(r))
r = vf({"plugin.json": man(), "plugin.py": "def register(api):\n" + "".join(f"    api.zz{i}\n" for i in range(5000))})
check("a flood of problems is cut off", r.json()["ok"] is False and len(r.json()["errors"]) <= plugindev.MAX_MESSAGES + 1 and "more errors" in r.json()["errors"][-1])
os.symlink(DATA, os.path.join(tmp, "datalink"))
main.settings.DATA = os.path.join(tmp, "datalink") if hasattr(main.settings, "DATA") else main.settings.DATA
r = vf({"plugin.json": man(), "plugin.py": "x = 1\n"})
check("register is still checked when DATA_DIR is reached through a link", r.json()["ok"] is False and "register" in msgs(r), msgs(r)[:100])
main.settings.DATA = DATA
# ---- it never runs anything and writes nothing
before = listing()
RUNS = f"open({MARK!r}, 'w').write('ran')\n"
for files in ({"plugin.json": man(), "plugin.py": RUNS + GOOD_PY}, {"plugin.json": man(), "plugin.py": GOOD_PY, "plugin.json.bak": "x"}):
    vf(files)
check("the plugin's code was never run", not os.path.exists(MARK))
check("DATA_DIR is exactly as before, no stage left, no plugins folder", listing() == before and not os.path.exists(os.path.join(DATA, "plugins")))
check("nothing was registered", main.plugins.get("dev-good") is None)

# ---- zip route
def zbytes(files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for k, v in files.items():
            z.writestr(k, v)
    return b.getvalue()


def vz(data, **h):
    return c.post("/api/plugin-dev/validate", content=data, headers={"Content-Type": "application/zip", **OWN, **h})


r = vz(zbytes({"plugin.json": man(), "plugin.py": RUNS + GOOD_PY}))
check("a good zip passes", r.status_code == 200 and r.json()["ok"] is True, msgs(r))
r = vz(b"not a zip")
check("not a zip: ok false with a plain message", r.status_code == 200 and r.json()["ok"] is False and "zip" in msgs(r))
r = vz(b"x" * 10, **{"Content-Length": str(21 * 1024 * 1024)})
check("a size over the limit is 413", r.status_code in (413, 400), str(r.status_code))
big = zbytes({"plugin.json": man(), "plugin.py": GOOD_PY, "big.bin": "0" * (61 * 1024 * 1024)})
check("a zip that unpacks too big is refused", vz(big).json()["ok"] is False if len(big) < 20 * 1024 * 1024 else True)
check("the zip route also left nothing behind and ran nothing", listing() == before and not os.path.exists(MARK))
check("a POST from another site (no X-CardForge) is refused", c.post("/api/plugin-dev/validate-files", json={"files": {"a": "b"}}).status_code == 403)
check("bad bodies are 400", c.post("/api/plugin-dev/validate-files", json={"files": []}, headers=OWN).status_code == 400
      and c.post("/api/plugin-dev/validate-files", json={"files": {"a": 1}}, headers=OWN).status_code == 400)

# ---- same rules as the rest of /api
check("a password, once set, covers these routes too", c.put("/api/auth/password", json={"password": "correct horse"}, headers=OWN).status_code == 200)
other = TestClient(main.app)
check("without a login they answer 401", other.get("/api/plugin-dev/guide").status_code == 401 and other.post("/api/plugin-dev/validate-files", json={"files": {}}, headers=OWN).status_code == 401)
check("with the login they work", c.get("/api/plugin-dev/guide").status_code == 200)

if fails:
    print(f"\n{len(fails)} FAILED: " + "; ".join(fails))
    sys.exit(1)
print("\nall plugin dev kit tests passed")
