"""Tests for settings export and import: python3 scripts/test_settingsio.py
Temporary folders and a temporary DATA_DIR, obviously fake keys and hosts; no server, Sonarr or NAS."""
import copy
import json
import os
import sys
import tempfile

root = tempfile.mkdtemp()
tv, bk, mx, mv = (os.path.join(root, n) for n in ("tv", "backup", "mediux", "movies"))
for d in (tv, bk, mx, mv):
    os.makedirs(d)
for k in list(os.environ):
    if k.startswith(("SONARR_", "RADARR_", "PLEX_", "MEDIUX_", "COVERS_")) or k.endswith(("_KEY", "_TOKEN")):
        del os.environ[k]
data = os.path.join(root, "data")
os.environ.update(DATA_DIR=data, TV_DIR=tv, BACKUP_DIR=bk, MEDIUX_DIR=mx, MOVIES_DIR=mv, FILM_DIR="")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fastapi.testclient import TestClient  # noqa: E402

from app import main as M, settings, settingsio  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


SECRETS = {"SONARR_API_KEY": "FAKE-SONARR-KEY-123", "RADARR_API_KEY": "FAKE-RADARR-KEY-456", "TMDB_KEY": "FAKE-TMDB-KEY-789",
           "PLEX_TOKEN": "FAKE-PLEX-TOKEN-abc", "WHATFONTIS_API_KEY": "FAKE-WFI-KEY-def", "FANART_API_KEY": "FAKE-FANART-KEY-ghi"}
start = {**SECRETS, "SONARR_URL": "http://user:FAKE-PASS-1@sonarr.fake.example:8989/sonarr?apikey=FAKE-QUERY-1",
         "RADARR_URL": "https://radarr.fake.example", "PLEX_URL": "http://plex.fake.example:32400/?X-Plex-Token=FAKE-PLEX-TOKEN-abc",
         "SONARR_PATH_MAP": f"\\\\NAS-FAKE\\share\\TV={tv};Y:\\Other=/other", "RADARR_PATH_MAP": f"Y:\\Movies={mv}",
         "AUTO_MODE": "ask", "SETUP_DONE": "1", "NAME_POSTER": "{{Title}} ({{Year}})"}
settings.save(start)
FAKES = list(SECRETS.values()) + ["FAKE-PASS-1", "FAKE-QUERY-1", "sonarr.fake.example", "radarr.fake.example", "plex.fake.example", "NAS-FAKE", "user:"]
sfile = os.path.join(data, "settings.json")
client = TestClient(M.app, headers={"X-CardForge": "1"})
J = {"content-type": "application/json"}

# every key is classified
check("every key classified", sorted(set(settings._KEYS) - set(settingsio.CLASS)), [])
check("no stray classes", sorted(set(settingsio.CLASS) - set(settings._KEYS)), [])

# full export, then a round trip into a fresh DATA_DIR gives the same settings
full = settingsio.export("full")
check("full has every key but the internal one", sorted(full["settings"]), sorted(set(settings._KEYS) - {"SETUP_DONE"}))
check("full keeps a secret", full["settings"]["SONARR_API_KEY"], SECRETS["SONARR_API_KEY"])
check("unset folder exports empty", full["settings"]["MOVIES_BACKUP_DIR"], "")
r = client.post("/api/settings/export", content=json.dumps({"kind": "full"}), headers=J)
check("export endpoint", (r.status_code, r.headers["cache-control"], "cardforge-settings-full-" in r.headers["content-disposition"]), (200, "no-store", True))
check("export endpoint body", r.json()["settings"], full["settings"])
check("export needs json type", client.post("/api/settings/export", content='{"kind":"full"}', headers={"content-type": "text/plain"}).status_code, 415)

settings.DATA = os.path.join(root, "data2")
from app import setup  # noqa: E402
setup._code["value"] = "TESTCODE"  # a fresh install is still in first-run setup: a restore needs its code
client = TestClient(M.app, headers={setup.HEADER: "TESTCODE", "X-CardForge": "1"})
settings._cache["vals"] = None
p = settingsio.plan(full)
check("full plan has no errors", p["errors"], [])
rr = client.post("/api/settings/import", content=json.dumps(full), headers=J)
check("import ok", rr.status_code, 200)
check("round trip identical", settingsio.export("full")["settings"], full["settings"])
check("optional folder none survives", json.load(open(os.path.join(settings.DATA, "settings.json")))["MOVIES_BACKUP_DIR"], "none")
check("movies backup still unset", settings.movies_backup_dir(), "")

# redacted: no secrets, no hosts; refused on import
red = settingsio.export("redacted")
text = json.dumps(red)
for f in FAKES:
    check("redacted lacks " + f[:8], f in text, False)
check("redacted marks secret", red["settings"]["TMDB_KEY"], "<redacted>")
check("same host same name", red["settings"]["SONARR_URL"].split("/")[2], "host-1:8989")
check("path map host", red["settings"]["SONARR_PATH_MAP"].startswith("\\\\host-"), True)
p = settingsio.plan(red)
check("redacted refused", (len(p["errors"]), "redacted" in p["errors"][0]), (1, True))

# an invalid file leaves settings.json untouched
before = open(os.path.join(settings.DATA, "settings.json"), "rb").read()
bad = copy.deepcopy(full)
bad["settings"]["SONARR_URL"] = "ftp://fake.example"
bad["settings"]["AUTO_MODE"] = "maybe"
bad["settings"]["TV_DIR"] = os.path.join(root, "missing")
bad["settings"]["CACHE_ALERT_MB"] = "-5"
bad["settings"]["NAME_POSTER"] = "{{Nope}}"
bad["settings"]["TMDB_KEY"] = "FAKE-LINE\nBREAK"
rr = client.post("/api/settings/import", content=json.dumps(bad), headers=J)
check("bad import refused", rr.status_code, 400)
check("bad import errors", len(rr.json()["errors"]) >= 6, True)
check("settings.json unchanged", open(os.path.join(settings.DATA, "settings.json"), "rb").read(), before)
check("errors hide secrets", "FAKE-LINE" in json.dumps(rr.json()), False)
for body, label in (("not json", "not json"), ('{"a":1}', "wrong file"), ('{"cardforge_settings":1,"kind":"full","settings":[]}', "settings list")):
    rr = client.post("/api/settings/import/check", content=body, headers=J)
    check("refused " + label, rr.status_code == 400 or bool(rr.json().get("errors")), True)
check("too big", client.post("/api/settings/import/check", content=" " * 1_100_000, headers=J).status_code, 413)

# masked / absent secrets keep the stored value; a Mediux token in an old export is ignored (that API is gone)
m = copy.deepcopy(full)
m["settings"]["SONARR_API_KEY"] = "••••-123"
m["settings"]["TMDB_KEY"] = "<redacted>"
del m["settings"]["PLEX_TOKEN"]
m["settings"]["RADARR_API_KEY"] = ""
m["settings"]["MEDIUX_TOKEN"] = "FAKE-OTHER-TOKEN"
m["settings"]["SONARR_URL"] = "http://other.fake.example:8989"
m["settings"]["AUTO_MODE"] = "save"
m["settings"]["FANART_API_KEY"] = "FAKE-NEW-FANART"
m["settings"]["NAME_POSTER"] = ""
m["settings"]["BOGUS"] = "x"
p = settingsio.plan(m)
check("masked plan ok", p["errors"], [])
rr = client.post("/api/settings/import/check", content=json.dumps(m), headers=J).json()
t = json.dumps(rr)
for f in list(SECRETS.values()) + ["FAKE-OTHER-TOKEN", "FAKE-NEW-FANART"]:
    check("changes hide " + f[:10], f in t, False)
rows = {c["key"]: c for c in rr["changes"]}
check("auto mode highlighted", bool(rows["AUTO_MODE"].get("highlight")), True)
check("url+kept key highlighted", "Sonarr API key" in rows["SONARR_URL"].get("highlight", ""), True)
check("url shown without credentials", rows["SONARR_URL"]["from"], "http://sonarr.fake.example:8989/sonarr")
check("secret row has no values", ("from" in rows["FANART_API_KEY"], rows["FANART_API_KEY"]["status"]), (False, "changed"))
check("name reset", rows["NAME_POSTER"]["status"], "reset")
check("old mediux token ignored", ("MEDIUX_TOKEN" not in rows, any("MEDIUX_TOKEN" in w for w in rr["warnings"])), (True, True))
check("unknown key warned", any("BOGUS" in w for w in rr["warnings"]), True)
client.post("/api/settings/import", content=json.dumps(m), headers=J)
now = settings.load()
check("kept sonarr key", now["SONARR_API_KEY"], SECRETS["SONARR_API_KEY"])
check("kept plex token", now["PLEX_TOKEN"], SECRETS["PLEX_TOKEN"])
check("kept radarr key", now["RADARR_API_KEY"], SECRETS["RADARR_API_KEY"])
check("old mediux token not stored", now.get("MEDIUX_TOKEN"), None)
check("fanart changed", now["FANART_API_KEY"], "FAKE-NEW-FANART")
check("name reset to default", now["NAME_POSTER"], "")

# a path map that disagrees with its folder is refused; the same folder twice too
d = copy.deepcopy(full)
d["settings"]["SONARR_PATH_MAP"] = "Y:\\TV=/elsewhere"
check("path map mismatch refused", len(settingsio.plan(d)["errors"]), 1)
d = copy.deepcopy(full)
d["settings"]["BACKUP_DIR"] = tv
check("same folder twice refused", len(settingsio.plan(d)["errors"]), 1)
d = copy.deepcopy(full)
d["settings"]["TV_DIR"] = ""
check("TV required", len(settingsio.plan(d)["errors"]), 1)
d = copy.deepcopy(full)
d["settings"]["BACKUP_DIR"] = ""
settingsio.apply(settingsio.plan(d))
check("empty optional folder written as none", json.load(open(os.path.join(settings.DATA, "settings.json")))["BACKUP_DIR"], "none")
check("backup off", settings.backup_dir(), "")
check("no temp file left", [f for f in os.listdir(settings.DATA) if f.endswith(".tmp")], [])
for ep in ("/api/settings/import", "/api/settings/import/check"):
    check("415 " + ep, client.post(ep, content="{}", headers={"content-type": "text/plain"}).status_code, 415)
bad2 = {"cardforge_settings": 1, "kind": "full", "settings": {"TV_DIR": "", "SONARR_URL": "http://a.fake.example", "SONARR_API_KEY": "FAKE-KEY-1"}}  # TV Shows can't be empty while Sonarr is connected
rr = client.post("/api/settings/import", content=json.dumps(bad2), headers=J)
check("import 400 has error string", isinstance(rr.json().get("error"), str) and bool(rr.json()["error"]), True)
# PUT /api/locations after the refactor
ok = client.put("/api/locations", json={"tv": tv, "backup": ""})
check("PUT locations valid", (ok.status_code, ok.json()["backup"]["set"]), (200, False))
nope = client.put("/api/locations", json={"tv": os.path.join(root, "missing")})
check("PUT locations bad path", (nope.status_code, "isn't a folder" in json.dumps(nope.json())), (400, True))
rel = client.put("/api/locations", json={"movies_backup": "relative"})
check("PUT locations relative refused", rel.status_code, 400)
# a URL reset to empty doesn't warn about the stored key
settings.save({"SONARR_URL": "http://a.fake.example", "SONARR_API_KEY": "FAKE-KEY-123"})
rs = copy.deepcopy(full)
rs["settings"]["SONARR_URL"] = ""
rs["settings"]["SONARR_API_KEY"] = ""
rows = {c["key"]: c for c in settingsio.plan(rs)["changes"]}
check("no warning when URL reset", rows["SONARR_URL"].get("highlight"), None)
# an import never touches whether setup is finished (a file without it, or with it empty or set, changes nothing)
settings.save({"SETUP_DONE": "1"})
for extra in ({}, {"SETUP_DONE": ""}, {"SETUP_DONE": "1"}):
    f = copy.deepcopy(full)
    f["settings"].update(extra)
    pl = settingsio.plan(f)
    check("import leaves SETUP_DONE alone", ("SETUP_DONE" in pl["writes"], any(c["key"] == "SETUP_DONE" for c in pl["changes"])), (False, False))
settings.save({"SETUP_DONE": ""})
check("setup state not exported", "SETUP_DONE" in settingsio.export("full")["settings"], False)
settings.save({"SETUP_DONE": "1"})
check("settings still answer after an import", client.get("/api/settings").status_code, 200)
# two saves at once keep both keys and a valid file
import threading  # noqa: E402
ths = [threading.Thread(target=lambda i=i: [settings.save({"NAME_POSTER" if i else "NAME_TITLECARD": f"{{{{Title}}}} {n}"}) for n in range(40)]) for i in (0, 1)]
[t.start() for t in ths]
[t.join() for t in ths]
disk = json.load(open(os.path.join(settings.DATA, "settings.json")))
check("concurrent saves keep both keys", ("NAME_POSTER" in disk, "NAME_TITLECARD" in disk), (True, True))
if fails:
    print(len(fails), "failed")
    sys.exit(1)
print("settings export/import: all passed")
