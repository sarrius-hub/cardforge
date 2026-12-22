"""How long a preview took, for the editors' preview pictures (card, poster, template).

Every answer of the POST previews (card, poster, poster part, template, and the save list) carries a Server-Timing header (queue = waiting for one of the two drawing places, draw = the
drawing itself, total = the whole request), so the browser's network tab shows where the time went. A preview that
takes over two seconds in total writes one line to the server's log (at most one per 30 seconds): plain words and
numbers only (which kind of preview it was and how many drawings were running at that moment), never a show, episode or
file name.

The card editor's preview waits for one of two places of its own (`showroutes._EDITOR_RENDERS`, apart from the season
thumbnails' places, so neither waits behind the other): a drag can't pile up many drawings at once. The poster previews
share two places, the template preview has one.

An editor that is being dragged asks for a new preview many times a second. Each request can carry `stream` (which
preview picture it is for: one id per editor and kind of picture) and `gen` (a counter that only goes up within that
stream). The server remembers the highest gen it has seen per stream; a request with a lower gen is out of date and is
dropped without drawing (answered 204, which the page ignores), both before it waits for a drawing place and again once
it has one. Streams never affect each other, and a request without stream and gen is drawn as always. Nothing here
changes how anything is drawn."""
from __future__ import annotations

import threading
import time
from contextlib import contextmanager

SLOW_MS = 2000       # a preview slower than this is worth a line in the log
LOG_EVERY = 30       # seconds between those lines
_LOG_LOCK = threading.Lock()
_last_log = [0.0]
_RUNNING = [0]       # drawings going on right now (all kinds), for the log line
_RUNNING_LOCK = threading.Lock()

STREAMS_MAX = 200    # streams remembered at once (a few per open editor)
STREAM_TTL = 600     # seconds a stream is remembered after its last request
_GENS: dict = {}     # stream -> [highest gen, time last seen]
_GENS_LOCK = threading.Lock()


class Stale(Exception):
    """A newer preview of the same picture has been asked for: this one isn't drawn."""


def _stream_of(body) -> tuple:
    """(stream, gen) from a request body, or (None, None) when it doesn't carry both properly."""
    if not isinstance(body, dict):
        return None, None
    stream, gen = body.get("stream"), body.get("gen")
    if isinstance(stream, str) and 0 < len(stream) <= 80 and isinstance(gen, int) and not isinstance(gen, bool):
        return stream, gen
    return None, None


def _arrive(stream: str, gen: int):
    """Remember gen as the newest of its stream (if it is); raise Stale if a newer one has been seen."""
    now = time.monotonic()
    with _GENS_LOCK:
        for k in [k for k, v in _GENS.items() if now - v[1] > STREAM_TTL]:
            del _GENS[k]
        cur = _GENS.get(stream)
        if cur and gen < cur[0]:
            cur[1] = now
            raise Stale()
        _GENS[stream] = [gen, now]
        while len(_GENS) > STREAMS_MAX:  # the one not heard from for longest goes
            del _GENS[min(_GENS, key=lambda k: _GENS[k][1])]


def _is_stale(stream: str, gen: int) -> bool:
    with _GENS_LOCK:
        cur = _GENS.get(stream)
        return bool(cur and gen < cur[0])


def _log_slow(queue: float, draw: float, name: str = "", running: int = 0):
    with _LOG_LOCK:
        now = time.monotonic()
        if _last_log[0] and now - _last_log[0] < LOG_EVERY:
            return
        _last_log[0] = now
    what = f"{name}, " if name else ""
    more = f", {running} drawing at once" if running else ""
    print(f"CardForge: Previews: slow ({what}queue {queue:.0f} ms, draw {draw:.0f} ms{more})", flush=True)
    try:
        from . import activitylog
        activitylog.add("activity", f"A {name + ' ' if name else ''}preview was slow (waited {queue:.0f} ms, drew for {draw:.0f} ms{more})", "warn")
    except Exception:
        pass


class Timing:
    """One preview request's clock. `with t.slot(sem):` waits for a drawing place and times the drawing;
    `t.stamp(response)` adds the Server-Timing header (and the log line when it was slow) and returns the response."""

    def __init__(self, body=None, name: str = ""):
        self.name = name  # short plain name of the kind of preview, for the log line
        self.peak = 0     # most drawings running at once while this one drew (itself included)
        self.t0 = time.perf_counter()
        self.queue = 0.0
        self.draw = 0.0
        self.stream, self.gen = _stream_of(body)
        if self.stream is not None:
            _arrive(self.stream, self.gen)  # raises Stale when a newer one has already been asked for

    @contextmanager
    def slot(self, sem=None):
        """Waits for a drawing place (sem; none: draws at once) and times the
        drawing. A preview that a newer one has replaced raises Stale instead, before waiting and again once it has a place."""
        t = time.perf_counter()
        if self.stream is not None and _is_stale(self.stream, self.gen):
            raise Stale()  # a newer one arrived: don't even wait
        if sem is not None:
            sem.acquire()
        t1 = time.perf_counter()
        counted = False
        try:
            if self.stream is not None and _is_stale(self.stream, self.gen):
                raise Stale()  # a newer one arrived while this one waited
            self.queue += (t1 - t) * 1000
            with _RUNNING_LOCK:
                _RUNNING[0] += 1
                counted = True
                self.peak = _RUNNING[0]
            yield
        finally:
            if counted:
                with _RUNNING_LOCK:
                    _RUNNING[0] -= 1
            self.draw += (time.perf_counter() - t1) * 1000
            if sem is not None:
                sem.release()

    def stamp(self, resp):
        total = (time.perf_counter() - self.t0) * 1000
        resp.headers["Server-Timing"] = f"queue;dur={self.queue:.0f}, draw;dur={self.draw:.0f}, total;dur={total:.0f}"
        if total > SLOW_MS:
            _log_slow(self.queue, self.draw, self.name, self.peak)
        return resp
