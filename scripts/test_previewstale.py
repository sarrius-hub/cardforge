"""Tests for the editors' preview pictures: every answer carries Server-Timing, a slow one is noted in the log at most once
every 30 seconds (plain words, no names), and old previews of the same stream are dropped without drawing:
python3 scripts/test_previewstale.py. Uses a temporary DATA_DIR and a stand-in for the drawing (it only waits); no server, Sonarr or NAS."""
import io
import os
import re
import sys
import tempfile
import threading
import time

root = tempfile.mkdtemp()
tv, bk, data = (os.path.join(root, n) for n in ("tv", "backup", "data"))
for d in (tv, bk, data):
    os.makedirs(d)
os.environ.update(DATA_DIR=data, TV_DIR=tv, BACKUP_DIR=bk)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

from app import main as M  # noqa: E402
from app import designroutes as D  # noqa: E402
from app import settings as _settings; _settings.save({"SETUP_DONE": "1"})  # an installed app, not one in first-run setup  # noqa: E402
from app import posters, previewgate  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", str(got)[:300], "\n   want", str(want)[:300])


DRAW_S = 0.25
calls = []  # one entry per full drawing
calls_lock = threading.Lock()
BLANK = Image.new("RGB", (posters.W, posters.H), (10, 20, 30))


hold = threading.Event()  # while cleared, drawings of the "held" kind wait here (not timing: the test lets them go)
hold.set()


def fake_draw(design, only=None):
    with calls_lock:
        calls.append(design.get("n"))
    if design.get("boom"):
        raise RuntimeError("the drawing failed")
    hold.wait(30)
    time.sleep(DRAW_S)
    if only:  # a part: see-through, and with nothing on it here
        return Image.new("RGBA", (posters.W, posters.H), (0, 0, 0, 0)), [], {}
    return BLANK.copy(), [], []


posters.draw = fake_draw
client = TestClient(M.app, headers={"X-CardForge": "1"})


def ask(n, **extra):
    return client.post("/api/poster/preview", json={"design": {"n": n}, "w": 300, **extra})


# ---- Server-Timing on an answer
r = ask(1)
check("answer is a picture", (r.status_code, r.headers["content-type"]), (200, "image/jpeg"))
st = r.headers.get("server-timing", "")
m = re.fullmatch(r"queue;dur=(\d+), draw;dur=(\d+), total;dur=(\d+)", st)
check("Server-Timing has queue, draw and total", bool(m), True)
if m:
    q, d, t = map(int, m.groups())
    check("draw is at least the drawing time", d >= DRAW_S * 1000 * 0.9, True)
    check("total is at least queue + draw", t >= q + d - 2, True)

# ---- the slow-preview line: one per 30 s, plain words, no names
lines = []
real_print = print
previewgate.print = lambda *a, **k: lines.append(" ".join(str(x) for x in a))
previewgate.SLOW_MS = 100  # the stand-in takes DRAW_S (250 ms)
previewgate._last_log[0] = 0.0
for n in range(3):
    ask(100 + n)
check("slow previews write one line, not one each", len(lines), 1)
check("the line is plain words and numbers", bool(re.fullmatch(r"CardForge: Previews: slow \(poster, queue \d+ ms, draw \d+ ms, [12] drawing at once\)", lines[0] if lines else "")), True)
previewgate._last_log[0] -= previewgate.LOG_EVERY + 1  # 30 s later
ask(103)
check("a line again after 30 s", len(lines), 2)
previewgate.SLOW_MS = 2000
ask(104)
check("a fast preview writes nothing", len(lines), 2)
del previewgate.print

# ---- old previews of one stream are dropped without drawing
def burst(stream, gens, gap=0.02, make=lambda g: g, held=False):
    """Ask for each gen in turn (gap seconds apart, each from its own thread); answers by gen."""
    out, ths = {}, []

    def one(g):
        out[g] = TestClient(M.app, headers={"X-CardForge": "1"}).post("/api/poster/preview", json={"design": {"n": make(g)}, "w": 300, "stream": stream, "gen": g})
    for g in gens:
        th = threading.Thread(target=one, args=(g,))
        th.start()
        ths.append(th)
        time.sleep(gap)
    if held:  # every request has arrived (the newest gen is noted on arrival) before any drawing is let go
        end = time.time() + 30
        while previewgate._GENS.get(stream, [0])[0] < max(gens) and time.time() < end:
            time.sleep(0.01)
        time.sleep(0.2)  # and the ones that came in earlier have reached the queue
        hold.set()
    for th in ths:
        th.join()
    return out


calls.clear()
hold.clear()  # the two that get a place stay in the drawing until all 12 have been asked: no race against the clock
res = burst("A", range(1, 13), gap=0, held=True)
drawn = sorted(n for n in calls)
check("the newest one is drawn", 12 in drawn, True)
check("12 quick requests draw at most 3 (two that started at once, and the newest)", drawn if len(drawn) > 3 else "ok", "ok")  # all 12 arrive within about 50 ms, while the first two are still drawing
check("every answer is a picture or a quiet 204", sorted({r.status_code for r in res.values()}) in ([200], [200, 204]), True)
check("the newest answer is the picture", (res[12].status_code, res[12].headers["content-type"]), (200, "image/jpeg"))
check("a dropped one has no body and says why", [(r.content, r.headers.get("x-preview")) for r in res.values() if r.status_code == 204][0], (b"", "stale"))
check("answered 200 exactly for the ones drawn", sorted(g for g, r in res.items() if r.status_code == 200), drawn)
check("drawing places all given back", posters._RENDERS._value, 2)

calls.clear()
r = client.post("/api/poster/preview", json={"design": {"n": "late"}, "w": 300, "stream": "A", "gen": 3})
check("an older gen arriving late is dropped before waiting", (r.status_code, calls), (204, []))
r = client.post("/api/poster/preview", json={"design": {"n": "same"}, "w": 300, "stream": "A", "gen": 12})
check("the same gen again is drawn", (r.status_code, calls), (200, ["same"]))

# ---- a drawing that fails gives its place back
r500 = TestClient(M.app, raise_server_exceptions=False, headers={"X-CardForge": "1"}).post("/api/poster/preview", json={"design": {"boom": True}, "w": 300, "stream": "X", "gen": 1})
check("a failing drawing answers an error", r500.status_code, 500)
check("and the drawing place is given back", posters._RENDERS._value, 2)
r500 = TestClient(M.app, raise_server_exceptions=False, headers={"X-CardForge": "1"}).post("/api/poster/preview", json={"design": {"boom": True}, "w": 300})
check("so does one without a stream", posters._RENDERS._value, 2)

# ---- the card editor's preview takes no drawing place, but a stale one is still dropped before drawing
tm0 = previewgate.Timing({"stream": "K", "gen": 5})
with tm0.slot():
    pass
check("no place: nothing queued, nothing drawn counts as queue", tm0.queue < 50, True)
tm1 = previewgate.Timing({"stream": "K", "gen": 6})
try:
    with tm0.slot():  # the first one is now out of date
        check("a stale one without a place must not draw", "drew", "dropped")
except previewgate.Stale:
    pass
try:
    previewgate.Timing({"stream": "K", "gen": 4})
    check("an older gen is refused at the door", "accepted", "Stale")
except previewgate.Stale:
    pass
tm2 = previewgate.Timing({})
with tm2.slot():
    pass
check("without a stream it simply draws", tm2.draw >= 0, True)

# ---- the card editor's preview is capped at 2 drawings at once, apart from the thumbnails' places
from app import showroutes  # noqa: E402
state = {"now": 0, "peak": 0, "n": 0}
st_lock = threading.Lock()


def fake_render_ep(sid, ep, recipe, boxes, preview=False, title_font=True):
    with st_lock:
        state["now"] += 1
        state["n"] += 1
        state["peak"] = max(state["peak"], state["now"])
    time.sleep(0.2)
    with st_lock:
        state["now"] -= 1
    return Image.new("RGB", (64, 36), (1, 2, 3)), []


real_re, real_er = M.render_ep, showroutes.ep_for_render
M.render_ep = fake_render_ep
showroutes.ep_for_render = lambda sid, season, code: {}
outs = {}


def card(g, stream="CARD"):
    outs[g] = TestClient(M.app, headers={"X-CardForge": "1"}).post("/api/preview", json={"sid": 1, "season": 1, "code": "S01E01", "stream": stream, "gen": g})


ths = [threading.Thread(target=card, args=(i,)) for i in range(1, 7)]  # six at once, in one stream, in order
for th in ths:
    th.start()
    time.sleep(0.01)
for th in ths:
    th.join()
check("card previews: never more than 2 drawn at once", state["peak"], 2)
check("card previews: stale ones answered 204 without drawing, the newest drawn", (outs[6].status_code, state["n"] < 6, {r.status_code for r in outs.values()} <= {200, 204}), (200, True, True))
check("card previews: places all given back", showroutes._EDITOR_RENDERS._value, 2)
check("card previews: not the thumbnails' places", showroutes._EDITOR_RENDERS is M._RENDERS, False)
check("card previews: the thumbnails' places untouched", M._RENDERS._value, 2)
state.update(now=0, peak=0, n=0)
ths = [threading.Thread(target=card, args=(1, "NOSTREAM%d" % i)) for i in range(5)]
for th in ths:
    th.start()
for th in ths:
    th.join()
check("card previews: five different streams still never more than 2 at once, all drawn", (state["peak"], state["n"]), (2, 5))
check("card previews: Server-Timing", "server-timing" in outs[1].headers, True)
M.render_ep, showroutes.ep_for_render = real_re, real_er
# the running count and the log line's words
lines2 = []
previewgate.print = lambda *a, **k: lines2.append(" ".join(str(x) for x in a))
previewgate.SLOW_MS = 0
previewgate._last_log[0] = 0.0
tmx = previewgate.Timing({}, "card")
with tmx.slot():
    check("running count while drawing", previewgate._RUNNING[0], 1)
tmx.stamp(M.Response(b""))
check("running count back to 0", previewgate._RUNNING[0], 0)
check("log line names the kind and the count", lines2, ["CardForge: Previews: slow (card, queue 0 ms, draw 0 ms, 1 drawing at once)"])
previewgate._last_log[0] = 0.0
lines2.clear()
old = previewgate.Timing({})  # an old caller: no name
old.stamp(M.Response(b""))
check("log line without a name or count is as before", lines2, ["CardForge: Previews: slow (queue 0 ms, draw 0 ms)"])
previewgate.SLOW_MS = 2000
del previewgate.print
check("a stale one leaves the count alone", previewgate._RUNNING[0], 0)

# ---- streams don't affect each other
calls.clear()
client.post("/api/poster/preview", json={"design": {"n": "b-high"}, "w": 300, "stream": "B", "gen": 500})
r = client.post("/api/poster/preview", json={"design": {"n": "c-low"}, "w": 300, "stream": "C", "gen": 1})
check("another stream's low gen is drawn", r.status_code, 200)
res = burst("D", [1, 2, 3, 4, 5, 6], make=lambda g: "D%d" % g)
res2 = burst("E", [1, 2], gap=0)
check("two streams at once: each one's newest is drawn", (res[6].status_code, res2[2].status_code), (200, 200))
# the card, the poster part and the template stream names are separate too, and the same name from two editors is two ids
calls.clear()
r1 = client.post("/api/poster/preview", json={"design": {"n": "x"}, "w": 300, "stream": "poster-aaaaaa", "gen": 9})
r2 = client.post("/api/poster/preview", json={"design": {"n": "y"}, "w": 300, "stream": "poster-bbbbbb", "gen": 1})
check("two editors (two tabs) never cancel each other", (r1.status_code, r2.status_code), (200, 200))

# ---- no stream (or a bad one): drawn as always
calls.clear()
bodies = [{}, {"stream": "F"}, {"gen": 1}, {"stream": "", "gen": 1}, {"stream": "F", "gen": "1"}, {"stream": "F", "gen": True}, {"stream": 5, "gen": 1}]
outs = []
for extra in bodies * 2:
    outs.append(client.post("/api/poster/preview", json={"design": {"n": "plain"}, "w": 300, **extra}).status_code)
check("requests without a proper stream and gen all draw", (set(outs), len(calls)), ({200}, len(bodies) * 2))
ths = [threading.Thread(target=ask, args=(i,)) for i in range(6)]
calls.clear()
[th.start() for th in ths]
[th.join() for th in ths]
check("six at once without stream all draw", len(calls), 6)

# ---- the poster part and the template preview use the same rule
calls.clear()
r_new = client.post("/api/poster/preview-part", json={"design": {"n": "p"}, "w": 300, "only": "logo", "stream": "P", "gen": 4})
r_old = client.post("/api/poster/preview-part", json={"design": {"n": "p"}, "w": 300, "only": "logo", "stream": "P", "gen": 2})
check("preview-part: an older gen is dropped", r_old.status_code, 204)
check("preview-part: Server-Timing on the answer it did draw", "server-timing" in r_new.headers or r_new.status_code == 404, True)  # the blank stand-in has nothing to show: 404 is fine
tcalls = []
real_tp = D._template_preview
D._template_preview = lambda body: (tcalls.append(1), M.Response(b"x", media_type="image/png", headers={"X-Boxes": "[]"}))[1]
tb = {"recipe": {"width": 1280, "height": 720}, "title": "T"}
a = client.post("/api/template-preview", json={**tb, "stream": "T", "gen": 1})
b = client.post("/api/template-preview", json={**tb, "stream": "T", "gen": 2})
c = client.post("/api/template-preview", json={**tb, "stream": "T", "gen": 1})
check("template preview: gen and stream aren't part of what's cached", (a.status_code, b.status_code, len(tcalls)), (200, 200, 1))
check("template preview: an older gen is dropped even when it would be cached", c.status_code, 204)
check("template preview: Server-Timing, on a cached answer too", ("server-timing" in a.headers, "server-timing" in b.headers), (True, True))
D._template_preview = real_tp

# ---- a smaller template preview (while dragging): same shape, never larger, never under 320 wide, kept apart in the cache
rec = M.load_recipe("Default")
sizes = {}
for w in (None, 640, 640, 200, True):
    r = client.post("/api/template-preview", json={"recipe": rec, "title": "T", **({} if w is None else {"w": w})})
    sizes.setdefault(repr(w), []).append(Image.open(io.BytesIO(r.content)).size)
check("template preview: full size without w", sizes["None"], [(1280, 720)])
check("template preview: w=640 is the same shape, half size (and again from the cache)", sizes["640"], [(640, 360), (640, 360)])
check("template preview: under 320 wide is ignored, not stretched or shrunk", sizes["200"], [(1280, 720)])
check("template preview: a true is not a width", sizes["True"], [(1280, 720)])

# ---- the memory of streams stays small and forgets
for i in range(previewgate.STREAMS_MAX * 2):
    previewgate._arrive("many-%d" % i, 1)
check("only a bounded number of streams is remembered", len(previewgate._GENS) <= previewgate.STREAMS_MAX, True)
for v in previewgate._GENS.values():
    v[1] -= previewgate.STREAM_TTL + 1
previewgate._arrive("fresh", 1)
check("streams not heard from for a while are forgotten", sorted(previewgate._GENS), ["fresh"])

if fails:
    print(len(fails), "FAILED")
    sys.exit(1)
print("preview timing and stale-preview tests passed")
