"""The optional shared fonts folder (MEDIA_COVERS_DIR): its "00 Template…" folders are searched for missing fonts; a missing folder does nothing."""
import os, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
tmp = tempfile.mkdtemp(); os.environ["DATA_DIR"] = os.path.join(tmp, "data"); os.environ["MEDIA_COVERS_DIR"] = os.path.join(tmp, "shared")
from app import main as M  # noqa: E402
from app import designroutes as D  # noqa: E402
fails = []
def check(n, ok):
    print(("ok   " if ok else "FAIL ") + n); ok or fails.append(n)
check("no shared folder: no folders, no error", D.shared_template_dirs() == [])
os.makedirs(os.path.join(tmp, "shared", "00 Template Fonts")); os.makedirs(os.path.join(tmp, "shared", "01 Other"))
check("only the 00 Template folders are listed", [os.path.basename(d) for d in D.shared_template_dirs()] == ["00 Template Fonts"])
print("\nFAILED: " + ", ".join(fails) if fails else "\nshared fonts: all passed"); sys.exit(1 if fails else 0)
