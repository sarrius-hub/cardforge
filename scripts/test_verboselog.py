"""Settings → Logs → Verbose logging: details are kept with an entry only while VERBOSE_LOGS is "on", secrets are blanked in them,
a detail function is not called while it is off, they come back from /api/logs and the export, and the setting only takes "" or "on"."""
import os
import sys
import tempfile

root = tempfile.mkdtemp()
os.environ.update(DATA_DIR=os.path.join(root, "data"), TV_DIR=os.path.join(root, "tv"), BACKUP_DIR=os.path.join(root, "bk"))
os.makedirs(os.environ["DATA_DIR"])
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fastapi.testclient import TestClient  # noqa: E402

from app import activitylog, main, settings  # noqa: E402

bad = 0


def check(name, got, want):
    global bad
    ok = got == want
    bad += not ok
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"\n   got  {got!r}\n   want {want!r}"))


if hasattr(main, "setup"):
    main.setup.is_complete = lambda: True  # about logs, not first-run setup (which needs a code)
c = TestClient(main.app, headers={"X-CardForge": "1"})
calls = []
check("off by default", activitylog.verbose(), False)
activitylog.add("activity", "Off entry", detail=lambda: calls.append(1) or ["never kept"])
check("a detail function is not called while it is off", calls, [])
rows = c.get("/api/logs?cat=activity").json()
check("the entry has no detail while off", rows["rows"][0]["detail"], [])
check("the page is told it is off", rows["verbose"], False)

check("the switch is saved", c.put("/api/settings", json={"VERBOSE_LOGS": "on"}).status_code, 200)
check("on", activitylog.verbose(), True)
activitylog.add("activity", "On entry", detail=["Written: /tv/a.jpg", "url=http://x/?api_key=SECRET123&b=1", "  "])
r = c.get("/api/logs?cat=activity").json()
check("the entry keeps its detail (empty lines dropped, keys blanked)", r["rows"][0]["detail"], ["Written: /tv/a.jpg", "url=http://x/?api_key=…&b=1"])
check("the page is told it is on", r["verbose"], True)
check("the detail comes back under All too", c.get("/api/logs?cat=all").json()["rows"][0]["detail"][0], "Written: /tv/a.jpg")
ex = c.get("/api/logs/export?cat=activity").text
check("the export lists the detail under its entry", "    Written: /tv/a.jpg" in ex and "SECRET123" not in ex, True)
activitylog.add("activity", "Many", detail=[f"line {i}" for i in range(100)])
check("at most MAX_DETAIL lines are kept", len(c.get("/api/logs?cat=activity").json()["rows"][0]["detail"]), activitylog.MAX_DETAIL)
activitylog.add("activity", "Plain on")
check("an entry with no detail has an empty list", c.get("/api/logs?cat=activity").json()["rows"][0]["detail"], [])
check("the switch's value is kept as on", settings.load()["VERBOSE_LOGS"], "on")
c.put("/api/settings", json={"VERBOSE_LOGS": ""})
check("off again", activitylog.verbose(), False)
print("verbose log: all passed" if not bad else f"verbose log: {bad} failed")
sys.exit(1 if bad else 0)
