"""Remove background: the ISNet "general use" model (the one rembg ships), run on this machine with onnxruntime, so no
picture leaves the NAS. The model (about 170 MB) is downloaded once, the first time it's wanted, into DATA_DIR/models.

The preparation follows rembg's own DisSession for this model (read from its source, Nov 2026): the picture shrunk to
1024 × 1024, each channel divided by the picture's brightest value then minus 0.5, the answer stretched to 0..1 and scaled
back to the picture's size as an 8-bit mask.
"""
from __future__ import annotations

import os
import threading

import numpy as np
from PIL import Image

from . import modeldl

NAME = "isnet-general-use"
URL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-general-use.onnx"
MD5 = "fc16ebd8b0c10d971d3513d564d01e29"  # from rembg's own list for this file
SIZE = (1024, 1024)

MODEL = modeldl.Model("cutout", NAME + ".onnx", URL, ("md5", MD5), 170)  # downloaded on request (Settings → Optional tools)
_run = threading.BoundedSemaphore(1)  # one cut-out at a time: the model is big and the NAS is slow
_session = None


def _forget():
    global _session
    _session = None


MODEL.on_change = _forget
model_path, status, prepare = MODEL.path, MODEL.status, MODEL.prepare


def _get_session():
    global _session
    if _session is None:
        import onnxruntime as ort
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = max(1, min(4, os.cpu_count() or 1))
        _session = ort.InferenceSession(model_path(), sess_options=opts, providers=["CPUExecutionProvider"])
    return _session


def mask_for(img: Image.Image) -> Image.Image:
    """The picture's foreground as an 8-bit mask (white: keep, black: background), at the picture's own size."""
    if not os.path.isfile(model_path()):
        raise FileNotFoundError("The background-removal model isn't downloaded yet.")
    rgb = img.convert("RGB")
    arr = np.asarray(rgb.resize(SIZE, Image.Resampling.LANCZOS), dtype=np.float64)
    arr = arr / max(arr.max(), 1e-6)
    arr = ((arr - 0.5) / 1.0).transpose(2, 0, 1)[None].astype(np.float32)
    with _run:
        sess = _get_session()
        out = sess.run(None, {sess.get_inputs()[0].name: arr})[0][:, 0, :, :]
    ma, mi = out.max(), out.min()
    pred = np.squeeze((out - mi) / max(ma - mi, 1e-12))
    mask = Image.fromarray((pred * 255).astype("uint8"), mode="L")
    return mask.resize(img.size, Image.Resampling.LANCZOS)


def apply_mask(img: Image.Image, mask: Image.Image) -> Image.Image:
    """The picture with its background see-through: its own colours, the mask as its opacity (kept under any see-through it already had)."""
    out = img.convert("RGBA")
    m = mask.convert("L")
    if m.size != out.size:
        m = m.resize(out.size, Image.Resampling.LANCZOS)
    a = np.minimum(np.asarray(out.getchannel("A"), dtype=np.uint16), np.asarray(m, dtype=np.uint16)).astype("uint8")
    out.putalpha(Image.fromarray(a, mode="L"))
    return out
