"""The image cache size shown, cleared and checked by the alert is one number (imgcache only, vanishing files skipped)."""
import os, sys, tempfile
os.environ["DATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app import main as M
from app import stillstidy as TIDY  # noqa: E402
from app import cacheroutes as CR  # noqa: E402

fails = 0
def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(("ok   " if ok else "FAIL ") + name, "" if ok else f"got {got!r} want {want!r}")

root = M.imgcache()
for rel, n in (("cards/a.jpg", 1000), ("cards/b.jpg", 500), ("lookups/x.json", 200), ("remote/y.img", 300), ("loose.bin", 50), ("newfolder/z", 25)):
    os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
    open(os.path.join(root, rel), "wb").write(b"x" * n)
os.makedirs(os.path.join(M.settings.DATA, "stills"), exist_ok=True)
open(os.path.join(M.settings.DATA, "stills", "kept.jpg"), "wb").write(b"x" * 9999)  # kept images: never counted
os.symlink("/nonexistent", os.path.join(root, "cards", "broken"))  # a broken link must not break counting
r = CR.api_imgcache()
check("total", r["bytes"], 2075)
check("files", r["files"], 6)
check("parts add up", sum(p["bytes"] for p in r["parts"]), r["bytes"])
check("labels", sorted(p["label"] for p in r["parts"]), ["Card previews", "Episode lists", "Other", "Show and movie artwork"])
check("before any check, stills unknown and stale", (r["stills"], r["stale"], r["total"]), (None, True, 2075))
TIDY.stills_tidy = lambda apply: {"files": 3, "bytes": 777, "kept": {}, "note": "", "switched": 0, "backup_set": True}  # Backup holds 3 identical copies
r = CR.api_imgcache_clearable()
check("total includes saved images with a Backup copy", (r["total"], r["stale"], r["stills"]["files"]), (2075 + 777, False, 3))
check("alert measures the same total", M.clearable_total(), r["total"])
c = CR.api_imgcache_clear(0)
check("clear forgets the old check", CR.api_imgcache()["stills"], None)
check("clear frees the shown number", c["freed"], 2075)
check("cache empty after", CR.api_imgcache()["bytes"], 0)
check("stills untouched", os.path.exists(os.path.join(M.settings.DATA, "stills", "kept.jpg")), True)
sys.exit(1 if fails else 0)
