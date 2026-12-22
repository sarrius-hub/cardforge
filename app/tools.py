"""Settings → Optional tools: the extras CardForge can download when wanted (nothing downloads by itself).

Each tool is a model file kept in DATA_DIR/models. The page lists what it does, where CardForge uses it, its links and its
licence; the buttons start, stop or undo the download."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from . import cutout, ffmpegtool, logoremove

router = APIRouter()

TOOLS = [
    {"key": "lama", "model": logoremove.MODEL, "name": "Remove logo",
     "what": "Fills in an area of a picture so a network logo or watermark disappears, copying the look of what surrounds it. "
             "The model is LaMa, an inpainting model, in an ONNX copy by Carve.",
     "use": "Card editor → Change image → Remove logo. You mark the logo on the episode image, check the preview, then use it: "
            "the edited picture becomes the card's image, and the downloaded original is left alone. A show can remember "
            "where its logo sits. It runs on your own computer, so no picture leaves it.",
     "links": [{"label": "LaMa (code and paper)", "url": "https://github.com/advimman/lama"},
               {"label": "ONNX model", "url": "https://huggingface.co/Carve/LaMa-ONNX"}],
     "licence": {"text": "Apache License 2.0 (LaMa code; Carve's ONNX copy is marked Apache-2.0 too)",
                 "url": "https://github.com/advimman/lama/blob/main/LICENSE"}},
    {"key": "cutout", "model": cutout.MODEL, "name": "Remove background",
     "what": "Cuts the subject out of a picture and makes the background see-through. The model is IS-Net “general use”, "
             "as packaged by the rembg project.",
     "use": "Poster template editor → a picture’s Remove background (then Refine to touch it up by hand). It runs on your own computer, "
            "so no picture leaves it.",
     "links": [{"label": "IS-Net / DIS (the model)", "url": "https://github.com/xuebinqin/DIS"},
               {"label": "rembg (packaged file)", "url": "https://github.com/danielgatis/rembg"}],
     "licence": {"text": "Apache License 2.0 for the IS-Net model, as its model cards state (rembg’s own code is MIT)",
                 "url": "https://github.com/danielgatis/rembg/blob/main/LICENSE.txt"}},
    {"key": "ffmpeg", "model": ffmpegtool.MODEL, "name": "Video frames (ffmpeg)",
     "what": "Takes still frames from an episode’s video file. Without it, “Video frames” in the card editor is switched off. "
             "CardForge’s image doesn’t include it. This is ffmpeg 7.0.2 from the imageio-ffmpeg 0.7.0 package on PyPI, for this "
             "CPU, checked against PyPI’s SHA-256 before it is unpacked, and kept in your data folder.",
     "use": "Card editor → Change image → Video frames. It runs on your own computer, so no video leaves it.",
     "links": [{"label": "imageio-ffmpeg on PyPI", "url": "https://pypi.org/project/imageio-ffmpeg/0.7.0/"},
               {"label": "ffmpeg", "url": "https://ffmpeg.org/"}],
     "licence": {"text": "The ffmpeg build is GPL (version 3); the imageio-ffmpeg wrapper is BSD-2-Clause",
                 "url": "https://www.gnu.org/licenses/gpl-3.0.html"}},
]


def _by_key(key: str) -> dict:
    t = next((x for x in TOOLS if x["key"] == key), None)
    if not t:
        raise HTTPException(404, "Unknown tool.")
    return t


def _row(t: dict) -> dict:
    return {k: v for k, v in t.items() if k != "model"} | {"status": t["model"].status(), "url": t["model"].url}


@router.get("/api/tools")
def api_tools():
    return {"tools": [_row(t) for t in TOOLS]}


@router.post("/api/tools/{key}/download")
def api_tool_download(key: str):
    return _by_key(key)["model"].prepare()


@router.post("/api/tools/{key}/stop")
def api_tool_stop(key: str):
    return _by_key(key)["model"].stop()


@router.delete("/api/tools/{key}")
def api_tool_delete(key: str):
    try:
        return _by_key(key)["model"].delete()
    except RuntimeError as ex:
        raise HTTPException(409, str(ex))
