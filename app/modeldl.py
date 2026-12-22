"""Optional downloads (Settings → Optional tools): one model file that is fetched on request into DATA_DIR/models.

Nothing here runs by itself: a download starts only when `prepare()` is called (the Download button, or the question the
tool asks the first time it is used). A file is written as `<name>.part`, checked against its checksum, and only then
renamed, so a stopped or failed download never leaves a half file that looks installed."""
from __future__ import annotations

import hashlib
import os
import threading

import httpx

from . import settings


def _friendly(ex: Exception, host: str) -> str:
    """What went wrong, in words: a machine with no internet is the usual cause."""
    if isinstance(ex, (httpx.ConnectError, httpx.ConnectTimeout)):
        return f"couldn't reach {host}. Is it online?"
    if isinstance(ex, httpx.ReadTimeout):
        return f"{host} stopped answering part-way. Try again."
    if isinstance(ex, httpx.HTTPStatusError):
        return f"{host} answered {ex.response.status_code}."
    if isinstance(ex, OSError) and getattr(ex, "errno", None) == 28:
        return "the disk is full."
    return str(ex) or ex.__class__.__name__


class Model:
    def __init__(self, key: str, filename: str, url: str, digest: tuple[str, str], approx_mb: int):
        self.key, self.filename, self.url, self.digest, self.approx_mb = key, filename, url, digest, approx_mb
        self._state = {"state": "missing", "done": 0, "total": 0, "error": ""}
        self._lock = threading.Lock()  # one download at a time
        self._stop = threading.Event()
        self.chunk = 1 << 20  # how much is read before progress and the stop button are looked at
        self.on_change = None  # called when the file is added or removed (a tool drops its loaded copy)

    def path(self) -> str:
        return os.path.join(settings.DATA, "models", self.filename)

    def installed(self) -> bool:
        return os.path.isfile(self.path())

    def status(self) -> dict:
        """{ready, state: missing | downloading | ready | error, done, total, error, bytes, approx_mb}"""
        if self.installed() and self._state["state"] != "downloading":
            size = os.path.getsize(self.path())
            return {"ready": True, "state": "ready", "done": size, "total": size, "error": "", "bytes": size, "approx_mb": self.approx_mb}
        st = self._state if self._state["state"] != "ready" else {**self._state, "state": "missing"}  # a deleted file
        return {"ready": False, **st, "bytes": 0, "approx_mb": self.approx_mb}

    def _download(self):
        dst = self.path()
        tmp = dst + ".part"
        host = httpx.URL(self.url).host
        try:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            h = hashlib.new(self.digest[0])
            with httpx.stream("GET", self.url, follow_redirects=True, timeout=60) as r:
                r.raise_for_status()
                self._state["total"] = int(r.headers.get("content-length") or 0)
                with open(tmp, "wb") as f:
                    for chunk in r.iter_bytes(self.chunk):
                        if self._stop.is_set():
                            raise InterruptedError("stopped")
                        f.write(chunk)
                        h.update(chunk)
                        self._state["done"] += len(chunk)
            if h.hexdigest() != self.digest[1]:
                raise ValueError("the downloaded file didn't match its checksum")
            os.replace(tmp, dst)
            self._state.update(state="ready", error="")
        except InterruptedError:
            self._state.update(state="missing", error="", done=0, total=0)
        except Exception as ex:
            self._state.update(state="error", error="Couldn't download: " + _friendly(ex, host))
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass

    def prepare(self) -> dict:
        """Starts the download in the background (nothing happens if the file is there or already on its way)."""
        with self._lock:
            if not self.installed() and self._state["state"] != "downloading":
                self._stop.clear()
                self._state.update(state="downloading", done=0, total=0, error="")
                threading.Thread(target=self._download, daemon=True, name="download-" + self.key).start()
        return self.status()

    def stop(self) -> dict:
        """Stops a download that is on its way (the part file is removed)."""
        self._stop.set()
        return self.status()

    def delete(self) -> dict:
        """Removes the file. Refused while it is downloading."""
        with self._lock:
            if self._state["state"] == "downloading":
                raise RuntimeError("It is downloading: stop it first.")
            if self.installed():
                os.remove(self.path())
            self._state.update(state="missing", error="", done=0, total=0)
        if self.on_change:
            self.on_change()
        return self.status()
