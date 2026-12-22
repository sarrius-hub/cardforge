"""Tests for the push notification and Sonarr webhook routes (app/pushroutes.py): python3 scripts/test_pushroutes.py"""
import os, sys, tempfile, io, contextlib, logging
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
os.environ["SETUP_CODE"] = "ABC123"
for k in ("SONARR_URL", "SONARR_API_KEY", "RESET_PASSWORD"):
    os.environ.pop(k, None)
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="cfpush_")
from starlette.testclient import TestClient

fails = []
def check(label, ok, extra=""):
    print(("ok    " if ok else "FAIL  ") + label + (f"  [{extra}]" if extra else ""))
    if not ok: fails.append(label)

with contextlib.redirect_stdout(io.StringIO()):
    from app import main
    c = TestClient(main.app, headers={"X-CardForge": "1"}); c.__enter__()
c.post("/api/setup/verify", json={"code": "ABC123"})
main.settings.save({"SETUP_DONE": "1"})

# Everything the app prints or logs from here on is captured, so we can prove the webhook key never appears in it.
out, err, logbuf = io.StringIO(), io.StringIO(), io.StringIO()
class _Cap(logging.Handler):
    def emit(self, rec):
        if rec.name.split(".")[0] == "httpx":
            return  # the test client's own "HTTP Request: POST <url>" line, not the app's (the app never sees a log of its URLs)
        logbuf.write(self.format(rec) + "\n")
lh = _Cap(); lh.setLevel(logging.DEBUG)
root = logging.getLogger(); old_level = root.level
root.addHandler(lh); root.setLevel(logging.DEBUG)
bodies = []  # every response body checked (text), searched for the key at the end

def get(method, url, **kw):
    r = getattr(c, method)(url, **kw)
    bodies.append(r.text)
    return r

with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
    r = c.get("/api/push")  # the one place the key is meant to appear
    check("GET /api/push answers 200", r.status_code == 200)
    hp = str(r.json().get("hook_path", ""))
    check("its hook_path starts with /api/hooks/sonarr?key=", hp.startswith("/api/hooks/sonarr?key="))
    key = hp.split("key=", 1)[-1]
    check("the webhook key is a real secret (8+ characters)", len(key) >= 8)
    r = get("post", "/api/hooks/sonarr?key=wrong")
    check("webhook with a wrong key is refused (403)", r.status_code == 403, str(r.status_code))
    check("webhook with no key is refused (403)", get("post", "/api/hooks/sonarr").status_code == 403)
    r = get("post", "/api/hooks/sonarr?key=" + key, json={"eventType": "Test"})
    check("webhook with the right key and a Test event answers ok", r.status_code == 200 and r.json().get("ok") is True)
    rp = str(get("get", "/api/push").json().get("radarr_hook_path", ""))
    check("the Radarr hook_path starts with /api/hooks/radarr?key= and holds the same key", rp == "/api/hooks/radarr?key=" + key)
    check("Radarr hook with a wrong key is refused (403)", get("post", "/api/hooks/radarr?key=wrong").status_code == 403)
    check("Radarr hook with no key is refused (403)", get("post", "/api/hooks/radarr").status_code == 403)
    r = get("post", "/api/hooks/radarr?key=" + key, json={"eventType": "Test"})
    check("Radarr hook with the right key and a Test event answers ok", r.status_code == 200 and r.json().get("ok") is True)
    r = get("post", "/api/hooks/radarr?key=" + key, json={"eventType": "Download", "movie": {"tmdbId": 603, "title": "T", "year": 1999}})
    check("Radarr hook with an import answers with the movie", r.status_code == 200 and r.json().get("movie") == 603, r.text[:100])
    check("Radarr hook with no movie is ignored, not an error", get("post", "/api/hooks/radarr?key=" + key, json={"eventType": "Rename"}).json().get("ignored") == "Rename")
    r = get("post", "/api/push/test", json={})
    check("POST /api/push/test with no devices gives a real answer", r.status_code not in (404, 405), str(r.status_code))
    check("unsubscribe answers", get("post", "/api/push/unsubscribe", json={"id": "nope"}).status_code == 200)
    # subscribe: an empty or invalid body is refused with 400 ("Not a push subscription"), never 404/405/500
    for label, body in (("empty body", {}), ("empty subscription", {"subscription": {}}),
                        ("endpoint that is not https", {"subscription": {"endpoint": "http://x.example/a", "keys": {"p256dh": "a", "auth": "b"}}}),
                        ("subscription with no keys", {"subscription": {"endpoint": "https://push.example/abc"}})):
        r = get("post", "/api/push/subscribe", json=body)
        check("subscribe with " + label + " is refused (400)", r.status_code == 400, str(r.status_code))
    # a valid-looking one only writes a file (no network), then is removed again
    r = get("post", "/api/push/subscribe", json={"name": "Test phone", "subscription": {"endpoint": "https://push.example/abc", "keys": {"p256dh": "pk", "auth": "ak"}}})
    sid = r.json().get("id") if r.status_code == 200 else None
    check("subscribe with a valid-looking subscription answers 200 with an id", r.status_code == 200 and bool(sid), str(r.status_code))
    r = get("get", "/api/push")
    check("the new device is listed", any(d.get("id") == sid for d in r.json().get("devices", [])))
    r = get("post", "/api/push/unsubscribe", json={"id": sid or "none"})
    check("unsubscribe removes it", r.status_code == 200 and r.json().get("removed") is True)

root.removeHandler(lh); root.setLevel(old_level)
# the /api/push answers are meant to hold the key; every other body, the output and the log must not
check("the key is not in the 403 / other response bodies", all(key not in b for b in bodies if "hook_path" not in b))
check("the key is not in anything printed", key not in out.getvalue() and key not in err.getvalue())
check("the key is not in the app's log output", key not in logbuf.getvalue())
print("FAILED: " + ", ".join(fails) if fails else "all passed")
sys.exit(1 if fails else 0)
