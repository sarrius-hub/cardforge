"""Tests for Optional tools and Remove logo: python3 scripts/test_logoremove.py
The area maths and blending (with a stand-in for the LaMa model, so nothing is downloaded), the model downloader
(a good file, a wrong checksum, no connection, stopping, deleting) and the /api/tools answers. No NAS, Sonarr or internet.
The real model is checked separately: set LAMA_MODEL to a copy of lama_fp32.onnx to add a run of it."""
import hashlib
import http.server
import os, shutil
import sys
import tempfile
import threading
import time

os.environ["DATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

from app import logoremove as L, modeldl, tools  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


# ---- the marked area: whole pixels, inside the picture, corners in any order
check("clamp normal", L.clamp_rect((10.4, 20.6, 50, 60), 200, 100), (10, 21, 50, 60))
check("clamp swapped corners", L.clamp_rect((50, 60, 10, 20), 200, 100), (10, 20, 50, 60))
check("clamp outside the picture", L.clamp_rect((-30, -5, 500, 500), 200, 100), (0, 0, 200, 100))
check("clamp a dot is at least 2x2", L.clamp_rect((199, 99, 199, 99), 200, 100), (198, 98, 200, 100))

# ---- the piece the model sees: a square, inside the picture, around the area
x0, y0, x1, y1 = L.crop_box((1700, 20, 1900, 100), 1920, 1080)
check("crop is square", x1 - x0, y1 - y0)
check("crop inside the picture", (x0 >= 0, y0 >= 0, x1 <= 1920, y1 <= 1080), (True, True, True, True))
check("crop holds the area", (x0 <= 1700, y0 <= 20, x1 >= 1900, y1 >= 100), (True, True, True, True))
check("crop at least 256", x1 - x0 >= 256, True)
check("small picture: all of it", L.crop_box((10, 10, 60, 40), 320, 180), (0, 0, 320, 180))

# ---- filling, with a stand-in model that paints the marked area a flat grey: only that area may change
calls = []


def fake_model(rgb, mask):
    calls.append((rgb.shape, mask.shape, int((mask > 127).sum())))
    out = rgb.copy()
    out[mask > 127] = (128, 128, 128)
    return out


real_model = L._model
L._model = fake_model
rng = np.random.default_rng(1)
base = Image.fromarray(rng.integers(0, 255, (720, 1280, 3), dtype=np.uint8))
out = L.fill(base, [(1000, 40, 1240, 120)])
a, b = np.asarray(base), np.asarray(out)
check("same size", out.size, base.size)
check("model got a 512 square", calls[0][:2], ((512, 512, 3), (512, 512)))
check("model was told to fill something", calls[0][2] > 0, True)
inside = b[60:100, 1020:1220]
check("area filled grey", bool((np.abs(inside.astype(int) - 128) < 3).all()), True)
far = np.ones(a.shape[:2], bool)
far[20:150, 980:1262] = False  # the area, its growth and the soft edge
check("far from the area nothing changed", bool((a[far] == b[far]).all()), True)
n = len(calls)
L.fill(base, [(10, 10, 80, 50), (1100, 600, 1200, 700)])
check("one model run per area", len(calls) - n, 2)
# a corner area at the very edge of a small picture still works
small = L.fill(Image.new("RGB", (320, 180), (10, 20, 30)), [(0, 0, 60, 30)])
check("small picture", small.size, (320, 180))
L._model = real_model

# ---- the downloader
body = os.urandom(300_000)
good = hashlib.sha256(body).hexdigest()


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/slow":
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                for i in range(0, len(body), 10_000):
                    self.wfile.write(body[i:i + 10_000])
                    time.sleep(0.05)
            except OSError:
                pass
            return
        if self.path == "/missing":
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base_url = f"http://127.0.0.1:{srv.server_port}"


def wait(m, secs=15):
    t = time.time()
    while m.status()["state"] == "downloading" and time.time() - t < secs:
        time.sleep(0.05)
    return m.status()


m = modeldl.Model("t1", "t1.onnx", base_url + "/ok", ("sha256", good), 1)
check("starts missing", m.status()["state"], "missing")
changed = []
m.on_change = lambda: changed.append(1)
m.prepare()
st = wait(m)
check("good download is ready", (st["ready"], st["state"], st["bytes"]), (True, "ready", len(body)))
check("file is where models go", os.path.dirname(m.path()), os.path.join(os.environ["DATA_DIR"], "models"))
check("no part file left", os.path.exists(m.path() + ".part"), False)
m.delete()
check("deleted", (m.installed(), m.status()["state"], changed), (False, "missing", [1]))

bad = modeldl.Model("t2", "t2.onnx", base_url + "/ok", ("sha256", "0" * 64), 1)
bad.prepare()
st = wait(bad)
check("wrong checksum is an error", (st["state"], "checksum" in st["error"]), ("error", True))
check("wrong checksum leaves nothing", (bad.installed(), os.path.exists(bad.path() + ".part")), (False, False))

gone = modeldl.Model("t3", "t3.onnx", base_url + "/missing", ("sha256", good), 1)
gone.prepare()
st = wait(gone)
check("a 404 says so", (st["state"], "404" in st["error"]), ("error", True))

offline = modeldl.Model("t4", "t4.onnx", "http://127.0.0.1:9/none", ("sha256", good), 1)
offline.prepare()
st = wait(offline)
check("offline says it may be offline", (st["state"], "Is it online" in st["error"]), ("error", True))
offline.prepare()  # a retry after an error starts again
check("retry runs again", offline.status()["state"] in ("downloading", "error"), True)
wait(offline)

slow = modeldl.Model("t5", "t5.onnx", base_url + "/slow", ("sha256", good), 1)
slow.chunk = 10_000
slow.prepare()
time.sleep(0.3)
check("downloading shows progress", (slow.status()["state"], slow.status()["done"] > 0), ("downloading", True))
try:
    slow.delete()
    check("delete refused while downloading", "no error", "an error")
except RuntimeError:
    pass
slow.stop()
st = wait(slow)
check("stopped download is missing again", (st["state"], slow.installed(), os.path.exists(slow.path() + ".part")), ("missing", False, False))

# ---- the page's API
app = FastAPI()
app.include_router(tools.router)
c = TestClient(app)
rows = c.get("/api/tools").json()["tools"]
check("three tools", [r["key"] for r in rows], ["lama", "cutout", "ffmpeg"])
for r in rows:
    check(f"{r['key']} has the texts and links", bool(r["what"] and r["use"] and r["links"] and r["licence"]["text"] and r["licence"]["url"]), True)
    check(f"{r['key']} not installed", r["status"]["state"], "system" if r["key"] == "ffmpeg" and shutil.which("ffmpeg") else "missing")  # a system ffmpeg counts as there
check("unknown tool is a 404", c.post("/api/tools/nope/download").status_code, 404)
# install a stand-in file for the cut-out model, then delete it through the API
os.makedirs(os.path.dirname(tools.cutout.MODEL.path()), exist_ok=True)
with open(tools.cutout.MODEL.path(), "wb") as f:
    f.write(b"x" * 1234)
r = c.get("/api/tools").json()["tools"][1]["status"]
check("installed shows its size", (r["ready"], r["bytes"]), (True, 1234))
check("delete through the API", c.delete("/api/tools/cutout").json()["state"], "missing")
check("file is gone", os.path.exists(tools.cutout.MODEL.path()), False)

# ---- the real model, when a copy is given (the same file Settings → Optional tools downloads)
real = os.environ.get("LAMA_MODEL")
if real:
    os.makedirs(os.path.dirname(L.model_path()), exist_ok=True)
    if not os.path.exists(L.model_path()):
        os.symlink(real, L.model_path())
    yy, xx = np.mgrid[0:720, 0:1280]
    smooth = np.stack([xx / 5, yy / 3, (xx + yy) / 8], -1).astype(np.uint8)
    marked = smooth.copy()
    marked[40:110, 1000:1240] = 255  # a white "logo"
    t = time.time()
    res = np.asarray(L.fill(Image.fromarray(marked), [(1000, 40, 1240, 110)])).astype(int)
    err = np.abs(res[40:110, 1000:1240] - smooth[40:110, 1000:1240].astype(int)).mean()
    print(f"real model: {time.time() - t:.1f}s, mean error in the filled area {err:.1f} of 255")
    check("real model fills the logo close to the smooth background", err < 12, True)
    check("real model leaves the rest alone", bool((res[300:600, :800] == marked[300:600, :800]).all()), True)

print("FAILED: " + ", ".join(fails) if fails else "all passed")
sys.exit(1 if fails else 0)
