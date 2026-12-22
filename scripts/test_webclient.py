"""Shared web clients: TMDB, Sonarr and Radarr calls reuse one httpx client each (not a new one per call), send the same
address, headers, params and timeout as before, and word errors as before (never the TMDB address). python3 scripts/test_webclient.py
No network: the clients are stand-ins with a mock transport."""
import os
import sys
import tempfile
import threading

root = tempfile.mkdtemp()
os.environ.update(DATA_DIR=os.path.join(root, "data"), TV_DIR=root, BACKUP_DIR=root)
os.makedirs(os.environ["DATA_DIR"])
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import httpx  # noqa: E402

from app import main as M  # noqa: E402
from app import posters, settings, sources, webclient  # noqa: E402
from fastapi import HTTPException  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", str(got)[:300], "\n   want", str(want)[:300])


seen = []
state = {"code": 200}


def handler(req: httpx.Request):
    seen.append((str(req.url), dict(req.headers)))
    if state["code"] == "down":
        raise httpx.ConnectError("down")
    return httpx.Response(state["code"], json={"ok": 1})


made = []


def make():
    c = httpx.Client(transport=httpx.MockTransport(handler))
    made.append(c)
    return c


real_make = webclient.make
webclient.make = make
webclient._CLIENTS.clear()
settings.TMDB_KEY = "k" * 32
real_load = settings.load
settings.load = lambda: {**real_load(), "SONARR_URL": "http://sonarr:8989/", "SONARR_API_KEY": "SK", "RADARR_URL": "http://radarr:7878", "RADARR_API_KEY": "RK"}

# two calls, one client
sources.tmdb_get("/tv/1")
sources.tmdb_get("/tv/2", language="en")
check("TMDB: two calls reuse one client", len(made), 1)
check("TMDB: full address and the key as a parameter", [s[0] for s in seen], ["https://api.themoviedb.org/3/tv/1?api_key=" + "k" * 32, "https://api.themoviedb.org/3/tv/2?language=en&api_key=" + "k" * 32])
settings.TMDB_KEY = "t" * 50
seen.clear()
sources.tmdb_get("/tv/3")
check("TMDB: a v4 token goes in the header", (seen[0][0], seen[0][1].get("authorization")), ("https://api.themoviedb.org/3/tv/3", "Bearer " + "t" * 50))
for code, msg in ((404, LookupError), (401, ValueError), (500, ValueError)):
    state["code"] = code
    try:
        sources.tmdb_get("/x")
        check("TMDB error %s" % code, "no error", msg)
    except msg as e:
        check("TMDB error %s never echoes the address" % code, "themoviedb" in str(e) or "api_key" in str(e), False)
state["code"] = "down"
try:
    sources.tmdb_get("/x")
except ValueError as e:
    check("TMDB: no answer", str(e), "TMDB didn't answer")
state["code"] = 200

# Sonarr and Radarr: each has its own client, reused
seen.clear()
M._sonarr_get("/series", a=1)
M._sonarr_get("/episode")
check("Sonarr: one more client, reused", len(made), 2)
check("Sonarr: address, params and key", [(s[0], s[1].get("x-api-key")) for s in seen], [("http://sonarr:8989/api/v3/series?a=1", "SK"), ("http://sonarr:8989/api/v3/episode", "SK")])
state["code"] = "down"
try:
    M._sonarr_get("/series")
except HTTPException as e:
    check("Sonarr: no answer", (e.status_code, e.detail.startswith("Sonarr didn't answer (")), (M.UPSTREAM, True))
state["code"] = 200
seen.clear()
posters._RADARR.clear()
posters.radarr("/movie")
posters._RADARR.clear()
posters.radarr("/movie")
check("Radarr: one more client, reused", len(made), 3)
check("Radarr: address and key", [(s[0], s[1].get("x-api-key")) for s in seen], [("http://radarr:7878/api/v3/movie", "RK")] * 2)
for code, want in ((401, "Radarr refused the API key (check it in Settings)."), (500, "Radarr answered 500.")):
    state["code"] = code
    posters._RADARR.clear()
    try:
        posters.radarr("/movie")
    except HTTPException as e:
        check("Radarr %s" % code, e.detail, want)
state["code"] = 200
check("three services, three clients", sorted(webclient._CLIENTS), ["radarr", "sonarr", "tmdb"])

# threads asking at once still make one
webclient._CLIENTS.clear()
made.clear()
ths = [threading.Thread(target=webclient.client, args=("tmdb",)) for _ in range(20)]
[t.start() for t in ths]
[t.join() for t in ths]
check("twenty threads, one client", len(made), 1)

# the real client (made by webclient.make) keeps no cookies, as a one-off httpx.get kept none
rc = real_make()
rc._transport = httpx.MockTransport(lambda req: httpx.Response(200, headers={"Set-Cookie": "a=b; Path=/"}, json={}))
rc.get("http://example.com/x")
check("the real client keeps no cookies", len(rc.cookies.jar), 0)
if fails:
    print(len(fails), "FAILED")
    sys.exit(1)
print("shared web client tests passed")
