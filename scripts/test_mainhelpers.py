"""Test: the small rules in main.py that decide names, numbers and what counts as "due" (roman numerals, season letters,
file-name parsing, double-episode titles, episode counting, network rules, the aired-not-downloaded list).
Each expectation is taken from the function's own docstring or comment. Temporary folders; Sonarr is replaced by a stand-in.
Run: python3 scripts/test_mainhelpers.py  (from the repo root, or from anywhere with PYTHONPATH=/srv inside the image)"""
import json
import os
import sys
import tempfile
import time

root = tempfile.mkdtemp()
os.environ.update(DATA_DIR=os.path.join(root, "data"), TV_DIR=os.path.join(root, "tv"))
os.makedirs(os.environ["TV_DIR"])
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from app import main as M  # noqa: E402
from app import showroutes as SH  # noqa: E402
from app import settings  # noqa: E402
from app import settingsroutes as SR  # noqa: E402
from fastapi import HTTPException  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


# --- numbers ---------------------------------------------------------------------------------------------------------
check("roman 1994", M.roman(1994), "MCMXCIV")
check("roman 4 / 9 / 14 / 40", [M.roman(n) for n in (4, 9, 14, 40)], ["IV", "IX", "XIV", "XL"])
check("roman 0 stays a digit", M.roman(0), "0")
check("season letters: 1 is A, 26 is Z", (M.season_letter(1), M.season_letter(24), M.season_letter(26)), ("A", "X", "Z"))
check("season letters: past 26 stays a number", (M.season_letter(27), M.season_letter(0)), ("27", "0"))
check("fmt_num padded", M.fmt_num(5, "padded"), "05")
check("fmt_num roman", M.fmt_num(12, "roman"), "XII")
check("fmt_num words", (M.fmt_num(3, "words"), M.fmt_num(20, "words")), ("three", "twenty"))
check("fmt_num words past the list", M.fmt_num(21, "words"), "21")
check("fmt_num default", M.fmt_num(7, "plain"), "7")
check("plural_", (M.plural_(1, "card"), M.plural_(0, "card"), M.plural_(3, "card")), ("1 card", "0 cards", "3 cards"))

# --- names -----------------------------------------------------------------------------------------------------------
check("winsafe swaps the characters Windows refuses", M.winsafe('A:B/C\\D*E?F"G<H>I|J'), "A_B_C_D_E_F_G_H_I_J")
check("winsafe never returns nothing", (M.winsafe(""), M.winsafe("  ")), ("untitled", "untitled"))
check("name_prefix: the show part, normalised", M.name_prefix("Cosmos (2014) - S01E01 - Standing Up.mkv"), "cosmos2014")
check("name_prefix: no SxxEyy gives nothing", M.name_prefix("poster.jpg"), "")


def ep(name):
    m = M.EP_RANGE.search(name)
    return m and tuple(g and int(g) for g in m.groups())


check("EP_RANGE single", ep("S01E02"), (1, 2, None))
check("EP_RANGE S08E07-08", ep("S08E07-08"), (8, 7, 8))
check("EP_RANGE S38E06-E07", ep("S38E06-E07"), (38, 6, 7))
check("EP_RANGE S01E01E02", ep("S01E01E02"), (1, 1, 2))
check("EP_RANGE: a title that starts with a number isn't an episode range", ep("S03E06 - 99 Ships"), (3, 6, None))
check("join_titles: different parts", M.join_titles(["A", "B"]), "A + B")
check("join_titles: parts of one name", M.join_titles(["All Good Things... (1)", "All Good Things... (2)"]), "All Good Things...")
check("join_titles: 'Part 1' / 'Part 2'", M.join_titles(["Finale (Part 1)", "Finale (Part 2)"]), "Finale")
check("join_titles: the same title twice", M.join_titles(["A", "A"]), "A")
check("join_titles: one title", M.join_titles(["Solo"]), "Solo")
check("_under: the folder itself and what is inside it", (SR._under("/data", "/data"), SR._under("/data/x", "/data")), (True, True))
check("_under: a folder that only starts with the same letters isn't inside", SR._under("/database", "/data"), False)
check("secrets_equal", (M.secrets_equal("abc", "abc"), M.secrets_equal("abc", "abd"), M.secrets_equal(None, "")), (True, False, True))


M.series = lambda sid: {"title": "My Show", "path": "/tv/My Show"}
files = {1: {"relativePath": "Season 1/My Show - S01E01 - One.mkv"}}
check("placeholder_stem: named like the show's other files, colon becomes a dash",
      M.placeholder_stem(1, 30, [7], "Season 4 Remix: One Degree", files), "My Show - S30E07 - Season 4 Remix- One Degree")
check("placeholder_stem: other characters Windows refuses are dropped",
      M.placeholder_stem(1, 1, [2], 'Who? What* "Now"', files), "My Show - S01E02 - Who What Now")
check("placeholder_stem: double episode", M.placeholder_stem(1, 1, [2, 3], "Two", {}), "My Show - S01E02-E03 - Two")
check("placeholder_stem: no title", M.placeholder_stem(1, 1, [2], "", {}), "My Show - S01E02")
check("placeholder_stem: trailing dot dropped", M.placeholder_stem(1, 1, [2], "Wait...", {}), "My Show - S01E02 - Wait")

# --- counting episodes in a folder -----------------------------------------------------------------------------------
cards = os.path.join(root, "cards")
os.makedirs(cards)
for n in ("Show - S01E01 - A.jpg", "Show - S01E02-E03 - B.jpg", "Other (2014) - S01E05 - C.jpg", "Show - S01E09 - not a picture.txt"):
    open(os.path.join(cards, n), "w").close()
check("count_eps: every picture, double episodes in full", M.count_eps(cards), {1, 2, 3, 5})
check("count_eps: only this show's files with prefixes", M.count_eps(cards, {M.name_prefix("Show - S01E01")}), {1, 2, 3})
check("count_eps: a folder that isn't there", M.count_eps(os.path.join(root, "nothing")), set())
old = time.time() - 1000
os.utime(os.path.join(cards, "Show - S01E01 - A.jpg"), (old, old))
check("count_eps: since leaves out cards made before a reset", M.count_eps(cards, since=time.time() - 500), {2, 3, 5})

# --- network rules ---------------------------------------------------------------------------------------------------
M.write_json(M.dpath("networks.json"), [{"match": "HBO", "sources": ["hbo", "tmdb"], "links": []},
                                        {"match": "*", "sources": ["tmdb"], "links": [{"label": "X", "url": "u"}]}])
r = SH.network_rule("HBO Max")
check("network_rule: matches part of the name", r["sources"], ["hbo", "tmdb"])
check("network_rule: case does not matter", SH.network_rule("hbo")["match"], "HBO")
check("network_rule: TMDB link is always added last", r["links"], [SH.TMDB_LINK])
check("network_rule: '*' catches the rest", (SH.network_rule("BBC One")["sources"], SH.network_rule("")["sources"]), (["tmdb"], ["tmdb"]))
M.write_json(M.dpath("networks.json"), [{"match": "HBO", "sources": ["hbo"], "links": []}])
check("network_rule: no rule fits", SH.network_rule("BBC One"), {"match": "default", "sources": ["z", "tmdb", "tvmaze", "frame"], "links": [SH.TMDB_LINK]})
check("network_rule: an empty network name fits no named rule", SH.network_rule("")["match"], "default")
M.write_json(M.dpath("networks.json"), [{"match": "", "sources": ["x"], "links": []}])
check("network_rule: a rule with an empty match never fits", SH.network_rule("Anything")["match"], "default")

# --- _dash_variant: a leading hyphen marks a half-finished show's folder ------------------------------------------------
settings.COVERS = os.path.join(root, "backup")
os.makedirs(os.path.join(settings.COVERS, "Lost"))
os.makedirs(os.path.join(settings.COVERS, "-Quantum Leap"))
check("_dash_variant: the hyphened name isn't there", M._dash_variant("Lost"), None)
check("_dash_variant: hyphen removed", M._dash_variant("-Lost"), "Lost")
check("_dash_variant: hyphen added to a plain name", M._dash_variant("Quantum Leap"), "-Quantum Leap")
check("_dash_variant: other one isn't there", M._dash_variant("Nothing"), None)

# --- aired_not_downloaded --------------------------------------------------------------------------------------------
now = time.time()


def iso(delta):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now + delta))


calls = []
CAL = [
    {"seriesId": 5, "seasonNumber": 2, "episodeNumber": 1, "airDateUtc": iso(-3600), "title": "Aired", "hasFile": False},
    {"seriesId": 5, "seasonNumber": 2, "episodeNumber": 2, "airDateUtc": iso(-3600), "title": "", "hasFile": False},
    {"seriesId": 5, "seasonNumber": 2, "episodeNumber": 3, "airDateUtc": iso(-7200), "title": "TBA", "hasFile": False},
    {"seriesId": 5, "seasonNumber": 2, "episodeNumber": 4, "airDateUtc": iso(-3600), "title": "Has file", "hasFile": True},
    {"seriesId": 5, "seasonNumber": 2, "episodeNumber": 5, "airDateUtc": iso(+7200), "title": "Not yet", "hasFile": False},
    {"seriesId": 5, "seasonNumber": 0, "episodeNumber": 1, "airDateUtc": iso(-3600), "title": "Special", "hasFile": False},
    {"seriesId": 5, "seasonNumber": 2, "episodeNumber": 6, "airDateUtc": iso(-3600), "title": "Already due", "hasFile": False},
    {"seriesId": 5, "seasonNumber": 2, "episodeNumber": 7, "airDateUtc": iso(-3600), "title": "Card saved", "hasFile": False},
    {"seriesId": 5, "seasonNumber": 2, "episodeNumber": 8, "airDateUtc": iso(-3600), "title": "Marked done", "hasFile": False},
    {"seriesId": 5, "seasonNumber": 2, "episodeNumber": 10, "airDateUtc": iso(-3600), "title": "Inside a saved double", "hasFile": False},
    {"seriesId": 5, "seasonNumber": 2, "episodeNumber": 12, "airDateUtc": "", "title": "No date", "hasFile": False},
    {"seriesId": 9, "seasonNumber": 2, "episodeNumber": 1, "airDateUtc": iso(-3600), "title": "Other show", "hasFile": False},
]


def fake_sonarr(path, **kw):
    calls.append((path, kw))
    return CAL


M.sonarr = fake_sonarr
M.show_cfg = lambda sid: {"episodes": {"S02E07": {"saved_at": 1}, "S02E08": {"skip": True}, "S02E09-E11": {"saved_at": 1}}}
due = [{"season": 2, "episodes": [6]}]
got = M.aired_not_downloaded(5, due)
check("aired_not_downloaded: only what aired, has no file, isn't due, isn't handled, isn't a special",
      [d["code"] for d in got], ["S02E03", "S02E01", "S02E02"])
check("aired_not_downloaded: oldest air time first", [d["air"] for d in got] == sorted(d["air"] for d in got), True)
by = {d["code"]: d for d in got}
check("aired_not_downloaded: TBA and empty titles wait", (by["S02E01"]["tba"], by["S02E02"]["tba"], by["S02E03"]["tba"]), (False, True, True))
check("aired_not_downloaded: asks the calendar once", [c[0] for c in calls], ["/calendar"])


def down(path, **kw):
    raise HTTPException(502, "Sonarr is down")


M.sonarr = down
check("aired_not_downloaded: Sonarr down gives nothing, not an error", M.aired_not_downloaded(5, []), [])

print("main helpers:", "all passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
