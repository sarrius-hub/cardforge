"""Test: choosing an image, listing candidates and Download images don't rebuild the whole season's file information
for every episode: python3 scripts/test_lightlookup.py
Uses temporary folders and a made-up Sonarr answer; no server, Sonarr or NAS."""
import os
import sys
import tempfile

root = tempfile.mkdtemp()
tv = os.path.join(root, "tv")
os.makedirs(tv)
os.environ.update(DATA_DIR=os.path.join(root, "data"), TV_DIR=tv)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PIL import Image  # noqa: E402

from app import main as M  # noqa: E402
from app import showroutes as SH  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


video = os.path.join(tv, "Show", "Season 01", "v.mkv")
os.makedirs(os.path.dirname(video))
open(video, "wb").close()
pic = os.path.join(root, "pic.jpg")
Image.new("RGB", (64, 36), "red").save(pic)

N = 6
EPS = [{"seasonNumber": 1, "episodeNumber": i, "title": f"E{i}", "airDate": "2020-01-01", "episodeFileId": 10 + i} for i in range(1, N + 1)]
FILES = [{"id": 10 + i, "relativePath": f"Season 01/v{i}.mkv", "path": f"/tv/Show/Season 01/v{i}.mkv"} for i in range(1, N + 1)]
SERIES = [{"id": 1, "title": "Show", "tmdbId": 5, "network": "Other", "path": "/tv/Show", "seasons": []}]
M.sonarr = lambda path, **p: {"/episode": EPS, "/episodefile": FILES, "/series": SERIES}[path]
M.video_path = lambda sid, f, cfg=None: video
M.series = lambda sid: SERIES[0]
SH.api_show = lambda sid: {"z_folder": "Show", "tmdb_id": 5, "sources": ["tmdb", "frame"], "series": SERIES[0]}
M.season_folders = lambda sid, season: [f"Season {season:02d}"]
M.sources.z_still = lambda *a, **k: []
M.sources.resolve = lambda c, v: (RESOLVED.append((c["source"], v)), pic)[1]
SH.measure_candidates = lambda c: None
SH.online_sources = lambda sid, season, ep, cfg: [("tmdb", "TMDB", lambda: [M.sources.cand("tmdb", "http://x/" + ep["code"], "t")])]
M.ffmpegtool.available = lambda: True
RESOLVED = []

built = []
real_full = M.season_episodes
M.season_episodes = lambda sid, season, *a: (built.append(season), real_full(sid, season, *a))[1]

built.clear()
r = SH.api_candidates(1, 1, "S01E03")
check("candidates: found, no season rebuild", (len(r["candidates"]), built), (2 - 1, []))
SH.api_choose(1, 1, "S01E03", {"source": "tmdb", "ref": "http://x"})
check("choose (tmdb): no season rebuild", built, [])
SH.api_choose(1, 1, "S01E03", {"source": "upload", "ref": pic})
check("choose (upload): no season rebuild", built, [])
check("choose stored the still", M.show_cfg(1)["episodes"]["S01E03"]["still"]["source"], "upload")
SH.api_choose(1, 1, "S01E04", {"source": "frame", "ref": "12.5"})
check("choose (frame): the full lookup, with the video", (built, RESOLVED[-1]), ([1], ("frame", video)))

# Download images: the season is built once for the whole run
built.clear()
RESOLVED.clear()
rep = SH.api_autofill(1, 1, {"order": ["tmdb"], "codes": [f"S01E0{i}" for i in range(1, N + 1)]})["report"]
check("autofill: every episode chosen", rep, [f"S01E0{i}: tmdb" for i in range(1, N + 1)])
check("autofill: the season is built once", built, [1])
check("autofill: every download made", len(RESOLVED), N)

if fails:
    print(len(fails), "failed")
    sys.exit(1)
print("light lookup: all passed")
