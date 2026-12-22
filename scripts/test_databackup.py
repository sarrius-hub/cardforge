"""Backup before an update (app/databackup.py): a copy of shows/ and recipes/ when the version changes, the newest few kept,
nothing else touched or removed, and never an error: python3 scripts/test_databackup.py. Temporary folders only; no server."""
import itertools
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app import databackup  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", str(got)[:300], "\n   want", str(want)[:300])


def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def tree(root):
    return {os.path.relpath(os.path.join(r, f), root): open(os.path.join(r, f), encoding="utf-8").read() for r, _, fs in os.walk(root) for f in fs}


def fresh():
    d = tempfile.mkdtemp()
    put(d + "/shows/1.json", '{"a": 1}')
    put(d + "/shows/2.json", '{"b": 2}')
    put(d + "/recipes/Default.json", '{"c": 3}')
    put(d + "/stills/pic.png", "not touched")
    put(d + "/push/secret.json", "never copied")
    return d


clock = itertools.count(1)  # each backup gets a later time, even within one second
stamps = []  # what each name was made from: it must be UTC (a time.struct_time from gmtime), whatever the time zone


def fake_strftime(fmt, t=None):
    stamps.append(t)
    return "20260101-%06d" % next(clock)


databackup.time.strftime = fake_strftime
lines = []
databackup.print = lambda *a, **k: lines.append(" ".join(str(x) for x in a))

# a local run makes none
d = fresh()
check("version dev: nothing", (databackup.run(d, "dev"), os.path.exists(d + "/backups")), (None, False))
check("no version: nothing", databackup.run(d, ""), None)
check("an odd version name is refused", databackup.run(d, "../x"), None)

# the first run with a real version copies shows and recipes, and only those
before = tree(d)
name = databackup.run(d, "abc1234")
check("a backup is made", bool(name) and name.startswith("before-abc1234-"), True)
b = tree(d + "/backups/" + name)
check("it holds shows and recipes exactly, and its marker", b, {"shows/1.json": '{"a": 1}', "shows/2.json": '{"b": 2}', "recipes/Default.json": '{"c": 3}', ".cardforge-backup": "abc1234"})
check("the name is made from UTC", [t is not None and t.tm_isdst == 0 for t in stamps], [True])
check("the data itself is unchanged", {k: v for k, v in tree(d).items() if not k.startswith("backups")}, before)
check("one plain line in the log", lines, [f"CardForge: backup before update: copied shows and recipes to backups/{name}"])
check("the same version again: nothing more", (databackup.run(d, "abc1234"), len(os.listdir(d + "/backups"))), (None, 2))  # the folder and .version
put(d + "/shows/1.json", '{"a": "changed"}')
name2 = databackup.run(d, "def5678")
check("a new version: a second backup, with the data as it then was", tree(d + "/backups/" + name2)["shows/1.json"], '{"a": "changed"}')
check("the first backup is as it was", tree(d + "/backups/" + name)["shows/1.json"], '{"a": 1}')

# only the newest 5 are kept; other things in backups/ are left alone
put(d + "/backups/notes.txt", "mine")
put(d + "/backups/some folder/file.txt", "mine too")
put(d + "/backups/before-old-notmatching/file.txt", "not made by this")
put(d + "/backups/before-lookalike-20200101-000000/file.txt", "has the right name but no marker: not ours")
put(d + "/backups/.making-before-crashed-20200101-000000/shows/1.json", "left by a crash")
put(d + "/backups/.making-other/file.txt", "not a name of ours")
for v in ("v3", "v4", "v5", "v6", "v7", "v8"):
    databackup.run(d, v)
own = sorted((x for x in os.listdir(d + "/backups") if databackup.OURS.match(x) and os.path.isfile(d + "/backups/" + x + "/.cardforge-backup")), key=lambda x: x[-15:])
check("the newest five are kept", [x.split("-")[1] for x in own], ["v4", "v5", "v6", "v7", "v8"])
check("nothing else in backups was removed", {k: v for k, v in tree(d + "/backups").items() if not k.startswith("before-v") and not k.startswith("before-abc") and not k.startswith("before-def") and k != ".version"},
      {"notes.txt": "mine", "some folder/file.txt": "mine too", "before-old-notmatching/file.txt": "not made by this",
       "before-lookalike-20200101-000000/file.txt": "has the right name but no marker: not ours", ".making-other/file.txt": "not a name of ours"})
check("a crashed half-made copy is removed", os.path.exists(d + "/backups/.making-before-crashed-20200101-000000"), False)
check("the data folder's own files are all still there", {k: v for k, v in tree(d).items() if not k.startswith("backups")},
      {"shows/1.json": '{"a": "changed"}', "shows/2.json": '{"b": 2}', "recipes/Default.json": '{"c": 3}', "stills/pic.png": "not touched", "push/secret.json": "never copied"})
check("the secrets folder is never copied", [k for k in tree(d + "/backups") if "secret" in k or k.startswith("push")], [])

# a new data folder (nothing to copy): the version is noted and no folder made
e = tempfile.mkdtemp()
check("nothing to copy: no backup, no error", (databackup.run(e, "abc1234"), os.listdir(e + "/backups")), (None, [".version"]))

# trouble never raises, and leaves the data alone
f = fresh()
put(f + "/backups", "this is a file where the folder should go")
lines.clear()
check("a problem is a plain line, not an error", (databackup.run(f, "abc1234"), len(lines), lines[0].startswith("CardForge: backup before update: skipped (")), (None, 1, True))
check("and the data is untouched", sorted(tree(f)), sorted(["shows/1.json", "shows/2.json", "recipes/Default.json", "stills/pic.png", "push/secret.json", "backups"]))
g = fresh()
check("a missing data folder doesn't raise", databackup.run(g + "/nowhere", "abc1234"), None)

# the small font titles file comes along when it exists, and only that
k = fresh()
put(k + "/fonts_titles.json", '{"A.ttf": "A"}')
put(k + "/fonts_first.json", '{"A.ttf": "The Simpsons"}')
name = databackup.run(k, "abc1234")
check("font titles and first-template notes are copied", sorted(x for x in tree(k + "/backups/" + name) if "/" not in x), sorted([".cardforge-backup", "fonts_titles.json", "fonts_first.json"]))
check("the first-template copy is exact", tree(k + "/backups/" + name)["fonts_first.json"], '{"A.ttf": "The Simpsons"}')
check("and its original is untouched", open(k + "/fonts_first.json", encoding="utf-8").read(), '{"A.ttf": "The Simpsons"}')
check("and the original is untouched", open(k + "/fonts_titles.json", encoding="utf-8").read(), '{"A.ttf": "A"}')

# poster designs (posters/*.json) and poster templates (postertemplates/) come along; nothing else of posters/, never push/ or stills/
m = fresh()
put(m + "/posters/tv-1-s1.json", '{"design": {"template": "Mine"}}')
put(m + "/posters/tv-1-s2.json", '{"design": {}}')
put(m + "/posters/art.png", "a picture, not a design")
put(m + "/postertemplates/Mine.json", '{"name": "Mine"}')
put(m + "/postertemplates/Mine/overlay.png", "overlay picture")
put(m + "/posters-complete.json", '{"k": ["poster"]}')
lines.clear()
name = databackup.run(m, "abc1234")
got = tree(m + "/backups/" + name)
check("poster designs are copied, and only the .json ones", sorted(x for x in got if x.startswith("posters/")), ["posters/tv-1-s1.json", "posters/tv-1-s2.json"])
check("poster templates are copied with their pictures", sorted(x for x in got if x.startswith("postertemplates/")), ["postertemplates/Mine.json", "postertemplates/Mine/overlay.png"])
check("the poster complete marks come along, exactly", got.get("posters-complete.json"), '{"k": ["poster"]}')
check("still no push/ and no stills/", [x for x in got if x.startswith(("push", "stills"))], [])
check("the log line names what was copied", lines, [f"CardForge: backup before update: copied shows, recipes, postertemplates and posters to backups/{name}"])
check("the originals are untouched", tree(m + "/posters")["art.png"], "a picture, not a design")

# in the background: start() answers at once, the copy finishes by itself, and two runs never overlap
import threading  # noqa: E402
import time  # noqa: E402
n = fresh()
real_copytree = databackup.shutil.copytree
gate, inside, active, most = threading.Event(), threading.Event(), [0], [0]


def slow_copytree(*a, **k):
    active[0] += 1
    most[0] = max(most[0], active[0])
    inside.set()
    gate.wait(5)
    try:
        return real_copytree(*a, **k)
    finally:
        active[0] -= 1


databackup.shutil.copytree = slow_copytree
t0 = time.time()
t1 = databackup.start(n, "abc1234")
inside.wait(5)
t2 = databackup.start(n, "abc1234")  # the same version asked for again while the first is copying
check("start returns at once, while the copy is still going", (time.time() - t0 < 1.0, t1.is_alive(), os.path.exists(n + "/backups/.version")), (True, True, False))
gate.set()
t1.join(10)
t2.join(10)
databackup.shutil.copytree = real_copytree
made = [x for x in os.listdir(n + "/backups") if databackup.OURS.match(x)]
check("the same version is backed up once, never two at a time", (len(made), most[0]), (1, 1))
check("and then it is noted", open(n + "/backups/.version").read(), "abc1234")
# trouble inside the thread is a log line, not an error
o = fresh()
put(o + "/backups", "a file where the folder should go")
lines.clear()
t3 = databackup.start(o, "abc1234")
t3.join(10)
check("trouble in the background is one plain line", (len(lines), lines[0].startswith("CardForge: backup before update: skipped (")), (1, True))

# a save at the same moment: a .part file is left out, and a file that vanishes while the copy runs is skipped (the rest is still backed up)
v = fresh()
put(v + "/shows/9.json.part", "half written")
put(v + "/shows/gone.json", "{}")
put(v + "/posters/p.json.part", "half")
real_copy2 = databackup.shutil.copy2
def vanishing(src, dst, **k):
    if src.endswith("gone.json"):
        os.remove(src)  # replaced by the app between listing and copying
    return real_copy2(src, dst, **k)
databackup.shutil.copy2 = vanishing
try:
    nm = databackup.run(v, "abc1234")
finally:
    databackup.shutil.copy2 = real_copy2
check("a save during the copy doesn't stop the backup", bool(nm), True)
got = tree(v + "/backups/" + nm) if nm else {}
check("the .part files are left out, the vanished one skipped, the rest copied", (sorted(got), "shows/1.json" in got and "shows/2.json" in got and "recipes/Default.json" in got), (sorted(k for k in got if not (k.endswith(".part") or "gone" in k)), True))
check("no .part and no vanished file in the copy", [k for k in got if k.endswith(".part") or "gone" in k], [])

if fails:
    print(len(fails), "FAILED")
    sys.exit(1)
print("backup before update: all passed")
