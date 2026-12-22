"""Settings → Logs: the event file (add, read newest first, search, clear, secrets blanked, trim) and the /api/logs endpoint.
Run from the repo root: PYTHONPATH=. python3 scripts/test_activitylog.py"""
import os, sys, tempfile, time

os.environ["DATA_DIR"] = tempfile.mkdtemp()
from app import activitylog as a

ok = True
def check(name, got, want):
    global ok
    good = got == want
    print(("PASS " if good else "FAIL ") + name + ("" if good else f"\n   got  {got!r}\n   want {want!r}"))
    ok = ok and good

check("empty log", a.read("activity"), [])
a.add("activity", "first", show="Show A"); a.add("activity", "second"); a.add("errors", "boom", "error"); a.add("nonsense", "x")
check("newest first", [r["text"] for r in a.read("activity")], ["second", "first"])
check("categories apart", [r["text"] for r in a.read("errors")], ["boom"])
check("unknown category ignored", a.read("nonsense"), [])
check("search by show", [r["text"] for r in a.read("activity", "show a")], ["first"])
a.add("plex", "failed: X-Plex-Token=abc123 and api_key=zzz&other=1", "warn")
t = a.read("plex")[0]["text"]
check("secrets blanked", "abc123" not in t and "zzz" not in t and "other=1" in t, True)
check("clear one category", (a.clear("activity"), a.read("activity"), len(a.read("errors"))), (2, [], 1))
from fastapi.testclient import TestClient
from app import main
if hasattr(main, 'setup'):
    main.setup.is_complete = lambda: True  # about logs, not first-run setup (which needs a code)
c = TestClient(main.app, headers={"X-CardForge": "1"})
r = c.get("/api/logs?cat=errors").json()
check("endpoint lists categories", [x["key"] for x in r["cats"]], ["all", "activity", "errors", "plex", "auto"])
check("endpoint rows", [x["text"] for x in r["rows"]], ["boom"])
# All: every category together, newest first, each row naming its category; Clear all empties every one
a.add("activity", "card saved", "info", "Show A")
time.sleep(1.1)
a.add("plex", "plex said no", "warn")
time.sleep(1.1)
a.add("errors", "boom 2", "error")
al = c.get("/api/logs?cat=all").json()
check("all: newest first across categories", [(x["cat"], x["text"]) for x in al["rows"]][:3], [("Errors", "boom 2"), ("Plex", "plex said no"), ("Activity", "card saved")])
check("all: older rows from every category follow", {x["cat"] for x in al["rows"]} >= {"Errors", "Plex", "Activity"} and len(al["rows"]) == 5, True)
check("all: count is the others added up", [x["count"] for x in al["cats"] if x["key"] == "all"][0], sum(x["count"] for x in al["cats"] if x["key"] != "all"))
check("all: search covers every category", [x["text"] for x in c.get("/api/logs?cat=all&q=boom").json()["rows"]], ["boom 2", "boom"])
check("all: limit keeps the newest", [x["text"] for x in c.get("/api/logs?cat=all&limit=2").json()["rows"]], ["boom 2", "plex said no"])
check("a category's rows name it too", c.get("/api/logs?cat=plex").json()["rows"][0]["cat"], "Plex")
check("unknown log is 404", c.get("/api/logs?cat=nope").status_code, 404)
ex = c.get("/api/logs/export?cat=errors")
check("export: a text file named for the tab", (ex.status_code, ex.headers["content-type"].startswith("text/plain"), "cardforge-log-errors-" in ex.headers["content-disposition"], ex.headers["content-disposition"].endswith('.txt"')), (200, True, True, True))
check("export: header and one line per entry, newest first", [ln for ln in ex.text.splitlines()[3:]][0].endswith("boom 2") and ex.text.splitlines()[0] == "CardForge log: Errors" and "2 entries" in ex.text.splitlines()[1], True)
exa = c.get("/api/logs/export?cat=all").text
check("export all: every category, each line names its category", ("[Errors]" in exa, "[Plex]" in exa, "[Activity]" in exa, exa.count("\n") - 3), (True, True, True, 5))
check("export of an unknown log is 404", c.get("/api/logs/export?cat=nope").status_code, 404)
check("clear through the API", c.delete("/api/logs/errors").json(), {"removed": 2})
check("clear all empties every category", (c.delete("/api/logs/all").json()["removed"] == 3, c.get("/api/logs?cat=all").json()["rows"], [x["count"] for x in c.get("/api/logs").json()["cats"]]), (True, [], [0, 0, 0, 0, 0]))
check("auto log reads", c.get("/api/logs?cat=auto").json()["rows"], [])
for i in range(3000):
    a.add("activity", "x" * 500 + str(i))
check("trimmed to the newest", (len(a.read("activity", limit=5000)) <= 3000 and len(a.read("activity", limit=5000)) >= a.MAX_LINES - 1, a.read("activity")[0]["text"].endswith("2999")), (True, True))

# All with a lot of events: the list stops at the limit (newest first) and the count stops at the cap
time.sleep(1.1)
for i in range(40):
    a.add("plex", f"p{i}")
big = c.get("/api/logs?cat=all&limit=500").json()
check("all: at most the limit, newest first", (len(big["rows"]), big["rows"][0]["text"]), (500, "p39"))
check("all: count is capped per category then added", [x["count"] for x in big["cats"] if x["key"] == "all"][0], 500 + 40)
ex_big = c.get("/api/logs/export?cat=all").text.splitlines()
check("export has everything kept, not just the 200 shown", len(ex_big) - 3 >= 500, True)
main.write_json(main.dpath("auto", "log.json"), [{"at": "2026-11-28 10:00", "text": "Error: GET https://x/?api_key=SECRET123 failed", "show": "Ghosts", "code": "S01E01"}])
check("export blanks secrets in Automatic cards too", ("SECRET123" in c.get("/api/logs/export?cat=auto").text, "SECRET123" in str(c.get("/api/logs?cat=auto").json())), (False, False))

sys.exit(0 if ok else 1)
