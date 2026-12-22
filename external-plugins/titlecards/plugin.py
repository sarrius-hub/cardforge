"""Title card frames: for an animated show whose episodes show a full-screen illustrated title card, offer frames cut from the episode's own video.

Which shows: the ones he sets on this plugin's page (Settings -> Title card frames), each with a method: "Still picture" or "Typed title"
(the intro that types the episode title along the bottom, which was the Taskmaster plugin). A show with "taskmaster" in its title uses
"Typed title" until he sets it otherwise. The choices are kept in this plugin's data folder.

Still picture, how it looks: the first 5 minutes of the video are read at 4 frames a second, small and in grey. A title card is a picture that stays
still for a moment, so it looks for runs of frames that hardly change (1.5 s to 15 s), and leaves out near-black, near-white and flat
runs. It cannot know what a title card looks like, so it offers the few most likely runs (at most 6, the one with the most picture detail
marked best) and he picks by eye. The frame is cut 70% of the way into the still, when text that fades or types in has arrived.
Nothing is picked by Download images or Automatic cards.

Typed title: the intro types the episode title on the bottom of the picture, letter by letter, in one shot, and then cuts away. The finder
looks for that shot from 27 s to 45 s (then 0-100 s, then 60-240 s) by counting bright pixels in the bottom strip: they grow steadily, hold, and a
cut ends the shot. The last frames before the cut show the finished title; the one just before the cut (less a margin) is marked best,
and about five more are offered."""
import hashlib
import json
import os
import threading

import numpy as np
from fastapi import APIRouter, Body, HTTPException

SCAN_END = 300.0   # seconds of the video that are read, from the start
FPS, WIDTH = 4, 160
STILL = 1.5        # a mean change between two frames below this counts as the picture standing still
MIN_RUN, MAX_RUN = 1.5, 15.0  # seconds a still picture must last
MIN_STD, MIN_MEAN, MAX_MEAN = 20.0, 25.0, 245.0  # a frame that is flat, nearly black or nearly white is not a card
KEEP = 6
AT = 0.7           # the frame is cut this far into the still
STILL_VERSION = "s1"     # part of the cache key: a change to the rules above looks at every video again
_lock = threading.Lock()  # one scan at a time: it reads a lot of video

# ---- typed title (the finder of the Taskmaster plugin, unchanged)
SCAN_FPS, SCAN_W, STRIP = 10, 480, (0.7, 1.0)
BRIGHT = 200  # a pixel above this counts as title text
CUT_DIFF = 15.0  # a mean change between two frames of the strip above this is a cut
FINE_FPS = 25
MARGIN = 2  # frames kept clear of the cut, so the best frame is never the first of the next shot
TYPED_VERSION = "d3"  # the detector's version: part of the cache key, so a change to the rules above looks at every video again


def _measure(a):
    """Per frame: the number of bright pixels, and the mean change from the frame before (0 for the first)."""
    counts = (a > BRIGHT).sum(axis=(1, 2)).astype(np.int64)
    diffs = np.zeros(len(a))
    for i in range(1, len(a)):
        diffs[i] = np.abs(a[i].astype(np.int16) - a[i - 1].astype(np.int16)).mean()
    return counts, diffs


def _cuts(counts, diffs, floor):
    """Indexes of the frames that start a new shot: the picture changes a lot, or the bright count collapses."""
    out = []
    for i in range(1, len(counts)):
        if diffs[i] > CUT_DIFF or (counts[i - 1] >= floor and counts[i] < 0.3 * counts[i - 1]):
            out.append(i)
    return out


def _title_shot(counts, diffs, strip_px, from_start):
    """(first, last) frame indexes of the shot where the title is typed, or None. In that shot the count climbs steadily to a plateau
    that lasts to the cut. Two kinds of shot are never taken, so that the next, wider window gets its turn: one still running at the end of the
    scan (no cut ends it there), and, when the scan did not start at the beginning of the video (from_start False), the first one, which
    may have begun before the window (its climb is cut off, and it is not a shot seen from its start)."""
    floor = 0.002 * strip_px
    cuts = _cuts(counts, diffs, floor)
    starts = [0] + cuts
    for k, s in enumerate(starts[:-1]):  # the last shot has no cut after it in this scan
        if k == 0 and not from_start:
            continue
        e = starts[k + 1] - 1  # last frame of the shot
        n = e - s + 1
        if n < 15:
            continue
        seg = counts[s:e + 1].astype(float)
        head, peak = float(np.median(seg[:3])), seg.max()
        if peak < 0.01 * strip_px or peak < 1.5 * max(head, 1.0):
            continue
        steps = seg[1:] >= seg[:-1] * 0.97
        if steps.mean() < 0.9:  # a steady climb, not a moving picture
            continue
        hold = 0
        for v in seg[::-1]:  # the plateau: the frames at the end within 5% of the peak
            if v >= 0.95 * peak:
                hold += 1
            else:
                break
        if hold < 8 or seg[-1] < 0.95 * peak:
            continue
        return s, e
    return None


# where to look, in this order, each a fresh scan (start, end) in seconds: the usual place first, then the whole first 100 s, then further on
WINDOWS = ((27.0, 45.0), (0.0, 100.0), (60.0, 240.0))


def _refine(api, video, cut_t, dur):
    """[(seconds, is_best)] from the end of the title shot at the finer rate (cut_t: the first frame of the next shot, on the video's clock), or None."""
    t0 = max(0.0, cut_t - 3.2)
    t1 = cut_t + 0.4
    if dur > 0:
        t1 = min(t1, dur)
    if t1 - t0 <= 0.5:
        return None
    f = api.frames.gray(video, t0, t1, FINE_FPS, SCAN_W, STRIP)
    if len(f) < 10:
        return None
    c, d = _measure(f)
    cuts = [i for i in _cuts(c, d, 0.002 * f.shape[1] * f.shape[2]) if t0 + i / FINE_FPS >= cut_t - 0.4]
    if not cuts:
        return None
    last = cuts[0] - 1  # the last frame before the cut
    best = last - MARGIN
    if best < 5:
        return None
    times = {best: True}
    peak = float(c[best])
    # where the count last grew in the final second and a half: the newest letters (and the full stop) appear there
    grows = [i for i in range(max(1, best - int(1.5 * FINE_FPS)), best + 1) if c[i] - c[i - 1] > 0.001 * peak]
    for i in sorted(set(grows), reverse=True)[:2]:
        if all(abs(i - j) >= 3 for j in times):
            times[i] = False
    j = best - 5  # 0.2 s steps back
    while len(times) < 6 and j > 0:
        if all(abs(j - x) >= 3 for x in times):
            times[j] = False
        j -= 5
    return [(round(t0 + i / FINE_FPS, 3), b) for i, b in sorted(times.items())]


def _find(api, video):
    """[(seconds, is_best)] for the video, time order, or []. Raises when ffmpeg fails (never a quiet "nothing")."""
    dur = api.frames.duration(video)
    for start, end in WINDOWS:
        if dur > 0:
            end = min(end, dur)  # a window that begins at or after the end of the video has no span: skipped
        if end - start < 2.0:
            continue
        a = api.frames.gray(video, start, end, SCAN_FPS, SCAN_W, STRIP)  # a fresh scan each time, never joined to an earlier one
        if a.ndim != 3 or len(a) < 20:
            continue  # too little video there: the next window
        counts, diffs = _measure(a)
        shot = _title_shot(counts, diffs, a.shape[1] * a.shape[2], start == 0)
        if not shot:
            continue
        found = _refine(api, video, start + (shot[1] + 1) / SCAN_FPS, dur)
        if found:
            return found
    return []


# ---- still picture


def find_runs(a, fps=FPS):
    """[(start_seconds, end_seconds, score)] for each still, picture-rich run of frames in a (n, h, w) uint8 array. Pure: no video, no files."""
    n = len(a)
    if n < 2:
        return []
    d = np.zeros(n)
    for i in range(1, n):
        d[i] = np.abs(a[i].astype(np.int16) - a[i - 1].astype(np.int16)).mean()
    out, i = [], 1
    while i < n:
        if d[i] >= STILL:
            i += 1
            continue
        s = i - 1  # the first frame of the run: the one before the first small change
        while i < n and d[i] < STILL:
            i += 1
        e = i - 1
        secs = (e - s) / fps
        if not MIN_RUN <= secs <= MAX_RUN:
            continue
        mid = a[(s + e) // 2].astype(float)
        if mid.std() < MIN_STD or not MIN_MEAN <= mid.mean() <= MAX_MEAN:
            continue
        out.append((s / fps, e / fps, float(mid.std()) + 5.0 * min(secs, 5.0)))
    return out


def pick(runs):
    """[(t, is_best, seconds_still)] in time order from the runs: the KEEP best by score, one frame each."""
    top = sorted(runs, key=lambda r: -r[2])[:KEEP]
    best = top[0] if top else None
    return [(round(s + AT * (e - s), 3), r is best, round(e - s, 1)) for r in sorted(top) for s, e, _ in [r]]


MODES = ("still", "typed")


def default_mode(title):
    """What a show with no saved choice uses: the typed title for a show whose title says taskmaster, else nothing."""
    return "typed" if "taskmaster" in (title or "").lower() else "off"


def register(api):
    store = os.path.join(api.data_dir, "shows.json")
    store_lock = threading.Lock()

    def modes():
        """{show id: "still" | "typed" | "off"} as saved. An older file held a plain list of ticked ids: each of those is "still"."""
        try:
            with open(store) as fh:
                raw = json.load(fh)
            if isinstance(raw, list):
                return {int(x): "still" for x in raw}
            return {int(k): v for k, v in raw.items() if v in MODES + ("off",)}
        except (OSError, ValueError, TypeError, AttributeError):
            return {}

    def save(m):
        tmp = store + ".part"
        with open(tmp, "w") as fh:
            json.dump({str(k): v for k, v in sorted(m.items())}, fh)
        os.replace(tmp, store)

    r = APIRouter()

    @r.get("/shows")
    def get_shows():
        return {"modes": {str(k): v for k, v in modes().items()}}

    @r.put("/shows/{sid}")
    def put_show(sid: int, body: dict = Body(...)):
        mode = body.get("mode")
        if mode not in MODES + ("off",):
            raise HTTPException(400, "The method must be still, typed or off.")
        with store_lock:
            m = modes()
            m[sid] = mode
            save(m)
        return {"modes": {str(k): v for k, v in m.items()}}

    api.router(r)

    def mode_of(ctx):
        return modes().get(ctx.sid) or default_mode(getattr(ctx, "title", ""))

    def find_still(video):
        dur = api.frames.duration(video)
        end = min(SCAN_END, dur) if dur > 0 else SCAN_END
        if end < 3:
            return []
        a = api.frames.gray(video, 0.0, end, FPS, WIDTH)
        return [list(x) for x in pick(find_runs(a))] if a.ndim == 3 else []

    def find_typed(video):
        return [[t, b, 0] for t, b in _find(api, video)]

    def cached(video, mode):
        st = os.stat(video)
        ver = STILL_VERSION if mode == "still" else TYPED_VERSION
        key = hashlib.sha1(f"{mode}|{ver}|{video}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:24]
        p = os.path.join(api.lookup_dir, "titlecards", key + ".json")
        try:
            with open(p) as fh:
                return json.load(fh)
        except (OSError, ValueError):
            pass
        with _lock:
            try:
                with open(p) as fh:
                    return json.load(fh)
            except (OSError, ValueError):
                pass
            got = (find_still if mode == "still" else find_typed)(video)  # an ffmpeg failure raises here, so it is never kept as an empty answer
            os.makedirs(os.path.dirname(p), exist_ok=True)
            tmp = p + ".part"
            with open(tmp, "w") as fh:
                json.dump(got, fh)
            os.replace(tmp, p)
            return got

    def stills(ctx, season, episode, title):
        mode = mode_of(ctx)
        if mode not in MODES or not api.frames.available():
            return []
        video = ctx.video(season, episode)
        if not video:
            return []
        out = []
        for t, best, still in cached(video, mode):
            label = (f"{t:.2f} s, still for {still:g} s" if mode == "still" else f"{t:.2f} s") + (" best" if best else "")
            out.append(api.cand("titlecards", f"{t:.3f}", label, thumb_path=api.frames.grab(video, t, 320), frame=True, t=t, best=best))
        return out

    api.image_source(
        "titlecards", "Title card frames", stills, order=106,
        uses=lambda ctx: mode_of(ctx) in MODES, note_fields=False, auto_add=False, probe=False, slow=True,
        tip="Frames from the episode's video, for shows set in Settings → Title card frames: a still picture, or the typed episode title in the intro "
            "(needs the episode's video file and ffmpeg).")
