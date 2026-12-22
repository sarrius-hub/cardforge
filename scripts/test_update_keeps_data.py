"""An update (a restart on a new image) must never delete, rename, move or rewrite what is in the data folder.
Builds a data folder full of the things the old start-up clean-ups used to touch, starts the whole app (every start-up step)
twice, and checks every file is still there with the same bytes. The only allowed changes are NEW files (the backups folder
databackup.py copies into, a built-in template copied in when missing) and the one "setup is done" mark added to settings.json
of an install that is already set up. Run from the repo root: PYTHONPATH=. python3 scripts/test_update_keeps_data.py"""
import hashlib, json, os, shutil, sys, tempfile

data = tempfile.mkdtemp()
os.environ["DATA_DIR"] = data
os.environ["ASSETS_DIR"] = os.path.join(data, "assets")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app import main as M, render, settings

def put(rel, content):
    p = os.path.join(data, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(content if isinstance(content, bytes) else content.encode())

base = {"dx": 1.3, "dy": 1.5, "blur": 2.5, "color": "#000000", "opacity": 0.76}
# a template the old clean-ups would have deleted (old Default font), renamed (look-alike name) or rewritten (old shadow)
put("recipes/Default.json", json.dumps({"name": "Default", "title": {"font": "OPTIKabelBoldCondensed", "shadows": [dict(base)]}}))
put("recipes/My_ Card.json", json.dumps({"name": "My_ Card", "title": {"shadows": [dict(base)]}}))
put("recipes/Plain.json", json.dumps({"name": "Plain"}))
# the same picture as the built-in gradient under another name (the old clean-up merged it and deleted the copy)
os.makedirs(os.path.join(data, "assets"), exist_ok=True)
shutil.copyfile(os.path.join(render.ASSET_DIRS[1], "v2-gradient.png"), os.path.join(data, "assets", "my-own-copy.png"))
put("assets/other.png", b"not a real picture")
put("fonts/MyFont.ttf", b"font bytes")
put("shows/5.json", json.dumps({"recipe": "My_ Card", "episodes": {"S01E01": {"title": "Pilot"}}}))
put("stills/keep.jpg", b"jpeg bytes")
put("cache/leftover.bin", b"x")        # the old folders the clean-up used to remove
put("thumbs/t.jpg", b"x")
put("push/subscriptions.json", "[]")
put("models/model.onnx", b"model")
put("bin/ffmpeg", b"binary")

def snapshot():
    out = {}
    for root, _d, files in os.walk(data):
        for f in files:
            p = os.path.join(root, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, data)] = hashlib.sha256(fh.read()).hexdigest()
    return out

put("settings.json", json.dumps({"SONARR_URL": "http://sonarr:8989", "SONARR_API_KEY": "key", "TMDB_KEY": "tmdb", "NAME_POSTER": "{{Title}}"}))
put("mediux/Show/poster.jpg", b"a card waiting for Mediux in the old folder")
put("recipes/example-card-v2.json", json.dumps({"name": "example-card-v2"}))  # an earlier name of the built-in template
put("shows/6.json", json.dumps({"recipe": "example-card-v2"}))
put("cache/old.jpg", b"an old still")
put("shows/7.json", json.dumps({"episodes": {"S01E01": {"still": {"path": os.path.join(data, "cache", "old.jpg")}}}}))
os.environ["APP_VERSION"] = "test-1"

before = snapshot()
from fastapi.testclient import TestClient  # noqa: E402
for _ in range(2):  # two restarts: the whole app starts, every start-up step runs
    with TestClient(M.app) as c:
        c.get("/api/health")
        M.recipe_dir()
after = snapshot()

ok = True
lost = sorted(set(before) - set(after))
# recipes/Default.json is refreshed on purpose at start-up (it follows the built-in Default, the old copy goes to backups/: scripts/test_default_refresh.py)
changed = sorted(k for k in before if k in after and before[k] != after[k] and k not in ("settings.json", "recipes/Default.json"))

sj_after = json.load(open(os.path.join(data, "settings.json")))
sj_ok = {k: v for k, v in sj_after.items() if k != "SETUP_DONE"} == {"SONARR_URL": "http://sonarr:8989", "SONARR_API_KEY": "key", "TMDB_KEY": "tmdb", "NAME_POSTER": "{{Title}}"}
checks = [("nothing deleted", lost), ("nothing rewritten", changed), ("settings.json keeps every setting (only the setup-done mark is added)", [] if sj_ok else sj_after),
          ("no old template or still was moved or renamed", [k for k in ("recipes/example-card-v2.json", "cache/old.jpg", "mediux/Show/poster.jpg") if k not in after]),
          ("an install that is already set up is not offered setup", [] if sj_after.get("SETUP_DONE") == "1" else ["SETUP_DONE missing"])]
for name, bad in checks:
    print(("PASS " if not bad else "FAIL ") + name + ("" if not bad else f": {bad}"))
    ok = ok and not bad
sys.exit(0 if ok else 1)
