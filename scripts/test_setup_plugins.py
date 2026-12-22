"""Tests for the setup wizard's Plugins step: python3 scripts/test_setup_plugins.py
The step sends zips one after another to the same /api/plugins/install route Settings uses. This checks, on a fresh install whose setup is
still open: the route needs the setup code and X-CardForge like every other step; several zips go in one after another and a bad one
does not stop the next; everything added is switched off and not loaded; and once a password exists the login is still needed."""
import contextlib, io, json, os, sys, tempfile, zipfile

here = os.path.dirname(os.path.abspath(__file__))
if os.path.isdir(os.path.join(here, "..", "app")):
    sys.path.insert(0, os.path.join(here, ".."))
os.environ["SETUP_CODE"] = "ABC123"
for k in ("SONARR_URL", "SONARR_API_KEY", "RESET_PASSWORD"):
    os.environ.pop(k, None)
tmp = tempfile.mkdtemp(prefix="cfsetupplug_")
os.environ["DATA_DIR"] = os.path.join(tmp, "data")
os.makedirs(os.environ["DATA_DIR"])
from starlette.testclient import TestClient  # noqa: E402

fails = []
def check(label, ok, extra=""):
    print(("ok    " if ok else "FAIL  ") + label + (f"  [{extra}]" if extra else ""))
    if not ok:
        fails.append(label)

def make(pid):
    p = os.path.join(tmp, pid + ".zip")
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("plugin.json", json.dumps({"id": pid, "name": "Name " + pid, "version": "1.0", "api": 1, "provides": ["an image source: T"]}))
        z.writestr("plugin.py", "open(%r, 'w').write('imported')\ndef register(api):\n    pass\n" % os.path.join(tmp, "imported-" + pid))
    return open(p, "rb").read()

with contextlib.redirect_stdout(io.StringIO()):
    from app import main, plugins
    c = TestClient(main.app); c.__enter__()
CODE, OWN, ZIP = {"X-Setup-Code": "ABC123"}, {"X-CardForge": "1"}, {"Content-Type": "application/zip"}
def post(data, **h):
    return c.post("/api/plugins/install", content=data, headers={**ZIP, **h})

check("setup is open", c.get("/api/setup/status").json()["complete"] is False)
a, b = make("wiz-one"), make("wiz-two")
check("no setup code: refused", post(a, **OWN).status_code == 403)
check("setup code but no X-CardForge: refused", post(a, **CODE).status_code == 403)
check("nothing was added by the refusals", not os.path.isdir(plugins.user_dir()) or not os.listdir(plugins.user_dir()))
rows = [post(a, **CODE, **OWN), post(b"not a zip", **CODE, **OWN), post(b, **CODE, **OWN)]  # what the step does: one after another
check("first zip added", rows[0].status_code == 200 and rows[0].json().get("name") == "Name wiz-one", rows[0].text[:100])
check("a bad zip is refused with a reason", rows[1].status_code == 400 and "zip" in rows[1].json().get("error", rows[1].text), rows[1].text[:100])
check("the zip after the bad one is still added", rows[2].status_code == 200 and rows[2].json().get("id") == "wiz-two")
check("the same zip again is refused (already installed)", post(a, **CODE, **OWN).status_code in (400, 409))
info = {r["id"]: r for r in plugins.info()}
for pid in ("wiz-one", "wiz-two"):
    r = info.get(pid, {})
    check(f"{pid} is listed, off and not running", bool(r) and not r.get("enabled") and not r.get("failed") and r.get("status") in ("off", None), str(r.get("status")))
    check(f"{pid} was never imported", not os.path.exists(os.path.join(tmp, "imported-" + pid)))
rec = json.load(open(os.path.join(os.environ["DATA_DIR"], "plugins.json")))
check("plugins.json has no enabled entry, only the trusted fingerprint", all(not v.get("enabled") and v.get("trusted_sha256") for v in rec.values()) and len(rec) == 2, str(rec)[:120])

# once a password exists, the wizard's route still wants the login
check("set a password (setup step Access)", c.put("/api/auth/password", json={"password": "correct horse"}, headers={**CODE, **OWN}).status_code == 200)
main.settings.save({"SETUP_DONE": "1"})
other = TestClient(main.app)
check("after setup with a password: no login, refused", other.post("/api/plugins/install", content=make("wiz-three"), headers={**ZIP, **OWN}).status_code in (401, 403))

# the wizard code itself
js = open(os.path.join(os.path.dirname(os.path.abspath(main.__file__)), "static", "setup.js"), encoding="utf-8").read()  # the app folder the test imported (in CI the script runs from /tmp)
check("the wizard has a Plugins step before Review", "{id: 'plugins'" in js and js.index("{id: 'plugins'") < js.index("{id: 'review'"))
check("it takes several files", "pickFile('.zip,application/zip', true)" in js)
check("it uses the install route and never switches a plugin on", "/api/plugins/install" in js and "/enabled" not in js and "/trust" not in js)
check("it asks the add-only-trusted warning", "Only add plugins you made or trust" in js)
print("\nALL OK" if not fails else f"\n{len(fails)} FAILED")
sys.exit(1 if fails else 0)
