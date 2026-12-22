"""Settings → Folders → Saved picture quality: SAVE_QUALITY (60 to 100, empty = 95) sets the JPEG quality of render.jpg_bytes,
a bad value is refused by the export/import check and ignored when read, and the setting is in the settings export."""
import io
import os
import sys
import tempfile

root = tempfile.mkdtemp()
os.environ.update(DATA_DIR=os.path.join(root, "data"), TV_DIR=os.path.join(root, "tv"), BACKUP_DIR=os.path.join(root, "bk"))
os.makedirs(os.environ["DATA_DIR"])
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

from app import main, render, settings, settingsio  # noqa: E402

bad = 0


def check(name, got, want):
    global bad
    ok = got == want
    bad += not ok
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"\n   got  {got!r}\n   want {want!r}"))


if hasattr(main, "setup"):
    main.setup.is_complete = lambda: True
c = TestClient(main.app, headers={"X-CardForge": "1"})
_g = np.linspace(0, 255, 500)[None, :, None] * np.ones((300, 1, 3)) + np.random.RandomState(1).randint(0, 20, (300, 500, 3))
img = Image.fromarray(np.clip(_g, 0, 255).astype(np.uint8))


def q_of(data):
    return Image.open(io.BytesIO(data)).quantization[0][0]  # smaller number = higher quality


check("default is 95", settings.save_quality(), 95)
d95 = render.jpg_bytes(img)
check("default bytes are quality 95", d95 == render.jpg_bytes(img), True)
check("saving the setting works", c.put("/api/settings", json={"SAVE_QUALITY": "70"}).status_code, 200)
check("read back", settings.save_quality(), 70)
d70 = render.jpg_bytes(img)
check("quality 70 makes a smaller file", len(d70) < len(d95), True)
check("quantisation is coarser at 70", q_of(d70) > q_of(d95), True)
c.put("/api/settings", json={"SAVE_QUALITY": "100"})
check("100 gives a bigger file than 95", len(render.jpg_bytes(img)) > len(d95), True)
for v in ("abc", "59", "101", "0", "-5", "90.5"):
    c.put("/api/settings", json={"SAVE_QUALITY": v})
    check(f"{v!r} falls back to 95", settings.save_quality(), 95)
c.put("/api/settings", json={"SAVE_QUALITY": ""})
check("empty is 95", settings.save_quality(), 95)
check("classified for export", settingsio.CLASS.get("SAVE_QUALITY"), "plain")
c.put("/api/settings", json={"SAVE_QUALITY": "80"})
check("in the export", [k for k in settingsio.CLASS if k == "SAVE_QUALITY"], ["SAVE_QUALITY"])
print("FAILED" if bad else "all passed")
sys.exit(1 if bad else 0)
