"""Saving a poster ticks its part of the poster set, never unticks, and a missing show list doesn't break saving."""
import os, sys, tempfile
os.environ["DATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app import posters as P  # noqa: E402

P.set_parts = lambda sk, seasons=None: ["show", "s1", "s2", "s0"] if sk.startswith("tv-") else ["poster"]
P.tick_saved("tv-5-s2"); P.tick_saved("tv-5"); P.tick_saved("tv-5-s2")
assert P._marks()["tv-5"] == ["s2", "show"], P._marks()
P.tick_saved("tv-5-s9")  # not a part of the set: ignored
assert P._marks()["tv-5"] == ["s2", "show"]
P.tick_saved("movie-7"); assert P._marks()["movie-7"] == ["poster"]
P.tick_saved("tpl-YWJj")  # a template: nothing
assert "tpl-YWJj" not in P._marks()
print("poster set ticks ok")
