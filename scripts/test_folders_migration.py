"""Movies backup / Collections backup start from the old Film posters folder: from the repo root: python3 scripts/test_folders_migration.py
Each case runs in its own process (settings reads the environment when it is imported). No server, Sonarr or NAS."""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.getcwd()  # the repo root, or /srv inside the image (run from there)
CODE = "from app import settings as s; print(s.movies_backup_dir() + '|' + s.collections_backup_dir())"
fails = []


def run(label, want, env=None, saved=None):
    data = tempfile.mkdtemp()
    if saved is not None:
        with open(os.path.join(data, "settings.json"), "w", encoding="utf-8") as f:
            json.dump(saved, f)
    e = {k: v for k, v in os.environ.items() if k not in ("FILM_DIR", "MOVIES_BACKUP_DIR", "COLLECTIONS_BACKUP_DIR")}
    e.update(env or {}, DATA_DIR=data, PYTHONPATH=ROOT)
    out = subprocess.run([sys.executable, "-c", CODE], env=e, capture_output=True, text=True, cwd=ROOT)
    got = out.stdout.strip()
    if got != want:
        fails.append(label)
        print("FAIL", label, "got", repr(got), "want", repr(want), out.stderr[-300:])


run("nothing set: the old default", "/film|/film")
run("old env only", "/old-env|/old-env", {"FILM_DIR": "/old-env"})
run("new env only", "/m-env|/c-env", {"MOVIES_BACKUP_DIR": "/m-env", "COLLECTIONS_BACKUP_DIR": "/c-env"})
run("new env beats old env", "/m-env|/old-env", {"MOVIES_BACKUP_DIR": "/m-env", "FILM_DIR": "/old-env"})
run("saved old path", "/old-saved|/old-saved", {"FILM_DIR": "/old-env"}, {"FILM_DIR": "/old-saved"})
run("saved old path beats new env", "/old-saved|/old-saved", {"MOVIES_BACKUP_DIR": "/m-env"}, {"FILM_DIR": "/old-saved"})
run("saved old none carries to both", "|", {"FILM_DIR": "/old-env"}, {"FILM_DIR": "none"})
run("saved new key beats saved old", "/m-new|/old-saved", None, {"FILM_DIR": "/old-saved", "MOVIES_BACKUP_DIR": "/m-new"})
run("one new key saved, other follows old", "/m-new|/old-saved", None, {"FILM_DIR": "/old-saved", "MOVIES_BACKUP_DIR": "/m-new"})
run("one new key saved, other follows env", "/film|/c-new", None, {"COLLECTIONS_BACKUP_DIR": "/c-new"})
run("saved new none stays none", "|/old-saved", None, {"FILM_DIR": "/old-saved", "MOVIES_BACKUP_DIR": "none"})

# saving a new key keeps the saved old value (so the other key still follows it)
data = tempfile.mkdtemp()
with open(os.path.join(data, "settings.json"), "w", encoding="utf-8") as f:
    json.dump({"FILM_DIR": "/old-saved"}, f)
code = ("from app import settings as s; s.save({'MOVIES_BACKUP_DIR': '/m-new'}); "
        "print(s.movies_backup_dir() + '|' + s.collections_backup_dir())")
out = subprocess.run([sys.executable, "-c", code], env={**os.environ, "DATA_DIR": data, "PYTHONPATH": ROOT}, capture_output=True, text=True, cwd=ROOT)
if out.stdout.strip() != "/m-new|/old-saved":
    fails.append("save keeps legacy")
    print("FAIL save keeps legacy", repr(out.stdout), out.stderr[-300:])

# Settings -> Folders saving rules (needs the app's packages)
code = r"""
import os, sys, tempfile
from fastapi.testclient import TestClient
from app import main, settings
from app import settings as _settings; _settings.save({"SETUP_DONE": "1"})  # an installed app, not one in first-run setup  # noqa: E402
base = tempfile.mkdtemp()
def mk(n):
    p = os.path.join(base, n); os.makedirs(p); return p
tv, bk, mb, cb, mv = mk("tv"), mk("bk"), mk("mb"), mk("cb"), mk("mv"); os.makedirs(bk + "/inner")
c = TestClient(main.app, headers={"X-CardForge": "1"})
def put(b): return c.put("/api/locations", json=b).status_code
bad = []
def want(label, got, exp):
    if got != exp: bad.append(f"{label}: got {got} want {exp}")
want("movies and collections backup may share", put({"tv": tv, "movies_backup": mb, "collections_backup": mb}), 200)
want("other folders may not share", put({"backup": mb}), 400)
want("nested backups refused", put({"backup": bk, "movies_backup": bk + "/inner"}), 400)
want("separate backups ok", put({"backup": bk, "movies_backup": mb, "collections_backup": cb}), 200)
want("tv may be emptied without Sonarr", put({"tv": ""}), 200)
settings.save({"SONARR_URL": "http://a", "SONARR_API_KEY": "k", "RADARR_URL": "http://b", "RADARR_API_KEY": "k"})
want("tv required with Sonarr", put({"tv": ""}), 400)
want("movies required with Radarr", put({"movies": ""}), 400)
want("optional may be emptied", put({"backup": ""}), 200)
want("body without tv/movies is fine", put({"mediux": ""}), 200)
print("|".join(bad))
"""
out = subprocess.run([sys.executable, "-c", code], env={**os.environ, "DATA_DIR": tempfile.mkdtemp(), "PYTHONPATH": ROOT}, capture_output=True, text=True, cwd=ROOT)
if out.returncode or out.stdout.strip():
    fails.append("save rules")
    print("FAIL save rules", out.stdout.strip(), out.stderr[-400:])

print("folders migration:", "FAILED " + ", ".join(fails) if fails else "all ok")
sys.exit(1 if fails else 0)
