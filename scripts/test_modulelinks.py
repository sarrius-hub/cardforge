"""Tests for the files main.py was split into (namesroutes, settingsroutes, assetroutes, libraryroutes, designroutes, cacheroutes,
showroutes, stillstidy, autocards, pushroutes, pluginroutes, plugins, plugininstall, pluginsafety): python3 scripts/test_modulelinks.py
1. each file can be loaded first, on its own, in a fresh Python (they reach main.py lazily, so the order never matters);
2. every `M.something` (or other `from . import file as X` alias, then `X.something`) in app/*.py exists in that file, so a name
   that moved can't be left pointing at the old place (that error would only show when its page is used)."""
import ast
import glob
import importlib
import os
import subprocess
import sys
import tempfile

here = os.path.dirname(os.path.abspath(__file__))
if os.path.isdir(os.path.join(here, "..", "app")):  # run from the repo; inside the image PYTHONPATH=/srv finds app
    sys.path.insert(0, os.path.join(here, ".."))
import app  # noqa: E402
root = os.path.dirname(os.path.dirname(os.path.abspath(app.__file__)))
tmp = tempfile.mkdtemp()
os.environ.update(DATA_DIR=os.path.join(tmp, "data"), TV_DIR=os.path.join(tmp, "tv"))
os.makedirs(os.environ["TV_DIR"])
fails = []


def check(label, ok, extra=""):
    print(("ok    " if ok else "FAIL  ") + label + (f"  [{extra}]" if extra else ""))
    if not ok:
        fails.append(label)


SPLIT = ["namesroutes", "settingsroutes", "assetroutes", "libraryroutes", "designroutes", "cacheroutes", "showroutes",
         "stillstidy", "autocards", "pushroutes", "pluginroutes", "plugindev", "plugins", "plugininstall", "pluginsafety"]
for name in SPLIT:
    r = subprocess.run([sys.executable, "-c", f"import app.{name}, app.main; assert app.main.app.routes"], cwd=root, capture_output=True, text=True,
                       env=dict(os.environ, PYTHONPATH=root))
    check(f"{name} loads first, on its own", r.returncode == 0, r.stderr.strip().splitlines()[-1] if r.returncode else "")

app_dir = os.path.join(root, "app")
mods = {}


def module(n):
    if n not in mods:
        mods[n] = importlib.import_module(f"app.{n}")
    return mods[n]


bad = []
checked = 0
for path in sorted(glob.glob(os.path.join(app_dir, "*.py"))):
    tree = ast.parse(open(path).read())
    aliases = {}  # alias -> app module name, wherever it is imported (function-level imports too)
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.level == 1 and not n.module:
            for a in n.names:
                if os.path.exists(os.path.join(app_dir, a.name + ".py")):
                    aliases[a.asname or a.name] = a.name
    assigned = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)} | {a.arg for n in ast.walk(tree) if isinstance(n, ast.arguments) for a in n.args + n.kwonlyargs}
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in aliases and n.value.id not in assigned:
            m = module(aliases[n.value.id])
            checked += 1
            if not hasattr(m, n.attr):
                bad.append(f"{os.path.basename(path)}:{n.lineno} {n.value.id}.{n.attr} (app/{aliases[n.value.id]}.py)")
check(f"{checked} references to other app files all exist", not bad, "; ".join(bad[:8]))
print("\nmodule links:", "FAILED " + ", ".join(fails) if fails else "all passed")
sys.exit(1 if fails else 0)
