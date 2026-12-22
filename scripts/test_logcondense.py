"""Settings → Logs: a Save cards run (neighbouring "Saved card" lines for one show, each within RUN_GAP seconds of the one before) is shown
as one line; other lines, other shows, a long pause and an unlike level stay as they are; Export and the log file keep every line."""
import json
import os
import sys
import tempfile

root = tempfile.mkdtemp()
os.environ.update(DATA_DIR=os.path.join(root, "data"), TV_DIR=os.path.join(root, "tv"), BACKUP_DIR=os.path.join(root, "bk"))
os.makedirs(os.path.join(os.environ["DATA_DIR"], "logs"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fastapi.testclient import TestClient  # noqa: E402

from app import activitylog, main  # noqa: E402

bad = 0


def check(name, got, want):
    global bad
    ok = got == want
    bad += not ok
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"\n   got  {got!r}\n   want {want!r}"))


def row(at, text, show="Franklin & Bash", level="info", detail=None):
    r = {"at": at, "cat": "activity", "level": level, "text": text, "show": show}
    if detail:
        r["detail"] = detail
    return r


saved = lambda n, at, **k: row(at, f"Saved card S02E{n:02d} (3 places)", **k)  # noqa: E731
lines = [row("2026-12-09 23:00:00", "Sonarr told CardForge: Download", "Ghosts")]
lines += [saved(n, f"2026-12-09 23:52:{n:02d}", detail=[f"Written: /tv/e{n}.jpg"]) for n in range(1, 11)]
lines += [saved(1, "2026-12-09 23:55:00", show="Ghosts"), saved(2, "2026-12-09 23:55:01", show="Ghosts")]  # other show, a new run
lines += [saved(5, "2026-12-09 23:56:00"), saved(6, "2026-12-09 23:59:00")]  # same show, 3 minutes apart: not one run
lines += [saved(7, "2026-12-10 00:02:00"), row("2026-12-10 00:02:02", "S02E08: note", level="warn"), saved(9, "2026-12-10 00:02:03")]
open(os.path.join(os.environ["DATA_DIR"], "logs", "events.jsonl"), "w").write("".join(json.dumps(r) + "\n" for r in lines))
raw = open(os.path.join(os.environ["DATA_DIR"], "logs", "events.jsonl")).read()

if hasattr(main, "setup"):
    main.setup.is_complete = lambda: True
c = TestClient(main.app, headers={"X-CardForge": "1"})
rows = c.get("/api/logs?cat=activity").json()["rows"]
texts = [r["text"] for r in rows]
check("a run of 10 is one line, a range", "Saved 10 cards (S02E01–S02E10)" in texts, True)
check("lines that don't fit stay as they are", texts.count("Saved card S02E05 (3 places)"), 1)
check("a note in between splits runs, and a lone card stays plain", [t for t in texts if "S02E07" in t or "S02E09" in t or "note" in t], ["Saved card S02E09 (3 places)", "S02E08: note", "Saved card S02E07 (3 places)"])
check("another show's pair is its own group", "Saved 2 cards (S02E01–S02E02)" in texts, True)
big = next(r for r in rows if r["text"].startswith("Saved 10"))
check("the group is at the newest time, with every card under it", (big["at"], len(big["detail"]), big["detail"][0], big["detail"][1]),
      ("2026-12-09 23:52:10", 20, "2026-12-09 23:52:01  Saved card S02E01 (3 places)", "    Written: /tv/e1.jpg"))
check("a non-run order is kept (newest first)", [r["at"] for r in rows] == sorted((r["at"] for r in rows), reverse=True), True)
check("the all tab shows it too", "Saved 10 cards (S02E01–S02E10)" in [r["text"] for r in c.get("/api/logs?cat=all").json()["rows"]], True)
ex = c.get("/api/logs/export?cat=activity").text
check("export keeps every card on its own line", ex.count("Saved card S02E"), 16)
check("the log file is unchanged", open(os.path.join(os.environ["DATA_DIR"], "logs", "events.jsonl")).read(), raw)
check("a few codes are listed", [r["text"] for r in __import__("app.settingsroutes", fromlist=["x"]).condense([
    {**saved(3, "2026-12-09 10:00:02"), "catkey": "activity"}, {**saved(1, "2026-12-09 10:00:01"), "catkey": "activity"}])], ["Saved 2 cards (S02E01, S02E03)"])
sys.exit(1 if bad else 0)
