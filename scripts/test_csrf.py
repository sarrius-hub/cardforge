"""Tests that a change sent by a web page on another site is refused (app/csrf.py, the middleware in app/main.py):
python3 scripts/test_csrf.py. Uses a temporary DATA_DIR; runs from the repo, or from anywhere with PYTHONPATH=/srv in the image.

Every non-GET route under /api is found from app.routes (so a route added later is covered), its path parameters filled with
dummies. A cross-site page can only send a "simple" request: a form (urlencoded), an upload (multipart) or text/plain, and no
custom header. Each form is sent with and without Origin / Sec-Fetch-Site and must get the exact 403 without reaching the
router. While the router is stood in for (so no handler runs, nothing is downloaded or written), a request with
X-CardForge: 1 from the same origin must reach it."""
import contextlib
import io
import os
import re
import sys
import tempfile

here = os.path.dirname(os.path.abspath(__file__))
if os.path.isdir(os.path.join(here, "..", "app")):
    sys.path.insert(0, os.path.join(here, ".."))
for k in ("SONARR_URL", "SONARR_API_KEY", "RESET_PASSWORD"):
    os.environ.pop(k, None)
os.environ["DATA_DIR"] = os.path.join(tempfile.mkdtemp(prefix="cfcsrf_"), "data")
os.makedirs(os.environ["DATA_DIR"])

from starlette.responses import Response  # noqa: E402
from starlette.routing import Route  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

fails = []


def check(label, ok, extra=""):
    print(("ok    " if ok else "FAIL  ") + label + (f"  [{extra}]" if extra else ""))
    if not ok:
        fails.append(label)


with contextlib.redirect_stdout(io.StringIO()):
    from app import csrf, main
main.settings.save({"SETUP_DONE": "1"})

reached = []  # (method, path) of every request that got past the middlewares
RouterClass = type(main.app.router)
real_call = RouterClass.__call__
stand_in = {"on": True}


async def counting_call(self, scope, receive, send):
    if scope["type"] == "http" and stand_in["on"]:
        reached.append((scope["method"], scope["path"]))
        return await Response(status_code=204)(scope, receive, send)
    return await real_call(self, scope, receive, send)


RouterClass.__call__ = counting_call

c = TestClient(main.app)
REFUSED = {"error": csrf.NOT_OWN_PAGE}
OTHER = {"error": csrf.OTHER_SITE}

filled = []
for r in main.app.routes:
    if isinstance(r, Route) and r.path.startswith("/api/"):
        for m in sorted(r.methods or []):
            if m not in ("GET", "HEAD", "OPTIONS"):
                filled.append((m, re.sub(r"\{[^}]*\}", "x", r.path), r.path))
check("found the change routes to test", len(filled) > 50, f"{len(filled)} routes")
check("the webhooks are among them", ("POST", "/api/hooks/sonarr", "/api/hooks/sonarr") in filled and ("POST", "/api/hooks/radarr", "/api/hooks/radarr") in filled)

FORMS = {
    "urlencoded": dict(data={"a": "b"}),
    "multipart with a file": dict(files={"file": ("a.png", b"x", "image/png")}),
    "text/plain {}": dict(content=b"{}", headers={"Content-Type": "text/plain"}),
    "text/plain empty": dict(content=b"", headers={"Content-Type": "text/plain"}),
}
SITES = {
    "no Origin or Sec-Fetch": {},
    "cross-site": {"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"},
    "Origin only": {"Origin": "https://evil.example"},
    "same-site": {"Sec-Fetch-Site": "same-site"},
}

bad, leaked, sent = [], [], 0
for m, path, pattern in filled:
    if (m, path) in csrf.EXEMPT:
        continue
    for fname, form in FORMS.items():
        for sname, extra in SITES.items():
            before = len(reached)
            kw = dict(form)
            kw["headers"] = {**kw.get("headers", {}), **extra}
            r = c.request(m, path, **kw)
            sent += 1
            if len(reached) != before:
                leaked.append(f"{m} {pattern} [{fname}, {sname}]")
            if r.status_code != 403 or r.json() != REFUSED:
                bad.append(f"{m} {pattern} [{fname}, {sname}] -> {r.status_code}")
check(f"{sent} cross-site requests all refused with the exact 403", not bad, "; ".join(bad[:5]))
check("none of them reached the router", not leaked, "; ".join(leaked[:5]))

# the header alone is not enough when the browser says it is another site
bad = []
for m, path, pattern in filled:
    if (m, path) in csrf.EXEMPT:
        continue
    before = len(reached)
    for site in ("cross-site", "same-site", "none"):
        r = c.request(m, path, headers={"X-CardForge": "1", "Sec-Fetch-Site": site})
        if r.status_code != 403 or r.json() != OTHER:
            bad.append(f"{m} {pattern} {site} -> {r.status_code}")
    if len(reached) != before:
        bad.append(f"{m} {pattern} reached the router")
check("header plus Sec-Fetch-Site other than same-origin is refused", not bad, "; ".join(bad[:5]))
r = c.post("/api/show/x/ep/1/s01e01/save", headers={"X-CardForge": "0"})
check("a header with another value is refused", r.status_code == 403 and r.json() == REFUSED)

# the page's own request gets through (the router is stood in for: nothing runs)
miss = []
for m, path, pattern in filled:
    for extra in ({}, {"Sec-Fetch-Site": "same-origin"}):
        before = len(reached)
        r = c.request(m, path, headers={"X-CardForge": "1", **extra})
        if len(reached) != before + 1 or r.status_code != 204:
            miss.append(f"{m} {pattern} {extra} -> {r.status_code}")
check("with X-CardForge: 1 (same-origin or no Sec-Fetch) every route reaches the router", not miss, "; ".join(miss[:5]))

# the Sonarr webhook, and things that are not changes
before = len(reached)
r = c.post("/api/hooks/sonarr", content=b"{}", headers={"Content-Type": "text/plain", "Origin": "https://evil.example"})
check("the Sonarr webhook is reachable without the header", len(reached) == before + 1 and r.status_code == 204)
before = len(reached)
r = c.post("/api/hooks/radarr", content=b"{}", headers={"Content-Type": "text/plain", "Origin": "https://evil.example"})
check("the Radarr webhook is reachable without the header", len(reached) == before + 1 and r.status_code == 204)
for m in ("GET", "HEAD", "OPTIONS"):
    before = len(reached)
    r = c.request(m, "/api/health", headers={"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"})
    check(f"{m} is not checked", len(reached) == before + 1 and r.status_code == 204)
before = len(reached)
r = c.post("/not-api", content=b"x", headers={"Content-Type": "text/plain"})
check("a change outside /api is not this check's business", len(reached) == before + 1)

# with the real router back: the webhook answers with its own refusal (no key), not this one; a GET works
stand_in["on"] = False
r = c.post("/api/hooks/sonarr", content=b"{}", headers={"Content-Type": "text/plain"})
check("real router: webhook without the key is answered by the webhook, not the page check", r.json() not in (REFUSED, OTHER), f"{r.status_code} {r.text[:80]}")
check("real router: GET /api/health", c.get("/api/health", headers={"Sec-Fetch-Site": "cross-site"}).json() == {"ok": True})
check("real router: a same-origin change with the header is handled by its route",
      c.post("/api/auth/logout", headers={"X-CardForge": "1", "Sec-Fetch-Site": "same-origin"}).status_code != 403)
check("real router: the same without the header is refused", c.post("/api/auth/logout").json() == REFUSED)

# the shared check itself
check("problem(): header only", csrf.problem({"x-cardforge": "1"}) is None)
check("problem(): no header", csrf.problem({}) == csrf.NOT_OWN_PAGE)
check("problem(): same-origin", csrf.problem({"x-cardforge": "1", "sec-fetch-site": "same-origin"}) is None)
check("problem(): none is refused", csrf.problem({"x-cardforge": "1", "sec-fetch-site": "none"}) == csrf.OTHER_SITE)

RouterClass.__call__ = real_call
print("\nFAILED: " + ", ".join(fails) if fails else "\nAll checks passed.")
sys.exit(1 if fails else 0)
