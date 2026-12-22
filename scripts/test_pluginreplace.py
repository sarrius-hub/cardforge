"""Tests for Replace on an added plugin (app/plugininstall.py replace(), app/pluginroutes.py POST /api/plugins/{id}/replace): python3 scripts/test_pluginreplace.py
Uses a temporary DATA_DIR and zips built here. Replace deletes nothing: the old folder moves to DATA_DIR/backups/. A marker file written by the new
plugin.py (if it were ever imported) proves a replaced plugin is never imported. Note: a JSON number 1.10 arrives as 1.1 (the loader does str(version)),
so versions here are strings."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import zipfile

here = os.path.dirname(os.path.abspath(__file__))
if os.path.isdir(os.path.join(here, "..", "app")):
    sys.path.insert(0, os.path.join(here, ".."))
os.environ["SETUP_CODE"] = "ABC123"
for k in ("SONARR_URL", "SONARR_API_KEY", "RESET_PASSWORD", "CARDFORGE_SAFE_MODE", "APP_VERSION"):  # APP_VERSION: the image sets it, and a start-up backup would make backups/
    os.environ.pop(k, None)
tmp = tempfile.mkdtemp(prefix="cfplugrep_")
DATA = os.path.join(tmp, "data")
os.environ["DATA_DIR"] = DATA
os.makedirs(DATA)
MARK = os.path.join(tmp, "imported-marker")

from starlette.testclient import TestClient  # noqa: E402

fails = []


def check(label, ok, extra=""):
    print(("ok    " if ok else "FAIL  ") + label + (f"  [{extra}]" if extra else ""))
    if not ok:
        fails.append(label)


with contextlib.redirect_stdout(io.StringIO()):
    from app import activitylog, main, plugininstall, plugins, pluginsafety
    import extplugins  # the ten plugins live in external-plugins/ now; loaded as "built in" so the built-in rules are still checked
    extplugins.load(main.app)
    c = TestClient(main.app)
    c.__enter__()
c.post("/api/setup/verify", json={"code": "ABC123"}, headers={"X-CardForge": "1"})
main.settings.save({"SETUP_DONE": "1"})
c.put("/api/auth/password", json={"password": "correct horse"}, headers={"X-CardForge": "1"})
other = TestClient(main.app)  # no cookie: not logged in
OWN = {"X-CardForge": "1"}
PLUG = os.path.join(DATA, "plugins")


def listing(root=None):
    out = []
    for r, dirs, files in os.walk(root or DATA):
        out += [os.path.join(r, n) for n in dirs + files]
    return sorted(out)


def snap(folder):
    """{relative path: bytes or ('link', target)} of a folder."""
    out = {}
    for r, dirs, files in os.walk(folder):
        for n in dirs + files:
            p = os.path.join(r, n)
            rel = os.path.relpath(p, folder)
            out[rel] = ("link", os.readlink(p)) if os.path.islink(p) else (None if os.path.isdir(p) else open(p, "rb").read())
    return out


def files_for(pid, version="1.0", py="def register(api):\n    pass\n", **extra):
    m = {"id": pid, "name": "Rep " + pid, "version": version, "api": 1, "provides": ["an image source: Test"]}
    m.update(extra)
    return {"plugin.json": json.dumps(m), "plugin.py": py, "static/a.js": "window.x = 1;\n"}


def build(entries, prefix=""):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for n, d in entries.items():
            z.writestr(prefix + n, d)
    return b.getvalue()


def add(pid, version="1.0", **kw):
    r = c.post("/api/plugins/install", content=build(files_for(pid, version, **kw)), headers={"Content-Type": "application/zip", **OWN})
    assert r.status_code == 200, r.text
    return os.path.join(PLUG, pid)


def rep(pid, data, query="", client=None, headers=None):
    return (client or c).post(f"/api/plugins/{pid}/replace{query}", content=data, headers={"Content-Type": "application/zip", **(OWN if headers is None else headers)})


def dry(pid, data):
    return rep(pid, data, "?check=1")


def real(pid, data, expect, confirm=False):
    return rep(pid, data, f"?expect={expect}" + ("&confirm=1" if confirm else ""))


def err(r):
    return r.json().get("error", "") if r.headers.get("content-type", "").startswith("application/json") else r.text


def state():
    p = os.path.join(DATA, "plugins.json")
    return json.load(open(p)) if os.path.isfile(p) else {}


def leftovers():
    return [n for n in os.listdir(DATA) if n.startswith(".plugin-")]


# ------------------------------------------------------------ version comparison
cv = plugininstall.compare_versions
check("newer / same / older by number", cv("1.0", "1.1") == "newer" and cv("1.1", "1.1") == "same" and cv("1.2", "1.1") == "older" and cv("1.9", "1.10") == "newer")
check("1.2 and 1.2.0 are the same; 1.2 and 1.2.1 differ", cv("1.2", "1.2.0") == "same" and cv("1.2.0", "1.2") == "same" and cv("1.2", "1.2.1") == "newer")
check("+build is ignored; - splits like a dot", cv("1.0+a", "1.0+b") == "same" and cv("1.0-1", "1.0-2") == "newer" and cv("2.0.0+x", "1.9") == "older")
check("anything not all-numbers is unknown", all(cv(a, b) == "unknown" for a, b in (("1.0", "1.0-beta"), ("beta", "1.0"), ("1.0", ""), ("1..0", "1.0"), (None, "1.0"), ("1.0", "v2"), ("1", "١"), ("1" * 200, "1"))))
check("the version in a backup folder name is cleaned", plugininstall._safe_version("1.0") == "1.0" and plugininstall._safe_version("../../x") == "unknown" and plugininstall._safe_version("a b/c") == "a_b_c"
      and plugininstall._safe_version("x" * 100) == "x" * 40 and plugininstall._safe_version("") == "unknown" and plugininstall._safe_version(None) == "unknown" and plugininstall._safe_version("1..2") == "unknown")

# ------------------------------------------------------------ the dry run changes nothing
old = add("rep-a", "1.0")
open(os.path.join(old, "static", "extra.txt"), "w").write("his edit")  # in the folder, so the fingerprint is of what is really there
plugins.trust("rep-a", pluginsafety.fingerprint(old, fresh=True))
os.makedirs(os.path.join(old, "data", "sub"))
open(os.path.join(old, "data", "own.txt"), "w").write("the plugin's own file")
open(os.path.join(old, "data", "sub", "deep.txt"), "w").write("deep")
secret = os.path.join(tmp, "outside-secret.txt")
open(secret, "w").write("not part of the plugin")
os.symlink(secret, os.path.join(old, "data", "link-out"))
plugins.set_enabled("rep-a", True)  # was on
plugins.set_enabled("rep-keep", True)
st = state()
st["rep-a"]["extra_key"] = "kept"
json.dump(st, open(os.path.join(DATA, "plugins.json"), "w"))
plugins.used_by()  # the app makes its recipes and postertemplates folders the first time templates are looked at (on his server they exist): not part of what Replace does
before, state_before, old_snap = listing(), open(os.path.join(DATA, "plugins.json")).read(), snap(old)
newzip = build(files_for("rep-a", "1.1", py=f"open({MARK!r}, 'w').write('imported')\ndef register(api):\n    pass\n"))
r = dry("rep-a", newzip)
j = r.json()
fp_old = pluginsafety.fingerprint(old, fresh=True)
check("dry run answers what would happen", r.status_code == 200 and j.get("id") == "rep-a" and j.get("name") == "Rep rep-a" and j.get("old_version") == "1.0" and j.get("new_version") == "1.1"
      and j.get("relation") == "newer" and j.get("old_fingerprint") == fp_old and j.get("was_on") is True and j.get("used_by_count") == 0, str(j))
check("dry run changes nothing (no backups folder, no leftovers, same files, same plugins.json)", listing() == before and open(os.path.join(DATA, "plugins.json")).read() == state_before and snap(old) == old_snap
      and not os.path.exists(os.path.join(DATA, "backups")) and not leftovers(), str(set(listing()) ^ set(before)))
for v, rel in (("1.0", "same"), ("0.9", "older"), ("1.0.0", "same"), ("2-beta", "unknown")):
    jj = dry("rep-a", build(files_for("rep-a", v))).json()
    check(f"dry run relation for {v}: {rel}", jj.get("relation") == rel, str(jj))
jj = dry("rep-a", b"".join([build({**files_for("rep-a"), "plugin.json": '{"id": "rep-a", "name": "N", "version": 1.10, "api": 1}'})])).json()
check("a JSON number 1.10 arrives as the text 1.1 (the loader's str(version)), so it is newer than 1.0 and not 1.10", jj.get("new_version") == "1.1" and jj.get("relation") == "newer", str(jj))
check("a byte-identical zip is the same version: dry run says so", dry("rep-a", build(files_for("rep-a", "1.0"))).json().get("relation") == "same")

# ------------------------------------------------------------ refusals (nothing changes)
def refuses(label, r, words=(), status=None):
    ok = r.status_code >= 400 and (status is None or r.status_code == status) and all(w.lower() in err(r).lower() for w in words)
    check("refused: " + label, ok and listing() == before and open(os.path.join(DATA, "plugins.json")).read() == state_before and snap(old) == old_snap and not leftovers(), f"{r.status_code} {err(r)[:110]!r}")


refuses("the zip is for another id", dry("rep-a", build(files_for("rep-b", "2.0"))), ("rep-b", "not"), 400)
refuses("the zip is for another id (real call)", real("rep-a", build(files_for("rep-b", "2.0")), fp_old), ("rep-b",), 400)
refuses("a built-in plugin", dry("cbs", build(files_for("cbs", "9.0"))), ("comes with CardForge",), 400)
refuses("a plugin that is not installed", dry("rep-none", build(files_for("rep-none", "9.0"))), ("no such plugin",), 404)
refuses("a name that is not an id", dry("Bad_Id", build(files_for("rep-a", "9.0"))), (), None)
outside = os.path.join(tmp, "outside-dir")
os.makedirs(outside)
open(os.path.join(outside, "keep.txt"), "w").write("his file")
os.symlink(outside, os.path.join(PLUG, "rep-link"))
before, o_snap = listing(), snap(outside)
refuses("a plugin folder that is a link", dry("rep-link", build(files_for("rep-link", "2.0"))), ("link",), 400)
check("the link and where it points are untouched", os.path.islink(os.path.join(PLUG, "rep-link")) and snap(outside) == o_snap)
os.remove(os.path.join(PLUG, "rep-link"))
before = listing()
refuses("not a zip", dry("rep-a", b"just text"), ("zip",), 400)
refuses("a zip with a top-level data folder", dry("rep-a", build({**files_for("rep-a", "2.0"), "data/x": "x"})), ("data folder",), 400)
refuses("real call without expect", rep("rep-a", newzip, "?confirm=1"), ("check",), None)
refuses("real call with an expect that does not match (409)", real("rep-a", newzip, "0" * 64), ("changed",), 409)
refuses("an older zip without confirm (409)", real("rep-a", build(files_for("rep-a", "0.9")), fp_old), ("not newer",), 409)
refuses("the same version without confirm (409)", real("rep-a", build(files_for("rep-a", "1.0.0")), fp_old), ("not newer",), 409)
refuses("an unknown version without confirm (409)", real("rep-a", build(files_for("rep-a", "2-beta")), fp_old), ("not newer",), 409)
check("the marker was never written by any of these", not os.path.exists(MARK))
before = listing()
refuses("not logged in (401)", rep("rep-a", newzip, "?check=1", client=other), (), 401)
# the folder changes between the dry run and the real call
open(os.path.join(old, "static", "extra.txt"), "w").write("changed meanwhile")
before, old_snap = listing(), snap(old)
refuses("the installed files changed since the check (409)", real("rep-a", newzip, fp_old), ("changed",), 409)
open(os.path.join(old, "static", "extra.txt"), "w").write("his edit")
before, old_snap = listing(), snap(old)

# ------------------------------------------------------------ login rules
no_header = rep("rep-a", newzip, "?check=1", headers={})
check("without the X-CardForge header: refused (403)", no_header.status_code == 403 and listing() == before, str(no_header.status_code))
x = rep("rep-a", newzip, "?check=1", headers={**OWN, "Sec-Fetch-Site": "cross-site"})
check("marked cross-site by the browser: refused", x.status_code == 403 and listing() == before)
fake_session = TestClient(main.app)
fake_session.cookies.set("cardforge_session", "forged")
check("a made-up cookie is not a login", rep("rep-a", newzip, "?check=1", client=fake_session).status_code in (401, 403) and listing() == before)
# first-run setup: the wizard's setup code alone must NOT be enough (it is for install, not for Replace)
fresh = tempfile.mkdtemp(prefix="cfplugrepfresh_")
code_ = r"""
import io, os, sys, json, zipfile, contextlib
os.environ["DATA_DIR"] = sys.argv[1]; os.environ["SETUP_CODE"] = "ABC123"
sys.path.insert(0, sys.argv[2])
with contextlib.redirect_stdout(io.StringIO()):
    from app import main
    from starlette.testclient import TestClient
    c = TestClient(main.app); c.__enter__()
def z(v):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as f:
        f.writestr("plugin.json", json.dumps({"id": "wiz-r", "name": "W", "version": v, "api": 1})); f.writestr("plugin.py", "def register(api):\n    pass\n")
    return b.getvalue()
H = {"Content-Type": "application/zip", "X-CardForge": "1", "X-Setup-Code": "ABC123"}
a = c.post("/api/plugins/install", content=z("1.0"), headers=H)
before = sorted(os.listdir(os.path.join(sys.argv[1], "plugins", "wiz-r")))
r1 = c.post("/api/plugins/wiz-r/replace?check=1", content=z("2.0"), headers=H)
fp = "0" * 64
r2 = c.post("/api/plugins/wiz-r/replace?confirm=1&expect=" + fp, content=z("2.0"), headers=H)
v = json.load(open(os.path.join(sys.argv[1], "plugins", "wiz-r", "plugin.json")))["version"]
print(a.status_code, r1.status_code, r2.status_code, v, os.path.exists(os.path.join(sys.argv[1], "backups")))
"""
out = subprocess.run([sys.executable, "-I", "-c", code_, fresh, os.path.dirname(os.path.dirname(os.path.abspath(main.__file__)))], capture_output=True, text=True).stdout.strip().splitlines()[-1]
check("while setup is open the setup code adds a plugin, but does not let Replace through (403, 403, still 1.0, no backups)", out == "200 403 403 1.0 False", out)
__import__("shutil").rmtree(fresh, ignore_errors=True)

# ------------------------------------------------------------ a failed second move puts the old plugin back
real_rename = os.rename
loaded = plugins._record("rep-a", old, "added")
plugins._plugins["rep-a"] = loaded
before, state_before, old_snap = listing(), open(os.path.join(DATA, "plugins.json")).read(), snap(old)


def fail_second(src, dst, *a, **k):
    if str(dst) == old and ".plugin-install-" in str(src):  # the new folder going into place
        raise OSError("disk says no")
    return real_rename(src, dst, *a, **k)


os.rename = fail_second
try:
    r = real("rep-a", newzip, fp_old)
finally:
    os.rename = real_rename
check("a failed second rename is refused (500)", r.status_code == 500 and "nothing was replaced" in err(r).lower(), f"{r.status_code} {err(r)[:100]}")
check("the old plugin is back, intact, the loaded record too; DATA_DIR has no backup or stage leftovers; plugins.json unchanged",
      listing() == before and snap(old) == old_snap and plugins._plugins.get("rep-a") is loaded and not os.path.exists(os.path.join(DATA, "backups"))
      and open(os.path.join(DATA, "plugins.json")).read() == state_before, str(set(listing()) ^ set(before)))


def fail_first(src, dst, *a, **k):
    if str(src) == old:
        raise OSError("disk says no")
    return real_rename(src, dst, *a, **k)


os.rename = fail_first
try:
    r = real("rep-a", newzip, fp_old)
finally:
    os.rename = real_rename
check("a failed first rename (old into backups) is refused, nothing changed, loaded record kept", r.status_code == 500 and listing() == before and snap(old) == old_snap and plugins._plugins.get("rep-a") is loaded, f"{r.status_code} {err(r)[:90]}")


def fail_both(src, dst, *a, **k):
    if str(dst) == old or (str(src).startswith(os.path.join(DATA, "backups")) and str(dst) == old):
        raise OSError("disk says no")
    return real_rename(src, dst, *a, **k)


os.rename = fail_both
try:
    r = real("rep-a", newzip, fp_old)
finally:
    os.rename = real_rename
bk = os.listdir(os.path.join(DATA, "backups")) if os.path.isdir(os.path.join(DATA, "backups")) else []
logs = " ".join(x.get("text", "") for x in activitylog.read("errors"))
check("if the move back fails too: an Errors log line names the backup, the old plugin is safe inside it", r.status_code == 500 and len(bk) == 1 and bk[0] in err(r) and bk[0] in logs
      and snap(os.path.join(DATA, "backups", bk[0], "rep-a")) == old_snap, f"{r.status_code} {bk} {err(r)[:120]}")
# put things back by hand for the rest of the tests (this test's own mess, in its own temp folder)
real_rename(os.path.join(DATA, "backups", bk[0], "rep-a"), old)
os.rmdir(os.path.join(DATA, "backups", bk[0]))
os.rmdir(os.path.join(DATA, "backups"))
plugins._plugins["rep-a"] = loaded  # (the failed run unloaded it, as it should)
check("(test housekeeping) the old plugin is in place again", snap(old) == old_snap and listing() == before)

# a copy of data/ that fails refuses with nothing changed
import shutil  # noqa: E402
real_copytree = shutil.copytree


def bad_copy(*a, **k):
    raise OSError("no space")


shutil.copytree = bad_copy
try:
    r = real("rep-a", newzip, fp_old)
finally:
    shutil.copytree = real_copytree
check("a data copy that fails refuses with nothing changed", r.status_code == 500 and "data" in err(r).lower() and listing() == before and snap(old) == old_snap and plugins._plugins.get("rep-a") is loaded, f"{r.status_code} {err(r)[:90]}")

# the backups folder is on another disk (a rename can't cross)
def exdev(src, dst, *a, **k):
    if str(src) == old:
        raise OSError(18, "Invalid cross-device link")
    return real_rename(src, dst, *a, **k)


os.rename = exdev
try:
    r = real("rep-a", newzip, fp_old)
finally:
    os.rename = real_rename
check("a backups folder on another disk (EXDEV) is refused in plain words, nothing changed", r.status_code == 500 and listing() == before and snap(old) == old_snap, f"{r.status_code} {err(r)[:90]}")
real_stat = os.stat


class FakeStat:
    def __init__(self, st, dev):
        self._st, self.st_dev = st, dev

    def __getattr__(self, n):
        return getattr(self._st, n)


def other_disk(p, *a, **k):
    st = real_stat(p, *a, **k)
    return FakeStat(st, st.st_dev + 1) if os.path.realpath(str(p)) == os.path.realpath(os.path.join(DATA)) else st


os.stat = other_disk
try:
    r = dry("rep-a", newzip)
finally:
    os.stat = real_stat
check("the dry run already says a backups folder on another disk can't be used", r.status_code == 500 and "another disk" in err(r) and listing() == before, f"{r.status_code} {err(r)[:90]}")
open(os.path.join(DATA, "backups"), "w").write("a file in the way")
r = dry("rep-a", newzip)
check("a backups path that is a file is refused", r.status_code == 500 and "backups folder" in err(r) and snap(old) == old_snap, f"{r.status_code} {err(r)[:90]}")
os.remove(os.path.join(DATA, "backups"))
before = listing()

# ------------------------------------------------------------ the real Replace
loaded_mod_before = "cardforge_plugins.rep-a" in sys.modules
fp_new_expected = None
r = real("rep-a", newzip, fp_old)
j = r.json()
check("a newer zip is replaced without confirm (200)", r.status_code == 200 and j.get("ok") is True and j.get("id") == "rep-a" and j.get("old_version") == "1.0" and j.get("new_version") == "1.1"
      and j.get("was_on") is True and j.get("restart") is True and j.get("backup", "").startswith("backups/plugin-rep-a-1.0-"), f"{r.status_code} {j}")
msg = j.get("message", "")
check("the message says: replaced, switched OFF, switch on + restart, reload the page, blocked until then, no updates fetched",
      all(w in msg for w in ("Replaced", "OFF", "switch it on", "restart CardForge", "Reload the page", "blocked", "switched on and CardForge has restarted", "its plugin.json says it draws card layouts", "Automatic cards", "does not fetch updates", j["backup"])), msg)
backs = os.listdir(os.path.join(DATA, "backups"))
check("exactly one backup folder, named plugin-<id>-<old version>-<UTC date time>", len(backs) == 1 and backs[0].startswith("plugin-rep-a-1.0-") and j["backup"] == "backups/" + backs[0], str(backs))
check("the old folder is inside it, contents identical (his edit and the data/ symlink too)", snap(os.path.join(DATA, "backups", backs[0], "rep-a")) == old_snap and not os.path.exists(os.path.join(DATA, "backups", backs[0], "rep-a", "x")))
new = os.path.join(PLUG, "rep-a")
check("the new files are in place", json.load(open(os.path.join(new, "plugin.json")))["version"] == "1.1" and not os.path.exists(os.path.join(new, "static", "extra.txt")))
ns = snap(new)
check("data/ was carried over, with the link copied as a link (never followed, the target is not copied)",
      ns.get("data/own.txt") == b"the plugin's own file" and ns.get("data/sub/deep.txt") == b"deep" and ns.get("data/link-out") == ("link", secret) and open(secret).read() == "not part of the plugin")
check("nothing but the new files and data/ are in the new folder", {k for k in ns if not k.startswith("data")} == {"plugin.json", "plugin.py", "static", "static/a.js"}, str(sorted(ns)))
check("no stage folder is left; nothing was deleted (the old file still exists in the backup)", not leftovers() and os.path.isfile(os.path.join(DATA, "backups", backs[0], "rep-a", "data", "own.txt")))
s = state()
e = s["rep-a"]
check("plugins.json: switched off, the new fingerprint trusted, enabled_once dropped, other keys kept, was_on and replaced_from recorded",
      e.get("enabled") is False and e.get("trusted_sha256") == pluginsafety.fingerprint(new, fresh=True) != fp_old and "enabled_once" not in e and e.get("extra_key") == "kept"
      and e.get("was_on") is True and e.get("replaced_from") == "1.0" and e.get("replaced_at") and e.get("trusted_at"), str(e))
check("every other plugins.json entry is untouched", {k: v for k, v in s.items() if k != "rep-a"} == {k: v for k, v in json.loads(state_before).items() if k != "rep-a"})
check("the plugin was unloaded (its record is gone) and is not on", plugins.get("rep-a") is None and plugins.is_enabled("rep-a") is False)
row = next(p for p in c.get("/api/plugins").json() if p["id"] == "rep-a")
check("its row says installed, waiting for a restart; off; trusted at the new fingerprint; version 1.1",
      row["installed_pending"] is True and row["enabled"] is False and row["wanted"] is False and row["status"] == "off" and row["trusted"] is True and row["version"] == "1.1" and row["removable"] is True, str(row)[:300])
check("the new plugin.py was never imported (marker not written, not in sys.modules)", not os.path.exists(MARK) and "cardforge_plugins.rep-a" not in sys.modules and not loaded_mod_before)
logs = " ".join(x.get("text", "") for x in activitylog.read("activity"))
check("an activity line says it was replaced and where the old copy is", "rep-a" in logs and "was replaced" in logs and backs[0] in logs)
check("a replaced plugin is trusted, so it can be switched on afterwards (and takes effect after a restart)", c.post("/api/plugins/rep-a/enabled", json={"enabled": True}, headers=OWN).status_code == 200)
c.post("/api/plugins/rep-a/enabled", json={"enabled": False}, headers=OWN)

# ------------------------------------------------------------ confirm for an older / same / unknown version, a second backup never reuses a name
fp2 = pluginsafety.fingerprint(new, fresh=True)
old_snap2 = snap(new)
r = real("rep-a", build(files_for("rep-a", "1.0")), fp2, confirm=True)
backs2 = sorted(os.listdir(os.path.join(DATA, "backups")))
check("an older zip is replaced with confirm=1; a second backup folder is made, the first is untouched", r.status_code == 200 and len(backs2) == 2 and backs[0] in backs2 and r.json()["old_version"] == "1.1"
      and snap(os.path.join(DATA, "backups", backs[0], "rep-a")) == old_snap, f"{r.status_code} {err(r)[:80]} {backs2}")
check("the backup of the second holds version 1.1 exactly", any(snap(os.path.join(DATA, "backups", b, "rep-a")) == old_snap2 for b in backs2))
check("was_on is False now (it was switched off) and the message does not claim a block", r.json()["was_on"] is False and "blocked" not in r.json()["message"], r.json()["message"][:200])

# same-second backup names: an existing folder is never reused
import time as _t  # noqa: E402
fixed = _t.gmtime(1700000000)
real_gm = _t.gmtime
_t.gmtime = lambda *a: fixed
try:
    fp3 = pluginsafety.fingerprint(os.path.join(PLUG, "rep-a"), fresh=True)
    r1 = real("rep-a", build(files_for("rep-a", "7.0")), fp3)
    fp4 = pluginsafety.fingerprint(os.path.join(PLUG, "rep-a"), fresh=True)
    r2 = real("rep-a", build(files_for("rep-a", "8.0")), fp4)
finally:
    _t.gmtime = real_gm
b1, b2 = r1.json().get("backup", ""), r2.json().get("backup", "")
check("two backups of the same version in the same second get different folders (-1 suffix), none reused", r1.status_code == 200 and r2.status_code == 200 and b1 != b2 and os.path.isdir(os.path.join(DATA, b1)) and os.path.isdir(os.path.join(DATA, b2)), f"{b1} {b2}")

# ------------------------------------------------------------ a folder with an unreadable plugin.json is still replaceable
add("rep-bad", "1.0")
open(os.path.join(PLUG, "rep-bad", "plugin.json"), "w").write("{not json")
plugins.trust("rep-bad", pluginsafety.fingerprint(os.path.join(PLUG, "rep-bad"), fresh=True))
fpb = pluginsafety.fingerprint(os.path.join(PLUG, "rep-bad"), fresh=True)
j = dry("rep-bad", build(files_for("rep-bad", "2.0"))).json()
check("an unreadable plugin.json: the dry run works, old version unknown, relation unknown", j.get("old_version") is None and j.get("relation") == "unknown" and j.get("old_fingerprint") == fpb, str(j))
check("it is refused without confirm", real("rep-bad", build(files_for("rep-bad", "2.0")), fpb).status_code == 409)
r = real("rep-bad", build(files_for("rep-bad", "2.0")), fpb, confirm=True)
check("and replaced with confirm; the backup name says unknown and holds the broken file", r.status_code == 200 and "plugin-rep-bad-unknown-" in r.json()["backup"]
      and open(os.path.join(DATA, r.json()["backup"], "rep-bad", "plugin.json")).read() == "{not json", f"{r.status_code} {err(r)[:80]}")
# a hostile old version string never reaches the folder name
add("rep-evil", "1.0")
evil = os.path.join(PLUG, "rep-evil")
m = json.load(open(os.path.join(evil, "plugin.json")))
m["version"] = "../../../etc/x y"
json.dump(m, open(os.path.join(evil, "plugin.json"), "w"))
fpe = pluginsafety.fingerprint(evil, fresh=True)
r = real("rep-evil", build(files_for("rep-evil", "2.0")), fpe, confirm=True)
check("a hostile old version is cleaned in the backup folder name", r.status_code == 200 and os.path.dirname(os.path.join(DATA, r.json()["backup"])) == os.path.join(DATA, "backups") and ".." not in r.json()["backup"] and os.path.isdir(os.path.join(DATA, r.json()["backup"], "rep-evil")), r.json().get("backup"))

# ------------------------------------------------------------ a plugin that is loaded at the moment is unloaded first
add("rep-live", "1.0")
live = os.path.join(PLUG, "rep-live")
plugins._plugins["rep-live"] = plugins._record("rep-live", live, "added")
fpl = pluginsafety.fingerprint(live, fresh=True)
seen = {}
real_unload = plugins.unload


def spy_unload(pid):
    seen["dir_existed"] = os.path.isdir(live) and not os.path.exists(os.path.join(live, "NEW"))
    return real_unload(pid)


plugins.unload = spy_unload
try:
    r = real("rep-live", build(files_for("rep-live", "1.1")), fpl)
finally:
    plugins.unload = real_unload
check("a loaded plugin is unloaded before its folder moves", r.status_code == 200 and seen.get("dir_existed") is True and plugins.get("rep-live") is None, f"{r.status_code} {seen}")


# ------------------------------------------------------------ the plugins.json write happens inside the lock: a Remove meanwhile waits
import threading  # noqa: E402
import time as _tm  # noqa: E402
add("rep-race", "1.0")
race = os.path.join(PLUG, "rep-race")
fpr = pluginsafety.fingerprint(race, fresh=True)
real_replaced, ev = plugins.replaced, {}


def slow_replaced(*a, **k):
    t = threading.Thread(target=lambda: ev.setdefault("removed", plugininstall.remove("rep-race")))
    ev["t"] = t
    t.start()
    _tm.sleep(0.5)
    ev["waited"] = t.is_alive() and not ev.get("removed")  # Remove can't take the lock while Replace holds it
    ev["folder_still_there"] = os.path.isdir(race)
    return real_replaced(*a, **k)


plugins.replaced = slow_replaced
try:
    r = real("rep-race", build(files_for("rep-race", "1.1")), fpr)
finally:
    plugins.replaced = real_replaced
ev["t"].join(10)
check("a Remove started between the swap and the plugins.json write waits for Replace to finish, then removes the new copy",
      r.status_code == 200 and ev.get("waited") is True and ev.get("folder_still_there") is True and ev.get("removed", {}).get("id") == "rep-race" and not os.path.exists(race) and "rep-race" not in state(), f"{r.status_code} {ev}")

# the "blocked" sentence is also said when the plugin was off but templates need it
add("rep-used", "1.0")
fpu = pluginsafety.fingerprint(os.path.join(PLUG, "rep-used"), fresh=True)
real_used = plugins.used_by
plugins.used_by = lambda: {"rep-used": [{"kind": "card", "name": "T"}]}
try:
    r = real("rep-used", build(files_for("rep-used", "1.1")), fpu)
finally:
    plugins.used_by = real_used
check("was_on False but a template needs it: the message still says cards and posters are blocked until it is switched on and CardForge has restarted",
      r.status_code == 200 and r.json()["was_on"] is False and "blocked" in r.json()["message"] and "switched on and CardForge has restarted" in r.json()["message"], r.text[:200])

# ------------------------------------------------------------ the plugin dev kit: an installed id is a hint, not a failure
v = c.post("/api/plugin-dev/validate", content=build(files_for("rep-live", "9.0")), headers={"Content-Type": "application/zip", **OWN}).json()
check("the validator says 'already installed: use Replace' as a warning and still passes", v.get("ok") is True and not v.get("errors") and any("Replace" in w and "already installed" in w for w in v.get("warnings", [])), str(v)[:300])
v = c.post("/api/plugin-dev/validate", content=build(files_for("cbs", "9.0")), headers={"Content-Type": "application/zip", **OWN}).json()
check("a built-in id is still an error in the validator", v.get("ok") is False and any("comes with CardForge" in e for e in v.get("errors", [])))
r = c.post("/api/plugins/install", content=build(files_for("rep-live", "9.0")), headers={"Content-Type": "application/zip", **OWN})
check("Add plugin still refuses an id that is installed, and points to Replace", r.status_code == 400 and "Replace" in err(r) and "already installed" in err(r))

# ------------------------------------------------------------ the page's wording
js = open(os.path.join(here, "..", "app", "static", "settings-pages.js"), encoding="utf-8").read()
check("the page has a Replace button that sends confirm and expect", "?check=1" in js and "confirm=1" in js and "expect=" in js and "'Replace anyway'" in js)

# ------------------------------------------------------------ the changes list ("changes" in plugin.json)
CH = [{"version": "1.2", "items": ["Second change."]}, {"version": "1.1", "items": ["First change.", "Another."]}, {"version": "1.0", "items": ["First version."]}]
add("chg", "1.0", changes=CH[2:])
d = dry("chg", build(files_for("chg", "1.2", changes=CH))).json()
check("the dry run lists only the changes newer than the installed version, newest first", [x["version"] for x in d.get("changes", [])] == ["1.2", "1.1"], d.get("changes"))
d = dry("chg", build(files_for("chg", "1.0", changes=CH[2:]))).json()
check("a zip with nothing newer lists no changes", d.get("changes") == [], d.get("changes"))
d = dry("chg", build(files_for("chg", "1.1"))).json()
check("a zip with no changes list answers an empty list", d.get("changes") == [], d.get("changes"))
bad = dry("chg", build(files_for("chg", "1.1", changes=[{"version": "1.1", "items": []}])))
check("a bad changes list is refused with a plain message", bad.status_code >= 400 and "changes" in err(bad), err(bad)[:120])
check("the page shows the changes and the dialog lists them", "plugChanges" in js and "Changes since the installed version" in js and "plugVersion" in js and "plugName" in js)

if fails:
    print(f"\n{len(fails)} FAILED: " + "; ".join(fails))
    sys.exit(1)
print("\nall plugin replace tests passed")
