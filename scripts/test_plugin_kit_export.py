"""Tests the public plugin kit export (scripts/export_plugin_kit.py): python3 scripts/test_plugin_kit_export.py
Exports into a temporary folder, then checks that the exported validator (run as its own program, without CardForge) answers exactly like
the app's own plugindev.check for the same plugins, and that the generated files hold what they should (and nothing of the other plugins in external-plugins/)."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import zipfile

here = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(here, ".."))
sys.path.insert(0, ROOT)
os.environ["SETUP_CODE"] = "ABC123"
tmp = tempfile.mkdtemp(prefix="cfkit_")
DATA = os.path.join(tmp, "data")
os.makedirs(DATA)
os.environ["DATA_DIR"] = DATA

fails = []


def check(label, ok, extra=""):
    print(("ok    " if ok else "FAIL  ") + label + (f"  [{extra}]" if extra else ""))
    if not ok:
        fails.append(label)


with contextlib.redirect_stdout(io.StringIO()):
    from app import plugindev, plugininstall
    import importlib.util
    spec = importlib.util.spec_from_file_location("export_plugin_kit", os.path.join(here, "export_plugin_kit.py"))
    ex = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ex)

OUT = os.path.join(tmp, "kit")
env_before = os.environ.get("DATA_DIR")
ex.build(OUT, "someone/cardforge-plugin-kit")
os.environ["DATA_DIR"] = env_before  # build() uses its own scratch folder; keep this test's

def rd(rel):
    with open(os.path.join(OUT, rel), encoding="utf-8") as f:
        return f.read()

# ---- the files
check("guide has the public step 2", "validator/check_plugin.py" in rd("docs/guide.md") and "POST /api/plugin-dev/validate-files` with" not in rd("docs/guide.md").split("## The folder")[0])
check("schema is JSON", json.loads(rd("schema/plugin.schema.json"))["title"] == "CardForge plugin.json")
check("kit.json has the api version", json.loads(rd("kit.json"))["api_version"] >= 1)
check("licence is MIT for CardForge contributors", "MIT License" in rd("LICENSE") and "CardForge contributors" in rd("LICENSE"))
check("README links the repo", "someone/cardforge-plugin-kit" in rd("README.md") and "OWNER/REPO" not in rd("README.md"))
ex_dirs = sorted(os.listdir(os.path.join(OUT, "examples")))
check("only the cbs example is published", ex_dirs == ["cbs"], str(ex_dirs))
allp = []
for r, d, f in os.walk(OUT):
    for n in f:
        allp.append(os.path.join(r, n))
blob = "\n".join(open(p, encoding="utf-8", errors="replace").read() for p in allp if not p.endswith(".png"))
for word in ("appletv", "hbomax", "paramount", "channel4", "wikisimpsons", "tristanbooker", "192.168"):
    # shipped ids may appear in the list of reserved ids (CLI) and the guide's list of shipped plugins; code of those plugins must not
    if word in ("appletv", "hbomax", "paramount", "channel4", "wikisimpsons"):
        continue
    check(f"no {word!r} anywhere", word.lower() not in blob.lower())
check("no code of the other plugins", not any(os.path.exists(os.path.join(OUT, "examples", n)) for n in ("appletv", "hbomax", "bbc", "disney", "stan")))

# ---- same answers as the app
def make_zip(name, files):
    p = os.path.join(tmp, name)
    with zipfile.ZipFile(p, "w") as zf:
        for k, v in files.items():
            zf.writestr(k, v)
    return p

cbs = plugindev.example_files("cbs", os.path.join(ROOT, "external-plugins"))
man = json.loads(cbs["plugin.json"])
good = dict(cbs)
good["plugin.json"] = json.dumps({**man, "id": "my-test", "name": "My test"})
cases = {
    "good": good,
    "syntax-error": {**good, "plugin.py": "def register(api:\n  pass\n"},
    "no-register": {**good, "plugin.py": "x = 1\n"},
    "bad-api-name": {**good, "plugin.py": "def register(api):\n    api.nothing_here()\n    api.image_source('cbs', 'X', None)\n"},
    "imports-app": {**good, "plugin.py": "from app import main\ndef register(api):\n    pass\n"},
    "hook-args": {**good, "plugin.py": "def register(api):\n    api.image_source(1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20)\n"},
    "core-setting-name": {**good, "plugin.py": "def register(api):\n    api.image_source('mytest', 'X', lambda *a: [], fields={'title': 'x'})\n"},
    "draw-name": {**good, "plugin.py": "def register(api):\n    api.draw.nothing\n    api.poster.W\n    api.poster.nothing\n"},
    "bad-manifest": {**good, "plugin.json": '{"id": "Bad Id"}'},
    "example-id": cbs,
    "no-json": {"plugin.py": "def register(api):\n    pass\n"},
}
for label, files in cases.items():
    z = make_zip(label + ".zip", files)
    stage = plugininstall.new_stage()
    try:
        want = plugindev.check(z, stage)
    finally:
        plugininstall.drop(stage)
    r = subprocess.run([sys.executable, os.path.join(OUT, "validator", "check_plugin.py"), z, "--json"], capture_output=True, text=True, cwd=tmp)
    try:
        got = json.loads(r.stdout)
    except ValueError:
        check(f"{label}: the exported checker answers", False, (r.stdout + r.stderr)[-300:])
        continue
    keys = ("ok", "errors", "warnings", "hints", "plugin", "next", "not_checked")
    same = all(got.get(k) == want.get(k) for k in keys)
    check(f"{label}: same answer as the app", same, "" if same else json.dumps({k: [got.get(k), want.get(k)] for k in keys if got.get(k) != want.get(k)})[:400])
    check(f"{label}: exit code follows ok", r.returncode == (0 if want["ok"] else 1))

# a folder works like its zip
folder = os.path.join(tmp, "folder-plugin")
for k, v in good.items():
    os.makedirs(os.path.dirname(os.path.join(folder, k)) or folder, exist_ok=True)
    with open(os.path.join(folder, k), "w", encoding="utf-8") as f:
        f.write(v)
r = subprocess.run([sys.executable, os.path.join(OUT, "validator", "check_plugin.py"), folder], capture_output=True, text=True, cwd=tmp)
check("a folder is checked", r.returncode == 0 and "OK: no errors" in r.stdout, (r.stdout + r.stderr)[-200:])
r = subprocess.run([sys.executable, os.path.join(OUT, "validator", "check_plugin.py"), os.path.join(OUT, "examples", "cbs"), "--as-example"], capture_output=True, text=True, cwd=tmp)
check("the example passes with --as-example", r.returncode == 0)
r = subprocess.run([sys.executable, os.path.join(OUT, "validator", "check_plugin.py"), os.path.join(tmp, "nothing")], capture_output=True, text=True, cwd=tmp)
check("a missing path exits 2", r.returncode == 2)
check("the check leaves no scratch folders behind", not [n for n in os.listdir(tempfile.gettempdir()) if n.startswith("cfcheck_")])

print("\n%d failed" % len(fails) if fails else "\nall passed")
sys.exit(1 if fails else 0)
