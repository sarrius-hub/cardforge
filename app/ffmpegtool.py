"""ffmpeg, an optional download (Settings → Optional tools): it is only used to take frames from an episode's video file.

CardForge's image doesn't carry ffmpeg. When the NAS has none, "Video frames" is switched off, and the Optional tools page
offers to download it into DATA_DIR/bin. The download is the ffmpeg 7.0.2 binary inside the imageio-ffmpeg 0.7.0 wheel on
PyPI (BSD-2-Clause wrapper; the ffmpeg build is GPL), picked for the CPU (x86-64 or ARM64) and checked against the
SHA-256 that PyPI lists for that file before anything is unpacked. An ffmpeg already on the PATH (a system one) is used first."""
from __future__ import annotations

import os
import platform
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile

from . import modeldl, settings

# CPU -> (wheel file name, address on PyPI's file host, SHA-256 PyPI lists for it, size in MB, the binary inside the wheel)
WHEELS = {
    "x86_64": ("imageio_ffmpeg-0.7.0-py3-none-manylinux2014_x86_64.whl",
               "https://files.pythonhosted.org/packages/04/96/15fe7ef562f7494c358cbd9b521d2da82d7a331b5513703756166478bd5f/imageio_ffmpeg-0.7.0-py3-none-manylinux2014_x86_64.whl",
               "4e1f36bef7bedd4bc5dc25f60a8345d88f57133fa1e754f09b411ac61b854408", 29,
               "imageio_ffmpeg/binaries/ffmpeg-linux-x86_64-v7.0.2"),
    "aarch64": ("imageio_ffmpeg-0.7.0-py3-none-manylinux2014_aarch64.whl",
                "https://files.pythonhosted.org/packages/9c/68/5c7eac9733c0a35b46f939df7079bbf72463dc347d4ff51fbad138d15ba9/imageio_ffmpeg-0.7.0-py3-none-manylinux2014_aarch64.whl",
                "588a23c6a1c55a7cb51febfe97d3ef8dd5e7fa0ef7e14c7da8828e2886bdd3a3", 26,
                "imageio_ffmpeg/binaries/ffmpeg-linux-aarch64-v7.0.2"),
}
CPU = {"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "aarch64", "arm64": "aarch64"}.get(platform.machine().lower())
MISSING = "Video frames need ffmpeg, which isn't installed. Settings → Optional tools → Download it, then try again."


class FFmpegMissing(RuntimeError):
    """Something asked for a video frame while there is no ffmpeg."""

    def __init__(self):
        super().__init__(MISSING)


def bin_path() -> str:
    return os.path.join(settings.DATA, "bin", "ffmpeg")


def find() -> str | None:
    """The ffmpeg to run: one on the PATH, else the downloaded one, else None."""
    sys_one = shutil.which("ffmpeg")
    if sys_one:
        return sys_one
    p = bin_path()
    return p if os.path.isfile(p) and os.access(p, os.X_OK) else None


def available() -> bool:
    return find() is not None


def require() -> str:
    p = find()
    if not p:
        raise FFmpegMissing()
    return p


_DURATION = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")


def parse_duration(text: str) -> float:
    """Seconds from ffmpeg's "Duration: 00:42:10.52, start: ..." line (0 when it isn't there, e.g. "N/A")."""
    m = _DURATION.search(text or "")
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0


def duration(video: str) -> float:
    r = subprocess.run([require(), "-hide_banner", "-i", video], capture_output=True, text=True, timeout=60)  # no output file: it exits with an error, after printing the duration
    return parse_duration(r.stderr)


def extract(wheel: str, member: str, dest: str) -> None:
    """Unpacks the ffmpeg binary from the wheel to `dest` (written beside it first, so a failed unpack leaves nothing)."""
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(dest), suffix=".part")
    try:
        with zipfile.ZipFile(wheel) as z, z.open(member) as src, os.fdopen(fd, "wb") as out:
            shutil.copyfileobj(src, out, 1 << 20)
        os.chmod(tmp, os.stat(tmp).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


class FFmpegModel(modeldl.Model):
    """The download, with the same buttons and progress as the model downloads: the wheel is fetched and checked as a model
    file would be, then the binary is unpacked and the wheel removed."""

    def __init__(self):
        name, url, sha, mb, self.member = WHEELS.get(CPU or "", ("", "", "", 30, ""))
        super().__init__("ffmpeg", name, url, ("sha256", sha), mb)

    def installed(self) -> bool:
        return os.path.isfile(bin_path()) and os.access(bin_path(), os.X_OK)  # the same test find() uses

    def _download(self):
        if not CPU:
            self._state.update(state="error", error=f"There is no ffmpeg download for this kind of CPU ({platform.machine()}).")
            return
        super()._download()  # the wheel, checked against its SHA-256
        wheel = self.path()
        if self._state["state"] != "ready" or not os.path.isfile(wheel):
            return
        self._state.update(state="downloading")  # still busy: the binary is being unpacked
        try:
            extract(wheel, self.member, bin_path())
            self._state.update(state="ready", error="")
        except Exception as ex:
            self._state.update(state="error", error="Couldn't unpack ffmpeg: " + (str(ex) or ex.__class__.__name__))
        finally:
            try:
                os.remove(wheel)
            except OSError:
                pass

    def delete(self) -> dict:
        with self._lock:
            if self._state["state"] == "downloading":
                raise RuntimeError("It is downloading: stop it first.")
            if os.path.isfile(bin_path()):
                os.remove(bin_path())
            self._state.update(state="missing", error="", done=0, total=0)
        return self.status()

    def status(self) -> dict:
        if self.installed() and self._state["state"] != "downloading":  # the wheel is gone by now: the size is the binary's
            size = os.path.getsize(bin_path())
            st = {"ready": True, "state": "ready", "done": size, "total": size, "error": "", "bytes": size, "approx_mb": self.approx_mb}
        else:
            st = super().status()
        if not st["ready"] and st["state"] != "downloading" and shutil.which("ffmpeg"):  # the system has its own: nothing to download
            return {**st, "state": "system", "ready": True, "error": ""}
        return st


MODEL = FFmpegModel()
