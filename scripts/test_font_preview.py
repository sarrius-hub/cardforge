"""Tests for Design -> Fonts' preview pictures (app/main.py: /api/fonts/preview.png and the keys in /api/fonts):
python3 scripts/test_font_preview.py   (PYTHONPATH=. if needed). Temporary data folders; no Sonarr or NAS."""
import io
import os
import shutil
import sys
import tempfile
import time

tmp = tempfile.mkdtemp()
os.environ["DATA_DIR"] = os.path.join(tmp, "data")
os.environ["FONTS_DIR"] = os.path.join(tmp, "fonts")
os.environ["ASSETS_DIR"] = os.path.join(tmp, "assets")
for d in ("data", "fonts", "assets"):
    os.makedirs(os.path.join(tmp, d), exist_ok=True)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

from app import main as M  # noqa: E402
from app import designroutes as D  # noqa: E402
from app import settings as _settings; _settings.save({"SETUP_DONE": "1"})  # an installed app, not one in first-run setup  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


c = TestClient(M.app, headers={"X-CardForge": "1"})
IMM = "public, max-age=31536000, immutable"
FD = os.environ["FONTS_DIR"]
SRC = "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"
if not os.path.exists(SRC):
    SRC = os.path.join(M.render.FONT_DIRS[1], "Montserrat-Regular.ttf")
EXT = os.path.splitext(SRC)[1]
shutil.copy(SRC, os.path.join(FD, "Mine" + EXT))
FILE = "Mine" + EXT


def keys():
    return c.get("/api/fonts").json()["preview"]


k1 = keys()[FILE]
check("every font file has a key (uploaded and built-in)", set(keys()) >= {FILE, "Montserrat-Regular.ttf"}, True)
check("key is steady", keys()[FILE], k1)
r = c.get(f"/api/fonts/preview.png?font={FILE}&v={k1}")
check("preview 200, PNG, immutable when v matches", (r.status_code, r.headers["content-type"], r.headers["cache-control"]), (200, "image/png", IMM))
im = Image.open(io.BytesIO(r.content))
check("preview is 640 x 72 with see-through background", (im.size, im.mode, im.getpixel((630, 2))[3]), ((640, 72), "RGBA", 0))
check("the text is drawn (white pixels)", any(p[3] > 200 for p in im.getdata()), True)
check("no-cache when v is old", c.get(f"/api/fonts/preview.png?font={FILE}&v=old").headers["cache-control"], "no-cache")
check("no-cache without v", c.get(f"/api/fonts/preview.png?font={FILE}").headers["cache-control"], "no-cache")
check("the same name without the extension reaches the same font", c.get(f"/api/fonts/preview.png?font=Mine&v={k1}").status_code, 200)

# the key follows the file (size and modified time)
future = time.time() + 500
os.utime(os.path.join(FD, FILE), (future, future))
k2 = keys()[FILE]
check("key changes with the file's modified time", k2 != k1, True)
shutil.copy("/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf" if os.path.exists("/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf") else SRC, os.path.join(FD, FILE))
k3 = keys()[FILE]
check("key changes when the font is replaced", k3 != k2, True)
c.get(f"/api/fonts/preview.png?font={FILE}&v={k3}")
folder = os.path.dirname(D.font_preview_file(os.path.join(FD, FILE), k3))
check("an older picture of the same font is removed", len([f for f in os.listdir(folder) if f.endswith(".png")]), 1)
check("old key is no longer immutable", c.get(f"/api/fonts/preview.png?font={FILE}&v={k1}").headers["cache-control"], "no-cache")

# 404, never kept, never an error page
def nostore(label, url):
    r = c.get(url)
    check(label, (r.status_code, r.headers.get("cache-control")), (404, "no-store"))


nostore("missing font", "/api/fonts/preview.png?font=Nope.ttf")
nostore("blank font", "/api/fonts/preview.png?font=")
nostore("no font given", "/api/fonts/preview.png")
nostore("null byte in the name", "/api/fonts/preview.png?font=a%00b.ttf")
nostore("path outside the fonts folders", "/api/fonts/preview.png?font=../../../etc/passwd")
nostore("absolute path outside the fonts folders", "/api/fonts/preview.png?font=/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf")
open(os.path.join(tmp, "outside.ttf"), "wb").write(b"not a font")
nostore("a font file outside the folders", f"/api/fonts/preview.png?font={os.path.join(tmp, 'outside.ttf')}")
open(os.path.join(FD, "Broken.ttf"), "wb").write(b"this is not a font")
nostore("an unreadable font file", "/api/fonts/preview.png?font=Broken.ttf")
check("an unreadable font still has a key listed (its picture just 404s)", "Broken.ttf" in keys(), True)

# a font with no Latin letters draws nothing: the same as an unreadable font
NOLATIN = None
for cand in ("/usr/share/fonts/truetype/noto/NotoSansSymbols2-Regular.ttf", "/usr/share/fonts/truetype/noto/NotoSansMath-Regular.ttf",
             "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"):
    if os.path.exists(cand):
        NOLATIN = cand
        break
if NOLATIN is None:  # make one: a copy of a font with its letters taken out
    from fontTools.subset import Options, Subsetter
    from fontTools.ttLib import TTFont
    tt = TTFont(SRC)
    sub = Subsetter(Options())
    sub.populate(unicodes=[0x2603])
    sub.subset(tt)
    NOLATIN = os.path.join(tmp, "NoLatin.ttf")
    tt.save(NOLATIN)
shutil.copy(NOLATIN, os.path.join(FD, "NoLatin" + os.path.splitext(NOLATIN)[1]))
nostore("a font that draws nothing", "/api/fonts/preview.png?font=NoLatin" + os.path.splitext(NOLATIN)[1])

# deleting or renaming a font removes its pictures
def pics_of(file):
    p = D.font_preview_file(os.path.join(FD, file), "x")
    pre = os.path.basename(p).split("-")[0] + "-"
    return [f for f in os.listdir(os.path.dirname(p)) if f.startswith(pre)]


k = keys()[FILE]
c.get(f"/api/fonts/preview.png?font={FILE}&v={k}")
check("a picture is kept for the font", len(pics_of(FILE)), 1)
r = c.post(f"/api/fonts/{FILE}/rename", json={"name": "Renamed"})
check("rename works", r.status_code, 200)
check("renaming removes the old name's pictures", pics_of(FILE), [])
k = keys()["Renamed" + EXT]
c.get(f"/api/fonts/preview.png?font=Renamed{EXT}&v={k}")
check("the new name has its own picture", len(pics_of("Renamed" + EXT)), 1)
check("delete works", c.delete(f"/api/fonts/Renamed{EXT}").status_code, 200)
check("deleting removes its pictures", pics_of("Renamed" + EXT), [])

# ---- the words: the name of the first template that used the font
def put_tpl(name, font, age):
    """A card template that uses `font`, its file `age` seconds old (a bigger number is older)."""
    p = os.path.join(M.recipe_dir(), M.safe(name) + ".json")
    if name == "Default":  # the editor's PUT refuses Default (checked below); the test writes the file as an update would
        M.write_json(p, {"title": {"font": font}, "texts": []})
    else:
        r = c.put(f"/api/recipes/{name}", json={"title": {"font": font}, "texts": []})
        assert r.status_code == 200, r.text
    t = time.time() - age
    os.utime(p, (t, t))
    return p


def fonts_info():
    return c.get("/api/fonts").json()


def first():
    fonts_info()
    return M._fonts_first()


def pic(file):
    k = fonts_info()["preview"][file]
    r = c.get(f"/api/fonts/preview.png?font={file}&v={k}")
    return r, k


def ink(r):
    im = Image.open(io.BytesIO(r.content)).convert("RGBA")
    return im.getchannel("A").getbbox(), im


for n in "ABCDEFGHI":
    shutil.copy(SRC, os.path.join(FD, f"Fnt{n}{EXT}"))
fa, fb, fc, fd, fe, ff, fg, fh, fi = (f"Fnt{n}{EXT}" for n in "ABCDEFGHI")
check("no template uses it: no entry, and the sample words are drawn", (first().get(fa), D.font_preview_text({}, os.path.join(FD, fa))), (None, "Sample Episode Title"))
r0, k0 = pic(fa)
check("the sample picture is the one drawn with the sample words", r0.content, D.draw_font_preview(os.path.join(FD, fa), "Sample Episode Title"))

put_tpl("The Simpsons", fa, 3000)
put_tpl("Taskmaster", fa, 1000)
check("the oldest template file that uses the font is first", first().get(fa), "The Simpsons")
r1, k1a = pic(fa)
check("its picture is drawn with that name", r1.content, D.draw_font_preview(os.path.join(FD, fa), "The Simpsons"))
check("and differs from the sample picture", r1.content != r0.content, True)
check("the key changed with the words", k1a != k0, True)
check("the old picture of that font is cleaned up", len(pics_of(fa)), 1)
check("a stale key is not immutable", c.get(f"/api/fonts/preview.png?font={fa}&v={k0}").headers["cache-control"], "no-cache")
check("asking again with nothing changed gives the same key", pic(fa)[1], k1a)

put_tpl("Zed Newer", fa, 10)
put_tpl("Alpha Newest", fa, 1)
put_tpl("The Simpsons", fa, 0)  # saved again: now the NEWEST file of all
check("The Simpsons really is the newest file now", max(("The Simpsons", "Zed Newer", "Alpha Newest"), key=lambda n: os.stat(os.path.join(M.recipe_dir(), n + ".json")).st_mtime_ns), "The Simpsons")
check("a later template or a save of it doesn't change it", first().get(fa), "The Simpsons")
check("and the key is steady", pic(fa)[1], k1a)

# the oldest user wins at the first look; a tie goes by name; Default never counts
put_tpl("Taskmaster", fb, 2000)
put_tpl("Show Z", fb, 500)
put_tpl("Default", fb, 99999)
check("a font the Default template uses has no show, even when other templates use it", first().get(fb), None)
check("the editor's save of Default is refused", (c.put("/api/recipes/Default", json={"title": {"font": fb}, "texts": []}).status_code,), (409,))
put_tpl("Default", fd, 99999)  # Default stops using fb again, so the rest of this test sees the first-template rules as before
check("and fb is tied to its oldest user again", first().get(fb), "Taskmaster")
tie = time.time() - 700
for nm in ("Beta Show", "Alpha Show"):
    p = os.path.join(M.recipe_dir(), nm + ".json")
    c.put(f"/api/recipes/{nm}", json={"title": {"font": fc}, "texts": []})
    os.utime(p, ns=(int(tie * 1e9), int(tie * 1e9)))
check("same age: by name", first().get(fc), "Alpha Show")
put_tpl("Default", fd, 99999)
check("only Default uses it: no entry and the sample words", (first().get(fd), D.font_preview_text(M._fonts_first(), os.path.join(FD, fd))), (None, "Sample Episode Title"))
check("the sample picture is still drawn for it", pic(fd)[0].status_code, 200)

# a renamed template is followed (a rename writes a new file, so it would otherwise look newest)
r = c.post("/api/recipes/Taskmaster/rename", json={"name": "Taskmaster NZ"})
check("template rename works", r.status_code, 200)
check("the font follows the renamed template", first().get(fb), "Taskmaster NZ")
rb, kb = pic(fb)
check("its picture is drawn with the new name", rb.content, D.draw_font_preview(os.path.join(FD, fb), "Taskmaster NZ"))

# a deleted template: the oldest remaining user takes over. fa's users now: Zed Newer (10 s old) and Alpha Newest (1 s old)
# (Taskmaster was saved again with fb, Taskmaster NZ doesn't use fa)
check("template delete works", c.delete("/api/recipes/The%20Simpsons").status_code, 200)
check("deleted -> the oldest remaining user", first().get(fa), "Zed Newer")
ra, ka = pic(fa)
check("its picture is drawn with that name", ra.content, D.draw_font_preview(os.path.join(FD, fa), "Zed Newer"))
check("the key followed the words", ka != k1a, True)
# the choice is sticky: the template stops using the font (a temporary switch) and still keeps it
check("template switches to another font", c.put("/api/recipes/Zed%20Newer", json={"title": {"font": fb}, "texts": []}).status_code, 200)
check("(it no longer names fa)", "Zed Newer" in fonts_info()["used"][fa], False)
check("but the entry stays with the same template", first().get(fa), "Zed Newer")
check("and it is switched back: still the same", (c.put("/api/recipes/Zed%20Newer", json={"title": {"font": fa}, "texts": []}).status_code, first().get(fa)), (200, "Zed Newer"))
c.put("/api/recipes/Zed%20Newer", json={"title": {"font": fb}, "texts": []})
check("deleted while not using the font -> re-seeds to the right next one", (c.delete("/api/recipes/Zed%20Newer").status_code, first().get(fa)), (200, "Alpha Newest"))

# a typed title doesn't change the words
c.post(f"/api/fonts/{fe}/rename", json={"title": "My Pretty Name"})
put_tpl("Typed Title Show", fe, 100)
put_tpl("Later Show", fe, 10)
check("a title he typed is only the row's name; two templates use the font", (first().get(fe), fonts_info()["names"][fe], len(fonts_info()["used"][fe])), ("Typed Title Show", "My Pretty Name", 2))
check("the picture uses the template name, not the typed title", pic(fe)[0].content, D.draw_font_preview(os.path.join(FD, fe), "Typed Title Show"))

# long names are cut with an ellipsis, never mid-letter and never past the picture
LONG = "The Extraordinarily Long Winded Documentary About Everything Under The Sun And Then Some More Words"
put_tpl(LONG, ff, 100)
rl, kl = pic(ff)
check("a long name still draws", rl.status_code, 200)
box, im = ink(rl)
check("its ink stays inside the picture, with the padding", (box[0] >= 11, box[2] <= 640 - 11), (True, True))
full = D.draw_font_preview(os.path.join(FD, ff), "Short")
check("a long name draws something different from a short one", rl.content != full, True)
# the cut words are the longest start of the name that fits at the smallest size, plus an ellipsis
from PIL import ImageFont  # noqa: E402
small = ImageFont.truetype(os.path.join(FD, ff), 14, layout_engine=M.render.LAYOUT)


def wide(t):
    b = small.getbbox(t)
    return b[2] - b[0]


check("the whole name is too wide even at the smallest size", wide(LONG) > 640 - 24, True)
fit = [n for n in range(1, len(LONG) + 1) if wide(LONG[:n].rstrip() + "\u2026") <= 640 - 24]
n = max(fit)
check("drawn as the longest start that fits + an ellipsis", rl.content, D.draw_font_preview(os.path.join(FD, ff), LONG[:n].rstrip() + "\u2026"))
check("and it is a real cut (shorter than the name)", n < len(LONG), True)
check("a name that fits is not cut", D.draw_font_preview(os.path.join(FD, ff), "Taskmaster") != D.draw_font_preview(os.path.join(FD, ff), "Taskmaster\u2026"), True)

# a font with no Latin letters still gives the 404 (nothing drawn)
put_tpl("Symbols Show", "NoLatin" + os.path.splitext(NOLATIN)[1], 100)
nostore("a font that draws nothing with a show's name", "/api/fonts/preview.png?font=NoLatin" + os.path.splitext(NOLATIN)[1])

# names are stored with look-alike characters (safe()); the real ones are drawn, and a font lacking a glyph gets the sample words
check("a template named with a colon is stored with the look-alike", c.put("/api/recipes/Star Trek: Picard", json={"title": {"font": fh}, "texts": []}).status_code, 200)
check("(stored as U+2236)", first().get(fh), "Star Trek\u2236 Picard")
check("the text drawn has the real colon", D.font_preview_text(M._fonts_first(), os.path.join(FD, fh)), "Star Trek: Picard")
check("the picture is drawn with the real colon", pic(fh)[0].content, D.draw_font_preview(os.path.join(FD, fh), "Star Trek: Picard"))
check("(and the key hashes that text)", fonts_info()["preview"][fh], D.font_preview_key(os.path.join(FD, fh), "Star Trek: Picard"))
check("the font pickers get the show name with the real colon (/api/fonts show)", fonts_info()["show"].get(fh), "Star Trek: Picard")
check("every look-alike turns back", "".join(D._UNLOOKALIKE.get(ord(ch), ch) for ch in M.safe(':?*"<>|/\\')), ':?*"<>|/\\')
from fontTools.subset import Options, Subsetter  # noqa: E402
from fontTools.ttLib import TTFont  # noqa: E402
tt = TTFont(SRC)
sub = Subsetter(Options())
sub.populate(unicodes=list(range(0x41, 0x5b)) + list(range(0x61, 0x7b)) + [0x20])  # letters and space, no colon
sub.subset(tt)
tt.save(os.path.join(FD, "LettersOnly.ttf"))
put_tpl("Star Trek: Picard", "LettersOnly.ttf", 100)
check("a font without the colon draws the sample words", D.font_preview_text(M._fonts_first(), os.path.join(FD, "LettersOnly.ttf")), "Sample Episode Title")
check("(and the picture is drawn, not boxes)", pic("LettersOnly.ttf")[0].content, D.draw_font_preview(os.path.join(FD, "LettersOnly.ttf"), "Sample Episode Title"))
put_tpl("Plain Letters", "LettersOnly.ttf", 100)
check("(the entry stays with the template)", first().get("LettersOnly.ttf"), "Star Trek\u2236 Picard")
c.delete("/api/recipes/Star Trek: Picard")
check("a name the font can draw uses the name", D.font_preview_text(first(), os.path.join(FD, "LettersOnly.ttf")), "Plain Letters")

# Default is matched exactly, as for rename and delete elsewhere: "default" is an ordinary template
put_tpl("default", fi, 100)
check("a template called default (lower case) counts", first().get(fi), "default")
c.delete("/api/recipes/default")

# a disk that can't be written doesn't break the list
real_path = M._first_path
M._first_path = lambda: os.path.join(tmp, "no-such-folder", "fonts_first.json")
try:
    got = D._first_sync({fi: ["Some Show"]})
finally:
    M._first_path = real_path
check("an unwritable first-template file: the answer still comes from memory", got, {fi: "Some Show"})
check("(and no .part is left)", [f for f in os.listdir(os.path.dirname(real_path())) if f.endswith(".part")], [])
put_tpl("Poke", fi, 100)
os.chmod(os.path.dirname(real_path()), 0o500)
try:
    rr = c.get("/api/fonts")
    if os.geteuid() != 0:
        check("a read-only data folder: /api/fonts still answers", rr.status_code, 200)
finally:
    os.chmod(os.path.dirname(real_path()), 0o755)

# a font renamed while /api/fonts is being read keeps its entry
import threading  # noqa: E402
put_tpl("Race Show", fg, 100)
first()
real_rename = os.rename
seen = []


def slow_rename(a, b, *args, **kw):
    if a.endswith(fg):
        th = threading.Thread(target=lambda: seen.append(c.get("/api/fonts").status_code))
        th.start()
        time.sleep(0.4)
        slow_rename.th = th
    return real_rename(a, b, *args, **kw)


os.rename = slow_rename
try:
    r = c.post(f"/api/fonts/{fg}/rename", json={"name": "FntRaced"})
finally:
    os.rename = real_rename
slow_rename.th.join(10)
check("rename with a /api/fonts read in between works", (r.status_code, seen), (200, [200]))
check("the entry is under the new name", (M._fonts_first().get(fg), M._fonts_first().get("FntRaced" + EXT)), (None, "Race Show"))
c.delete(f"/api/fonts/FntRaced{EXT}")
shutil.copy(SRC, os.path.join(FD, fg))
put_tpl("Move Me", fg, 100)

# deleting or renaming the font moves or forgets its entry
shutil.copy(SRC, os.path.join(FD, fg))
put_tpl("Move Me", fg, 100)
check("seeded", first().get(fg), "Move Me")
r = c.post(f"/api/fonts/{fg}/rename", json={"name": "FntMoved"})
check("font rename works", r.status_code, 200)
f2 = "FntMoved" + EXT
check("the entry moved with the font file", (M._fonts_first().get(fg), M._fonts_first().get(f2)), (None, "Move Me"))
check("(and still after the list is read again)", first().get(f2), "Move Me")
check("font delete works", c.delete(f"/api/fonts/{f2}").status_code, 200)
check("the entry is forgotten", (f2 in M._fonts_first(), f2 in first()), (False, False))
check("deleting the font leaves the templates alone", os.path.exists(os.path.join(M.recipe_dir(), "Move Me.json")), True)


print("FAILED:" if fails else "all passed", *fails)
sys.exit(1 if fails else 0)
