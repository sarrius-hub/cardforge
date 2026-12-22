"""Blocks that used to swallow an error now leave one short line in Settings → Logs (once, not on every call).
Run from the repo root: PYTHONPATH=. python3 scripts/test_silent_logs.py"""
import os, sys, tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp()
from app import activitylog as a, designroutes, main, render

ok = True
def check(name, got, want):
    global ok
    good = got == want
    print(("PASS " if good else "FAIL ") + name + ("" if good else f"\n   got  {got!r}\n   want {want!r}"))
    ok = ok and good

a.add_once("errors", "same thing", "warn"); a.add_once("errors", "same thing", "warn"); a.add_once("errors", "other", "warn")
check("add_once writes an identical line once", sorted(r["text"] for r in a.read("errors")), ["other", "same thing"])

bad = os.path.join(tempfile.mkdtemp(), "Broken Font.ttf")
open(bad, "wb").write(b"not a font")
check("render.font_display_name still falls back to the file name", render.font_display_name(bad), "Broken Font")
check("designroutes._read_font_names still answers the file name", designroutes._read_font_names(bad), {"broken font"})
check("designroutes._font_own_names still answers nothing", designroutes._font_own_names(bad), set())
texts = [r["text"] for r in a.read("errors")]
check("each failure left a line naming the file, not its folder",
      (any(t.startswith("Font name not read from Broken Font.ttf") for t in texts), any("/" in t for t in texts)), (True, False))
n = len(a.read("errors"))
render.font_display_name(bad); designroutes._read_font_names(bad); designroutes._font_own_names(bad)
check("calling again adds nothing", len(a.read("errors")), n)

sys.exit(0 if ok else 1)
