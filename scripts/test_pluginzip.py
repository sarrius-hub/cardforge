"""Tests for adding a plugin from a zip and removing it (app/plugininstall.py, app/pluginroutes.py): python3 scripts/test_pluginzip.py
Uses a temporary DATA_DIR and zips built here; runs from the repo, or from anywhere with PYTHONPATH=/srv in the image.
Every refusal is checked to leave DATA_DIR exactly as it was (a listing of every file and folder before and after)."""
import contextlib
import io
import json
import os
import sys
import tempfile
import warnings
import zipfile

here = os.path.dirname(os.path.abspath(__file__))
if os.path.isdir(os.path.join(here, "..", "app")):
    sys.path.insert(0, os.path.join(here, ".."))
os.environ["SETUP_CODE"] = "ABC123"
for k in ("SONARR_URL", "SONARR_API_KEY", "RESET_PASSWORD"):
    os.environ.pop(k, None)
tmp = tempfile.mkdtemp(prefix="cfplugzip_")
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
    from app import main, plugininstall, plugins
    import extplugins  # the ten plugins live in external-plugins/ now; loaded as "built in" so the built-in rules are still checked
    extplugins.load(main.app)
    c = TestClient(main.app)
    c.__enter__()
c.post("/api/setup/verify", json={"code": "ABC123"}, headers={"X-CardForge": "1"})
main.settings.save({"SETUP_DONE": "1"})
check("a password is set so the login can be tested", c.put("/api/auth/password", json={"password": "correct horse"}, headers={"X-CardForge": "1"}).status_code == 200)
other = TestClient(main.app)  # no cookie: not logged in


OWN = {"X-CardForge": "1"}  # what the page's api() adds to every change; a request from another site's page cannot carry it


def listing():
    out = []
    for root, dirs, files in os.walk(DATA):
        out += [os.path.join(root, n) for n in dirs + files]
    return sorted(out)


def manifest(pid="zip-good", **extra):
    m = {"id": pid, "name": "Zip " + pid, "version": "1.0", "api": 1, "scripts": ["a.js"], "provides": ["an image source: Test"]}
    m.update(extra)
    return {k: v for k, v in m.items() if v is not None}


def files_for(pid="zip-good", **extra):
    return {"plugin.json": json.dumps(manifest(pid, **extra)), "plugin.py": "def register(api):\n    pass\n", "static/a.js": "window.x = 1;\n"}


def build(entries, prefix=""):
    """A zip from {name: text or bytes or ZipInfo-with-data tuple}."""
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries.items():
            z.writestr(prefix + name, data)
    return b.getvalue()


def post(data, name="plugin.zip", client=None):
    return (client or c).post("/api/plugins/install", content=data, headers={"Content-Type": "application/zip", **OWN})


def refused(label, data, words=(), status=None, name="plugin.zip"):
    """The upload is refused with a plain message, and DATA_DIR is exactly as before."""
    before = listing()
    r = post(data, name)
    msg = r.json().get("error", "") if r.headers.get("content-type", "").startswith("application/json") else r.text
    ok = r.status_code in (400, 413) and (status is None or r.status_code == status) and listing() == before and all(w.lower() in msg.lower() for w in words)
    check("refused: " + label, ok, f"{r.status_code} {msg[:110]!r}" + ("" if listing() == before else "  DATA_DIR CHANGED"))


def patch_bytes(data, old, new):
    assert old in data and len(old) == len(new)
    return data.replace(old, new)


# ------------------------------------------------------------ good zips, both layouts
before = listing()
r = post(build(files_for("zip-good")))
j = r.json()
check("a zip with the files at its top installs", r.status_code == 200 and j.get("id") == "zip-good" and j.get("restart") is True
      and j.get("message") == "Added, and switched off. Look it over, switch it on, then restart CardForge.", f"{r.status_code} {j}")
d = os.path.join(DATA, "plugins", "zip-good")
check("its files are in DATA_DIR/plugins/<id>/", all(os.path.isfile(os.path.join(d, *p.split("/"))) for p in ("plugin.json", "plugin.py", "static/a.js")))
check("no temporary folder is left", not [n for n in os.listdir(DATA) if n.startswith(".plugin-")], str(os.listdir(DATA)))
row = next((p for p in c.get("/api/plugins").json() if p["id"] == "zip-good"), None)
check("the list reports it as installed_pending (not loaded in this run)", bool(row) and row["installed_pending"] is True and row["removable"] is True and not row["failed"] and row["name"] == "Zip zip-good", str(row))
check("it arrives switched off, with its fingerprint recorded (and not switched on)", row["enabled"] is False and row["wanted"] is False and row["status"] == "off" and row["trusted"] is True
      and plugins.trusted_record("zip-good").get("sha256") == row["fingerprint"] and len(row["fingerprint"]) == 64 and plugins.is_enabled("zip-good") is False, str(row))
check("it is not loaded and nothing was imported", plugins.get("zip-good") is None and "cardforge_plugins.zip-good" not in sys.modules)
check("built-in plugins are listed as not pending and not removable", all(p["installed_pending"] is False and p["removable"] is False for p in c.get("/api/plugins").json() if p["id"] == "cbs"))

r = post(build(files_for("zip-folder"), prefix="some-other-name/"))
check("a zip with everything in one folder installs (the folder's name is ignored; the id comes from plugin.json)",
      r.status_code == 200 and r.json()["id"] == "zip-folder" and os.path.isfile(os.path.join(DATA, "plugins", "zip-folder", "plugin.json"))
      and not os.path.exists(os.path.join(DATA, "plugins", "some-other-name")), r.text[:100])

junk = dict(files_for("zip-mac"), **{"__MACOSX/._plugin.json": "junk", ".DS_Store": "junk", "static/._a.js": "junk"})
r = post(build(junk))
check("Finder's __MACOSX, .DS_Store and ._ files are left out", r.status_code == 200 and sorted(os.listdir(os.path.join(DATA, "plugins", "zip-mac"))) == ["plugin.json", "plugin.py", "static"]
      and os.listdir(os.path.join(DATA, "plugins", "zip-mac", "static")) == ["a.js"], r.text[:100])

# ------------------------------------------------------------ atomic move
real_rename, seen = os.rename, {}


def spy(src, dst, *a, **k):
    if str(dst).startswith(os.path.join(DATA, "plugins") + os.sep):
        seen["dest_before"] = os.path.exists(dst)
        seen["src_whole"] = sorted(os.listdir(src))
    return real_rename(src, dst, *a, **k)


os.rename = spy
try:
    r = post(build(files_for("zip-atomic")))
finally:
    os.rename = real_rename
check("the plugin is moved in with one rename of a finished folder", r.status_code == 200 and seen.get("dest_before") is False and seen.get("src_whole") == ["plugin.json", "plugin.py", "static"], str(seen))


def failing(src, dst, *a, **k):
    if str(dst).startswith(os.path.join(DATA, "plugins") + os.sep):
        raise OSError("disk says no")
    return real_rename(src, dst, *a, **k)


before = listing()
os.rename = failing
try:
    r = post(build(files_for("zip-nomove")))
finally:
    os.rename = real_rename
check("if the move fails nothing is left behind", r.status_code == 500 and listing() == before and not os.path.exists(os.path.join(DATA, "plugins", "zip-nomove")), f"{r.status_code} {r.text[:80]}")

# ------------------------------------------------------------ unsafe paths
refused("a ../ path (zip-slip)", build({**files_for("zip-slip"), "../evil.py": "x"}), ("goes up or out",))
refused("a ../ path inside the folder layout", build({**files_for("zip-slip"), "../evil.py": "x"}, prefix="top/"), ("goes up or out",))
refused("a path that climbs out in the middle", build({**files_for("zip-slip"), "static/../../evil.py": "x"}), ("goes up or out",))
refused("an absolute path", build({**files_for("zip-abs"), "/etc/evil.py": "x"}), ("top of a drive",))
refused("a drive-letter path", build({**files_for("zip-abs"), "C:/evil.py": "x"}), ("top of a drive",))
refused("a backslash in a path", build({**files_for("zip-bs"), "static\\..\\..\\evil.py": "x"}), ("backslash",))
refused("a double slash / dot part", build({**files_for("zip-dot"), "static/./a2.js": "x"}), ("goes up or out",))

b = io.BytesIO()
with zipfile.ZipFile(b, "w") as z:
    for n, t in files_for("zip-link").items():
        z.writestr(n, t)
    zi = zipfile.ZipInfo("static/link.js")
    zi.create_system = 3
    zi.external_attr = 0o120777 << 16
    z.writestr(zi, "/etc/passwd")
refused("a symlink entry", b.getvalue(), ("link",))

b = io.BytesIO()
with zipfile.ZipFile(b, "w") as z:
    for n, t in files_for("zip-dev").items():
        z.writestr(n, t)
    zi = zipfile.ZipInfo("static/fifo")
    zi.create_system = 3
    zi.external_attr = 0o010644 << 16
    z.writestr(zi, "")
refused("an entry that is not a plain file (a fifo)", b.getvalue(), ("not a plain file",))

nul = build({**files_for("zip-nul"), "static/aXb.js": "x"})
refused("a NUL in a file name", patch_bytes(nul, b"aXb.js", b"a\x00b.js"), ("hidden character",))

enc = build(files_for("zip-enc"))
enc = enc.replace(b"PK\x03\x04\x14\x00\x00\x00", b"PK\x03\x04\x14\x00\x01\x00", 1).replace(b"PK\x01\x02\x14\x03\x14\x00\x00\x00", b"PK\x01\x02\x14\x03\x14\x00\x01\x00", 1)
refused("an encrypted entry", enc, ("password",))


def dup_zip():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, t in files_for("zip-dup").items():
            z.writestr(n, t)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # zipfile warns about the duplicate name, which is the point
            z.writestr("plugin.py", "second")
    return b.getvalue()


refused("two entries with the same name", dup_zip(), ("twice",))

# ------------------------------------------------------------ size and count limits
old = (plugininstall.MAX_ZIP, plugininstall.MAX_UNPACKED, plugininstall.MAX_FILES)
plugininstall.MAX_ZIP = 2000
refused("a zip over the size limit", build({**files_for("zip-big"), "static/big.bin": os.urandom(5000)}), ("at most",), 413)
plugininstall.MAX_ZIP = old[0]
plugininstall.MAX_UNPACKED = 3000
refused("a zip that unpacks to too much (small zip, big content)", build({**files_for("zip-bomb"), "static/zeros.bin": b"\0" * 200000}), ("unpacks to", "at most"), 413)
plugininstall.MAX_UNPACKED = old[1]
plugininstall.MAX_FILES = 5
refused("too many files", build({**files_for("zip-many"), **{f"static/f{i}.js": "x" for i in range(5)}}), ("at most 5",))
plugininstall.MAX_FILES = old[2]
check("the limits are what the message says (20 MB zip, 60 MB unpacked, 500 files)", old == (20 * 1024 * 1024, 60 * 1024 * 1024, 500), str(old))

# ------------------------------------------------------------ the upload is read as a stream, with the limit checked early
import asyncio  # noqa: E402
from starlette.requests import Request  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from app import pluginroutes  # noqa: E402

CHUNK = 1 << 20


def fake_request(chunks, headers, counter):
    """A Request whose body is read chunk by chunk from `chunks`; counter["n"] counts the chunks the endpoint took."""
    it = iter(chunks)

    async def receive():
        try:
            data = next(it)
        except StopIteration:
            return {"type": "http.request", "body": b"", "more_body": False}
        counter["n"] += 1
        return {"type": "http.request", "body": data, "more_body": True}
    from app import auth  # the endpoint also wants a real login (a password is set above): send this client's own session cookie
    hs = [(k.lower().encode(), v.encode()) for k, v in {**OWN, **headers, "cookie": auth.COOKIE + "=" + auth.make_session()}.items()]
    return Request({"type": "http", "method": "POST", "path": "/api/plugins/install", "headers": hs, "query_string": b""}, receive)


def call(chunks, headers):
    n = {"n": 0}
    before = listing()
    try:
        r = asyncio.run(pluginroutes.api_plugin_install(fake_request(chunks, headers, n)))
        return 200, n["n"], r, listing() == before
    except HTTPException as ex:
        return ex.status_code, n["n"], ex.detail, listing() == before


def endless(total_chunks):
    for _ in range(total_chunks):
        yield b"\0" * CHUNK


limit_mb = plugininstall.MAX_ZIP // CHUNK
code, n, msg, clean = call(endless(5000), {"content-length": str(plugininstall.MAX_ZIP)})
check("a body that keeps coming past the limit stops being read just after it (chunks taken, not 5000)", code in (400, 413) and limit_mb <= n <= limit_mb + 2 and clean, f"{code} chunks={n} clean={clean}")
code, n, msg, clean = call(endless(5000), {"content-length": "100"})
check("a small Content-Length with a huge body stops at once", code == 400 and n <= 2 and clean, f"{code} chunks={n} clean={clean}")
code, n, msg, clean = call(endless(5000), {})
check("no Content-Length is refused before anything is read", code == 411 and n == 0 and clean, f"{code} chunks={n} clean={clean}")
for bad in ("abc", "-5", "1.5", "0x10"):
    code, n, msg, clean = call(endless(5), {"content-length": bad})
    check(f"a Content-Length of {bad!r} is refused before anything is read", code == 400 and n == 0 and clean, f"{code} chunks={n}")
code, n, msg, clean = call(endless(5), {"content-length": str(plugininstall.MAX_ZIP + 1)})
check("a Content-Length over the limit is refused before anything is read", code == 413 and n == 0 and clean, f"{code} chunks={n}")
good = build(files_for("zip-streamed"))
code, n, msg, clean = call([good], {"content-length": str(len(good))})
check("a body in the stated size still installs (read from the stream)", code == 200 and os.path.isdir(os.path.join(DATA, "plugins", "zip-streamed")), f"{code} {msg}")
c.delete("/api/plugins/zip-streamed", headers=OWN)
before = listing()
r = c.post("/api/plugins/install", content=b"x" * 1000, headers={"Content-Type": "application/zip", "Content-Length": str(50 * 1024 * 1024), **OWN})
check("a request that says it is huge is refused (through the server)", r.status_code == 413 and listing() == before, f"{r.status_code}")
plugininstall.MAX_ZIP = 2000
refused("a zip over the size limit", build({**files_for("zip-big"), "static/big.bin": os.urandom(5000)}), ("at most",), 413)
plugininstall.MAX_ZIP = old[0]
check("the limits are what the message says (20 MB zip, 60 MB unpacked, 500 files)", old == (20 * 1024 * 1024, 60 * 1024 * 1024, 500), str(old))
no_tmp_spool = not [n for n in os.listdir(DATA) if n.startswith(".plugin-")]
check("no temporary folder is left after the stream tests", no_tmp_spool, str(os.listdir(DATA)))

# ------------------------------------------------------------ another site's page cannot do this
before = listing()
body, ct = build(files_for("zip-csrf")), {"Content-Type": "application/zip"}
r = c.post("/api/plugins/install", content=body, headers=ct)
check("install without the X-CardForge header is refused (403, nothing written)", r.status_code == 403 and listing() == before, f"{r.status_code}")
r = c.post("/api/plugins/install", files={"file": ("p.zip", body, "application/zip")})
check("a plain cross-site style form upload (multipart, no header) is refused", r.status_code in (403, 411, 422) and listing() == before, f"{r.status_code}")
r = c.post("/api/plugins/install", content=body, headers={**ct, **OWN, "Sec-Fetch-Site": "cross-site"})
check("install marked cross-site by the browser is refused even with the header", r.status_code == 403 and listing() == before, f"{r.status_code}")
r = c.post("/api/plugins/install", content=body, headers={**ct, **OWN, "Sec-Fetch-Site": "same-site"})
check("install marked same-site (a sibling address) is refused", r.status_code == 403 and listing() == before, f"{r.status_code}")
r = c.post("/api/plugins/install", content=body, headers={**ct, "X-CardForge": "0"})
check("install with the wrong header value is refused", r.status_code == 403 and listing() == before, f"{r.status_code}")
r = c.post("/api/plugins/install", content=body, headers={**ct, **OWN, "Sec-Fetch-Site": "same-origin"})
check("install marked same-origin with the header works", r.status_code == 200 and os.path.isdir(os.path.join(DATA, "plugins", "zip-csrf")), f"{r.status_code} {r.text[:80]}")
r = c.delete("/api/plugins/zip-csrf")
check("Remove without the header is refused and removes nothing", r.status_code == 403 and os.path.isdir(os.path.join(DATA, "plugins", "zip-csrf")), f"{r.status_code}")
r = c.delete("/api/plugins/zip-csrf", headers={**OWN, "Sec-Fetch-Site": "cross-site"})
check("Remove marked cross-site is refused", r.status_code == 403 and os.path.isdir(os.path.join(DATA, "plugins", "zip-csrf")), f"{r.status_code}")
r = c.post("/api/plugins/cbs/enabled", json={"enabled": False})
check("the on/off switch without the header is refused and changes nothing", r.status_code == 403 and plugins.is_enabled("cbs"), f"{r.status_code}")
r = c.post("/api/plugins/cbs/enabled", json={"enabled": True}, headers=OWN)
check("the on/off switch with the header works", r.status_code == 200, f"{r.status_code}")
c.delete("/api/plugins/zip-csrf", headers=OWN)

# a refusal on a fresh DATA_DIR must not even create the plugins folder (a new, empty data folder, checked in a separate process)
import subprocess  # noqa: E402
fresh = tempfile.mkdtemp(prefix="cfplugfresh_")
code_ = r"""
import io, os, sys, zipfile, contextlib
os.environ["DATA_DIR"] = sys.argv[1]; os.environ["SETUP_CODE"] = "ABC123"
sys.path.insert(0, sys.argv[2])
with contextlib.redirect_stdout(io.StringIO()):
    from app import main
    from starlette.testclient import TestClient
    c = TestClient(main.app); c.__enter__()
c.post("/api/setup/verify", json={"code": "ABC123"}, headers={"X-CardForge": "1"}); main.settings.save({"SETUP_DONE": "1"})
c.put("/api/auth/password", json={"password": "correct horse"}, headers={"X-CardForge": "1"})  # install needs a real login
b = io.BytesIO()
with zipfile.ZipFile(b, "w") as z:
    z.writestr("plugin.json", "{}"); z.writestr("../evil.py", "x")
r = c.post("/api/plugins/install", content=b.getvalue(), headers={"Content-Type": "application/zip", "X-CardForge": "1"})
print(r.status_code, os.path.exists(os.path.join(sys.argv[1], "plugins")), sorted(os.listdir(sys.argv[1])))
"""
out = subprocess.run([sys.executable, "-I", "-c", code_, fresh, os.path.dirname(os.path.dirname(os.path.abspath(main.__file__)))], capture_output=True, text=True).stdout.strip().splitlines()[-1]
check("a refused zip on a fresh DATA_DIR never creates the plugins folder and leaves no temporary folder", out.startswith("400 False") and ".plugin-" not in out, out)
__import__('shutil').rmtree(fresh, ignore_errors=True)

# ------------------------------------------------------------ what is inside
refused("no plugin.json (at the top)", build({"plugin.py": "x", "static/a.js": "x"}), ("no plugin.json",))
refused("no plugin.json (in a folder)", build({"plugin.py": "x"}, prefix="top/"), ("no plugin.json",))
refused("two folders and no plugin.json at the top", build({"a/plugin.json": "{}", "b/x.txt": "x"}), ("more than one folder",))
refused("a plugin.json that is not JSON", build({**files_for("zip-bad"), "plugin.json": "{nope"}), ("plugin.json can't be read",))
refused("a plugin.json nested 100000 deep", build({**files_for("zip-deep"), "plugin.json": "[" * 100000 + "]" * 100000}), ("plugin.json can't be read",))
refused("a plugin.json that is a list", build({**files_for("zip-bad"), "plugin.json": "[1]"}), ("one JSON object",))
refused("an id that is not kebab-case", build(files_for("Not Kebab")), ("lower-case words",))
refused("an id with a newline on the end (cbs)", build(files_for("cbs\n")), ("lower-case words",))
refused("an id with a newline on the end (appletv)", build(files_for("appletv\n")), ("lower-case words",))
refused("an id with a newline on the end (new name)", build(files_for("zip-nl\n")), ("lower-case words",))
refused("an id with a path in it", build(files_for("../../evil")), ("lower-case words",))
refused("a missing name", build(files_for("zip-noname", name=None)), ('"name" is missing',))
refused("a newer plugin api than CardForge offers", build(files_for("zip-newer", api=2)), ("needs plugin version 2", "offers 1"))
refused("a script that is not in the zip", build(files_for("zip-nojs", scripts=["gone.js"])), ("gone.js",))
refused("a python file that is not in the zip", build({k: v for k, v in files_for("zip-nopy").items() if k != "plugin.py"}), ("plugin.py", "not in the zip"))
refused("a python path that leaves the folder", build(files_for("zip-pyout", python="../x.py")), ("inside the plugin folder",))
refused("an id CardForge keeps for its own routes", build(files_for("sources")), ("kept by CardForge",))

# ------------------------------------------------------------ not a zip
refused("an upload that is not a zip", b"just some text, not a zip", ("isn't a zip",))
refused("an empty upload", b"", ("empty",))
refused("a zip with nothing in it", (lambda b: (zipfile.ZipFile(b, "w").close(), b.getvalue())[1])(io.BytesIO()), ("empty",))

# ------------------------------------------------------------ duplicates
refused("the id of a built-in plugin", build(files_for("cbs")), ("comes with CardForge",))
refused("the id of a plugin already installed", build(files_for("zip-good")), ("already installed", "use replace"))
os.makedirs(os.path.join(DATA, "plugins", "by-hand"))
refused("a folder already there by that name, loaded or not", build(files_for("by-hand")), ("already installed",))
os.rmdir(os.path.join(DATA, "plugins", "by-hand"))
check("the plugin that was already installed is untouched by the refused ones",
      json.load(open(os.path.join(DATA, "plugins", "zip-good", "plugin.json")))["id"] == "zip-good")

# ------------------------------------------------------------ Remove
def delete(pid, client=None):
    return (client or c).delete("/api/plugins/" + pid, headers=OWN)


# something of his that must survive: other settings in plugins.json, another added plugin, a file beside the plugins folder
plugins.set_enabled("zip-rm-keep", False)
plugins.set_enabled("cbs", False)
r = post(build(files_for("zip-rm")))
plugins.set_enabled("zip-rm", False)
os.makedirs(os.path.join(DATA, "shows"), exist_ok=True)
open(os.path.join(DATA, "shows", "1.json"), "w").write("{}")
os.makedirs(os.path.join(DATA, "plugins", "zip-rm", "data"))
open(os.path.join(DATA, "plugins", "zip-rm", "data", "own.txt"), "w").write("the plugin's own file")
state_before = json.load(open(os.path.join(DATA, "plugins.json")))
others_before = [x for x in listing() if "zip-rm" not in x.split(os.sep)[-3:] and not x.endswith("zip-rm")]
# a loaded plugin record, to see that a removed one stops counting at once
plugins._plugins["zip-rm"] = plugins._record("zip-rm", os.path.join(DATA, "plugins", "zip-rm"), "added")
r = delete("zip-rm")
check("Remove deletes an added plugin's folder", r.status_code == 200 and r.json().get("ok") is True and not os.path.exists(os.path.join(DATA, "plugins", "zip-rm")), f"{r.status_code} {r.text[:80]}")
others_after = [x for x in listing() if "zip-rm" not in x.split(os.sep)[-3:] and not x.endswith("zip-rm")]
check("nothing else on disk changed (other plugins, shows, plugins.json's file)", others_before == others_after, f"{set(others_before) ^ set(others_after)}")
state_after = json.load(open(os.path.join(DATA, "plugins.json")))
check("plugins.json only lost that plugin's entry", state_after == {k: v for k, v in state_before.items() if k != "zip-rm"} and "zip-rm" not in state_after and state_after.get("cbs", {}).get("enabled") is False, str(state_after))
check("a removed plugin is no longer loaded or listed", plugins.get("zip-rm") is None and not any(p["id"] == "zip-rm" for p in c.get("/api/plugins").json()))
check("the other added plugin and his shows file are still there", os.path.isfile(os.path.join(DATA, "plugins", "zip-good", "plugin.json")) and os.path.isfile(os.path.join(DATA, "shows", "1.json")))
check("no temporary folder is left after a removal", not [n for n in os.listdir(DATA) if n.startswith(".plugin-")], str(os.listdir(DATA)))
r = post(build(files_for("zip-rm")))
check("after Remove the same id can be added again", r.status_code == 200, f"{r.status_code} {r.text[:80]}")
delete("zip-rm")
plugins.set_enabled("cbs", True)

before = listing()
state_before = open(os.path.join(DATA, "plugins.json")).read()
r = delete("cbs")
check("Remove refuses a built-in plugin", r.status_code == 400 and "comes with CardForge" in r.json()["error"] and plugins.get("cbs")["where"] == "built in", f"{r.status_code} {r.text[:90]}")
r = delete("no-such-plugin")
check("Remove refuses an unknown id", r.status_code == 404, f"{r.status_code} {r.text[:80]}")
# a built-in's id with a folder of that name added by hand: still refused, the added folder is left alone
os.makedirs(os.path.join(DATA, "plugins", "bbc"))
r = delete("bbc")
check("Remove refuses an added folder that has a built-in's id", r.status_code == 400 and os.path.isdir(os.path.join(DATA, "plugins", "bbc")), f"{r.status_code}")
os.rmdir(os.path.join(DATA, "plugins", "bbc"))
outside = os.path.join(tmp, "outside")
os.makedirs(outside)
open(os.path.join(outside, "keep.txt"), "w").write("his file")
os.symlink(outside, os.path.join(DATA, "plugins", "linked-out"))
r = delete("linked-out")
check("Remove refuses a plugin folder that is a link, and does not touch where it points", r.status_code == 400 and os.path.isfile(os.path.join(outside, "keep.txt")) and os.path.islink(os.path.join(DATA, "plugins", "linked-out")), f"{r.status_code} {r.text[:90]}")
os.remove(os.path.join(DATA, "plugins", "linked-out"))
bad = {}
for tricky in ("%2e%2e", "%2e%2e%2fzip-good", "..%2f..%2fshows", "zip-good%2f..%2f..", "%2fetc", "Zip-Good", "zip good", "zip-good%00", "-x", "x--y", "%5c..%5cshows", "a%2fb", "."):
    rr = delete(tricky)
    bad[tricky] = rr.status_code
check("Remove refuses ids with path tricks (and removes nothing)", all(v in (400, 404, 405) for v in bad.values()) and listing() == before and open(os.path.join(DATA, "plugins.json")).read() == state_before, str(bad))
for nl in ("cbs%0A", "appletv%0A", "zip-good%0A"):
    rr = delete(nl)
    check(f"Remove refuses an id with a newline on the end ({nl})", rr.status_code in (400, 404) and "not a plugin name" in rr.text.lower() or rr.status_code in (404, 405), f"{rr.status_code} {rr.text[:60]}")
check("a newline id removed nothing", listing() == before and os.path.isdir(os.path.join(DATA, "plugins", "zip-good")))
check("Remove needs the login (401 without it)", delete("zip-good", other).status_code == 401 and os.path.isdir(os.path.join(DATA, "plugins", "zip-good")))

# ------------------------------------------------------------ code the fingerprint and the scan skip
refused("a top-level data folder", build({**files_for("zip-data"), "data/x.txt": "x"}), ("data folder",))
refused("a top-level data folder inside one outer folder", build({**files_for("zip-data2"), "data/x.txt": "x"}, prefix="outer/"), ("data folder",))
refused("a __pycache__ folder", build({**files_for("zip-pyc"), "__pycache__/plugin.cpython-312.pyc": b"x"}), ("compiled",))
refused("a __pycache__ folder deeper down", build({**files_for("zip-pyc2"), "static/__pycache__/x.txt": "x"}), ("compiled",))
refused("a .pyc file", build({**files_for("zip-pyc3"), "helper.pyc": b"x"}), ("compiled",))
refused("a .pyo file", build({**files_for("zip-pyc4"), "static/helper.PYO": b"x"}), ("compiled",))
refused("a plugin.json whose python file is in data/", build({**files_for("zip-pydata", python="data/plugin.py"), "data/plugin.py": "x"}), ("data",))
refused("a python path that goes through data/ with ..", build({**files_for("zip-pydata2", python="static/../data/p.py"), "static/a.js": "x", "p2.py": "x"}), ("data",))

# ------------------------------------------------------------ login
before = listing()
r1 = post(build(files_for("zip-auth")), client=other)
check("install needs the login (401 without it)", r1.status_code == 401 and listing() == before, str(r1.status_code))

if fails:
    print(f"\n{len(fails)} FAILED: " + "; ".join(fails))
    sys.exit(1)
print("\nall plugin zip tests passed")
