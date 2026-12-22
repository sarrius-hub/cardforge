"""Backup copies of templates: a folder in the Template folder of each show that uses it; none when no show does; a failure never
breaks the save. Run: python3 scripts/test_templatebackup.py"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app import templatestore as ts  # noqa: E402

tmp = tempfile.mkdtemp()
tpl, a, b = os.path.join(tmp, "tpl"), os.path.join(tmp, "A", "Template"), os.path.join(tmp, "B", "Template")
os.makedirs(tpl)
shows = {"v": [a, b]}


def build(z, name, fonts=False):
    z.writestr(name + ".json", open(ts.path(K, name)).read())
    if name == "One":
        z.writestr("One.psd", "copy")


flat = {"v": set()}
K = ts.Kind("template", lambda: tpl, lambda n: n, lambda n: os.path.join(tmp, n + ".psd"), build_zip=build, backup_dirs=lambda n: shows["v"],
            backup_flat_dirs=lambda n: flat["v"])
ts._BACKUP_DELAY = 0.05
ts.write(K, "One", {"name": "One"})
ts.write(K, "One", {"name": "One", "x": 1})  # a burst becomes one copy
import time  # noqa: E402
time.sleep(0.6)
for d in (a, b):
    assert json.load(open(os.path.join(d, "One", "One.json")))["x"] == 1, d
    assert os.listdir(d) == ["One"] and sorted(os.listdir(os.path.join(d, "One"))) == ["One.json", "One.psd"], d  # no .part left
open(os.path.join(a, "One.psd"), "w").write("mine")  # his own PSD in a flat Template folder is never replaced
flat["v"] = {a}  # show A's own template: its files go straight into Template, no folder named after it; B keeps its folder
ts.write(K, "One", {"name": "One", "x": 2})
time.sleep(0.6)
assert json.load(open(os.path.join(a, "One.json")))["x"] == 2
assert sorted(f for f in os.listdir(a) if os.path.isfile(os.path.join(a, f))) == ["One.json", "One.psd"]  # no .part left
assert open(os.path.join(a, "One.psd")).read() == "mine" and open(os.path.join(b, "One", "One.psd")).read() == "copy"
assert json.load(open(os.path.join(b, "One", "One.json")))["x"] == 2
flat["v"] = set()
shows["v"] = []  # no show uses it: nothing written
ts.write(K, "Two", {"name": "Two"})
time.sleep(0.4)
assert not os.path.exists(os.path.join(a, "Two"))
ts.delete(K, "One")  # deleting a template never removes its Backup copy
assert os.path.exists(os.path.join(a, "One", "One.json"))
shows["v"] = [a]
K2 = ts.Kind("template", lambda: tpl, lambda n: n, lambda n: "", build_zip=lambda z, n, f=False: 1 / 0, backup_dirs=lambda n: [a])
ts.write(K2, "Three", {"name": "Three"})  # a failing build leaves the template and no stray file
time.sleep(0.4)
assert ts.exists(K2, "Three") and not [f for f in os.listdir(a) if "Three" in f]
print("template backup tests: all passed")
