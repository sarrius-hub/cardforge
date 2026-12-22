"""Tests that the saved Default template follows the built-in one: python3 scripts/test_default_refresh.py"""
import contextlib
import io
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
os.environ["SETUP_CODE"] = "ABC123"
d = tempfile.mkdtemp(prefix="cfdefault_")
os.environ["DATA_DIR"] = d
with contextlib.redirect_stdout(io.StringIO()):
    from app import main  # noqa: E402

fails = []


def check(label, ok):
    print(("ok    " if ok else "FAIL  ") + label)
    if not ok:
        fails.append(label)


built = os.path.join(main.HERE, "builtin", "recipes", "Default.json")
built_bytes = open(built, "rb").read()
rd = os.path.join(d, "recipes")
saved = os.path.join(rd, "Default.json")
other = os.path.join(rd, "Mine.json")
bk = os.path.join(d, "backups")


def backups():
    return sorted(n for n in os.listdir(bk) if n.startswith("default-template-")) if os.path.isdir(bk) else []


# 1. a fresh data folder gets the built-in Default, no backup
main._DEFAULT_CHECKED.clear()
main.recipe_dir()
check("fresh folder: Default copied", open(saved, "rb").read() == built_bytes)
check("fresh folder: no backup", backups() == [])

# 2. an old Default and another template
old = json.dumps({"width": 10, "height": 10, "title": {"font": "OldFont"}}).encode()
open(saved, "wb").write(old)
open(other, "wb").write(b'{"mine": 1}')
main.recipe_dir()
check("same run: not checked again", open(saved, "rb").read() == old and backups() == [])
main._DEFAULT_CHECKED.clear()  # as after a restart
main.recipe_dir()
check("old Default replaced by the built-in one", open(saved, "rb").read() == built_bytes)
b = backups()
check("one backup folder made", len(b) == 1)
check("backup holds the old Default", b and open(os.path.join(bk, b[0], "Default.json"), "rb").read() == old)
check("another template untouched", open(other, "rb").read() == b'{"mine": 1}')
check("no .part left", not os.path.exists(saved + ".part"))

# 3. nothing differs: nothing happens
main._DEFAULT_CHECKED.clear()
main.recipe_dir()
check("up to date: no new backup", len(backups()) == 1)

# 4. backup cannot be written: Default stays
open(saved, "wb").write(old)
open(bk + "/blocker", "w").close()
orig = main.shutil.copy2
main.shutil.copy2 = lambda *a, **k: (_ for _ in ()).throw(OSError("full"))
main._DEFAULT_CHECKED.clear()
main.recipe_dir()
main.shutil.copy2 = orig
check("backup failed: Default left as it was", open(saved, "rb").read() == old)

# 5. the editor still refuses to save Default
from starlette.testclient import TestClient  # noqa: E402
with contextlib.redirect_stdout(io.StringIO()):
    c = TestClient(main.app, headers={"X-CardForge": "1"})
    c.__enter__()
r = c.put("/api/recipes/Default", json={"width": 1, "height": 1})
check("editor save of Default is refused (409)", r.status_code == 409)

print("\n%d failed" % len(fails) if fails else "\nall ok")
sys.exit(1 if fails else 0)
