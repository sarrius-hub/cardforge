"""An update must keep the user's settings. Each step runs in a fresh Python (a restart on the new image) on the same data
folder: saved values survive, keys this version doesn't know are kept in the file, a setting added by a newer version gets
its default without touching the rest, a damaged file falls back to its last good copy, and setup is not offered again.
Run from the repo root: python3 scripts/test_update_keeps_settings.py"""
import json, os, subprocess, sys, tempfile

data = tempfile.mkdtemp()
root = os.getcwd()  # the repo root, or /srv inside the image (run from there)
env = {**os.environ, "DATA_DIR": data, "PYTHONPATH": root}
for k in ("SONARR_URL", "PLEX_URL", "TV_DIR", "BACKUP_DIR", "COVERS_DIR", "TMDB_KEY"):
    env.pop(k, None)

def run(code: str) -> str:
    r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, cwd=root)
    if r.returncode:
        print(r.stderr[-800:])
    return r.stdout.strip()

ok = True
def check(name, got, want):
    global ok
    good = got == want
    print(("PASS " if good else "FAIL ") + name + ("" if good else f"\n   got  {got!r}\n   want {want!r}"))
    ok = ok and good

# the first version saves settings and finishes setup
run("from app import settings; settings.save({'SONARR_URL': 'http://sonarr:8989', 'TMDB_KEY': 'abc', 'PLEX_URL': 'http://plex:32400', 'SETUP_DONE': '1', 'AUTO_MODE': 'save'})")
# an older or newer version also left a key this version doesn't know
p = os.path.join(data, "settings.json")
saved = json.load(open(p)); saved["SOME_FUTURE_KEY"] = "keep me"; json.dump(saved, open(p, "w"))

# restart 1: everything is still there, and setup is not offered again
out = run("from app import settings, setup; v = settings.load(); print(v['SONARR_URL'], v['TMDB_KEY'], v['PLEX_URL'], v['AUTO_MODE'], setup.is_complete())")
check("saved settings survive a restart", out, "http://sonarr:8989 abc http://plex:32400 save True")

# restart 2 saves one change: the other values and the unknown key are kept in the file
run("from app import settings; settings.save({'PLEX_URL': 'http://plex2:32400'})")
now = json.load(open(p))
check("a later save keeps the other values", (now["SONARR_URL"], now["TMDB_KEY"], now["PLEX_URL"]), ("http://sonarr:8989", "abc", "http://plex2:32400"))
check("a key this version doesn't know is kept", now.get("SOME_FUTURE_KEY"), "keep me")

# a setting this file has never had gets its default and nothing else changes
out = run("from app import settings; v = settings.load(); print(repr(v['FOLDER_SEASON']), v['SONARR_URL'])")
check("a newer setting takes its default", out, "'' http://sonarr:8989")

# the file is damaged (a crash or a full disk): the last good copy is used and nothing is lost
open(p, "w").write("{ not json")
out = run("from app import settings, setup; v = settings.load(); print(v['SONARR_URL'], v['PLEX_URL'], setup.is_complete(), bool(settings.problem()))")
check("a damaged file falls back to its last good copy", out, "http://sonarr:8989 http://plex2:32400 True True")
sys.exit(0 if ok else 1)
