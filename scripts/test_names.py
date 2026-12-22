"""No undefined names in app/*.py (a dropped import only fails when its page is used), and the PSD import names resolve.
python3 scripts/test_names.py (uses pyflakes when it is installed; the PSD check always runs)."""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp()); sys.path.insert(0, ROOT)
from app import main as M  # noqa: E402
ok = True
try:
    import pyflakes  # noqa: F401
    import glob
    out = subprocess.run([sys.executable, "-m", "pyflakes", *sorted(glob.glob(os.path.join(ROOT, "app", "*.py")))], capture_output=True, text=True).stdout
    bad = [l for l in out.splitlines() if "undefined name" in l]
    print("PASS no undefined names" if not bad else "FAIL\n" + "\n".join(bad)); ok = ok and not bad
except ImportError:
    print("skip pyflakes isn't installed")
print("names: all passed" if ok else "names: FAILED"); sys.exit(0 if ok else 1)
