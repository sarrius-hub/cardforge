"""A season's episode list reads the show's settings file once, not once per episode, and gives the same answers as before
(video_path / tv_folder asked without the already-read settings): python3 scripts/test_seasonreads.py. Temporary folders; no Sonarr or NAS."""
import os
import sys
import tempfile

root = tempfile.mkdtemp()
tv, bk, data = (os.path.join(root, n) for n in ("tv", "backup", "data"))
for d in (tv, bk, data):
    os.makedirs(d)
os.environ.update(DATA_DIR=data, TV_DIR=tv, BACKUP_DIR=bk)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from app import main as M  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", str(got)[:300], "\n   want", str(want)[:300])


N = 24
SHOW = {"id": 1, "title": "Big Show", "year": 2020, "tmdbId": 1, "tvdbId": 2, "path": "/tv/Big Show", "network": "", "status": "continuing", "seasons": [{"seasonNumber": 1}], "images": []}
eps = [{"id": e, "seriesId": 1, "seasonNumber": 1, "episodeNumber": e, "title": f"Ep {e}", "airDate": "2020-01-01", "episodeFileId": e, "hasFile": True} for e in range(1, N + 1)]
files = [{"id": e, "relativePath": f"Season 01/Big Show - S01E{e:02d}.mkv", "seriesId": 1, "path": f"/tv/Big Show/Season 01/Big Show - S01E{e:02d}.mkv"} for e in range(1, N + 1)]
M.sonarr = lambda path, **p: {"/series": [SHOW], "/episode": eps, "/episodefile": files}[path]
M.tmdb_id = lambda sid, cfg=None: 1
# the show's folder was hand-matched to a differently named one, whose files are named differently (the slower branch of video_path)
sd = os.path.join(tv, "Big Show (2020)", "Season 1")
os.makedirs(sd)
for e in range(1, N + 1, 2):
    open(os.path.join(sd, f"Big.Show.S01E{e:02d}.mkv"), "wb").write(b"v")
M.save_show_cfg(1, {"tv_folder": "Big Show (2020)", "episodes": {}})

reads = []
real_read = M.read_json
M.read_json = lambda path, default: (reads.append(os.path.basename(path)) if path.endswith(os.path.join("shows", "1.json")) else None, real_read(path, default))[1]
new = M.season_episodes(1, 1)
check("the show's file is read once for a 24-episode season", reads.count("1.json"), 1)
check("all 24 episodes came back", len(new), N)

real_vp = M.video_path
M.video_path = lambda sid, f, cfg=None: real_vp(sid, f)  # the old way: every call reads the file itself
reads.clear()
old = M.season_episodes(1, 1)
check("the old way read it once per episode (the test counts what it should)", reads.count("1.json") > N, True)
M.video_path = real_vp
check("same answers as before", new, old)
check("some video was found in the hand-matched folder", sum(1 for e in new if e.get("video") and os.path.exists(e["video"])) > 0, True)

# tv_folder and video_path without cfg still work, and with cfg don't read the file
reads.clear()
check("tv_folder without cfg: as before", M.tv_folder(1), "Big Show (2020)")
check("tv_folder reads the file when not given it", reads.count("1.json"), 1)
reads.clear()
check("tv_folder given cfg", M.tv_folder(1, {"tv_folder": "X"}), "X")
check("tv_folder given a cfg with no folder: Sonarr's", M.tv_folder(1, {"episodes": {}}), "Big Show")
check("given cfg, no read", reads, [])

if fails:
    print(len(fails), "FAILED")
    sys.exit(1)
print("season reads tests passed")
