"""Tests for drawing a template's editor preview ahead of time (POST /api/template-warm): python3 scripts/test_template_warm.py
After a warm-up, the very request the template editor sends is answered from the kept previews (nothing is drawn again)."""
import contextlib
import io
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
for k in ("SONARR_URL", "SONARR_API_KEY", "RESET_PASSWORD"):
    os.environ.pop(k, None)
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="cfwarm_")
from starlette.testclient import TestClient  # noqa: E402

fails = []


def check(label, ok, extra=""):
    print(("ok    " if ok else "FAIL  ") + label + (f"  [{extra}]" if extra else ""))
    if not ok:
        fails.append(label)


with contextlib.redirect_stdout(io.StringIO()):
    from app import designroutes, main  # noqa: E402
    main.setup.is_complete = lambda: True
    c = TestClient(main.app, headers={"X-CardForge": "1"})
    c.__enter__()

drawn = []
designroutes._TPL_WARM_QUIET = 0  # no waiting for card previews in these checks
real = designroutes._template_preview
designroutes._template_preview = lambda body: (drawn.append(1), real(body))[1]

r = c.post("/api/template-warm", json={"name": "No such template"})
check("an unknown template is answered plainly, nothing drawn", r.status_code == 200 and r.json() == {"ok": False} and not drawn, r.text)
r = c.post("/api/template-warm", json={})
check("no name is refused", r.status_code == 400, r.status_code)
r = c.post("/api/template-warm", json={"name": "Default"})
check("the Default template is drawn once", r.status_code == 200 and r.json().get("ok") is True and len(drawn) == 1, r.text)
rec = c.get("/api/recipes/Default").json()
rec["overlays"] = rec.get("overlays") or []
r = c.post("/api/template-preview", json={"recipe": rec, "title": "Sample Episode|Title Second Line"})
check("the editor's own request is answered from the kept picture", r.status_code == 200 and len(drawn) == 1, f"{r.status_code} draws={len(drawn)}")
rec["title"]["size"] = rec["title"]["size"] + 1
r = c.post("/api/template-preview", json={"recipe": rec, "title": "Sample Episode|Title Second Line"})
check("a changed template is still drawn fresh", r.status_code == 200 and len(drawn) == 2, f"draws={len(drawn)}")
# the editor asks while the warm-up is still drawing: it waits for that draw instead of drawing the picture a second time
import threading
import time
designroutes._TPL_CACHE.clear()
drawn.clear()
slow_real = real
designroutes._template_preview = lambda body: (drawn.append(1), time.sleep(1.0), slow_real(body))[2]
rec2 = c.get("/api/recipes/Default").json()
rec2["overlays"] = rec2.get("overlays") or []
rec2["title"]["size"] = rec2["title"]["size"] + 7  # a picture nobody has asked for yet
box = {}
t1 = threading.Thread(target=lambda: box.update(a=c2.post("/api/template-preview", json={"recipe": rec2, "title": "Sample Episode|Title Second Line"})))
c2 = TestClient(main.app, headers={"X-CardForge": "1"})
t1.start()
time.sleep(0.3)
t0 = time.time()
r = c.post("/api/template-preview", json={"recipe": rec2, "title": "Sample Episode|Title Second Line", "stream": "tpl-x", "gen": 1})
t1.join()
check("a second ask for a picture being drawn waits for it and is answered with it", r.status_code == 200 and box["a"].status_code == 200 and len(drawn) == 1 and r.content == box["a"].content,
      f"draws={len(drawn)} waited={time.time() - t0:.1f}s")
# the warm-up waits while card previews are being drawn, then goes ahead
import threading  # noqa: E402
import time  # noqa: E402
from app import showroutes  # noqa: E402
designroutes._TPL_CACHE.clear()
designroutes._TPL_WARM_QUIET = 0.5
showroutes._FG_RENDERS = 1
box = {}
th = threading.Thread(target=lambda: box.update(r=c2.post("/api/template-warm", json={"name": "Default"})))
t0 = time.time()
th.start()
time.sleep(1.2)
check("waits while a card preview is being drawn", th.is_alive())
showroutes._FG_RENDERS = 0
th.join(15)
check("goes ahead once they are done", not th.is_alive() and box["r"].status_code == 200 and time.time() - t0 >= 1.6, f"{time.time() - t0:.1f}s")
designroutes._TPL_WARM_QUIET = 0
print("\n" + (f"{len(fails)} FAILED" if fails else "template warm: all passed"))
sys.exit(1 if fails else 0)
