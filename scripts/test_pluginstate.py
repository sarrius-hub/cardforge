"""plugins.json is kept in memory while the file is unchanged, and every change is seen at once: a hand edit (even one of the same size,
with a new modified time), a write through the plugins module, a file that goes missing or bad. What a caller gets is a copy.
python3 scripts/test_pluginstate.py. Temporary DATA_DIR; no server."""
import json
import os
import sys
import tempfile

tmp = tempfile.mkdtemp()
os.environ["DATA_DIR"] = os.path.join(tmp, "data")
os.makedirs(os.environ["DATA_DIR"])
os.environ.pop("CARDFORGE_SAFE_MODE", None)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from app import plugins  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", str(got)[:300], "\n   want", str(want)[:300])


f = plugins.state_file()
opens = []
real_open = open
plugins.open = lambda p, *a, **k: (opens.append(p) if p == f else None, real_open(p, *a, **k))[1]

check("no file: empty", plugins._read_state(), {})
check("missing file is not remembered as a state", plugins._state_kept[0], None)
plugins.set_enabled("hello-one", True)
opens.clear()
for _ in range(50):
    plugins._read_state()
    plugins.is_enabled("hello-one")
check("fifty checks open the file at most once (a write through the module dropped the kept copy; the first read refills it)", len(opens) <= 1, True)
check("a write through the module is seen", plugins._read_state()["hello-one"]["enabled"], True)
plugins.set_enabled("hello-one", False)
check("... and the next write too, at once", plugins._read_state()["hello-one"]["enabled"], False)
plugins.set_safe_switch(True)
check("safe switch is seen at once", plugins.safe_mode()["switch"], True)
plugins.set_safe_switch(False)
check("safe switch off is seen at once", plugins.safe_mode()["switch"], False)
plugins.trust("hello-one", "ab" * 32)
check("trust is seen at once", plugins.trusted_record("hello-one")["sha256"], "ab" * 32)
plugins.forget("hello-one")
check("forget is seen at once", "hello-one" in plugins._read_state(), False)

# a hand edit of the same size, with a new modified time
plugins.set_enabled("aaaa", True)
check("start: enabled", plugins._read_state()["aaaa"]["enabled"], True)
txt = real_open(f).read()
st = os.stat(f)
with real_open(f, "w") as fh:
    fh.write(txt.replace("true", "null"))  # same size
check("same size edit", os.stat(f).st_size, st.st_size)
os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 7_000_000_000))
check("same size, new time: the hand edit is seen", plugins._read_state()["aaaa"]["enabled"], None)
# ... and a replaced file (new inode) with the same size and the same time
with real_open(f + ".new", "w") as fh:
    fh.write(txt)
os.utime(f + ".new", ns=(st.st_atime_ns, os.stat(f).st_mtime_ns))
os.replace(f + ".new", f)
check("replaced by another file of the same size and time: seen (new inode)", plugins._read_state()["aaaa"]["enabled"], True)

# a copy only: changing what was returned never changes what is kept
d = plugins._read_state()
d["aaaa"]["enabled"] = "changed"
d["extra"] = 1
check("callers get a copy", plugins._read_state()["aaaa"], {"enabled": True, "enabled_once": True})
check("... also at the top level", "extra" in plugins._read_state(), False)

# bad and missing files
with real_open(f, "w") as fh:
    fh.write("{not json")
check("a bad file reads as empty", plugins._read_state(), {})
with real_open(f, "w") as fh:
    fh.write("[1, 2]")
check("a list reads as empty", plugins._read_state(), {})
os.remove(f)
check("a missing file reads as empty, after it was read before", plugins._read_state(), {})
check("off-by-default and on-by-default as before with no file", (plugins.is_enabled("appletv"), plugins.is_enabled("not-there")), (True, True))

if fails:
    print(len(fails), "FAILED")
    sys.exit(1)
print("plugins.json memory tests passed")
