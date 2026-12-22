"""Finds a network's logo in the corner of an episode's video and says whether it is in a frame he picked, so the logo can be filled in
(Remove logo, logoremove.py) without him marking it. Plain code, numpy only. It is used only for a video frame chosen by hand in the
show page (showroutes.api_choose), never by Download images or Automatic cards.

How it knows what a logo is: about 60 frames spread over the episode (5-95% of its length, each cut with a seek, so the video is never
decoded as a whole) are turned into edge maps. A logo sits at the same place in every frame while the picture behind it changes, so its
edges are present in most frames. Only the four corners (the outer quarter in each direction) are looked at. Edges that persist are
joined into blobs; a blob is a logo only when it is a sensible size, is not a long thin line (letterbox or pillarbox bars), does not
run into the inside of the corner zone, and the area around it changes a lot over the episode while the blob itself hardly does (a
fixed-camera set, where everything stays put, is therefore not taken for a logo). What is kept is the shape: where the logo's edge
pixels are, at 640 pixels wide. It is remembered per video in the image cache.

Is it in this frame? The share of those edge pixels that are edges in the frame (one pixel of slack) has to be high AND clearly higher
than the same shape moved to nearby places in the same frame (which is what busy picture content scores by chance). Anything less sure
is "absent", and an absent logo means the picture is left exactly as it was."""
from __future__ import annotations

import hashlib
import json
import os
import threading

import numpy as np
from PIL import Image

from . import activitylog, ffmpegtool, settings

VERSION = "l1"  # in the cache key: change it when the way a logo is found changes
WIDTH = 640  # frames are looked at this wide (the height follows)
SAMPLES = 60
MIN_SAMPLES = 30  # fewer frames than this read from the video: nothing is concluded, nothing is remembered
EDGE = 20  # a step of this many grey levels between neighbouring pixels is an edge
PERSIST = 0.6  # a pixel is part of a logo when an edge is within 1 px of it in at least this share of the frames
TEMPLATE_PERSIST = 0.35  # and it is kept in the shape when an edge is exactly on it in this share
ZONE = 0.25  # the corner zones: this much of the width and of the height
MIN_AREA = 0.0006  # a logo's box covers at least this share of the frame (about 14 x 14 px at 640 x 360)
MAX_ZONE = 0.6  # and at most this share of its corner zone
MIN_PTS = 30  # edge pixels in the shape, at least
MAX_DENSE = 0.4  # a corner whose persistent mask covers more than this share is a static picture, not a logo
RING_MIN = 16.0  # grey levels: the area around a logo must change at least this much over the episode (middle half of its values over time)
RING_RATIO = 1.8  # and this many times as much as the logo itself does
PRESENT_SCORE = 0.75  # in a frame: at least this share of the shape's pixels are edges
PRESENT_MARGIN = 0.30  # and at least this much more than the same shape moved elsewhere in the frame
PAD = 3  # pixels (at 640 wide) added around a found box

_learn_lock = threading.Lock()  # one learn at a time: it reads a lot of the video
_running: set[str] = set()
_guard = threading.Lock()


# ------------------------------------------------------------ the detection core (numpy only)
def edge_map(g: np.ndarray) -> np.ndarray:
    """True where a grey picture (2-D) has an edge."""
    a = g.astype(np.int16)
    e = np.zeros(a.shape, bool)
    e[:, 1:] |= np.abs(a[:, 1:] - a[:, :-1]) >= EDGE
    e[1:, :] |= np.abs(a[1:, :] - a[:-1, :]) >= EDGE
    return e


def dilate(b: np.ndarray, r: int) -> np.ndarray:
    """A boolean picture grown by r pixels in every direction (a square)."""
    if r <= 0:
        return b
    out = b.copy()
    h, w = b.shape
    for axis in range(2):  # rows then columns
        acc = out.copy()
        for d in range(1, r + 1):
            if axis == 0:
                acc[:, d:] |= out[:, :w - d]
                acc[:, :w - d] |= out[:, d:]
            else:
                acc[d:, :] |= out[:h - d, :]
                acc[:h - d, :] |= out[d:, :]
        out = acc
    return out


def _blobs(mask: np.ndarray) -> list[np.ndarray]:
    """The 8-connected blobs of a boolean picture, each as an array of (y, x). The picture is small (one corner zone)."""
    ys, xs = np.nonzero(mask)
    todo = set(zip(ys.tolist(), xs.tolist()))
    out = []
    while todo:
        seed = todo.pop()
        stack, blob = [seed], [seed]
        while stack:
            y, x = stack.pop()
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    n = (y + dy, x + dx)
                    if n in todo:
                        todo.discard(n)
                        stack.append(n)
                        blob.append(n)
        out.append(np.array(blob, np.int32))
    return out


def detect(frames: np.ndarray) -> list[dict]:
    """Logos in a stack of grey frames (n, h, w) uint8 that are the same size: a list of {box: [x0, y0, x1, y1], pts: [[y, x], ...]} in
    the frames' pixels (box: x1 and y1 are exclusive). An empty list means no logo was found; it is a normal answer."""
    n, h, w = frames.shape
    if n < 8:
        return []
    edges = np.stack([edge_map(f) for f in frames])  # (n, h, w)
    pe = edges.mean(axis=0)
    pd = np.zeros((h, w), np.float32)
    for e in edges:
        pd += dilate(e, 1)
    pd /= n
    zw, zh = max(8, int(w * ZONE)), max(8, int(h * ZONE))
    zones = [(0, 0, zw, zh), (w - zw, 0, w, zh), (0, h - zh, zw, h), (w - zw, h - zh, w, h)]  # x0, y0, x1, y1
    found = []
    for zx0, zy0, zx1, zy1 in zones:
        mask = pd[zy0:zy1, zx0:zx1] >= PERSIST
        if mask.mean() > MAX_DENSE:
            continue  # nearly all of the corner holds still: a static picture
        for blob in _blobs(dilate(mask, 3)):
            ys, xs = blob[:, 0], blob[:, 1]
            y0, y1, x0, x1 = int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1
            bw, bh = x1 - x0, y1 - y0
            if bw * bh < MIN_AREA * w * h or bw * bh > MAX_ZONE * zw * zh:
                continue
            if (bw >= 0.8 * zw and bh <= 0.3 * zh) or (bh >= 0.8 * zh and bw <= 0.3 * zw):
                continue  # a long thin line across the corner: the edge of a letterbox or pillarbox bar
            if (zx0 == 0 and x1 >= zw) or (zx0 > 0 and x0 <= 0) or (zy0 == 0 and y1 >= zh) or (zy0 > 0 and y0 <= 0):
                continue  # runs into the inside of the zone: it goes on past what a logo does
            blobmask = np.zeros((zy1 - zy0, zx1 - zx0), bool)
            blobmask[ys, xs] = True
            sub = (pe[zy0:zy1, zx0:zx1] >= TEMPLATE_PERSIST) & blobmask
            py, px = np.nonzero(sub)
            if len(py) < MIN_PTS:
                continue
            gy, gx = py + zy0, px + zx0  # frame pixels
            bx0, by0, bx1, by1 = x0 + zx0, y0 + zy0, x1 + zx0, y1 + zy0
            if not _surroundings_change(frames, (bx0, by0, bx1, by1), gy, gx):
                continue
            found.append({"box": [bx0, by0, bx1, by1], "pts": np.stack([gy, gx], 1).astype(int).tolist()})
    return found


def _surroundings_change(frames: np.ndarray, box, gy: np.ndarray, gx: np.ndarray) -> bool:
    """A logo holds still while what is around it changes: the ring around the box must vary over the episode, much more than the logo does."""
    n, h, w = frames.shape
    x0, y0, x1, y1 = box
    m = max(8, int(0.5 * max(x1 - x0, y1 - y0)))
    ex0, ey0, ex1, ey1 = max(0, x0 - m), max(0, y0 - m), min(w, x1 + m), min(h, y1 + m)
    q = np.percentile(frames[:, ey0:ey1, ex0:ex1], (25, 75), axis=0)
    s = (q[1] - q[0]).astype(np.float32)  # the middle half of the values over time: a logo shown in most frames hardly spreads
    ring = np.ones(s.shape, bool)
    ring[y0 - ey0:y1 - ey0, x0 - ex0:x1 - ex0] = False
    if not ring.any():
        return False
    ring_std = float(s[ring].mean())
    own = float(s[gy - ey0, gx - ex0].mean())
    return ring_std >= RING_MIN and ring_std >= RING_RATIO * max(own, 1.0)


def scores(g: np.ndarray, comp: dict) -> tuple[float, float]:
    """(score, baseline) of a found logo in one grey frame the size the frames were learned at: the share of the shape's pixels that are
    edges (1 px slack), and the best share the same shape reaches when moved to a few nearby places."""
    h, w = g.shape
    e = dilate(edge_map(g), 1)
    pts = np.array(comp["pts"], int).reshape(-1, 2)
    if len(pts) == 0:
        return 0.0, 1.0
    score = float(e[pts[:, 0], pts[:, 1]].mean())
    x0, y0, x1, y1 = comp["box"]
    dx, dy = max(6, (x1 - x0) // 2 + 4), max(6, (y1 - y0) // 2 + 4)
    base = 0.0
    for sx, sy in ((dx, 0), (-dx, 0), (0, dy), (0, -dy), (dx, dy), (-dx, dy), (dx, -dy), (-dx, -dy)):
        ys, xs = pts[:, 0] + sy, pts[:, 1] + sx
        if ys.min() < 0 or xs.min() < 0 or ys.max() >= h or xs.max() >= w:
            continue
        base = max(base, float(e[ys, xs].mean()))
    return score, base


def present(g: np.ndarray, comp: dict) -> bool:
    """Is this learned logo in the frame? Only with a high score AND a clear margin over the baseline; anything else is no."""
    if g.shape[1] != comp.get("w", g.shape[1]) or g.shape[0] != comp.get("h", g.shape[0]):
        return False
    score, base = scores(g, comp)
    return score >= PRESENT_SCORE and score - base >= PRESENT_MARGIN


# ------------------------------------------------------------ the video side
def key(video: str) -> str:
    st = os.stat(video)
    return hashlib.sha1(f"{VERSION}|{video}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()


def _file(k: str) -> str:
    return os.path.join(settings.DATA, "imgcache", "lookups", "logodetect", k + ".json")


def cached(video: str):
    """What is remembered for this video: the list of found logos (maybe empty), or None when it hasn't been learned (or can't be read)."""
    try:
        with open(_file(key(video)), encoding="utf-8") as f:
            d = json.load(f)
        if d.get("v") == VERSION and isinstance(d.get("components"), list):
            return [dict(c, w=d["w"], h=d["h"]) for c in d["components"]]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def _store(k: str, w: int, h: int, comps: list[dict]) -> None:
    p = _file(k)
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)  # made now: Clear image cache may have removed it
        part = p + f".{threading.get_ident()}.part"
        with open(part, "w", encoding="utf-8") as f:
            json.dump({"v": VERSION, "w": w, "h": h, "components": [{"box": c["box"], "pts": c["pts"]} for c in comps]}, f)
        os.replace(part, p)
    except OSError:
        pass  # the folder went away meanwhile (Clear image cache): it will be learned again when asked for


def sample_frames(video: str) -> np.ndarray:
    """About 60 grey frames across the episode, 640 wide. Raises when ffmpeg can't give enough of them."""
    from concurrent.futures import ThreadPoolExecutor
    from . import sources
    dur = sources.duration(video)
    if dur <= 0:
        raise RuntimeError("the video's length could not be read")
    times = [dur * (0.05 + 0.9 * (i + 0.5) / SAMPLES) for i in range(SAMPLES)]
    with ThreadPoolExecutor(4) as ex:
        got = [g for g in ex.map(lambda t: sources.grab_gray(video, t, WIDTH), times) if g is not None]
    if len(got) < MIN_SAMPLES:
        raise RuntimeError(f"only {len(got)} frames could be read from the video")
    shape = max({g.shape for g in got}, key=lambda s: sum(1 for g in got if g.shape == s))
    return np.stack([g for g in got if g.shape == shape])


def learn(video: str) -> list[dict]:
    """The logos of this video (remembered; one learn at a time). Raises, remembering nothing, when the video can't be read."""
    k = key(video)
    with _learn_lock:
        got = cached(video)
        if got is not None:
            return got
        frames = sample_frames(video)
        comps = detect(frames)
        _store(k, frames.shape[2], frames.shape[1], comps)  # an empty answer is remembered too
        return [dict(c, w=frames.shape[2], h=frames.shape[1]) for c in comps]


def enabled() -> bool:
    """Switched on (Settings → Optional tools → Remove logo), ffmpeg there and the LaMa model downloaded."""
    from . import logoremove
    return settings.load().get("LOGO_AUTO") == "on" and ffmpegtool.available() and bool(logoremove.status().get("ready"))


def warm(video: str) -> None:
    """Starts learning this video in the background when logos can be removed and it isn't learned yet. Never raises, never waits."""
    try:
        if not enabled() or not video or not os.path.exists(video):
            return
        from . import logoremove
        k = key(video)
        if cached(video) is not None:
            threading.Thread(target=logoremove.warm, daemon=True).start()
            return
        with _guard:
            if k in _running:
                return
            _running.add(k)

        def run():
            try:
                logoremove.warm()
                learn(video)
            except Exception as ex:
                activitylog.add("errors", f"Looking for a network logo in a video failed: {ex.__class__.__name__}: {ex}", "warn")
            finally:
                with _guard:
                    _running.discard(k)
        threading.Thread(target=run, daemon=True).start()
    except Exception:  # a warm-up is never worth an error for the person
        pass


def frame_gray(path: str, comp: dict) -> np.ndarray:
    """A saved full-size frame as a grey picture the size the logo was learned at."""
    with Image.open(path) as im:
        return np.asarray(im.convert("L").resize((comp["w"], comp["h"]), Image.Resampling.LANCZOS))


def rects_in(frame_path: str, comps: list[dict]) -> list[tuple[float, float, float, float]]:
    """The boxes (pixels of the full-size frame, padded) of the learned logos that are in this frame."""
    out = []
    with Image.open(frame_path) as im:
        W, H = im.size
    for c in comps:
        if not present(frame_gray(frame_path, c), c):
            continue
        x0, y0, x1, y1 = c["box"]
        sx, sy = W / c["w"], H / c["h"]
        out.append((max(0, x0 - PAD) * sx, max(0, y0 - PAD) * sy, min(c["w"], x1 + PAD) * sx, min(c["h"], y1 + PAD) * sy))
    return out


def check(video: str, frame_path: str) -> tuple[str, list]:
    """("removed", boxes) when logos are in the frame, ("pending", []) when the video hasn't been learned yet (never waited for),
    ("none", []) otherwise. Boxes are for logoremove.fill."""
    comps = cached(video)
    if comps is None:
        return "pending", []
    boxes = rects_in(frame_path, comps)
    return ("removed", boxes) if boxes else ("none", [])
