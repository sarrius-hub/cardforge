"""Tests for the Restart CardForge button (app/restart.py): python3 scripts/test_restart.py
The process is never really ended: restart._exit is replaced by a recorder. Nothing here needs Docker."""
import contextlib
import io
import os
import sys
import tempfile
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


d = tempfile.mkdtemp(prefix="cfrestart_")
os.environ["DATA_DIR"] = d
with contextlib.redirect_stdout(io.StringIO()):
    from app import activitylog, main, restart  # noqa: E402
    c = TestClient(main.app, headers={"X-CardForge": "1"})
    c.__enter__()
main.settings.save({"SETUP_DONE": "1"})  # setup finished: only the password guard and the restart rules are under test

exits = []
restart._exit = lambda code=0: exits.append(code)
restart.DELAY = 0.05


def wait_exit():
    for _ in range(60):
        if exits:
            return True
        time.sleep(0.05)
    return False


def fresh():  # a new "process": nothing pending, nothing recorded
    restart._pending["on"] = False
    exits.clear()


# --- not in Docker (a PC, a test): plain 400, and the process is not ended
r = c.post("/api/restart")
check("not in Docker: 400 with the plain words", r.status_code == 400 and r.json()["error"] == restart.NOT_DOCKER, r.text)
time.sleep(0.2)
check("not in Docker: nothing was ended", not exits and not restart._pending["on"])
s = c.get("/api/restart").json()
check("not in Docker: status says it is not available, and why", s["available"] is False and s["why"] == restart.NOT_DOCKER and s["boot"] == restart.BOOT, str(s))
check("the words say what to do", "Restart it yourself" in restart.NOT_DOCKER and "restart policy" in restart.NOT_DOCKER)

# --- the header
os.environ["CARDFORGE_IN_DOCKER"] = "1"
bare = TestClient(main.app)
r = bare.post("/api/restart")
check("no X-CardForge header: 403 and nothing happens", r.status_code == 403 and r.json()["error"] == main.csrf.NOT_OWN_PAGE and not exits, r.text)
r = c.post("/api/restart", headers={"Sec-Fetch-Site": "cross-site"})
check("another site: 403", r.status_code == 403 and not exits)
time.sleep(0.2)
check("refused requests schedule nothing", not exits and not restart._pending["on"])

# --- in Docker, no password (like the other settings changes: open when nothing is set)
check("in Docker: status says available", c.get("/api/restart").json()["available"] is True)
r = c.post("/api/restart")
check("answers ok first, with this run's boot id", r.status_code == 200 and r.json() == {"ok": True, "boot": restart.BOOT}, r.text)
check("then the process is ended once, with code 0", wait_exit() and exits == [0], str(exits))
log = open(os.path.join(d, "logs", "events.jsonl"), encoding="utf-8").read()
check("the activity log says it", "CardForge was restarted from Settings." in log)
fresh()
r = c.post("/api/restart"); c.post("/api/restart")
wait_exit(); time.sleep(0.2)
check("pressing twice ends it only once", exits == [0], str(exits))

# --- something is running: refused unless forced
fresh()
main._SAVING["n"] = 1
st = c.get("/api/restart").json()
check("status lists a running save", st["busy"] == ["a card save"], str(st))
r = c.post("/api/restart")
check("a save running: 409 with plain words, nothing ended", r.status_code == 409 and "card save" in r.json()["error"] and "cut it off" in r.json()["error"] and not restart._pending["on"], r.text)
main._SAVING["n"] = 0
main._SCAN.clear(); main._SCAN["running"] = True
main.autocards._AUTO_LOCK.acquire()
st = c.get("/api/restart").json()
check("several are listed together", st["busy"] == ["a Sonarr scan", "an Automatic cards pass"], str(st))
r = c.post("/api/restart", json={"force": "yes"})
check("force must be exactly true", r.status_code == 409)
r = c.post("/api/restart", json={"force": True})
check("force: true restarts anyway", r.status_code == 200 and wait_exit() and exits == [0])
log = open(os.path.join(d, "logs", "events.jsonl"), encoding="utf-8").read()
check("and the log says what was running", "a Sonarr scan and an Automatic cards pass was running" in log)
main._SCAN.clear(); main._SCAN["running"] = False
main.autocards._AUTO_LOCK.release()
check("nothing running: status is empty", c.get("/api/restart").json()["busy"] == [])

# --- with a password
fresh()
c.put("/api/auth/password", json={"password": "correct horse"})
other = TestClient(main.app, headers={"X-CardForge": "1"})
r = other.post("/api/restart")
check("password set, not logged in: 401 login_required, nothing ended", r.status_code == 401 and r.json().get("login_required") is True and not restart._pending["on"], r.text)
check("and the status needs the login too", other.get("/api/restart").status_code == 401)
r = c.post("/api/restart")
check("logged in: it restarts", r.status_code == 200 and wait_exit() and exits == [0], r.text)
fresh()
other.post("/api/auth/login", json={"password": "correct horse"})
check("after logging in elsewhere: it works there too", other.post("/api/restart").status_code == 200 and wait_exit())

# --- the real exit is the operating system's own, until a test replaces it
import importlib  # noqa: E402
fresh_mod = importlib.reload(restart)
check("the real exit is os._exit", fresh_mod._exit is os._exit)

print("\nFAILED: " + ", ".join(fails) if fails else "\nAll checks passed.")
sys.exit(1 if fails else 0)
