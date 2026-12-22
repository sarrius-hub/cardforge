"""ffmpeg optional download: finding it, the duration parser, unpacking from a wheel, status, and the "missing" error.
Run from the repo root: PYTHONPATH=. python3 scripts/test_ffmpegtool.py"""
import os, sys, tempfile, zipfile

d = tempfile.mkdtemp()
os.environ["DATA_DIR"] = d
os.environ["PATH"] = "/nonexistent"  # no system ffmpeg
from app import ffmpegtool as f, settings

ok = True
def check(name, cond):
    global ok
    print(("PASS " if cond else "FAIL ") + name)
    ok = ok and bool(cond)

check("none found when nothing is installed", f.find() is None and not f.available())
try:
    f.require(); check("require raises when missing", False)
except f.FFmpegMissing as ex:
    check("require raises when missing", "Optional tools" in str(ex))
check("duration parsed", abs(f.parse_duration("  Duration: 00:42:10.52, start: 0") - 2530.52) < 0.01)
check("N/A gives 0", f.parse_duration("Duration: N/A") == 0.0 and f.parse_duration("") == 0.0)

wheel = os.path.join(d, "w.whl")
with zipfile.ZipFile(wheel, "w") as z:
    z.writestr("imageio_ffmpeg/binaries/x", "#!/bin/sh\necho hi\n")
dest = f.bin_path()
f.extract(wheel, "imageio_ffmpeg/binaries/x", dest)
check("binary unpacked and executable", os.path.isfile(dest) and os.access(dest, os.X_OK))
check("found after unpack", f.find() == dest and f.available())
st = f.MODEL.status()
check("status ready with the binary's size", st["ready"] and st["state"] == "ready" and st["bytes"] == os.path.getsize(dest))
check("no .part left behind", not [n for n in os.listdir(os.path.dirname(dest)) if n.endswith(".part")])
os.chmod(dest, 0o644)
check("a file without the execute bit isn't 'installed'", not f.MODEL.installed() and not f.available())
os.chmod(dest, 0o755)
st = f.MODEL.delete()
check("delete removes it", not os.path.exists(dest) and not st["ready"])
try:
    f.extract(wheel, "nope", dest); check("bad member fails", False)
except KeyError:
    check("bad member fails and leaves nothing", not os.path.exists(dest) and not os.listdir(os.path.dirname(dest)))
sys.exit(0 if ok else 1)
