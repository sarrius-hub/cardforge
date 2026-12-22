"""Reading Mediux's public API, against a stand-in (the real service isn't contacted). Run from the repo root:
PYTHONPATH=. python3 scripts/test_mediuxread.py"""
import os, sys, time
sys.path.insert(0, os.getcwd())
import httpx
from fastapi import HTTPException
from app import mediuxread as m

ok = True
def check(name, got, want):
    global ok
    good = got == want
    print(("PASS " if good else "FAIL ") + name + ("" if good else f"\n   got  {got!r}\n   want {want!r}"))
    ok = ok and good

pic = lambda i, w=1280, h=720: {"id": i, "extension": "jpg", "language": "en", "width": w, "height": h, "updatedAt": "2026-11-01T00:00:00.000Z"}
calls = []
state = {"limit": False, "code": 429, "etag": False}
def handler(req: httpx.Request):
    calls.append((req.url.path, req.headers.get("if-none-match")))
    p = req.url.path
    if state["limit"]:
        return httpx.Response(state["code"], headers={"Retry-After": "120"})
    if state["etag"]:
        return httpx.Response(304) if req.headers.get("if-none-match") == '"a"' else httpx.Response(200, json={"data": {"id": 77, "title": "Show", "year": 2011}}, headers={"ETag": '"a"'})
    if p == "/shows/tmdb/1399":
        return httpx.Response(200, json={"data": {"id": 77, "title": "Show", "year": 2011}}, headers={"ETag": '"a"'})
    if p == "/shows/tmdb/0":
        return httpx.Response(404)
    if p == "/shows/77/sets":
        return httpx.Response(200, json={"data": [
            {"id": 5, "title": "Old", "creator": {"id": "x", "username": "Sarrius"}, "updatedAt": "2026-01-01T00:00:00.000Z", "downloadCount": 3},
            {"id": 6, "title": "New", "creator": {"id": "y", "username": "other"}, "updatedAt": "2026-02-01T00:00:00.000Z", "downloadCount": 1},
            {"id": 7, "title": "Newest", "creator": {"id": "x", "username": "sarrius"}, "updatedAt": "2026-03-01T00:00:00.000Z", "downloadCount": 0}]})
    if p == "/show-set/7":
        return httpx.Response(200, json={"data": {"id": 7, "title": "Newest", "creator": {"username": "sarrius"}, "updatedAt": "u",
            "show": {"id": 77, "poster": pic("p1", 1000, 1500), "backdrop": None, "seasons": [
                {"seasonNumber": 1, "poster": pic("s1", 1000, 1500), "episodes": [
                    {"episodeNumber": 1, "title": "Pilot", "titlecard": pic("c1")}, {"episodeNumber": 2, "title": "Two", "titlecard": None}]},
                {"seasonNumber": 0, "poster": None, "episodes": [{"episodeNumber": 1, "title": "Special", "titlecard": pic("c0")}]}]}}})
    return httpx.Response(500)
m._client = lambda: httpx.Client(transport=httpx.MockTransport(handler), headers={"Accept": "application/json"})

check("show by TMDB id", m.show(1399), {"id": 77, "title": "Show", "year": 2011})
check("an unknown show is None", m.show(0), None)
check("sets: all, newest first", [s["id"] for s in m.sets(77)], [7, 6, 5])
check("sets: one creator's (any letter case)", [s["id"] for s in m.sets(77, "SARRIUS")], [7, 5])
d = m.set_detail(7)
check("set cards by season and episode", sorted(d["cards"]), [(0, 1), (1, 1)])
check("card picture url", d["cards"][(1, 1)]["url"], "https://img.mediux.io/assets/original/c1.jpg")
check("card title kept", d["cards"][(1, 1)]["title"], "Pilot")
check("season poster only where there is one", sorted(d["seasons"]), [1])
check("show poster and no backdrop", (d["poster"]["id"], d["backdrop"]), ("p1", None))
m.show(1399)
check("a repeat asks with the ETag", calls[-1], ("/shows/tmdb/1399", '"a"'))
state["etag"] = True
check("a 304 hands back the saved answer", m.show(1399), {"id": 77, "title": "Show", "year": 2011})
state["etag"] = False
state["limit"] = True
try:
    m.sets(77); got = "no error"
except HTTPException as ex:
    got = ex.status_code
check("small copy url", m.thumb_url({"id": "c1"}), "https://img.mediux.io/assets/w300/c1.avif")
check("429 is reported", got, m.UPSTREAM)
m._PAUSE["until"] = 0
state["code"] = 503
try:
    m.sets(77); got = "no error"
except HTTPException as ex:
    got = (ex.status_code, "busy" in ex.detail, "2 min" in ex.detail)
check("503 is reported and waited on", got, (m.UPSTREAM, True, True))
m._PAUSE["until"] = 0
state["code"] = 429
try:
    m.sets(77)
except HTTPException:
    pass
n = len(calls)
try:
    m.show(1399); got = "sent"
except HTTPException:
    got = "paused"
check("nothing is sent while paused", (got, len(calls)), ("paused", n))
os.environ["APP_VERSION"] = "abc1234"
check("User-Agent names CardForge and its version", m.user_agent(), "CardForge/abc1234")
sys.exit(0 if ok else 1)
