"""Test: episodes with no video file yet still get images and cards: python3 scripts/test_nofile.py
Uses temporary folders and a made-up Sonarr answer; no server, Sonarr or NAS."""
import os
import sys
import tempfile

root = tempfile.mkdtemp()
tv, bk, mx = (os.path.join(root, n) for n in ("tv", "backup", "mediux"))
for d in (tv, bk, mx):
    os.makedirs(d)
os.environ.update(DATA_DIR=os.path.join(root, "data"), TV_DIR=tv, BACKUP_DIR=bk, MEDIUX_DIR=mx)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PIL import Image  # noqa: E402

from app import main as M  # noqa: E402
from app import showroutes as SH  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


os.makedirs(os.path.join(tv, "Show", "Season 01"))
video = os.path.join(tv, "Show", "Season 01", "Show - S01E01 - One.mkv")
open(video, "wb").close()
pic = os.path.join(root, "pic.jpg")
Image.new("RGB", (64, 36), "red").save(pic)

# S01E01 has a video; S01E02 is listed (aired, no file); S01E03 hasn't aired and has no file; S02 has no files at all
EPS = [{"seasonNumber": 1, "episodeNumber": 1, "title": "One", "airDate": "2020-01-01", "episodeFileId": 11},
       {"seasonNumber": 1, "episodeNumber": 2, "title": "Two", "airDate": "2020-01-08"},
       {"seasonNumber": 1, "episodeNumber": 3, "title": "Three", "airDate": "2999-01-01"},
       {"seasonNumber": 2, "episodeNumber": 1, "title": "Next Year", "airDate": "2999-06-01"}]
FILES = [{"id": 11, "relativePath": "Season 01/Show - S01E01 - One.mkv", "path": "/tv/Show/Season 01/Show - S01E01 - One.mkv"}]
SERIES = [{"id": 1, "title": "Show", "tmdbId": 5, "network": "Other", "path": "/tv/Show", "seasons": [
    {"seasonNumber": 1, "statistics": {"episodeFileCount": 1, "totalEpisodeCount": 3}},
    {"seasonNumber": 2, "statistics": {"episodeFileCount": 0, "totalEpisodeCount": 1}}]}]


def fake_sonarr(path, **params):
    return {"/episode": EPS, "/episodefile": FILES, "/series": SERIES}[path]


M.sonarr = fake_sonarr
M.video_path = lambda sid, f, cfg=None: video
SH.api_show = lambda sid: {"z_folder": "Show", "mediux_folder": "Show", "tmdb_id": 5, "sources": ["z", "tmdb", "frame"],
                          "series": SERIES[0], "plex_title": "Show"}
M.season_folders = lambda sid, season: [f"Season {season:02d}"]
M.render_ep = lambda sid, e: (Image.new("RGB", (64, 36), "blue"), [])
M.design_key = lambda *a: "k"
M.card_id = lambda e: "id"
M.sources.tmdb_stills = lambda tmdb, season, ep, title: [M.sources.cand("tmdb", pic, title)] if ep in (2, 3) or season == 2 else []
M.sources.tvmaze_stills = lambda *a: []
M.sources.resolve = lambda c, v: pic
M.sources.z_still = lambda *a, **k: []

# the series list tells the page every season that has episodes, downloaded or not
sr = M.all_series(refresh=True)[0]
check("season_total", sr["season_total"], {"1": 3, "2": 1})
check("season_files unchanged", sr["season_files"], {"1": 1, "2": 0})

eps = {e["code"]: e for e in M.season_episodes(1, 1)}
check("episodes listed", sorted(eps), ["S01E01", "S01E02", "S01E03"])
check("no video on E02", eps["S01E02"]["video"], None)
check("E02 is a placeholder", eps["S01E02"]["placeholder"], True)
check("E02 card named like the show's files", eps["S01E02"]["card_name"], "Show - S01E02 - Two.jpg")

# Download images: every episode without an image gets one, with or without a video
M.show_cfg = lambda sid: {}
chosen = []
SH._choose_ep = lambda sid, code, ep, c: chosen.append((ep["season"], code, c["source"]))
rep = SH.api_autofill(1, 1, {"order": ["z", "tmdb", "frame"]})["report"]
check("autofill reaches the episode with no file", [r for r in rep if r.startswith("S01E02")], ["S01E02: tmdb"])
check("autofill reaches the unaired one", [r for r in rep if r.startswith("S01E03")], ["S01E03: tmdb"])
check("no video frame for an episode without a video", [c for c in chosen if c[2] == "frame" and c[1] != "S01E01"], [])
check("a season with no files at all", [r for r in SH.api_autofill(1, 2, {"order": ["tmdb"]})["report"]], ["S02E01: tmdb"])
check("video-only source with no video says nothing found", SH.api_autofill(1, 1, {"order": ["frame"], "codes": ["S01E02"]})["report"], ["S01E02: nothing found"])

# Saving a card for an episode with no video: Backup and Mediux Upload as usual, and the season folder in TV Shows
M.show_cfg = lambda sid: {"z_folder": "Show", "mediux_folder": "Show"}
M.set_ep = lambda *a, **k: None
e2 = dict(eps["S01E02"], still={"path": pic})
r = M.save_one(1, e2, None)
check("saved beside the other files in TV Shows", os.path.isfile(os.path.join(tv, "Show", "Season 01", "Show - S01E02 - Two.jpg")), True)
check("saved to Backup", any(f.endswith("Show - S01E02 - Two.jpg") for d, _, fs in os.walk(bk) for f in fs), True)
check("saved to Mediux Upload", any(f.endswith("Show - S01E02 - Two.jpg") for d, _, fs in os.walk(mx) for f in fs), True)

if fails:
    print(len(fails), "failed")
    sys.exit(1)
print("no-file episodes: all passed")
