"""Reference-image test: draws a few title cards and posters through the real drawing code (render.render for cards,
posters.draw for posters) and compares each with a stored reference picture, so a change to the drawing code (render.py, posters.py)
can't silently alter how a card looks.

python3 scripts/test_render_refs.py              compare; on a difference, say which picture and by how much
python3 scripts/test_render_refs.py --update     redraw and overwrite the references (do this on purpose, then look at them)
python3 scripts/test_render_refs.py --diffs DIR  also write a "reference | drawn | difference" picture for each failure

What is drawn: only free parts. The cards use the Default template's layout with the free built-in fonts
(Montserrat, Barlow Condensed); the posters use the poster editor's own default design, also with Montserrat. The
pictures behind the text are made up (smooth colour ramps), so nothing depends on the network, Sonarr or anyone's files.

How it stays steady: fonts come from app/builtin/fonts only (FONTS_DIR points at an empty folder), data goes to a temporary folder,
nothing reads the clock, and the drawing is done in memory (no saved file, so the EXIF Software tag and comment that Save writes are not
part of it; test_saveone_baseline.py covers saving). Each result is shrunk to a quarter of its width and height with a box filter before
it is compared, and the references are stored at that size, which keeps them small while a moved, resized or re-fonted line of text still shows.

Tolerance: a different FreeType / Pillow / HarfBuzz can place a letter's edge a fraction of a pixel differently, so a picture passes when its
mean difference is at most MEAN_MAX (of 255) and no more than BAD_MAX of its pixels differ by more than BAD_LEVEL.
Measured (30 Nov 2026): references drawn with the image's pinned Pillow 11.1.0 / FreeType 2.13.2; the same pictures drawn with Pillow 13.0.0 /
FreeType 2.14.3 differ by a mean of at most 0.003. A title moved 2 px, 1 px bigger, 10 more letter spacing, one changed letter or a gradient
opacity of 0.80 instead of 0.85 each come out at a mean of 0.16 or more, so the limits sit between the two. A colour change of 15 levels in
the small season text (mean 0.018) is below the limit on purpose. The Docker image itself was not available to check when this was written.

References are found next to this script (render_refs/), so it runs from the repository and from /tmp in the image (the build copies
the folder next to the script)."""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REFS = os.path.join(HERE, "render_refs")
TMP = tempfile.TemporaryDirectory()  # removed when the test ends
EMPTY = os.path.join(TMP.name, "empty")
os.makedirs(EMPTY)
os.environ.update(DATA_DIR=os.path.join(TMP.name, "data"), FONTS_DIR=EMPTY, ASSETS_DIR=EMPTY)
os.makedirs(os.environ["DATA_DIR"])
sys.path.insert(0, os.path.join(HERE, ".."))
import numpy as np  # noqa: E402
import PIL  # noqa: E402
from PIL import Image, features  # noqa: E402

from app import posters, render  # noqa: E402

UPDATE = "--update" in sys.argv
DIFFS = sys.argv[sys.argv.index("--diffs") + 1] if "--diffs" in sys.argv[:-1] else None
SHRINK = 4
MEAN_MAX = 0.05  # mean absolute difference over the whole picture, of 255
BAD_LEVEL = 40  # a pixel counts as clearly different when any colour is off by more than this
BAD_MAX = 0.0005  # share of pixels allowed to be clearly different (0.05%)


WARN: list = []  # what the drawing code complained about (a font that wasn't found, a missing picture): any warning fails the case


def free_recipe() -> dict:
    """The Default template's layout (its fonts are the free built-in ones)."""
    with open(os.path.join(os.path.dirname(render.__file__), "builtin", "recipes", "Default.json")) as f:
        return json.load(f)


def ramp(w: int, h: int, a: tuple, b: tuple) -> Image.Image:
    """A smooth colour ramp from a (top left) to b (bottom right) with a darker block, so the gradient and the text have something to sit on."""
    yy, xx = np.mgrid[0:h, 0:w].astype(float)
    t = (xx / w * 0.6 + yy / h * 0.4)[..., None]
    img = np.array(a, float) * (1 - t) + np.array(b, float) * t
    img[int(h * .15):int(h * .45), int(w * .55):int(w * .9)] *= 0.45
    return Image.fromarray(img.clip(0, 255).astype("uint8"))


def card(recipe: dict, ctx: dict) -> Image.Image:
    img, warn = render.render(recipe, ramp(1280, 720, (30, 70, 140), (200, 150, 70)), ctx)
    WARN.extend(warn)
    return img.convert("RGB")


def poster(kind: str) -> Image.Image:
    art = os.path.join(os.environ["DATA_DIR"], f"art-{kind}.png")
    ramp(1000, 1500, (120, 40, 60), (20, 60, 110)).save(art)
    sub = {"kind": kind, "title": "Test Show Name", "season": 3 if kind == "season" else None, "series": False, "label": "Test Show Name"}
    d = posters.default_design(sub)
    d["art"] = {"path": art, "source": "upload"}
    d["logo"].update(style="text", font="Montserrat-ExtraBold", text="TEST SHOW|NAME", size=190)
    d["label"].update(font="Montserrat-SemiBold")
    d["shadow"]["on"] = True
    return posters.draw(d, WARN)[0].convert("RGB")


CASES = {  # name -> function that draws it
    "card-one-line": lambda: card(free_recipe(), render.context("Test Show", 3, 5, "A Short Title")),
    "card-two-lines": lambda: card(free_recipe(), render.context("Test Show", 12, 24, "A Much Longer Title That Has To Wrap Onto A Second Line")),
    "card-special": lambda: card(free_recipe(), {**render.context("Test Show", 0, 2, "Behind The Scenes"), "special": True}),
    "poster-show": lambda: poster("show"),
    "poster-season": lambda: poster("season"),
}


def shrink(img: Image.Image) -> Image.Image:
    return img.resize((img.width // SHRINK, img.height // SHRINK), Image.BOX)


def measure(a: Image.Image, b: Image.Image) -> tuple[float, float]:
    d = np.abs(np.asarray(a, np.int16) - np.asarray(b, np.int16))
    return float(d.mean()), float((d.max(axis=2) > BAD_LEVEL).mean())


def side_by_side(ref: Image.Image, got: Image.Image) -> Image.Image:
    d = np.abs(np.asarray(ref, np.int16) - np.asarray(got, np.int16))
    diff = Image.fromarray((255 - np.minimum(d * 4, 255)).astype("uint8"))  # white = same, darker = more different (x4)
    out = Image.new("RGB", (ref.width * 3, ref.height))
    for i, im in enumerate((ref, got, diff)):
        out.paste(im.convert("RGB"), (ref.width * i, 0))
    return out


def main() -> int:
    layout = "raqm" if render.LAYOUT == render.ImageFont.Layout.RAQM else "basic"
    print(f"Pillow {PIL.__version__}, FreeType {features.version('freetype2')}, text layout {layout}")
    if UPDATE:
        os.makedirs(REFS, exist_ok=True)
    fails = []
    for name, make in CASES.items():
        path = os.path.join(REFS, name + ".png")
        del WARN[:]
        got = shrink(make())
        if WARN:
            fails.append(name)
            print(f"FAIL {name}: the drawing code warned: {'; '.join(map(str, WARN))}")
            continue
        if UPDATE:
            got.save(path, optimize=True)
            print("wrote", os.path.relpath(path, HERE), os.path.getsize(path) // 1024, "KB")
            continue
        if not os.path.exists(path):
            fails.append(name)
            print(f"FAIL {name}: no reference picture at {path} (the build must copy scripts/render_refs/ next to this script; "
                  "to make them on purpose: python3 scripts/test_render_refs.py --update)")
            continue
        with Image.open(path) as r:
            ref = r.convert("RGB")
        if ref.size != got.size:
            fails.append(name)
            print(f"FAIL {name}: drawn at {got.width * SHRINK}x{got.height * SHRINK}, the reference is {ref.width * SHRINK}x{ref.height * SHRINK}")
            continue
        mean, bad = measure(ref, got)
        ok = mean <= MEAN_MAX and bad <= BAD_MAX
        print(("ok   " if ok else "FAIL ") + f"{name}: mean difference {mean:.3f} (limit {MEAN_MAX}), "
              f"{bad * 100:.3f}% of pixels clearly different (limit {BAD_MAX * 100:.2f}%)")
        if not ok:
            fails.append(name)
            if DIFFS:
                os.makedirs(DIFFS, exist_ok=True)
                out = os.path.join(DIFFS, name + "-diff.png")
                side_by_side(ref, got).save(out)
                print(f"     reference | drawn | difference saved to {out}")
    if UPDATE:
        print("References rewritten: look at them before committing.")
        return 0
    if fails:
        print(f"\n{len(fails)} of {len(CASES)} pictures differ from their reference: {', '.join(fails)}\n"
              "If the drawing was changed on purpose: python3 scripts/test_render_refs.py --update, look at the new pictures, commit them.\n"
              "If nothing in the drawing changed and only this machine or image fails (a different Pillow, FreeType or text layout can move letters\n"
              "a little), run with --diffs <folder> and look at the drawn picture before touching the limits.\n"
              f"This run: Pillow {PIL.__version__}, FreeType {features.version('freetype2')}, text layout {layout}.")
        return 1
    print(f"all {len(CASES)} pictures match their references")
    return 0


if __name__ == "__main__":
    sys.exit(main())
