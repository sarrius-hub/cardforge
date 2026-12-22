"""Unit tests for app/naming.py (no server, no Sonarr): python3 scripts/test_naming.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app import naming  # noqa: E402

V = {"Title": "Mission: Impossible", "Year": 1966, "TMDBID": 1, "SeasonNumber": "09", "EpisodeNumber": "03",
     "EpisodeFileName": "Show - S09E03 - A: Title"}
fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


def r(t, kind="titlecard", v=V):
    return naming.render(t, v, kind)


# AURA's own cases
check("colon stripped", r("{{Title}}", "poster"), ("Mission Impossible", False, True))
check("slash in a value stripped", r("{{Title}}", "poster", dict(V, Title="AC/DC Live"))[0], "ACDC Live")
check("episode file name kept as is", r("{{EpisodeFileName}}-thumb")[0], "Show - S09E03 - A: Title-thumb")
check("two digits", r("S{{SeasonNumber}}E{{EpisodeNumber}}")[0], "S09E03")
# empty or invalid -> the standard name is used (custom False, empty name)
check("empty", r(""), ("", False, False))
check("unknown token", r("{{Foo}}", "poster"), ("", False, False))
check("dotdot", r("../../etc/passwd", "poster"), ("", False, False))
check("dotdot inside", r("a/../b", "poster"), ("", False, False))
check("token not allowed for kind", r("{{SeasonNumber}}", "poster"), ("", False, False))
check("title card needs the episode", r("{{Title}}-thumb")[2], False)
check("title card with both numbers", r("{{Title}} {{SeasonNumber}}x{{EpisodeNumber}}")[0], "Mission Impossible 09x03")
check("unmatched braces", naming.problem("{{Title", "poster") != "", True)
check("illegal character in the template itself", naming.problem("a:b", "poster") != "", True)
# sub-folders and the top-of-folder rule
check("sub-folder", r("Posters/{{Title}}", "poster")[:2], ("Posters/Mission Impossible", False))
check("leading slash", r("/{{Title}}", "poster")[:2], ("Mission Impossible", True))
check("backslash is a slash", r("Posters\\{{Title}}", "poster")[0], "Posters/Mission Impossible")
# a missing year is empty and its brackets are tidied away
nov = dict(V, Year="")
check("no year", r("{{Title}} ({{Year}})", "folder_backup", nov)[0], "Mission Impossible")
check("year", r("{{Title}} ({{Year}})", "folder_backup")[0], "Mission Impossible (1966)")
check("year 0", r("{{Title}} ({{Year}})", "folder_backup", dict(V, Year=0))[0], "Mission Impossible")
check("trailing dot trimmed", r("{{Title}}.", "poster", dict(V, Title="Mr"))[0], "Mr")
check("folder names are one folder", naming.problem("{{Title}}/x", "folder_backup") != "", True)
check("folder name with year", r("{{Title}} ({{Year}})", "folder_mediux")[0], "Mission Impossible (1966)")
# where the file goes
t, c = "/tmp/t", "/tmp/c"
check("beside media", naming.place_file("tv", t + "/Show", t, "poster", False, ".jpg"), "/tmp/t/Show/poster.jpg")
check("top of backup", naming.place_file("backup", c + "/Show/Posters", c, "poster", True, ".jpg"), "/tmp/c/poster.jpg")
check("top ignored in TV", naming.place_file("tv", t + "/Show", t, "poster", True, ".jpg"), "/tmp/t/Show/poster.jpg")
check("top but no root", naming.place_file("backup", c + "/Show", "", "poster", True, ".jpg"), "/tmp/c/Show/poster.jpg")
check("sub-folder", naming.place_file("mediux", c + "/Show", c, "a/b", False, ".jpg"), "/tmp/c/Show/a/b.jpg")
check("can't escape", naming.place_file("mediux", c + "/Show", c, "../../x", False, ".jpg").startswith(c + "/Show"), True)
print("naming tests:", "FAILED " + ", ".join(fails) if fails else "all passed")
sys.exit(1 if fails else 0)
