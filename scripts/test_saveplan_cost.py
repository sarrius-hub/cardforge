"""The save preview is cheap where it can be (python3 scripts/test_saveplan_cost.py): an episode that is up to date is not looked at closely
(no Stills listing hash, no card file stats) unless "Save all again" asks for it; the pictures are read only when they can change the answer
(equal size in Backup's Stills) and not again while the answer is remembered. A small simulated show in temporary folders."""
import builtins, os, sys, tempfile, shutil, json, collections
root = tempfile.mkdtemp(); tv, bk, data = (os.path.join(root, n) for n in ("tv", "backup", "data"))
for d in (tv, bk, data): os.makedirs(d)
os.environ.update(DATA_DIR=data, TV_DIR=tv, BACKUP_DIR=bk)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from PIL import Image
from app import main as M, showroutes as SH
SEAS, EPS = 3, 4
SHOW = {"id": 1, "title": "Big Show", "year": 2020, "tmdbId": 1, "tvdbId": 2, "path": "/tv/Big Show", "network": "", "status": "continuing", "seasons": [{"seasonNumber": s} for s in range(1, SEAS + 1)], "images": []}
eps, files = [], []
for s in range(1, SEAS + 1):
    for e in range(1, EPS + 1):
        i = s * 100 + e
        eps.append({"id": i, "seriesId": 1, "seasonNumber": s, "episodeNumber": e, "title": f"Ep {s}x{e}", "airDate": "2020-01-01", "episodeFileId": i, "hasFile": True})
        files.append({"id": i, "relativePath": f"Season {s:02d}/Big Show - S{s:02d}E{e:02d}.mkv", "seriesId": 1})
M.sonarr = lambda path, **p: {"/series": [SHOW], "/episode": eps, "/episodefile": files}[path]
M.tmdb_id = lambda sid, cfg=None: 1
zf = os.path.join(bk, "Big Show"); [os.makedirs(os.path.join(zf, sub), exist_ok=True) for sub in M.Z_SUBFOLDERS]
cfgeps = {}
stills = os.path.join(data, "stills"); os.makedirs(stills)
import io
for s in range(1, SEAS + 1):
    sd = os.path.join(tv, "Big Show", f"Season {s:02d}"); os.makedirs(sd)
    os.makedirs(os.path.join(zf, "Stills", f"Season {s:02d}")); os.makedirs(os.path.join(zf, "Cards", f"Season {s:02d}"))
    for e in range(1, EPS + 1):
        stem = f"Big Show - S{s:02d}E{e:02d}"
        open(os.path.join(sd, stem + ".mkv"), "wb").write(b"v")
        img = Image.new("RGB", (160, 90), (s * 7 % 255, e * 11 % 255, 80)); st = os.path.join(stills, f"{s}_{e}.jpg"); img.save(st, "JPEG")
        shutil.copy2(st, os.path.join(zf, "Stills", f"Season {s:02d}", f"S{s:02d}E{e:02d}.jpg"))
        card = os.path.join(sd, stem + ".jpg"); data_b = b"card" * 50; M.render.save_bytes(data_b, card); M.render.save_bytes(data_b, os.path.join(zf, "Cards", f"Season {s:02d}", stem + "-thumb.jpg"))
        cfgeps[f"S{s:02d}E{e:02d}"] = {"still": {"path": st, "ref": st, "source": "tmdb"}, "saved_at": "2026-01-01 10:00", "saved_name": stem + "-thumb.jpg", "saved_file": M.card_file_record(card, data_b)}
M.save_show_cfg(1, {"z_folder": "Big Show", "episodes": cfgeps})
# make them "up to date": saved_key = current design key
cfg = M.show_cfg(1)
for s in range(1, SEAS + 1):
    for ep in SH.with_keys(1, M.season_episodes(1, s), fetch=False):
        cfg["episodes"][ep["code"]]["saved_key"] = M.design_key(1, ep, cfg)
M.save_show_cfg(1, cfg)
__import__("app.stillstidy", fromlist=["x"])._SAME_MEMO.clear()
cnt = collections.Counter()
rs, rl, ro, ot = os.stat, os.listdir, builtins.open, os.scandir
os.stat = lambda *a, **k: (cnt.update(["stat"]), rs(*a, **k))[1]
os.listdir = lambda *a, **k: (cnt.update(["listdir"]), rl(*a, **k))[1]
def op(f, mode="r", *a, **k):
    if isinstance(f, str) and "b" in str(mode) and "r" in str(mode) and f.startswith(root) and f.endswith((".jpg", ".png")): cnt.update(["read"])
    return ro(f, mode, *a, **k)
builtins.open = op

fails = []
def check(label, ok, extra=""):
    if not ok:
        fails.append(label)
    print(("ok    " if ok else "FAIL  ") + label + (f" ({extra})" if extra and not ok else ""))
n = SEAS * EPS
def run(detail):
    cnt.clear(); out = [SH.save_plan(1, s, set(M.SAVE_PLACES), detail=detail) for s in range(1, SEAS + 1)]; return out, dict(cnt)
plain, c1 = run(False)
rows = [r for p in plain for r in p["episodes"]]
check("every episode is up to date", all(r["state"] == "skip" for r in rows) and len(rows) == n, [r["state"] for r in rows][:3])
check("no picture is read when nothing needs a close look", c1.get("read", 0) == 0, c1)
check("an up to date card isn't looked at closely: no Stills answer, no file stats kept", all(r["still"] is None and r["expect"] == {} for r in rows))
stillstidy_memo = __import__("app.stillstidy", fromlist=["x"])._SAME_MEMO
stillstidy_memo.clear()
detail, c2 = run(True)
rows = [r for p in detail for r in p["episodes"]]
check("with Save all again each saved still is compared with its copy in Backup (equal sizes: read once each)", c2.get("read", 0) == 2 * n, c2)
check("and the answer is the exact one: the same picture is left alone", all(r["still"]["action"] == "same" and r["still"]["remove"] == [] for r in rows))
check("the card files are looked at once each, for the guard", all(set(r["expect"]) == {"backup", "tv"} for r in rows))
_, c3 = run(True)
check("asked again, nothing is read again (the answer is remembered)", c3.get("read", 0) == 0, c3)
check("looking closely costs more file calls than not", c2["stat"] > c1["stat"], (c1, c2))
print("save plan cost: all passed" if not fails else "save plan cost: FAILED")
sys.exit(1 if fails else 0)
