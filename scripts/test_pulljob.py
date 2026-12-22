"""Download images as a server job (app/pulljob.py): python3 scripts/test_pulljob.py
api_autofill is replaced by a stand-in, so nothing is downloaded. Checks: the job runs with no page asking, the page can follow it
(progress, finished episodes from `since`), only one at a time, Stop, a failing episode doesn't stop the rest, dismiss, restart.busy."""
import contextlib
import io
import os
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
os.environ["SETUP_CODE"] = "ABC123"
for k in ("SONARR_URL", "SONARR_API_KEY", "RESET_PASSWORD", "CARDFORGE_IN_DOCKER"):
    os.environ.pop(k, None)
from starlette.testclient import TestClient  # noqa: E402

fails = []


def check(label, ok, extra=""):
    print(("ok    " if ok else "FAIL  ") + label + (f"  [{extra}]" if extra else ""))
    if not ok:
        fails.append(label)


os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="cfpull_")
with contextlib.redirect_stdout(io.StringIO()):
    from app import main, pulljob, restart, showroutes  # noqa: E402
    c = TestClient(main.app, headers={"X-CardForge": "1"})
    c.__enter__()
main.settings.save({"SETUP_DONE": "1"})

gate, calls = threading.Event(), []


def fake(sid, season, body):
    calls.append((sid, season, body))
    if body["codes"][0] == "S01E03":
        from fastapi import HTTPException
        raise HTTPException(500, "boom")
    gate.wait(5)
    return {"report": [f"{body['codes'][0]}: tmdb"]}


showroutes.api_autofill = fake


def wait(cond, secs=5):
    t = time.time()
    while time.time() - t < secs:
        if cond():
            return True
        time.sleep(0.02)
    return False


check("no job at first", c.get("/api/pull").json() == {"job": None})
check("nothing to download is refused", c.post("/api/show/7/pull", json={"items": []}).status_code == 400)
items = [{"sn": 1, "code": f"S01E0{i}"} for i in range(1, 5)] + [{"sn": 2, "code": "S02E01"}]
r = c.post("/api/show/7/pull", json={"items": items, "local_first": False, "label": "Downloading images · 2 seasons"})
check("start answers with the job", r.status_code == 200 and r.json()["job"]["total"] == 5 and r.json()["job"]["running"], r.text[:120])
check("a second job is refused while one runs", c.post("/api/show/7/pull", json={"items": items}).status_code == 409)
check("restart would cut it off", "an image download or card save" in restart.busy())
check("it works with no page asking", wait(lambda: len(calls) >= 1))
check("each episode is asked with its own season and the local_first choice", calls[0] == (7, 1, {"codes": ["S01E01"], "local_first": False}), str(calls[0]))
gate.set()
check("it finishes by itself", wait(lambda: not pulljob.running()))
j = c.get("/api/pull").json()["job"]
check("finished: results for every episode, a failing one says so and the rest went on", j["count"] == 5 and len(j["results"]) == 5 and j["results"][2] == "S01E03: boom", str(j["results"]))
check("finished: not stopped, seasons listed", not j["stopped"] and j["seasons"] == [1, 2])
check("`since` returns only the newer episodes", [x[2] for x in c.get("/api/pull?since=3").json()["job"]["done"]] == ["S01E04", "S02E01"])
check("restart is no longer held up", "an image download or card save" not in restart.busy())
check("dismissing another id changes nothing", c.delete("/api/pull/nope").status_code == 200 and c.get("/api/pull").json()["job"] is not None)
c.delete(f"/api/pull/{j['id']}")
check("dismissed", c.get("/api/pull").json() == {"job": None})

# Stop
gate.clear(); calls.clear()
c.post("/api/show/7/pull", json={"items": [{"sn": 1, "code": f"S01E{i:02d}"} for i in range(4, 12)]})
wait(lambda: len(calls) >= 1)
s = c.post("/api/pull/stop").json()["job"]
check("stop says it is stopping", s["stopping"], str(s))
gate.set()
wait(lambda: not pulljob.running())
j = c.get("/api/pull").json()["job"]
check("stopped after the episode it was on, the rest not asked", j["stopped"] and j["count"] == 1 and len(calls) == 1, f"{j['count']} {len(calls)}")
check("a new job can start after a stopped one", c.post("/api/show/7/pull", json={"items": [{"sn": 1, "code": "S01E09"}]}).status_code == 200)
wait(lambda: not pulljob.running())

# Save cards as a job
saves, refreshed = [], []


def fake_save(sid, season, body):
    saves.append((sid, season, body))
    code = body["codes"][0]
    if code == "S01E02":
        from fastapi import HTTPException
        raise HTTPException(409, "Changed since the preview. Not replaced.")
    return {"saved": [{"places": 0 if code == "S01E03" else 1}], "errors": []}


showroutes._api_save_season = fake_save
main.plex_refresh = lambda sid, sn, codes: (refreshed.append((sid, sn, codes)), f"refreshed {sid} {sn}")[1]
sv = [{"sid": 7, "sn": 1, "code": "S01E01", "places": ["tv"], "expect": {}}, {"sid": 7, "sn": 1, "code": "S01E02"},
      {"sid": 7, "sn": 1, "code": "S01E03"}, {"sid": 9, "sn": 2, "code": "S02E01", "places": ["backup"]}]
check("nothing to save is refused", c.post("/api/save-job", json={"items": []}).status_code == 400)
r = c.post("/api/save-job", json={"items": sv, "refresh": True, "label": "Saving cards · 2 seasons"})
check("save job starts", r.status_code == 200 and r.json()["job"]["kind"] == "save" and r.json()["job"]["sids"] == [7, 9], r.text[:150])
wait(lambda: not pulljob.running())
j = c.get("/api/pull").json()["job"]
check("each card saved one at a time with its places and expect", saves[0] == (7, 1, {"codes": ["S01E01"], "refresh_plex": False, "places": ["tv"], "expect": {"S01E01": {}}}) and saves[3][2] == {"codes": ["S02E01"], "refresh_plex": False, "places": ["backup"]}, str(saves))
check("a refused card gives an error result and the rest went on", j["count"] == 4 and j["results"][1] == {"error": "S01E02: Changed since the preview. Not replaced."}, str(j["results"]))
check("the media server is asked once, with the saved cards, for the season that got a card in TV Shows only", refreshed == [(7, 1, ["S01E01"])] and j["plex"] == ["refreshed 7 1"], str(refreshed))
check("done entries name the show, season and card", j["done"][3] == [9, 2, "S02E01"] or c.get("/api/pull?since=3").json()["job"]["done"] == [[9, 2, "S02E01"]])
c.delete(f"/api/pull/{j['id']}")
refreshed.clear()
c.post("/api/save-job", json={"items": sv[:1], "refresh": False})
wait(lambda: not pulljob.running())
check("refresh off: the media server is not asked", refreshed == [])

print("\n" + ("ALL PASSED" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
