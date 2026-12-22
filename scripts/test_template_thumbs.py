"""Tests for the Templates list's pictures and "used by" counts (app/main.py, app/postertemplates.py):
python3 scripts/test_template_thumbs.py   (PYTHONPATH=. if needed). Temporary data folders; no Sonarr or NAS."""
import json
import os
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
from app import postertemplates as PT  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


c = TestClient(M.app, headers={"X-CardForge": "1"})
IMM = "public, max-age=31536000, immutable"
RD = M.recipe_dir()
base = json.load(open(os.path.join(RD, "Default.json")))


def put_recipe(name, r):
    with open(os.path.join(RD, M.safe(name) + ".json"), "w") as f:
        json.dump(r, f)


def keys():
    return c.get("/api/templates/thumbkeys").json()


def files(kind):
    d = M.imgcache("tplthumbs", kind, "x")
    return sorted(os.listdir(os.path.dirname(d)))


# ---- card template keys
put_recipe("Plain", base)
k1 = keys()["cards"]["Plain"]
check("key is steady", keys()["cards"]["Plain"], k1)
put_recipe("Plain", {**base, "width": 1281})
k2 = keys()["cards"]["Plain"]
check("key changes with the recipe", k1 != k2, True)
Image.new("RGB", (8, 8)).save(os.path.join(tmp, "assets", "ov.png"))
put_recipe("Pic", {**base, "overlays": [{"image": "ov.png"}]})
k3 = keys()["cards"]["Pic"]
future = time.time() + 100
os.utime(os.path.join(tmp, "assets", "ov.png"), (future, future))
check("key changes with a picture", keys()["cards"]["Pic"] != k3, True)
before = keys()["cards"]["Plain"]
open(os.path.join(tmp, "fonts", "New.ttf"), "wb").write(b"x")
check("key changes with a font", keys()["cards"]["Plain"] != before, True)

# ---- immutable only when ?v matches; stale files removed
key = keys()["cards"]["Default"]
r = c.get(f"/api/recipes/Default/thumb.jpg?v={key}")
check("card thumb 200", r.status_code, 200)
check("card thumb is a small JPEG", (r.headers["content-type"], Image.open(__import__("io").BytesIO(r.content)).width), ("image/jpeg", 640))
check("immutable when v matches", r.headers["cache-control"], IMM)
check("no-cache when v is old", c.get("/api/recipes/Default/thumb.jpg?v=old").headers["cache-control"], "no-cache")
check("no-cache without v", c.get("/api/recipes/Default/thumb.jpg").headers["cache-control"], "no-cache")
put_recipe("Default", {**base, "width": 1282})
key2 = keys()["cards"]["Default"]
c.get(f"/api/recipes/Default/thumb.jpg?v={key2}")
mine = [f for f in files("cards") if f.endswith(f"-{key}.jpg") or f.endswith(f"-{key2}.jpg")]
check("old picture removed, new kept", [f.split("-")[1] for f in mine], [key2 + ".jpg"])
check("old v is no longer immutable", c.get(f"/api/recipes/Default/thumb.jpg?v={key}").headers["cache-control"], "no-cache")

# ---- a template saved through the API (Adjust -> Save template, the poster editor's Save) gets a new key, so its picture is asked for again
put_recipe("Saved", base)
ks0 = keys()["cards"]["Saved"]
c.get(f"/api/recipes/Saved/thumb.jpg?v={ks0}")
saved = json.load(open(os.path.join(RD, "Saved.json")))
saved["title"]["size"] = saved["title"]["size"] + 5
check("saving a card template answers 200", c.put("/api/recipes/Saved", json=saved).status_code, 200)
ks1 = keys()["cards"]["Saved"]
check("saving a card template changes its picture key", ks1 != ks0, True)
r = c.get(f"/api/recipes/Saved/thumb.jpg?v={ks1}")
check("the new key serves a new picture, kept for good", (r.status_code, r.headers["cache-control"]), (200, IMM))
check("the old key no longer counts as current", c.get(f"/api/recipes/Saved/thumb.jpg?v={ks0}").headers["cache-control"], "no-cache")
check("saved with no change keeps the key", (c.put("/api/recipes/Saved", json=saved).status_code, keys()["cards"]["Saved"]), (200, ks1))

# ---- 404s, not 500s
check("missing card template", c.get("/api/recipes/Nope/thumb.jpg").status_code, 404)
check("unsafe card name", c.get("/api/recipes/..%2F..%2Fetc/thumb.jpg").status_code, 404)
open(os.path.join(RD, "Broken.json"), "w").write("{not json")
r = c.get("/api/recipes/Broken/thumb.jpg")
check("broken card JSON is 404", (r.status_code, r.headers["cache-control"]), (404, "no-store"))
check("broken card not in keys", "Broken" in keys()["cards"], False)
check("null byte in a card name is 404", c.get("/api/recipes/a%00b/thumb.jpg").status_code, 404)
put_recipe("Odd", {"width": "wide"})
r = c.get("/api/recipes/Odd/thumb.jpg")
check("card that can't be drawn is 404", (r.status_code, r.headers["cache-control"]), (404, "no-store"))

# ---- poster templates
tdir = PT.tdir()


def put_tpl(name, t):
    with open(os.path.join(tdir, name + ".json"), "w") as f:
        json.dump(t, f)


put_tpl("Poster A", {"name": "Poster A", "title": None, "label": None, "overlays": [], "logos": []})
pk = keys()["posters"]["Poster A"]
check("the sample picture exists once keys are asked for (so the key doesn't change on first draw)", os.path.isfile(os.path.join(os.environ["DATA_DIR"], "template-sample.jpg")), True)
r = c.get(f"/api/poster-templates/Poster%20A/thumb.jpg?v={pk}")
check("poster thumb 200 and immutable", (r.status_code, r.headers.get("cache-control")), (200, IMM))
check("poster thumb is 200 wide", Image.open(__import__("io").BytesIO(r.content)).size, (200, 300))
check("poster no-cache when v differs", c.get("/api/poster-templates/Poster%20A/thumb.jpg?v=x").headers["cache-control"], "no-cache")
os.makedirs(os.path.join(tdir, "Poster A"), exist_ok=True)
open(os.path.join(tdir, "Poster A", "sub.txt"), "w").write("a")
pk2 = keys()["posters"]["Poster A"]
check("poster key changes with a file in its folder", pk2 != pk, True)
os.makedirs(os.path.join(tdir, "Poster A", "deep"), exist_ok=True)
open(os.path.join(tdir, "Poster A", "deep", "p.png"), "w").write("a")
check("poster key changes with a file in a sub-folder", keys()["posters"]["Poster A"] != pk2, True)
put_tpl("Poster A", {"name": "Poster A", "title": None, "label": None, "overlays": [], "logos": [], "extra": 1})
pk3 = keys()["posters"]["Poster A"]
c.get(f"/api/poster-templates/Poster%20A/thumb.jpg?v={pk3}")
check("poster stale files removed", len([f for f in files("posters") if f.endswith(f"-{pk3}.jpg") or f.endswith(f"-{pk}.jpg")]), 1)
# the poster editor's Save (PUT /api/poster/tpl-...) writes the template, so its key changes too
import base64  # noqa: E402
tk = "tpl-" + base64.urlsafe_b64encode(b"Poster A").decode().rstrip("=")
pg = c.get("/api/poster/" + tk).json()
pg["design"]["title_color"] = "#ff0000"
pg["design"]["extra_note"] = "changed"
r = c.put("/api/poster/" + tk, json={"design": pg["design"], "title": "Poster A"})
check("saving a poster template answers 200", r.status_code, 200)
pk4 = keys()["posters"]["Poster A"]
check("saving a poster template changes its picture key", pk4 != pk3, True)
check("missing poster template", c.get("/api/poster-templates/Nope/thumb.jpg").status_code, 404)
check("blank poster template name", c.get("/api/poster-templates/%20/thumb.jpg").status_code, 404)
check("null byte in a poster name is 404", c.get("/api/poster-templates/a%00b/thumb.jpg").status_code, 404)
check("unsafe poster name", c.get("/api/poster-templates/..%2F..%2Fx/thumb.jpg").status_code, 404)
open(os.path.join(tdir, "Bad.json"), "w").write("{nope")
check("broken poster JSON is 404", c.get("/api/poster-templates/Bad/thumb.jpg").status_code, 404)
put_tpl("Odd", {"name": "Odd", "logos": [{"name": "a"}], "overlays": []})
r = c.get("/api/poster-templates/Odd/thumb.jpg")
check("poster that can't be drawn is 404 no-store", (r.status_code, r.headers["cache-control"]), (404, "no-store"))
check("broken poster JSON not in the listing of keys", "Bad" in keys()["posters"], False)

# ---- usage
sd = os.path.join(os.environ["DATA_DIR"], "shows")
os.makedirs(sd, exist_ok=True)


def show(sid, cfg):
    with open(os.path.join(sd, f"{sid}.json"), "w") as f:
        f.write(cfg if isinstance(cfg, str) else json.dumps(cfg))


put_recipe("Star Trek: Picard", base)  # saved as a look-alike name
safe_picard = M.safe("Star Trek: Picard")
show(1, {"recipe": "Plain", "episodes": {}})
show(2, {"recipe": "Plain", "episodes": {"S01E01": {"recipe": "Pic"}, "S01E02": {"recipe": "Pic"}}})  # Pic once for this show
show(3, {"episodes": {}})  # empty = Default
show(4, {"recipe": "Odd", "templates": ["Pic", "Plain"], "episodes": {}})  # the offer list isn't counted
show(5, {"recipe": "Star Trek: Picard", "episodes": {}})  # the show's name is the unsafe spelling
show(6, "{broken")  # skipped
show(7, {"recipe": None, "episodes": {"S02E01": None, "S02E02": {"recipe": "Plain"}}})
u = c.get("/api/templates/usage").json()
check("usage: show template (1, 2) and an episode override (7)", u["cards"]["Plain"], 3)
check("usage: a show counts once for its episodes' template, offer list not counted", u["cards"]["Pic"], 1)
check("usage: empty template means Default", u["cards"]["Default"], 2)  # shows 3 and 7
check("usage: show 4 counts for Odd only", u["cards"]["Odd"], 1)
check("usage: names match through safe()", u["cards"][safe_picard], 1)
check("usage: unused is 0", u["cards"]["Broken"], 0)
check("usage: asked again with nothing changed, the same answer", c.get("/api/templates/usage").json(), u)
show(8, {"recipe": "Plain", "episodes": {}})  # a changed show file is seen at once, not after the kept answer
check("usage: a new show file is counted", c.get("/api/templates/usage").json()["cards"]["Plain"], 4)
os.remove(os.path.join(sd, "8.json"))
check("usage: a removed show file is not counted", c.get("/api/templates/usage").json()["cards"]["Plain"], 3)
# posters
pd = os.path.join(os.environ["DATA_DIR"], "posters")
os.makedirs(pd, exist_ok=True)
for i, d in enumerate([{"template": "Poster A"}, {"template": "Poster A"}, {"template": "Poster/A"}, {"template": None}, {}]):
    json.dump({"design": d}, open(os.path.join(pd, f"p{i}.json"), "w"))
open(os.path.join(pd, "bad.json"), "w").write("{nope")
json.dump(["not a dict"], open(os.path.join(pd, "list.json"), "w"))
r = c.get("/api/templates/usage")
check("usage answers 200 with bad files around", r.status_code, 200)
up = r.json()["posters"]
check("poster usage counts design.template through safe_name()", up["Poster A"], 3)  # "Poster/A" -> "Poster A"
check("poster usage: unused is 0", up["Odd"], 0)

# ---- the answer never depends on the file still being there (another request may delete it)
real_store = D.thumb_store


def store_then_lose(kind, name, key, data):
    real_store(kind, name, key, data)
    os.remove(D.thumb_file(kind, name, key))  # as if another request's clean-up got it first


D.thumb_store = store_then_lose
put_recipe("Race", base)
kr = keys()["cards"]["Race"]
r = c.get(f"/api/recipes/Race/thumb.jpg?v={kr}")
check("card answer is the bytes, even if the file was removed", (r.status_code, r.headers["cache-control"], Image.open(__import__("io").BytesIO(r.content)).width), (200, IMM, 640))
r = c.get(f"/api/poster-templates/Poster%20A/thumb.jpg?v={pk3}")
check("poster answer is the bytes, even if the file was removed", (r.status_code, len(r.content) > 0), (200, True))
D.thumb_store = real_store

# ---- an older picture of another key is only removed when it is not newer
D.thumb_store("cards", "Keep", "k1", b"1")
D.thumb_store("cards", "Keep", "k2", b"2")
check("older sibling removed", sorted(f.split("-")[1] for f in files("cards") if f.startswith(D.thumb_file("cards", "Keep", "x").split("/")[-1].split("-")[0])), ["k2.jpg"])
D.thumb_store("cards", "Keep", "k3", b"3")
os.utime(D.thumb_file("cards", "Keep", "k3"), (1, 1))  # an older file written last
D.thumb_store("cards", "Keep", "k4", b"4")
check("newest kept", os.path.exists(D.thumb_file("cards", "Keep", "k4")), True)

# ---- rename and delete drop the old name's pictures
put_recipe("Gone", base)
kg = keys()["cards"]["Gone"]
c.get(f"/api/recipes/Gone/thumb.jpg?v={kg}")
check("picture made for Gone", os.path.exists(D.thumb_file("cards", "Gone", kg)), True)
show(21, {"recipe": "Gone", "episodes": {"S01E01": None, "S01E02": {"recipe": "Gone"}, "S01E03": {"recipe": "Plain"}}})  # a null episode
check("rename ok with a null episode in a show", c.post("/api/recipes/Gone/rename", json={"name": "Gone2"}).status_code, 200)
d21 = json.load(open(os.path.join(sd, "21.json")))
check("rename retargets the valid episodes and keeps the null one", (d21["recipe"], d21["episodes"]["S01E02"]["recipe"], d21["episodes"]["S01E03"]["recipe"], d21["episodes"]["S01E01"]), ("Gone2", "Gone2", "Plain", None))
check("renamed template's old picture removed", os.path.exists(D.thumb_file("cards", "Gone", kg)), False)
kg2 = keys()["cards"]["Gone2"]
c.get(f"/api/recipes/Gone2/thumb.jpg?v={kg2}")
check("picture made for Gone2", os.path.exists(D.thumb_file("cards", "Gone2", kg2)), True)
check("usage and saved-cards survive a null episode", (c.get("/api/templates/usage").status_code, c.get("/api/recipes/Gone2/saved-cards").status_code), (200, 200))
check("delete ok with a null episode in a show", c.delete("/api/recipes/Gone2").status_code, 200)
d21 = json.load(open(os.path.join(sd, "21.json")))
check("delete lets go of the template, null kept", ("recipe" in d21, "recipe" in d21["episodes"]["S01E02"], d21["episodes"]["S01E01"]), (False, False, None))
check("deleted template's picture removed", os.path.exists(D.thumb_file("cards", "Gone2", kg2)), False)
put_tpl("Pgone", {"name": "Pgone", "title": None, "label": None, "overlays": [], "logos": []})
kp = keys()["posters"]["Pgone"]
c.get(f"/api/poster-templates/Pgone/thumb.jpg?v={kp}")
check("picture made for Pgone", os.path.exists(D.thumb_file("posters", "Pgone", kp)), True)
check("poster rename ok", c.post("/api/poster-templates/Pgone/rename", json={"name": "Pgone2"}).status_code, 200)
check("renamed poster template's old picture removed", os.path.exists(D.thumb_file("posters", "Pgone", kp)), False)
kp2 = keys()["posters"]["Pgone2"]
c.get(f"/api/poster-templates/Pgone2/thumb.jpg?v={kp2}")
check("poster delete ok", c.delete("/api/poster-templates/Pgone2").status_code, 200)
check("deleted poster template's picture removed", os.path.exists(D.thumb_file("posters", "Pgone2", kp2)), False)

# ---- Update posters and the count use the same rule (safe_name on both sides)
check("posters using: same as the count", len(PT._posters_using("Poster A")), up["Poster A"])

print("FAILED:" if fails else "all passed", *fails)
sys.exit(1 if fails else 0)
