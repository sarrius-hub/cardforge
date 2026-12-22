"""Tests for the Sonarr / Radarr path map: python3 scripts/test_pathmap.py
settings.map_path, posters.movie_dir and main.video_path. Temporary folders and a temporary DATA_DIR; no server, Sonarr, Radarr or NAS."""
import os
import sys
import tempfile

root = tempfile.mkdtemp()
tv, mv = os.path.join(root, "tv"), os.path.join(root, "movies")
os.makedirs(tv)
os.makedirs(mv)
for k in list(os.environ):
    if k.startswith(("SONARR_", "RADARR_", "PLEX_", "MEDIUX_", "COVERS_")) or k.endswith(("_KEY", "_TOKEN")):
        del os.environ[k]
os.environ.update(DATA_DIR=os.path.join(root, "data"), TV_DIR=tv, MOVIES_DIR=mv, BACKUP_DIR="", MEDIUX_DIR="", FILM_DIR="")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from app import main as M, posters, settings  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


def maps(sonarr="", radarr=""):
    settings.save({"SONARR_PATH_MAP": sonarr, "RADARR_PATH_MAP": radarr})


# 1. settings.map_path, empty map: only backslashes become forward slashes
maps()
mp = settings.map_path
check("empty map: drive path", mp("Y:\\TV Shows\\Show\\S01\\a.mkv"), "Y:/TV Shows/Show/S01/a.mkv")
check("empty map: container path unchanged", mp("/tv/Show/a.mkv"), "/tv/Show/a.mkv")
check("empty map: UNC path", mp("\\\\NAS\\Media\\TV Shows\\x.mkv"), "//NAS/Media/TV Shows/x.mkv")
check("empty map: empty string", mp(""), "")
check("empty map: radarr key too", mp("D:\\Movies\\F", "RADARR_PATH_MAP"), "D:/Movies/F")

# a map
maps("\\\\NAS\\Media\\TV Shows=/tv")
check("map: UNC to /tv", mp("\\\\NAS\\Media\\TV Shows\\Show\\a.mkv"), "/tv/Show/a.mkv")
check("map: case-insensitive", mp("\\\\nas\\MEDIA\\tv shows\\Show\\a.mkv"), "/tv/Show/a.mkv")
check("map: forward slashes in the path", mp("//NAS/Media/TV Shows/Show/a.mkv"), "/tv/Show/a.mkv")
check("map: mixed slashes in the path", mp("\\\\NAS/Media\\TV Shows/Show\\a.mkv"), "/tv/Show/a.mkv")
check("map: unmatched path passes through", mp("D:\\Other\\a.mkv"), "D:/Other/a.mkv")
# A pair matches whole folders only: a sibling folder whose name starts with the same letters is not mapped.
check("map: sibling folder is not a match", mp("\\\\NAS\\Media\\TV ShowsX\\a"), "//NAS/Media/TV ShowsX/a")
check("map: exact folder", mp("\\\\NAS\\Media\\TV Shows"), "/tv")
check("map: exact folder with trailing slash", mp("\\\\NAS\\Media\\TV Shows\\"), "/tv/")
maps("\\\\NAS\\Media\\TV Shows=/tv;\\\\NAS\\Media\\TV Shows Extras=/tv-extras")
check("map: Extras goes to its own pair", mp("\\\\NAS\\Media\\TV Shows Extras\\Show\\a.mkv"), "/tv-extras/Show/a.mkv")
check("map: TV Shows still goes to /tv", mp("\\\\NAS\\Media\\TV Shows\\Show\\a.mkv"), "/tv/Show/a.mkv")
maps("\\\\NAS\\Media\\TV Shows\\=/tv")
check("map: trailing slash on the source ignored", mp("\\\\NAS\\Media\\TV Shows\\Show\\a.mkv"), "/tv/Show/a.mkv")
check("map: trailing slash on the source, sibling not matched", mp("\\\\NAS\\Media\\TV Shows Extras\\a"), "//NAS/Media/TV Shows Extras/a")
maps("/=/root")
check("map: source '/' maps absolute paths", mp("/Show/a.mkv"), "/root/Show/a.mkv")
check("map: source '/' leaves drive paths", mp("D:\\x"), "D:/x")
maps("\\\\NAS\\Media\\TV Shows=/tv")
maps("//nas/media/tv shows/=/tv/")
check("map: trailing slashes in both sides", mp("\\\\NAS\\Media\\TV Shows\\Show\\a.mkv"), "/tv/Show/a.mkv")
maps("Z:\\Nope=/nope;\\\\NAS\\Media\\TV Shows=/tv")
check("map: second pair used", mp("\\\\NAS\\Media\\TV Shows\\Show\\a.mkv"), "/tv/Show/a.mkv")
maps("garbage without equals;\\\\NAS\\Media\\TV Shows=/tv")
check("map: pair without '=' skipped", mp("\\\\NAS\\Media\\TV Shows\\Show\\a.mkv"), "/tv/Show/a.mkv")
check("map: pair without '=' alone does nothing", (maps("garbage"), mp("D:\\x\\y"))[1], "D:/x/y")

# the two maps are independent
maps("Y:\\TV=/tv", "Y:\\Movies=/movies")
check("sonarr map ignores radarr's", mp("Y:\\Movies\\F (2020)"), "Y:/Movies/F (2020)")
check("radarr map used with its key", mp("Y:\\Movies\\F (2020)", "RADARR_PATH_MAP"), "/movies/F (2020)")
check("radarr map ignores sonarr's", mp("Y:\\TV\\Show", "RADARR_PATH_MAP"), "Y:/TV/Show")
check("sonarr map still used", mp("Y:\\TV\\Show"), "/tv/Show")

# 2. posters.movie_dir
maps()
film = os.path.join(mv, "Film (2020)")
os.makedirs(film)
unc = "\\\\NAS\\Media\\Movies\\Film (2020)"
check("movie_dir: empty map finds it by folder name", posters.movie_dir(unc), film)
check("movie_dir: drive letter path too", posters.movie_dir("D:\\Movies\\Film (2020)"), film)
check("movie_dir: neither exists", posters.movie_dir("\\\\NAS\\Media\\Movies\\Missing (1999)"), None)
mapped = os.path.join(root, "elsewhere", "Film (2020)")
os.makedirs(mapped)
maps(radarr="\\\\NAS\\Media\\Movies=" + os.path.join(root, "elsewhere"))
check("movie_dir: matching map is used first", posters.movie_dir(unc), mapped)
maps(radarr="\\\\NAS\\Media\\Movies=" + os.path.join(root, "nowhere"))
check("movie_dir: map to a missing folder falls back to Movies", posters.movie_dir(unc), film)
maps(radarr="\\\\OTHER\\x=" + os.path.join(root, "elsewhere"))
check("movie_dir: non-matching map falls back to Movies", posters.movie_dir(unc), film)
maps()

# 3. main.video_path with an empty map
os.makedirs(os.path.join(tv, "Show", "Season 01"))
vid = os.path.join(tv, "Show", "Season 01", "Show - S01E01.mkv")
open(vid, "wb").close()
M.series = lambda sid: {"id": sid, "title": "Show", "path": "\\\\NAS\\Media\\TV Shows\\Show"}
M.sonarr_dir = lambda sid: "Show"
M.show_cfg = lambda sid: {}
M.tv_folder = lambda sid, cfg=None: "Show"
f = {"relativePath": "Season 01\\Show - S01E01.mkv", "path": "\\\\NAS\\Media\\TV Shows\\Show\\Season 01\\Show - S01E01.mkv"}
check("video_path: found by show folder + relativePath", M.video_path(1, f), vid)
f2 = {"relativePath": "Season 01/Show - S01E01.mkv", "path": f["path"]}
check("video_path: forward-slash relativePath", M.video_path(1, f2), vid)
f3 = {"path": f["path"]}
check("video_path: no relativePath falls back to map_path", M.video_path(1, f3), "//NAS/Media/TV Shows/Show/Season 01/Show - S01E01.mkv")
f4 = {"relativePath": "Season 01/Gone.mkv", "path": f["path"]}
check("video_path: file not there falls back to map_path", M.video_path(1, f4), "//NAS/Media/TV Shows/Show/Season 01/Show - S01E01.mkv")
maps("\\\\NAS\\Media\\TV Shows=/tv")
check("video_path: fallback uses the map when set", M.video_path(1, f3), "/tv/Show/Season 01/Show - S01E01.mkv")

if fails:
    print(len(fails), "FAILED:", ", ".join(fails))
    sys.exit(1)
print("path map tests passed")
