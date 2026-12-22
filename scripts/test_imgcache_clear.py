"""Tests for Clear image cache being quick and still safe (stillstidy._same_file memo, cacheroutes._clear_cache_folder):
python3 scripts/test_imgcache_clear.py
Uses temporary DATA_DIR, Backup and TV Shows folders and made-up shows; no server, Sonarr or NAS."""
import os
import sys
import tempfile
import time

root = tempfile.mkdtemp()
tv, bk, data = (os.path.join(root, n) for n in ("tv", "backup", "data"))
for d in (tv, bk):
    os.makedirs(d)
os.environ.update(DATA_DIR=data, TV_DIR=tv, BACKUP_DIR=bk)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import main as M  # noqa: E402
from app import stillstidy as TIDY  # noqa: E402
from app import cacheroutes as CR  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


ST = os.path.join(data, "stills")
os.makedirs(ST)


def fake_eps(sid, season):
    out = []
    for code, ov in M.show_cfg(sid).get("episodes", {}).items():
        m = M._EP_CODE.match(code)
        if int(m.group(1)) != season:
            continue
        out.append({"code": code, "season": season, "episodes": [int(m.group(2))], "title": "T", "recipe": None, "crop": {},
                    "episode_label": None, "season_label": None, "no_text": False, "side": None,
                    "still": dict(ov["still"]) if ov.get("still") else None})
    return out


M.season_light = lambda sid, season, cfg=None: fake_eps(sid, season)
M.series = lambda sid: {"title": "Show"}
M.z_folder = lambda sid, cfg=None: (cfg or M.show_cfg(sid)).get("z_folder")
M.season_folders = lambda sid, season: [f"Season {season:02d}"]


def put(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(content)
    return path


def make(sid, n, kept_bytes, backup_bytes):
    """Episode S01E<n> of show sid with a kept still and a Backup copy."""
    path = put(os.path.join(ST, f"{sid}-{n}.jpg"), kept_bytes)
    b = put(os.path.join(bk, f"Show{sid}", "Stills", "Season 01", f"S01E{n:02d}.jpg"), backup_bytes)
    cfg = M.show_cfg(sid)
    cfg["z_folder"] = f"Show{sid}"
    cfg.setdefault("episodes", {})[f"S01E{n:02d}"] = {"still": {"path": path, "ref": path, "source": "tmdb"}}
    M.save_show_cfg(sid, cfg)
    return path, b


A = b"A" * 2000
SHA = []
real_sha = M._sha1_file
M._sha1_file = lambda p: (SHA.append(p), real_sha(p))[1]

# ---- each pair is read once by the check and once more just before removal, not three or more times
files = [make(1, n, A + bytes([n]), A + bytes([n])) for n in (1, 2, 3)]
r = TIDY.stills_tidy(False)
check("check finds them", r["files"], 3)
check("check reads each file once", sorted(SHA), sorted([p for pair in files for p in pair]))
SHA.clear()
r = TIDY.stills_tidy(True)
check("apply removed them", (r["files"], [os.path.exists(k) for k, _ in files]), (3, [False] * 3))
per_file = {p: SHA.count(p) for pair in files for p in pair}
check("apply reads each file once (the last check), the rest from the check before", set(per_file.values()), {1})

# ---- a Backup copy that changed after the check, same size and same modified time: still kept
SHA.clear()
kept, b = make(2, 1, A, A)
TIDY._SAME_MEMO.clear()
r = TIDY.stills_tidy(False)
check("changed copy: check passes", r["files"], 1)
st = os.stat(b)
with open(b, "r+b") as f:
    f.write(b"B" * 2000)  # same size
os.utime(b, ns=(st.st_atime_ns, st.st_mtime_ns))  # and the same modified time
check("changed copy: size and mtime unchanged", (os.stat(b).st_size, os.stat(b).st_mtime_ns), (st.st_size, st.st_mtime_ns))
r = TIDY.stills_tidy(True)
check("changed copy: nothing removed", (r["files"], os.path.exists(kept)), (0, True))

# ---- the copy changes between the apply's comparison and the removal (the very last check reads the files again)
kept3, b3 = make(3, 1, A, A)
TIDY._SAME_MEMO.clear()
real_save = M.save_show_cfg


def save_and_spoil(sid, cfg):
    real_save(sid, cfg)
    if sid == 3:
        s = os.stat(b3)
        with open(b3, "r+b") as f:
            f.write(b"C" * 2000)
        os.utime(b3, ns=(s.st_atime_ns, s.st_mtime_ns))


M.save_show_cfg = save_and_spoil
r = TIDY.stills_tidy(True)
M.save_show_cfg = real_save
check("changed at the last moment: kept and put back", (os.path.exists(kept3), r["kept"].get("Backup copy changed"),
      M.show_cfg(3)["episodes"]["S01E01"]["still"]["path"]), (True, 1, kept3))

# ---- the memo never answers for a file that was touched
x, y = put(os.path.join(root, "x"), A), put(os.path.join(root, "y"), A)
check("same", TIDY._same_file(x, y), True)
put(y, b"Z" * 2000)
check("rewritten file is read again", TIDY._same_file(x, y), False)
z = put(os.path.join(root, "z"), A)
TIDY._same_file(x, z)
n = len(SHA)
check("remembered pair: not read again", (TIDY._same_file(x, z), len(SHA) - n), (True, 0))
check("fresh reads both files even for a remembered pair", (TIDY._same_file(x, z, fresh=True), len(SHA) - n), (True, 2))

# ---- Clear image cache: renamed away at once, deleted in the background, never read as data
for i in range(3):
    put(os.path.join(data, "imgcache", "cards", f"{i}.jpg"), b"x" * 100)
put(os.path.join(data, M._CLEARING_PREFIX + "old", "leftover.json"), b'{"a": "1-1.jpg"}')
check("size is shown", CR.api_imgcache_clear.__name__, "api_imgcache_clear")
CR._IMGCACHE_SIZE.clear()
check("size of the cache", CR.api_imgcache()["bytes"], 300)
put(os.path.join(data, "imgcache", "cards", "more.jpg"), b"x" * 100)
check("size is remembered for a short while", CR.api_imgcache()["bytes"], 300)
check("and only for 30 seconds", CR._IMGCACHE_SIZE_TTL, 30)
r = CR.api_imgcache_clear()
check("freed comes from one walk", r, {"freed": 400})
check("cache is gone at once", os.path.exists(os.path.join(data, "imgcache")), False)
check("a clear drops the remembered size", CR._IMGCACHE_SIZE.get("bytes"), None)
put(os.path.join(data, "imgcache", "cards", "x.jpg"), b"x" * 50)
check("size after a clear is read fresh", CR.api_imgcache()["bytes"], 50)
os.remove(os.path.join(data, "imgcache", "cards", "x.jpg"))
M.imgcache("cards", "new.jpg")  # made when needed
check("cache comes back when needed", os.path.isdir(os.path.join(data, "imgcache", "cards")), True)
for _ in range(50):
    left = [n for n in os.listdir(data) if n.startswith(M._CLEARING_PREFIX) and n != M._CLEARING_PREFIX + "old"]
    if not left:
        break
    time.sleep(0.1)
check("renamed folder deleted in the background", left, [])
seen = []
real_load = M.json.loads
M.json.loads = lambda raw, *a, **k: (seen.append(raw), real_load(raw, *a, **k))[1]
TIDY._stills_refs(os.path.realpath(ST), {})
M.json.loads = real_load
check("a renamed cache folder is not read", any("1-1.jpg" in s for s in seen), False)
os.makedirs(os.path.join(data, "keepme"))
M._remove_clearing_folders()
for _ in range(50):
    if not os.path.exists(os.path.join(data, M._CLEARING_PREFIX + "old")):
        break
    time.sleep(0.1)
check("start-up removes only its own leftover folder", (os.path.exists(os.path.join(data, M._CLEARING_PREFIX + "old")),
      os.path.isdir(os.path.join(data, "keepme")), os.path.isdir(ST)), (False, True, True))

print("image cache clear: " + ("all passed" if not fails else f"{len(fails)} FAILED"))
sys.exit(1 if fails else 0)
