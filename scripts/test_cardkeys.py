"""Test: with_keys looks up what a season's cards share once, and every card_key / design_key is exactly what it was:
python3 scripts/test_cardkeys.py
The reference functions below are the per-episode versions as they were before. Uses temporary folders; no server or NAS."""
import json
import os
import sys
import tempfile

root = tempfile.mkdtemp()
os.environ.update(DATA_DIR=os.path.join(root, "data"), TV_DIR=os.path.join(root, "tv"))
os.makedirs(os.environ["TV_DIR"])
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import main as M  # noqa: E402
from app import showroutes as SH  # noqa: E402
from app import render  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


def old_inputs(sid, ep, cfg):
    name = ep.get("recipe") or cfg.get("recipe") or "Default"
    rp = os.path.join(M.recipe_dir(), M.safe(name) + ".json")
    sp = (ep.get("still") or {}).get("path", "")
    main = [name, os.path.getmtime(rp) if os.path.exists(rp) else 0, sp,
            os.path.getmtime(sp) if sp and os.path.exists(sp) else 0,
            json.dumps(ep.get("crop") or {}, sort_keys=True), ep.get("title"), ep.get("episode_label"), ep.get("season_label"),
            ep["season"], ep["episodes"], M.series(sid)["title"]]
    flags = [bool(cfg.get("no_titles")), False, False, bool(ep.get("no_text"))]
    if ep.get("side"):
        flags.append("side:" + ep["side"])
    if ep.get("gradient"):
        flags.append("gradient:" + ep["gradient"])
    if cfg.get("three_lines"):
        flags.append("lines:3")
    if cfg.get("season_letters"):
        flags.append("letters")
    if M.use_series(sid, cfg, fetch=True):
        flags.append("series")
    return main, flags


def old_card_key(sid, ep, cfg):
    main, flags = old_inputs(sid, ep, cfg)
    fonts = [os.path.getmtime(d) for d in render.FONT_DIRS if os.path.isdir(d)]
    return M._hash(["r20", *main, fonts, *flags])


def old_design_key(sid, ep, cfg):
    main, flags = old_inputs(sid, ep, cfg)
    return M._hash([*main, *flags])


def old_with_keys(sid, eps):
    cfg = M.show_cfg(sid)
    for e in eps:
        e["card_key"] = old_card_key(sid, e, cfg) if e.get("still") else ""
        e["changed"] = bool(e.get("done") and e.get("still") and e.get("saved_key") and e["saved_key"] != old_design_key(sid, e, cfg))
        if e.get("done") and e.get("still") and e.get("saved_name") and not e.get("placeholder") and e["saved_name"] != M.card_id(e):
            e["changed"] = True
    return eps


M.series = lambda sid: {"title": "Show"}
os.makedirs(M.recipe_dir(), exist_ok=True)
for n in ("Default", "Alt", "Other"):
    with open(os.path.join(M.recipe_dir(), n + ".json"), "w") as f:
        json.dump({"width": 1280, "height": 720}, f)
os.utime(os.path.join(M.recipe_dir(), "Alt.json"), (1_700_000_000, 1_700_000_123))
M.save_show_cfg(1, {"episodes": {}, "recipe": "Other", "three_lines": True, "season_letters": True})


def season():
    eps = []
    for i in range(1, 25):
        p = os.path.join(root, f"still{i}.jpg")
        if i % 5:
            open(p, "wb").write(b"x" * i)
        eps.append({"code": f"S01E{i:02d}", "season": 1, "episodes": [i], "title": f"T{i}", "recipe": ("Alt" if i % 3 == 0 else None),
                    "crop": {"x": i / 10} if i % 4 == 0 else {}, "episode_label": None, "season_label": None,
                    "no_text": i % 7 == 0, "side": "left" if i % 6 == 0 else None,
                    "still": {"path": p} if i % 8 else None, "done": "x" if i % 2 else None,
                    "saved_key": "stale" if i % 3 == 0 else None, "saved_name": None, "placeholder": True})
    return eps


cfg = M.show_cfg(1)
ref = season()
for e in ref[:12]:  # saved with the keys of the day: not Changed
    if e.get("still") and e["done"]:
        e["saved_key"] = old_design_key(1, e, cfg)
new = json.loads(json.dumps(ref))

# count the file-system calls each way
calls = {"n": 0}
wrapped = []


def count(mod, name):
    f = getattr(mod, name)

    def w(*a, **k):
        calls["n"] += 1
        return f(*a, **k)
    setattr(mod, name, w)
    wrapped.append((mod, name, f))


for n in ("exists", "isdir", "getmtime", "isfile", "getsize"):
    count(os.path, n)
count(os, "stat")
SH.card_file_state = lambda *a, **k: "unknown"  # not part of the keys
old = old_with_keys(1, ref)
n_old = calls["n"]
calls["n"] = 0
got = SH.with_keys(1, new)
n_new = calls["n"]
for mod, name, f in wrapped:
    setattr(mod, name, f)

check("card_key and changed identical for every episode", [(e["card_key"], e["changed"]) for e in got], [(e["card_key"], e["changed"]) for e in old])
check("some keys exist and some are Changed", (sum(bool(e["card_key"]) for e in got) > 15, any(e["changed"] for e in got), not all(e["changed"] for e in got)),
      (True, True, True))
check("different templates give different keys", len({e["card_key"] for e in got}) > 10, True)
for e in got[:6]:
    if e["still"]:
        check(f"card_key {e['code']} alone", SH.card_key(1, e, cfg), old_card_key(1, e, cfg))
        check(f"design_key {e['code']} alone", M.design_key(1, e, cfg), old_design_key(1, e, cfg))
check("fewer file-system calls", n_new < n_old, True)

# Miniseries: its own key flag (only when on), different from Season and from Series, and never from TMDB
e1 = next(e for e in got if e["still"])
ks = {}
for word in (False, True, "mini"):
    c = dict(cfg, series_word=word)
    ks[word] = SH.card_key(1, e1, c)
    check(f"series_word {word!r}: design_key follows card_key's inputs", M._card_inputs(1, e1, c)[1][-1:], [{False: "letters", True: "series", "mini": "miniseries"}[word]] if word else ["letters"])
check("Season keeps today's key", ks[False], old_card_key(1, e1, dict(cfg, series_word=False)))
check("Series keeps today's key", ks[True], old_card_key(1, e1, dict(cfg, series_word=True)))
check("Miniseries differs from Season and Series", len(set(ks.values())), 3)
print(f"file-system calls for 24 episodes: before {n_old}, after {n_new}")

if fails:
    print(len(fails), "failed")
    sys.exit(1)
print("card keys: all passed")
