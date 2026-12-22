"""Remove logo: fills in an area of a picture (a network's logo or watermark) with LaMa, an inpainting model, run on this
machine with onnxruntime so no picture leaves the NAS. The model (Carve's ONNX copy of big-lama, about 200 MB) is
downloaded only when asked for (Settings → Optional tools), into DATA_DIR/models.

The model works on 512 × 512 pictures, so each marked area is handled on a square piece of the still around it (with
plenty of the surroundings to copy from), filled, scaled back and blended in with a soft edge. Nothing outside the marked
area changes, so the rest of the still keeps its full quality."""
from __future__ import annotations

import os
import threading

import numpy as np
from PIL import Image, ImageFilter

from . import modeldl

SIDE = 512  # the model's fixed picture size (checked on lama_fp32.onnx: image 1x3x512x512, mask 1x1x512x512, answer 0..255)
URL = "https://huggingface.co/Carve/LaMa-ONNX/resolve/main/lama_fp32.onnx"
SHA256 = "1faef5301d78db7dda502fe59966957ec4b79dd64e16f03ed96913c7a4eb68d6"  # the file's own hash on Hugging Face

MODEL = modeldl.Model("lama", "lama_fp32.onnx", URL, ("sha256", SHA256), 200)
_run = threading.BoundedSemaphore(1)  # one fill at a time: the model is big and the NAS is slow
_session = None
_load = threading.Lock()  # two callers (a warm-up and a fill) must not both load the model


def _forget():
    global _session
    _session = None


MODEL.on_change = _forget
model_path, status, prepare = MODEL.path, MODEL.status, MODEL.prepare


def _get_session():
    global _session
    with _load:
        if _session is None:
            import onnxruntime as ort
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = max(1, min(4, os.cpu_count() or 1))
            _session = ort.InferenceSession(model_path(), sess_options=opts, providers=["CPUExecutionProvider"])
        return _session


def warm() -> None:
    """Loads the model ahead of the first fill (it takes several seconds), so the fill only has to run it. Safe to call
    again; does nothing when the model isn't downloaded."""
    if status()["ready"]:
        _get_session()


def _model(rgb: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """rgb: 512 × 512 × 3 uint8; mask: 512 × 512 uint8 (255 = fill). Answers the filled picture, 512 × 512 × 3 uint8."""
    sess = _get_session()
    a = (rgb.astype(np.float32) / 255).transpose(2, 0, 1)[None]
    m = (mask > 127).astype(np.float32)[None, None]
    with _run:
        out = sess.run(None, {"image": a, "mask": m})[0][0]
    return np.clip(out.transpose(1, 2, 0), 0, 255).round().astype(np.uint8)


def clamp_rect(rect, w: int, h: int) -> tuple[int, int, int, int]:
    """A marked area as (left, top, right, bottom) in whole pixels, inside the picture (at least 2 × 2)."""
    x0, y0, x1, y1 = rect
    x0, x1 = sorted((int(round(x0)), int(round(x1))))
    y0, y1 = sorted((int(round(y0)), int(round(y1))))
    x0, y0 = max(0, min(w - 2, x0)), max(0, min(h - 2, y0))
    x1, y1 = max(x0 + 2, min(w, x1)), max(y0 + 2, min(h, y1))
    return x0, y0, x1, y1


def crop_box(rect, w: int, h: int) -> tuple[int, int, int, int]:
    """The piece of the picture the model sees for a marked area: a square about 2.5 times the area's long side (never
    less than 256 px), centred on it and kept inside the picture. When the picture is too small for that, the whole picture."""
    x0, y0, x1, y1 = rect
    side = int(max(256, max(x1 - x0, y1 - y0) * 2.5))
    if side >= min(w, h):
        return 0, 0, w, h
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    left = max(0, min(w - side, cx - side // 2))
    top = max(0, min(h - side, cy - side // 2))
    return left, top, left + side, top + side


def fill(img: Image.Image, rects: list, grow: float = 0.04) -> Image.Image:
    """The picture with each marked area filled in. `rects`: (left, top, right, bottom) in the picture's pixels.
    The marked area is grown a little (`grow`, of its size, at least 3 px) to cover a logo's glow or shadow."""
    rgb = img.convert("RGB")
    W, H = rgb.size
    for rect in rects:
        x0, y0, x1, y1 = clamp_rect(rect, W, H)
        g = max(3, int(max(x1 - x0, y1 - y0) * grow))
        x0, y0, x1, y1 = max(0, x0 - g), max(0, y0 - g), min(W, x1 + g), min(H, y1 + g)
        cl, ct, cr, cb = crop_box((x0, y0, x1, y1), W, H)
        piece = rgb.crop((cl, ct, cr, cb))
        pw, ph = piece.size
        small = piece.resize((SIDE, SIDE), Image.Resampling.LANCZOS if max(pw, ph) > SIDE else Image.Resampling.BICUBIC)
        sx, sy = SIDE / pw, SIDE / ph
        mask = Image.new("L", (SIDE, SIDE), 0)
        mask.paste(255, (int(np.floor((x0 - cl) * sx)), int(np.floor((y0 - ct) * sy)), int(np.ceil((x1 - cl) * sx)), int(np.ceil((y1 - ct) * sy))))
        filled = Image.fromarray(_model(np.asarray(small), np.asarray(mask)))
        filled = filled.resize((pw, ph), Image.Resampling.LANCZOS if SIDE > max(pw, ph) else Image.Resampling.BICUBIC)
        # only the marked area changes: a soft 2 px edge, so no seam shows where the fill meets the original
        blend = Image.new("L", (pw, ph), 0)
        blend.paste(255, (x0 - cl, y0 - ct, x1 - cl, y1 - ct))
        blend = blend.filter(ImageFilter.GaussianBlur(2))
        keep = np.asarray(blend, dtype=np.float32)[..., None] / 255
        # the soft edge may only reach outward; inside the area the fill is used in full
        inner = Image.new("L", (pw, ph), 0)
        inner.paste(255, (x0 - cl + 2, y0 - ct + 2, x1 - cl - 2, y1 - ct - 2))
        keep = np.maximum(keep, np.asarray(inner, dtype=np.float32)[..., None] / 255)
        out = np.asarray(piece, dtype=np.float32) * (1 - keep) + np.asarray(filled, dtype=np.float32) * keep
        rgb.paste(Image.fromarray(out.round().astype(np.uint8)), (cl, ct))
    return rgb
