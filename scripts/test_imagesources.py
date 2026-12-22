"""Test: the show page's image sources behave the same whether the site-specific ones (CBS, Wikisimpsons, Apple TV, HBO Max, Paramount+,
Stan, Channel 4, BBC, Disney+) are written into the core or live in plugins: python3 scripts/test_imagesources.py   (from the repo, or
from /tmp with PYTHONPATH=/srv inside the image)
No network: every site is a stand-in (httpx.get is replaced by pages shaped like each site's own). It drives the real code
(api_show, api_candidates, api_autofill, network_rule, the real scrapers, measure_candidates) and compares what comes out with BEFORE,
which was recorded (--record) from the code as it was BEFORE each source became a plugin. With a plugin switched off, its source vanishes,
a plain note appears, no request goes to its site and nothing else changes."""
import copy
import json
import os
import sys
import tempfile

tmp = tempfile.mkdtemp(prefix="cfimgsrc_")
os.environ.update(DATA_DIR=os.path.join(tmp, "data"), TV_DIR=os.path.join(tmp, "tv"))
os.makedirs(os.environ["TV_DIR"])
here = os.path.dirname(os.path.abspath(__file__))
if os.path.isdir(os.path.join(here, "..", "app")):
    sys.path.insert(0, os.path.join(here, ".."))

import httpx  # noqa: E402

from app import main as M  # noqa: E402
from app import posters, sources  # noqa: E402
from app import showroutes as SH  # noqa: E402
import extplugins  # noqa: E402  (the ten plugins live in external-plugins/, not in the image)

try:
    from app import plugins  # noqa: E402
except ImportError:  # the code before the plugins existed
    plugins = None
if plugins is not None:
    extplugins.load(M.app)

fails = []


def check(label, got, want):
    ok = got == want
    print(("ok    " if ok else "FAIL  ") + label)
    if not ok:
        fails.append(label)
        print("   got ", json.dumps(got, sort_keys=True)[:1500], "\n   want", json.dumps(want, sort_keys=True)[:1500])



# ------------------------------------------------------------ stand-ins for every site
CALLS = []
CBS_URL = "https://www.cbs.com/shows/"
HBO_UUID = "0a1b2c3d-1111-2222-3333-444455556666"
DIS_ENT = "entity-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
DIS_S1, DIS_S2 = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
APPLE_ART = "https://is1.mzstatic.com/image/thumb/Video/v4/{}/img.jpg/{{w}}x{{h}}{{f}}"


class Resp:
    def __init__(self, data=None, text="", status=200, url=""):
        self._d, self.text, self.status_code, self.url, self.headers = data, text, status, url, {"content-type": "text/html"}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(f"HTTP {self.status_code}", request=httpx.Request("GET", self.url or "http://x"), response=httpx.Response(self.status_code))

    def json(self):
        if self._d is None:
            raise ValueError("not json")
        return self._d


def _slug_of(url, marker):
    return url.split(marker, 1)[1].split("/")[0].split("?")[0]


def fake_get(url, params=None, **kw):
    CALLS.append(url if not params else url + "?" + str(sorted(params.items())))
    if "broken" in url:
        raise httpx.ConnectError("boom")
    if url.startswith(CBS_URL):
        slug = url[len(CBS_URL):].split("/")[0]
        return Resp({"result": {"data": [
            {"episode_number": 1, "episode_title": f"{slug} pilot", "thumb": {"large": f"https://img.cbs/{slug}/1.jpg"}},
            {"episode_number": 2, "episode_title": "Second", "thumb": {"large": f"https://img.cbs/{slug}/2.jpg"}},
            {"episode_number": 3, "episode_title": "No picture"}]}})
    if "simpsonswiki" in url:
        if params.get("action") == "parse":
            return Resp({"parse": {"images": ["Pilot_1.png", "Small.jpg", "doc.txt"]}} if params["page"] == "Pilot" else {"parse": {}})
        return Resp({"query": {"pages": {"1": {"imageinfo": [{"url": "https://wiki/Pilot_1.png", "width": 1920, "height": 1080}]},
                                         "2": {"imageinfo": [{"url": "https://wiki/Small.jpg", "width": 800, "height": 450}]}}}})
    # ---- Apple TV
    if url.startswith("https://tv.apple.com/us/search"):
        term = url.split("term=")[1]
        slug = term.lower().replace(" ", "-")
        return Resp(text=f'<a href="/us/show/other-show/umc.cmc.zzz0">x</a><a href="/us/show/{slug}/umc.cmc.id{slug.replace("-", "")[:6]}">y</a>')
    if url.startswith("https://tv.apple.com/us/show/"):
        return Resp(text='..."utscf":"u1","caller":"web","sf":"143460","v":"58","pfm":"web","locale":"en-AU"... "utsk":"key1"...')
    if url.startswith("https://tv.apple.com/api/uts/v3/shows/"):
        sid = _slug_of(url, "/shows/")
        return Resp({"data": {"totalEpisodeCount": 2, "episodes": [
            {"id": "e1", "title": "Pilot", "seasonNumber": 1, "episodeNumber": 1, "images": {"posterArt": {"url": APPLE_ART.format(sid + "/p1"), "width": 3840, "height": 2160}}},
            {"id": "e2", "title": "Second", "seasonNumber": 1, "episodeNumber": 2, "images": {}}],
            "playables": {"pl1": {"externalId": "AB1", "images": {"coverArt": {"url": APPLE_ART.format(sid + "/c1"), "width": 1920, "height": 1080}}},
                          "pl2": {"externalId": "CZ1", "images": {"coverArt": {"url": APPLE_ART.format(sid + "/signed"), "width": 3840, "height": 2160}}},
                          "pl3": {"externalId": "AB2", "images": {"coverArt": {"url": APPLE_ART.format(sid + "/c2"), "width": 3840, "height": 2160}}}},
            "episodesPlayables": {"e1": [{"playableId": "pl1"}, {"playableId": "pl2"}], "e2": [{"playableId": "pl3"}]}}})
    # ---- HBO Max
    if url.startswith("https://www.hbo.com/"):
        return Resp(text="", url=f"https://www.hbomax.com/show/{HBO_UUID}")
    if url.startswith("https://www.hbomax.com/show/"):
        if url.rstrip("/").endswith("/s1"):
            return Resp(text=''.join(
                f'<a href="/show/x/s1/e{n}-{t.lower()}" class="c"><div><img alt="{t}" class="i"></div><div><img data-src="https://img.hbo/{n}.jpg?w=200&amp;h=100"></div></a>'
                for n, t in ((1, "Pilot"), (2, "Second"))), url=url)
        return Resp(text="", url=url)
    # ---- Paramount+
    if url.startswith("https://www.paramountplus.com/shows/"):
        slug = _slug_of(url, "/shows/")
        return Resp({"result": {"data": [
            {"episode_number": 1, "episode_title": "Pilot", "thumb": {"large": f"https://img.pplus/{slug}/1.jpg"}},
            {"episode_number": 2, "episode_title": "Second", "thumb": {"large": f"https://img.pplus/{slug}/2.jpg"}},
            {"episode_number": 3, "episode_title": "No picture"}]}})
    # ---- Stan
    if url.startswith("https://www.stan.com.au/watch/"):
        slug = _slug_of(url, "/watch/")
        if "/season-1" not in url:
            return Resp(text="", status=404, url=url)
        return Resp(text=f'<a href="/watch/{slug}/season-1"></a>' + "".join(
            f'<h3 class="entry__title">{t}</h3><span class="x"></span><span class="entry__subtitle">EPISODE {n}</span><div data-url="https://img.stan/{slug}/{n}.jpg?w=1"></div>'
            for n, t in ((1, "Pilot"), (2, "Second"))), url=url)
    # ---- Channel 4
    if url.startswith("https://www.channel4.com/programmes/"):
        slug = _slug_of(url, "/programmes/")
        return Resp(text="".join(
            '..."episodeNumber":%d,"firstTXChannel":"C4","seriesNumber":1,"image":{"src":"https:\\u002F\\u002Fimg.c4\\u002F%s\\u002F%d.jpg?imformat=x"},"a":1,"originalTitle":"%s"...' % (n, slug, n, t)
            for n, t in ((1, "Pilot"), (2, "Second"))), url=url)
    # ---- BBC
    if url.startswith("https://www.bbc.co.uk/programmes/a-z/by/"):
        return Resp(text='<div>Page 1 of 1</div><div class="programme__titles"><a href="https://www.bbc.co.uk/programmes/b0000001" class="x"><span class="programme__title t"><span>Beeb Show</span></span></a></div>'
                         '<div class="programme__titles"><a href="https://www.bbc.co.uk/programmes/b0000009" class="x"><span class="programme__title t"><span>Another</span></span></a></div>')
    if url.startswith("https://www.bbc.co.uk/programmes/"):
        rest = url[len("https://www.bbc.co.uk/programmes/"):]
        pid = rest.split("/")[0].split(".")[0]
        if rest.endswith("/series.json"):
            return Resp({"programmes": [{"title": "Series 1", "pid": "s" + pid[1:], "position": 1}, {"title": "Series 2", "pid": "t" + pid[1:], "position": 2}]})
        if rest.endswith(".json"):
            return Resp({"programme": {"type": "brand", "pid": pid}})
        if rest.endswith("/episodes/guide"):
            if (params or {}).get("page", 1) > 1:
                return Resp(text="", status=404, url=url)
            return Resp(text="".join(
                f'<div class="programme programme--episode" data-pid="{pid}e{n}"><img src="https://ichef.bbci.co.uk/images/ic/480x270/img{n}{pid}.jpg"><div class="programme__titles"><h2 class="x"><span>{t}</span></h2></div></div>'
                for n, t in ((2, "Second"), (1, "Pilot"))), url=url)
    # ---- Disney+
    if url.startswith("https://www.disneyplus.com/"):
        path = url[len("https://www.disneyplus.com/"):]
        if "?season=" in path:
            sn, eps = 2, (("e21", 1, "Return"), ("e22", 2, "Second Return"))
            return Resp(text="".join(f'<img src="https://x/ripcut-delivery/v2/variant/disney/{i}/compose?format=webp&width=480" alt="thumbnail - S{sn}:E{n} {t}"' for i, n, t in eps), url=url)
        return Resp(text='"seasons":[{"id":"%s","name":"Season 1"},{"id":"%s","name":"Season 2"}]' % (DIS_S1, DIS_S2) + "".join(
            f'<img src="https://x/ripcut-delivery/v2/variant/disney/{i}/compose?format=webp&width=480" alt="thumbnail - S1:E{n} {t}"'
            for i, n, t in (("e11", 1, "Pilot"), ("e12", 2, "Second"))), url=url)
    raise AssertionError("an unexpected web request: " + url)


httpx.get = fake_get
sources.tmdb_stills = lambda tid, season, ep, title="": [sources.cand("tmdb", f"http://tmdb/{tid}/{season}/{ep}", "TMDB " + title)]
sources.tvmaze_show_id = lambda *a: 7
sources.tvmaze_stills = lambda sid, season, ep, title="": [sources.cand("tvmaze", f"http://tvmaze/{sid}/{ep}", "TVmaze")]
sources.z_still = lambda *a, **k: []

PG = f"https://www.disneyplus.com/en-au/browse/{DIS_ENT}"
SERIES = {
    1: {"id": 1, "title": "NCIS", "network": "CBS", "tvMazeId": 5, "path": "/tv/NCIS", "seasons": [], "season_total": {}},
    2: {"id": 2, "title": "The Simpsons", "network": "FOX", "tvMazeId": 6, "path": "/tv/Simpsons", "seasons": [], "season_total": {}},
    3: {"id": 3, "title": "Plain Show", "network": "Netflix", "tvMazeId": 7, "path": "/tv/Plain", "seasons": [], "season_total": {}},
    4: {"id": 4, "title": "Sweet Show", "network": "Paramount+", "tvMazeId": 8, "path": "/tv/Sweet", "seasons": [], "season_total": {}},
    5: {"id": 5, "title": "Odd Show", "network": "Netflix", "tvMazeId": 9, "path": "/tv/Odd", "seasons": [], "season_total": {}},
    6: {"id": 6, "title": "Simpsons Wannabe", "network": "CBS All Access", "tvMazeId": 10, "path": "/tv/W", "seasons": [], "season_total": {}},
    7: {"id": 7, "title": "Apple Show", "network": "Apple TV+", "tvMazeId": 11, "path": "/tv/A", "seasons": [], "season_total": {}},
    8: {"id": 8, "title": "Max Show", "network": "HBO", "tvMazeId": 12, "path": "/tv/M", "seasons": [], "season_total": {}},
    9: {"id": 9, "title": "Comedy Show", "network": "Comedy Central", "tvMazeId": 13, "path": "/tv/C", "seasons": [], "season_total": {}},
    10: {"id": 10, "title": "Down Under", "network": "Stan", "tvMazeId": 14, "path": "/tv/D", "seasons": [], "season_total": {}},
    11: {"id": 11, "title": "UK Show", "network": "Channel 4", "tvMazeId": 15, "path": "/tv/U", "seasons": [], "season_total": {}},
    12: {"id": 12, "title": "Beeb Show", "network": "BBC One", "tvMazeId": 16, "path": "/tv/B", "seasons": [], "season_total": {}},
    13: {"id": 13, "title": "Mouse Show", "network": "Netflix", "tvMazeId": 17, "path": "/tv/Mo", "seasons": [], "season_total": {}},
    14: {"id": 14, "title": "Many Pages", "network": "Netflix", "tvMazeId": 18, "path": "/tv/Ma", "seasons": [], "season_total": {}},
    15: {"id": 15, "title": "Everything", "network": "Netflix", "tvMazeId": 19, "path": "/tv/E", "seasons": [], "season_total": {}},
    16: {"id": 16, "title": "Max", "network": "Max", "tvMazeId": 20, "path": "/tv/Mx", "seasons": [], "season_total": {}},
    17: {"id": 17, "title": "Broken Show", "network": "HBO", "tvMazeId": 21, "path": "/tv/Br", "seasons": [], "season_total": {}},
    18: {"id": 18, "title": "Disney Kid", "network": "Disney Channel", "tvMazeId": 22, "path": "/tv/K", "seasons": [], "season_total": {}},
    19: {"id": 19, "title": "Stan Pasted", "network": "Netflix", "tvMazeId": 23, "path": "/tv/S", "seasons": [], "season_total": {}},
    20: {"id": 20, "title": "Odd Title", "network": "Apple TV+", "tvMazeId": 24, "path": "/tv/O", "seasons": [], "season_total": {}},
    21: {"id": 21, "title": "Series Four", "network": "Channel 4", "tvMazeId": 25, "path": "/tv/F", "seasons": [], "season_total": {}},
    22: {"id": 22, "title": "Pasted Max", "network": "Netflix", "tvMazeId": 26, "path": "/tv/P", "seasons": [], "season_total": {}},
}
HOME = {1: "https://www.cbs.com/shows/ncis/", 2: "https://www.fox.com/the-simpsons/"}
TITLE_FOR = {20: "Nope"}  # the Sonarr title of the episode: a title no site has, so the episode number decides
SEASON_FOR = {13: (1, 2), 14: (1, 2), 15: (1, 2)}  # shows asked for more than season 1
M.series = lambda sid: SERIES[sid]
M.tmdb_info = lambda sid, cfg: {"homepage": HOME.get(sid, ""), "networks": []}
M.tmdb_id = lambda sid, cfg=None: 100 + sid
M.z_folder = lambda sid, cfg=None: "Z" + str(sid)
M.guess_z = lambda title: None
M.sonarr_dir = lambda sid: "Dir"
M.tv_folder = lambda sid, cfg=None: ""
M.season_folders = lambda sid, season: [f"Season {season:02d}"]
posters.tv_thumb_url = lambda sid, remote=None: ""
M.progress_one = lambda *a, **k: None
REAL_MEASURE = SH.measure_candidates
SH.measure_candidates = lambda c, total=5.0: None
SH.ep_for_render = lambda sid, season, code: {"code": code, "episodes": [int(code[-2:])], "sonarr_title": TITLE_FOR.get(sid, "Pilot")}
M.save_show_cfg(5, {"cbs_slug": "oddslug"})  # a show whose CBS slug was typed in, on another network
M.save_show_cfg(4, {"cbs_slug": "sweet"})
M.save_show_cfg(6, {"cbs_slug": "wannabe"})
M.save_show_cfg(13, {"disney_url": PG})  # one page: season 2 is found through the season ids that page carries
M.save_show_cfg(14, {"disney_url": PG + "\n" + PG + "?season=" + DIS_S2})  # several pages, one per line
M.save_show_cfg(15, {"apple_url": "https://tv.apple.com/au/show/everything/umc.cmc.zzz111", "pplus_url": "https://www.paramountplus.com/shows/every-thing/", "stan_url": "https://www.stan.com.au/watch/every-stan",
                     "c4_url": "https://www.channel4.com/programmes/every-c4", "bbc_url": "https://www.bbc.co.uk/programmes/b0000002", "disney_url": PG})
M.save_show_cfg(22, {"hbo_url": f"https://www.hbomax.com/shows/some-name/{HBO_UUID}"})  # (a show with two id look-ups at once would race on its own file: the core's save is not safe for that)
M.save_show_cfg(19, {"stan_url": "https://www.stan.com.au/watch/pasted-stan"})
M.save_show_cfg(21, {"c4_url": "https://www.channel4.com/programmes/typed-slug"})
KEPT = ("apple_resolved", "hbo_resolved", "bbc_resolved")


def cands(sid, season=1):
    r = SH.api_candidates(sid, season, f"S{season:02d}E02")
    return {"list": [[c["source"], c["label"], c["ref"]] for c in r["candidates"]], "errors": r["errors"],
            "notes": r.get("notes", [])}


def autofill_order(sid):
    """The sources api_autofill tries, in order, for an episode with no image (every online source is empty here, so it tries all)."""
    tried = []
    M.season_episodes = lambda sid_, season, *a: [{"code": "S01E02", "season": 1, "episodes": [2], "sonarr_title": "Pilot", "still": None,
                                                   "skip": False, "z_card": False, "video": None}]
    real = SH.online_sources

    def spy(sid_, season, ep, cfg):
        out = []
        for k, n, f in real(sid_, season, ep, cfg):
            out.append((k, n, (lambda k, f: lambda: (tried.append(k), [])[1])(k, f)))
        return out
    SH.online_sources = spy
    try:
        SH.api_autofill(sid, 1, {"local_first": False})
    finally:
        SH.online_sources = real
    return tried


def show_bits(sid):
    s = SH.api_show(sid)
    return {k: s.get(k) for k in ("sources", "tip", "links", "cbs_slug", "wikisimpsons", "network_rule", "network_used",
                                  "apple_url", "hbo_url", "pplus_url", "stan_url", "c4_url", "bbc_url", "disney_url")}


def rule(name):
    r = SH.network_rule(name)
    return {k: r.get(k) for k in ("match", "sources", "tip", "links")}


NAMES = ["CBS", "CBS All Access", "Paramount+", "Paramount Network", "Comedy Central", "HBO", "HBO Max", "Max", "Apple TV+", "FOX", "", "Disney Channel",
         "Disney+", "Channel 4", "BBC One", "Stan", "Showtime"]


def DEFAULT_TABLE():
    """The built-in network table (the old code has no default_networks(); with no saved table networks() is the same list)."""
    return M.default_networks() if hasattr(M, "default_networks") else M.networks()


def snapshot(deep=False):
    """Everything the show page and Download images get from the sources. deep: also every web request each show's pictures made, the same
    again (what was remembered), and what the id look-ups kept in the show's file."""
    names = M.source_names() if hasattr(M, "source_names") else dict(M.SOURCE_NAMES)
    out = {"names": names, "rules": {n: rule(n) for n in NAMES},
           "table": [{"match": r["match"], "sources": r["sources"], "tip": r.get("tip", ""), "links": r.get("links", [])} for r in DEFAULT_TABLE()],
           "shows": {}}
    for sid in SERIES:
        one = {"show": show_bits(sid)}
        if deep:
            CALLS.clear()
            one["cands"] = cands(sid)
            one["requests"] = sorted(set(CALLS))
            CALLS.clear()
            cands(sid)
            one["again"] = sorted(set(CALLS))
            one["kept"] = {k: {a: b for a, b in (M.show_cfg(sid).get(k) or {}).items() if a != "at"} for k in KEPT if M.show_cfg(sid).get(k)}
        else:
            one["cands"] = cands(sid)
        for sn in SEASON_FOR.get(sid, ())[1:]:
            one[f"cands_s{sn}"] = cands(sid, sn)
        one["auto"] = autofill_order(sid)
        out["shows"][str(sid)] = one
    return out


def width_handling():
    """The real measure_candidates with a stand-in for the size check: Apple TV's label says the size it measured (or none)."""
    real_probe = SH.probe_size
    out = {}
    try:
        for label, size in (("measured", (1920, 1080)), ("not measured", (0, 0))):
            SH.probe_size = lambda client, url, deadline, size=size: size
            lst = [sources.cand("appletv", "http://a/1.jpg", "Apple TV 3840x2160", 3840, 2160), sources.cand("hbomax", "http://h/1.jpg", "HBO Max: Pilot", 3840, 2160),
                   sources.cand("tmdb", "http://t/1.jpg", "TMDB 100x50", 100, 50), sources.cand("appletv", "file:///x.jpg", "Apple TV 1x1", 1, 1)]
            REAL_MEASURE(lst)
            out[label] = [[c["source"], c["label"], c["width"], c["height"]] for c in lst]
    finally:
        SH.probe_size = real_probe
    return out


# ------------------------------------------------------------ what the code did BEFORE each source became a plugin
# Recorded with --record from a tree that had no plugins yet (the branch it came from has been deleted). Never re-record it from a tree that has plugins.
BEFORE = json.loads(r"""
{
 "names": {
  "appletv": "Apple TV",
  "bbc": "BBC",
  "cbs": "CBS",
  "channel4": "Channel 4",
  "disney": "Disney+",
  "frame": "a video frame",
  "hbomax": "HBO Max",
  "paramount": "Paramount+",
  "stan": "Stan",
  "tmdb": "TMDB",
  "tvmaze": "TVmaze",
  "upload": "an upload",
  "url": "an image address",
  "z": "Stills"
 },
 "rules": {
  "": {
   "links": [
    {
     "label": "TMDB",
     "url": "https://www.themoviedb.org/tv/{tmdb}"
    }
   ],
   "match": "*",
   "sources": [
    "z",
    "tmdb",
    "tvmaze",
    "frame"
   ],
   "tip": ""
  },
  "Apple TV+": {
   "links": [
    {
     "label": "TMDB",
     "url": "https://www.themoviedb.org/tv/{tmdb}"
    }
   ],
   "match": "Apple TV",
   "sources": [
    "z",
    "appletv",
    "tmdb",
    "tvmaze",
    "frame"
   ],
   "tip": ""
  },
  "BBC One": {
   "links": [
    {
     "label": "TMDB",
     "url": "https://www.themoviedb.org/tv/{tmdb}"
    }
   ],
   "match": "BBC",
   "sources": [
    "z",
    "bbc",
    "tmdb",
    "tvmaze",
    "frame"
   ],
   "tip": "BBC images: found by the show's exact title on the BBC A to Z; paste its bbc.co.uk/programmes page in the show settings if that fails."
  },
  "CBS": {
   "links": [
    {
     "label": "CBS",
     "url": "https://www.cbs.com/shows/{cbs}/"
    },
    {
     "label": "TMDB",
     "url": "https://www.themoviedb.org/tv/{tmdb}"
    }
   ],
   "match": "CBS",
   "sources": [
    "z",
    "cbs",
    "tmdb",
    "tvmaze",
    "frame"
   ],
   "tip": "CBS stills: set the show's CBS slug (the part after cbs.com/shows/)."
  },
  "CBS All Access": {
   "links": [
    {
     "label": "CBS",
     "url": "https://www.cbs.com/shows/{cbs}/"
    },
    {
     "label": "TMDB",
     "url": "https://www.themoviedb.org/tv/{tmdb}"
    }
   ],
   "match": "CBS",
   "sources": [
    "z",
    "cbs",
    "tmdb",
    "tvmaze",
    "frame"
   ],
   "tip": "CBS stills: set the show's CBS slug (the part after cbs.com/shows/)."
  },
  "Channel 4": {
   "links": [
    {
     "label": "TMDB",
     "url": "https://www.themoviedb.org/tv/{tmdb}"
    }
   ],
   "match": "Channel 4",
   "sources": [
    "z",
    "channel4",
    "tmdb",
    "tvmaze",
    "frame"
   ],
   "tip": "Channel 4 images: paste the show's channel4.com/programmes page in the show settings if its title differs."
  },
  "Comedy Central": {
   "links": [
    {
     "label": "TMDB",
     "url": "https://www.themoviedb.org/tv/{tmdb}"
    }
   ],
   "match": "Comedy Central",
   "sources": [
    "z",
    "paramount",
    "tmdb",
    "tvmaze",
    "frame"
   ],
   "tip": "Comedy Central shows are looked up on Paramount+ by title; paste the show's Paramount+ page in the show settings if that fails."
  },
  "Disney Channel": {
   "links": [
    {
     "label": "TMDB",
     "url": "https://www.themoviedb.org/tv/{tmdb}"
    }
   ],
   "match": "Disney",
   "sources": [
    "z",
    "tmdb",
    "tvmaze",
    "frame"
   ],
   "tip": "Disney+: paste the show's Disney+ page in the show settings (only that page is read)."
  },
  "Disney+": {
   "links": [
    {
     "label": "TMDB",
     "url": "https://www.themoviedb.org/tv/{tmdb}"
    }
   ],
   "match": "Disney",
   "sources": [
    "z",
    "tmdb",
    "tvmaze",
    "frame"
   ],
   "tip": "Disney+: paste the show's Disney+ page in the show settings (only that page is read)."
  },
  "FOX": {
   "links": [
    {
     "label": "TMDB",
     "url": "https://www.themoviedb.org/tv/{tmdb}"
    }
   ],
   "match": "*",
   "sources": [
    "z",
    "tmdb",
    "tvmaze",
    "frame"
   ],
   "tip": ""
  },
  "HBO": {
   "links": [
    {
     "label": "TMDB",
     "url": "https://www.themoviedb.org/tv/{tmdb}"
    }
   ],
   "match": "HBO",
   "sources": [
    "z",
    "hbomax",
    "tmdb",
    "tvmaze",
    "frame"
   ],
   "tip": ""
  },
  "HBO Max": {
   "links": [
    {
     "label": "TMDB",
     "url": "https://www.themoviedb.org/tv/{tmdb}"
    }
   ],
   "match": "HBO",
   "sources": [
    "z",
    "hbomax",
    "tmdb",
    "tvmaze",
    "frame"
   ],
   "tip": ""
  },
  "Max": {
   "links": [
    {
     "label": "TMDB",
     "url": "https://www.themoviedb.org/tv/{tmdb}"
    }
   ],
   "match": "*",
   "sources": [
    "z",
    "tmdb",
    "tvmaze",
    "frame"
   ],
   "tip": ""
  },
  "Paramount Network": {
   "links": [
    {
     "label": "TMDB",
     "url": "https://www.themoviedb.org/tv/{tmdb}"
    }
   ],
   "match": "Paramount",
   "sources": [
    "z",
    "paramount",
    "cbs",
    "tmdb",
    "tvmaze",
    "frame"
   ],
   "tip": ""
  },
  "Paramount+": {
   "links": [
    {
     "label": "TMDB",
     "url": "https://www.themoviedb.org/tv/{tmdb}"
    }
   ],
   "match": "Paramount",
   "sources": [
    "z",
    "paramount",
    "cbs",
    "tmdb",
    "tvmaze",
    "frame"
   ],
   "tip": ""
  },
  "Showtime": {
   "links": [
    {
     "label": "TMDB",
     "url": "https://www.themoviedb.org/tv/{tmdb}"
    }
   ],
   "match": "*",
   "sources": [
    "z",
    "tmdb",
    "tvmaze",
    "frame"
   ],
   "tip": ""
  },
  "Stan": {
   "links": [
    {
     "label": "TMDB",
     "url": "https://www.themoviedb.org/tv/{tmdb}"
    }
   ],
   "match": "*",
   "sources": [
    "z",
    "tmdb",
    "tvmaze",
    "frame"
   ],
   "tip": ""
  }
 },
 "shows": {
  "1": {
   "again": [
    "https://www.cbs.com/shows/ncis/xhr/episodes/page/0/size/50/xs/0/season/1/"
   ],
   "auto": [
    "cbs",
    "tmdb",
    "tvmaze"
   ],
   "cands": {
    "errors": [],
    "list": [
     [
      "tmdb",
      "TMDB Pilot",
      "http://tmdb/101/1/2"
     ],
     [
      "tvmaze",
      "TVmaze",
      "http://tvmaze/7/2"
     ],
     [
      "cbs",
      "CBS: Second",
      "https://img.cbs/ncis/2.jpg"
     ]
    ],
    "notes": []
   },
   "kept": {},
   "requests": [
    "https://www.cbs.com/shows/ncis/xhr/episodes/page/0/size/50/xs/0/season/1/"
   ],
   "show": {
    "apple_url": "",
    "bbc_url": "",
    "c4_url": "",
    "cbs_slug": "ncis",
    "disney_url": "",
    "hbo_url": "",
    "links": [
     {
      "label": "CBS",
      "url": "https://www.cbs.com/shows/ncis/"
     },
     {
      "label": "TMDB",
      "url": "https://www.themoviedb.org/tv/101"
     }
    ],
    "network_rule": "CBS",
    "network_used": "CBS",
    "pplus_url": "",
    "sources": [
     "z",
     "cbs",
     "tmdb",
     "tvmaze",
     "frame"
    ],
    "stan_url": "",
    "tip": "CBS stills: set the show's CBS slug (the part after cbs.com/shows/).",
    "wikisimpsons": false
   }
  },
  "10": {
   "again": [],
   "auto": [
    "stan",
    "tmdb",
    "tvmaze"
   ],
   "cands": {
    "errors": [],
    "list": [
     [
      "tmdb",
      "TMDB Pilot",
      "http://tmdb/110/1/2"
     ],
     [
      "stan",
      "Stan: Pilot",
      "https://img.stan/down-under/1.jpg"
     ],
     [
      "tvmaze",
      "TVmaze",
      "http://tvmaze/7/2"
     ]
    ],
    "notes": []
   },
   "kept": {},
   "requests": [
    "https://www.stan.com.au/watch/down-under/season-1"
   ],
   "show": {
    "apple_url": "",
    "bbc_url": "",
    "c4_url": "",
    "cbs_slug": "",
    "disney_url": "",
    "hbo_url": "",
    "links": [
     {
      "label": "TMDB",
      "url": "https://www.themoviedb.org/tv/110"
     }
    ],
    "network_rule": "*",
    "network_used": "Stan",
    "pplus_url": "",
    "sources": [
     "z",
     "tmdb",
     "tvmaze",
     "frame"
    ],
    "stan_url": "",
    "tip": "",
    "wikisimpsons": false
   }
  },
  "11": {
   "again": [],
   "auto": [
    "channel4",
    "tmdb",
    "tvmaze"
   ],
   "cands": {
    "errors": [],
    "list": [
     [
      "tmdb",
      "TMDB Pilot",
      "http://tmdb/111/1/2"
     ],
     [
      "channel4",
      "Channel 4: Pilot",
      "https://img.c4/uk-show/1.jpg"
     ],
     [
      "tvmaze",
      "TVmaze",
      "http://tvmaze/7/2"
     ]
    ],
    "notes": []
   },
   "kept": {},
   "requests": [
    "https://www.channel4.com/programmes/uk-show"
   ],
   "show": {
    "apple_url": "",
    "bbc_url": "",
    "c4_url": "",
    "cbs_slug": "",
    "disney_url": "",
    "hbo_url": "",
    "links": [
     {
      "label": "TMDB",
      "url": "https://www.themoviedb.org/tv/111"
     }
    ],
    "network_rule": "Channel 4",
    "network_used": "Channel 4",
    "pplus_url": "",
    "sources": [
     "z",
     "channel4",
     "tmdb",
     "tvmaze",
     "frame"
    ],
    "stan_url": "",
    "tip": "Channel 4 images: paste the show's channel4.com/programmes page in the show settings if its title differs.",
    "wikisimpsons": false
   }
  },
  "12": {
   "again": [],
   "auto": [
    "bbc",
    "tmdb",
    "tvmaze"
   ],
   "cands": {
    "errors": [],
    "list": [
     [
      "tmdb",
      "TMDB Pilot",
      "http://tmdb/112/1/2"
     ],
     [
      "bbc",
      "BBC: Series 1, Pilot",
      "https://ichef.bbci.co.uk/images/ic/1920x1080/img1s0000001.jpg"
     ],
     [
      "tvmaze",
      "TVmaze",
      "http://tvmaze/7/2"
     ]
    ],
    "notes": []
   },
   "kept": {
    "bbc_resolved": {
     "id": "b0000001",
     "title": "Beeb Show"
    }
   },
   "requests": [
    "https://www.bbc.co.uk/programmes/a-z/by/b/player",
    "https://www.bbc.co.uk/programmes/b0000001.json",
    "https://www.bbc.co.uk/programmes/b0000001/series.json",
    "https://www.bbc.co.uk/programmes/s0000001/episodes/guide",
    "https://www.bbc.co.uk/programmes/s0000001/episodes/guide?[('page', 2)]"
   ],
   "show": {
    "apple_url": "",
    "bbc_url": "",
    "c4_url": "",
    "cbs_slug": "",
    "disney_url": "",
    "hbo_url": "",
    "links": [
     {
      "label": "TMDB",
      "url": "https://www.themoviedb.org/tv/112"
     }
    ],
    "network_rule": "BBC",
    "network_used": "BBC One",
    "pplus_url": "",
    "sources": [
     "z",
     "bbc",
     "tmdb",
     "tvmaze",
     "frame"
    ],
    "stan_url": "",
    "tip": "BBC images: found by the show's exact title on the BBC A to Z; paste its bbc.co.uk/programmes page in the show settings if that fails.",
    "wikisimpsons": false
   }
  },
  "13": {
   "again": [],
   "auto": [
    "disney",
    "tmdb",
    "tvmaze"
   ],
   "cands": {
    "errors": [],
    "list": [
     [
      "tmdb",
      "TMDB Pilot",
      "http://tmdb/113/1/2"
     ],
     [
      "disney",
      "Disney+: Pilot",
      "https://disney.images.edge.bamgrid.com/ripcut-delivery/v2/variant/disney/e11/compose?format=jpeg&width=1920&quality=100"
     ],
     [
      "tvmaze",
      "TVmaze",
      "http://tvmaze/7/2"
     ]
    ],
    "notes": []
   },
   "cands_s2": {
    "errors": [],
    "list": [
     [
      "tmdb",
      "TMDB Pilot",
      "http://tmdb/113/2/2"
     ],
     [
      "disney",
      "Disney+: Second Return",
      "https://disney.images.edge.bamgrid.com/ripcut-delivery/v2/variant/disney/e22/compose?format=jpeg&width=1920&quality=100"
     ],
     [
      "tvmaze",
      "TVmaze",
      "http://tvmaze/7/2"
     ]
    ],
    "notes": []
   },
   "kept": {},
   "requests": [
    "https://www.disneyplus.com/en-au/browse/entity-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
   ],
   "show": {
    "apple_url": "",
    "bbc_url": "",
    "c4_url": "",
    "cbs_slug": "",
    "disney_url": "https://www.disneyplus.com/en-au/browse/entity-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
    "hbo_url": "",
    "links": [
     {
      "label": "TMDB",
      "url": "https://www.themoviedb.org/tv/113"
     }
    ],
    "network_rule": "*",
    "network_used": "Netflix",
    "pplus_url": "",
    "sources": [
     "z",
     "tmdb",
     "tvmaze",
     "frame"
    ],
    "stan_url": "",
    "tip": "",
    "wikisimpsons": false
   }
  },
  "14": {
   "again": [],
   "auto": [
    "disney",
    "tmdb",
    "tvmaze"
   ],
   "cands": {
    "errors": [],
    "list": [
     [
      "tmdb",
      "TMDB Pilot",
      "http://tmdb/114/1/2"
     ],
     [
      "disney",
      "Disney+: Pilot",
      "https://disney.images.edge.bamgrid.com/ripcut-delivery/v2/variant/disney/e11/compose?format=jpeg&width=1920&quality=100"
     ],
     [
      "tvmaze",
      "TVmaze",
      "http://tvmaze/7/2"
     ]
    ],
    "notes": []
   },
   "cands_s2": {
    "errors": [],
    "list": [
     [
      "tmdb",
      "TMDB Pilot",
      "http://tmdb/114/2/2"
     ],
     [
      "disney",
      "Disney+: Second Return",
      "https://disney.images.edge.bamgrid.com/ripcut-delivery/v2/variant/disney/e22/compose?format=jpeg&width=1920&quality=100"
     ],
     [
      "tvmaze",
      "TVmaze",
      "http://tvmaze/7/2"
     ]
    ],
    "notes": []
   },
   "kept": {},
   "requests": [],
   "show": {
    "apple_url": "",
    "bbc_url": "",
    "c4_url": "",
    "cbs_slug": "",
    "disney_url": "https://www.disneyplus.com/en-au/browse/entity-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee\nhttps://www.disneyplus.com/en-au/browse/entity-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee?season=22222222-2222-2222-2222-222222222222",
    "hbo_url": "",
    "links": [
     {
      "label": "TMDB",
      "url": "https://www.themoviedb.org/tv/114"
     }
    ],
    "network_rule": "*",
    "network_used": "Netflix",
    "pplus_url": "",
    "sources": [
     "z",
     "tmdb",
     "tvmaze",
     "frame"
    ],
    "stan_url": "",
    "tip": "",
    "wikisimpsons": false
   }
  },
  "15": {
   "again": [],
   "auto": [
    "appletv",
    "paramount",
    "stan",
    "channel4",
    "bbc",
    "disney",
    "tmdb",
    "tvmaze"
   ],
   "cands": {
    "errors": [],
    "list": [
     [
      "tmdb",
      "TMDB Pilot",
      "http://tmdb/115/1/2"
     ],
     [
      "appletv",
      "Apple TV 3840x2160",
      "https://is1.mzstatic.com/image/thumb/Video/v4/umc.cmc.zzz111/p1/img.jpg/3840x2160jpg"
     ],
     [
      "appletv",
      "Apple TV 1920x1080",
      "https://is1.mzstatic.com/image/thumb/Video/v4/umc.cmc.zzz111/c1/img.jpg/1920x1080jpg"
     ],
     [
      "paramount",
      "Paramount+: Pilot",
      "https://img.pplus/every-thing/1.jpg"
     ],
     [
      "paramount",
      "Paramount+: Second",
      "https://img.pplus/every-thing/2.jpg"
     ],
     [
      "stan",
      "Stan: Pilot",
      "https://img.stan/every-stan/1.jpg"
     ],
     [
      "channel4",
      "Channel 4: Pilot",
      "https://img.c4/every-c4/1.jpg"
     ],
     [
      "disney",
      "Disney+: Pilot",
      "https://disney.images.edge.bamgrid.com/ripcut-delivery/v2/variant/disney/e11/compose?format=jpeg&width=1920&quality=100"
     ],
     [
      "bbc",
      "BBC: Series 1, Pilot",
      "https://ichef.bbci.co.uk/images/ic/1920x1080/img1s0000002.jpg"
     ],
     [
      "tvmaze",
      "TVmaze",
      "http://tvmaze/7/2"
     ]
    ],
    "notes": []
   },
   "cands_s2": {
    "errors": [],
    "list": [
     [
      "tmdb",
      "TMDB Pilot",
      "http://tmdb/115/2/2"
     ],
     [
      "appletv",
      "Apple TV 3840x2160",
      "https://is1.mzstatic.com/image/thumb/Video/v4/umc.cmc.zzz111/p1/img.jpg/3840x2160jpg"
     ],
     [
      "appletv",
      "Apple TV 1920x1080",
      "https://is1.mzstatic.com/image/thumb/Video/v4/umc.cmc.zzz111/c1/img.jpg/1920x1080jpg"
     ],
     [
      "paramount",
      "Paramount+: Pilot",
      "https://img.pplus/every-thing/1.jpg"
     ],
     [
      "paramount",
      "Paramount+: Second",
      "https://img.pplus/every-thing/2.jpg"
     ],
     [
      "disney",
      "Disney+: Second Return",
      "https://disney.images.edge.bamgrid.com/ripcut-delivery/v2/variant/disney/e22/compose?format=jpeg&width=1920&quality=100"
     ],
     [
      "bbc",
      "BBC: Series 2, Pilot",
      "https://ichef.bbci.co.uk/images/ic/1920x1080/img1t0000002.jpg"
     ],
     [
      "tvmaze",
      "TVmaze",
      "http://tvmaze/7/2"
     ]
    ],
    "notes": []
   },
   "kept": {
    "apple_resolved": {
     "id": "umc.cmc.zzz111",
     "key": "https://tv.apple.com/au/show/everything/umc.cmc.zzz111"
    }
   },
   "requests": [
    "https://tv.apple.com/api/uts/v3/shows/umc.cmc.zzz111/episodes?[('caller', 'web'), ('locale', 'en-AU'), ('nextToken', '0:100'), ('pfm', 'web'), ('sf', '143460'), ('utscf', 'u1'), ('utsk', 'key1'), ('v', '58')]",
    "https://www.bbc.co.uk/programmes/b0000002.json",
    "https://www.bbc.co.uk/programmes/b0000002/series.json",
    "https://www.bbc.co.uk/programmes/s0000002/episodes/guide",
    "https://www.bbc.co.uk/programmes/s0000002/episodes/guide?[('page', 2)]",
    "https://www.channel4.com/programmes/every-c4",
    "https://www.paramountplus.com/shows/every-thing/xhr/episodes/page/0/size/100/xs/0/season/1/",
    "https://www.stan.com.au/watch/every-stan/season-1"
   ],
   "show": {
    "apple_url": "https://tv.apple.com/au/show/everything/umc.cmc.zzz111",
    "bbc_url": "https://www.bbc.co.uk/programmes/b0000002",
    "c4_url": "https://www.channel4.com/programmes/every-c4",
    "cbs_slug": "",
    "disney_url": "https://www.disneyplus.com/en-au/browse/entity-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
    "hbo_url": "",
    "links": [
     {
      "label": "TMDB",
      "url": "https://www.themoviedb.org/tv/115"
     }
    ],
    "network_rule": "*",
    "network_used": "Netflix",
    "pplus_url": "https://www.paramountplus.com/shows/every-thing/",
    "sources": [
     "z",
     "tmdb",
     "tvmaze",
     "frame"
    ],
    "stan_url": "https://www.stan.com.au/watch/every-stan",
    "tip": "",
    "wikisimpsons": false
   }
  },
  "16": {
   "again": [],
   "auto": [
    "hbomax",
    "tmdb",
    "tvmaze"
   ],
   "cands": {
    "errors": [],
    "list": [
     [
      "tmdb",
      "TMDB Pilot",
      "http://tmdb/116/1/2"
     ],
     [
      "hbomax",
      "HBO Max: Pilot",
      "https://img.hbo/1.jpg?w=3840&h=100"
     ],
     [
      "tvmaze",
      "TVmaze",
      "http://tvmaze/7/2"
     ]
    ],
    "notes": []
   },
   "kept": {
    "hbo_resolved": {
     "id": "0a1b2c3d-1111-2222-3333-444455556666",
     "key": ""
    }
   },
   "requests": [
    "https://www.hbo.com/max"
   ],
   "show": {
    "apple_url": "",
    "bbc_url": "",
    "c4_url": "",
    "cbs_slug": "",
    "disney_url": "",
    "hbo_url": "",
    "links": [
     {
      "label": "TMDB",
      "url": "https://www.themoviedb.org/tv/116"
     }
    ],
    "network_rule": "*",
    "network_used": "Max",
    "pplus_url": "",
    "sources": [
     "z",
     "tmdb",
     "tvmaze",
     "frame"
    ],
    "stan_url": "",
    "tip": "",
    "wikisimpsons": false
   }
  },
  "17": {
   "again": [
    "https://www.hbo.com/broken-show"
   ],
   "auto": [
    "hbomax",
    "tmdb",
    "tvmaze"
   ],
   "cands": {
    "errors": [
     "HBO Max: boom"
    ],
    "list": [
     [
      "tmdb",
      "TMDB Pilot",
      "http://tmdb/117/1/2"
     ],
     [
      "tvmaze",
      "TVmaze",
      "http://tvmaze/7/2"
     ]
    ],
    "notes": []
   },
   "kept": {},
   "requests": [
    "https://www.hbo.com/broken-show"
   ],
   "show": {
    "apple_url": "",
    "bbc_url": "",
    "c4_url": "",
    "cbs_slug": "",
    "disney_url": "",
    "hbo_url": "",
    "links": [
     {
      "label": "TMDB",
      "url": "https://www.themoviedb.org/tv/117"
     }
    ],
    "network_rule": "HBO",
    "network_used": "HBO",
    "pplus_url": "",
    "sources": [
     "z",
     "hbomax",
     "tmdb",
     "tvmaze",
     "frame"
    ],
    "stan_url": "",
    "tip": "",
    "wikisimpsons": false
   }
  },
  "18": {
   "again": [],
   "auto": [
    "tmdb",
    "tvmaze"
   ],
   "cands": {
    "errors": [],
    "list": [
     [
      "tmdb",
      "TMDB Pilot",
      "http://tmdb/118/1/2"
     ],
     [
      "tvmaze",
      "TVmaze",
      "http://tvmaze/7/2"
     ]
    ],
    "notes": []
   },
   "kept": {},
   "requests": [],
   "show": {
    "apple_url": "",
    "bbc_url": "",
    "c4_url": "",
    "cbs_slug": "",
    "disney_url": "",
    "hbo_url": "",
    "links": [
     {
      "label": "TMDB",
      "url": "https://www.themoviedb.org/tv/118"
     }
    ],
    "network_rule": "Disney",
    "network_used": "Disney Channel",
    "pplus_url": "",
    "sources": [
     "z",
     "tmdb",
     "tvmaze",
     "frame"
    ],
    "stan_url": "",
    "tip": "Disney+: paste the show's Disney+ page in the show settings (only that page is read).",
    "wikisimpsons": false
   }
  },
  "19": {
   "again": [],
   "auto": [
    "stan",
    "tmdb",
    "tvmaze"
   ],
   "cands": {
    "errors": [],
    "list": [
     [
      "tmdb",
      "TMDB Pilot",
      "http://tmdb/119/1/2"
     ],
     [
      "stan",
      "Stan: Pilot",
      "https://img.stan/pasted-stan/1.jpg"
     ],
     [
      "tvmaze",
      "TVmaze",
      "http://tvmaze/7/2"
     ]
    ],
    "notes": []
   },
   "kept": {},
   "requests": [
    "https://www.stan.com.au/watch/pasted-stan/season-1"
   ],
   "show": {
    "apple_url": "",
    "bbc_url": "",
    "c4_url": "",
    "cbs_slug": "",
    "disney_url": "",
    "hbo_url": "",
    "links": [
     {
      "label": "TMDB",
      "url": "https://www.themoviedb.org/tv/119"
     }
    ],
    "network_rule": "*",
    "network_used": "Netflix",
    "pplus_url": "",
    "sources": [
     "z",
     "tmdb",
     "tvmaze",
     "frame"
    ],
    "stan_url": "https://www.stan.com.au/watch/pasted-stan",
    "tip": "",
    "wikisimpsons": false
   }
  },
  "2": {
   "again": [
    "https://simpsonswiki.com/w/api.php?[('action', 'parse'), ('format', 'json'), ('page', 'Pilot'), ('prop', 'images'), ('redirects', 1)]",
    "https://simpsonswiki.com/w/api.php?[('action', 'query'), ('format', 'json'), ('iiprop', 'url|size'), ('prop', 'imageinfo'), ('titles', 'File:Pilot_1.png|File:Small.jpg')]"
   ],
   "auto": [
    "tmdb",
    "tvmaze"
   ],
   "cands": {
    "errors": [],
    "list": [
     [
      "tmdb",
      "TMDB Pilot",
      "http://tmdb/102/1/2"
     ],
     [
      "tvmaze",
      "TVmaze",
      "http://tvmaze/7/2"
     ],
     [
      "wikisimpsons",
      "Wikisimpsons 1920x1080",
      "https://wiki/Pilot_1.png"
     ]
    ],
    "notes": []
   },
   "kept": {},
   "requests": [
    "https://simpsonswiki.com/w/api.php?[('action', 'parse'), ('format', 'json'), ('page', 'Pilot'), ('prop', 'images'), ('redirects', 1)]",
    "https://simpsonswiki.com/w/api.php?[('action', 'query'), ('format', 'json'), ('iiprop', 'url|size'), ('prop', 'imageinfo'), ('titles', 'File:Pilot_1.png|File:Small.jpg')]"
   ],
   "show": {
    "apple_url": "",
    "bbc_url": "",
    "c4_url": "",
    "cbs_slug": "",
    "disney_url": "",
    "hbo_url": "",
    "links": [
     {
      "label": "FOX",
      "url": "https://www.fox.com/the-simpsons/"
     },
     {
      "label": "TMDB",
      "url": "https://www.themoviedb.org/tv/102"
     }
    ],
    "network_rule": "*",
    "network_used": "FOX",
    "pplus_url": "",
    "sources": [
     "z",
     "tmdb",
     "tvmaze",
     "frame"
    ],
    "stan_url": "",
    "tip": "",
    "wikisimpsons": false
   }
  },
  "20": {
   "again": [],
   "auto": [
    "appletv",
    "tmdb",
    "tvmaze"
   ],
   "cands": {
    "errors": [],
    "list": [
     [
      "tmdb",
      "TMDB Nope",
      "http://tmdb/120/1/2"
     ],
     [
      "appletv",
      "Apple TV 3840x2160",
      "https://is1.mzstatic.com/image/thumb/Video/v4/umc.cmc.idoddtit/c2/img.jpg/3840x2160jpg"
     ],
     [
      "tvmaze",
      "TVmaze",
      "http://tvmaze/7/2"
     ]
    ],
    "notes": []
   },
   "kept": {
    "apple_resolved": {
     "id": "umc.cmc.idoddtit",
     "key": ""
    }
   },
   "requests": [
    "https://tv.apple.com/api/uts/v3/shows/umc.cmc.idoddtit/episodes?[('caller', 'web'), ('locale', 'en-AU'), ('nextToken', '0:100'), ('pfm', 'web'), ('sf', '143460'), ('utscf', 'u1'), ('utsk', 'key1'), ('v', '58')]",
    "https://tv.apple.com/us/search?term=Odd Title"
   ],
   "show": {
    "apple_url": "",
    "bbc_url": "",
    "c4_url": "",
    "cbs_slug": "",
    "disney_url": "",
    "hbo_url": "",
    "links": [
     {
      "label": "TMDB",
      "url": "https://www.themoviedb.org/tv/120"
     }
    ],
    "network_rule": "Apple TV",
    "network_used": "Apple TV+",
    "pplus_url": "",
    "sources": [
     "z",
     "appletv",
     "tmdb",
     "tvmaze",
     "frame"
    ],
    "stan_url": "",
    "tip": "",
    "wikisimpsons": false
   }
  },
  "21": {
   "again": [],
   "auto": [
    "channel4",
    "tmdb",
    "tvmaze"
   ],
   "cands": {
    "errors": [],
    "list": [
     [
      "tmdb",
      "TMDB Pilot",
      "http://tmdb/121/1/2"
     ],
     [
      "channel4",
      "Channel 4: Pilot",
      "https://img.c4/typed-slug/1.jpg"
     ],
     [
      "tvmaze",
      "TVmaze",
      "http://tvmaze/7/2"
     ]
    ],
    "notes": []
   },
   "kept": {},
   "requests": [
    "https://www.channel4.com/programmes/typed-slug"
   ],
   "show": {
    "apple_url": "",
    "bbc_url": "",
    "c4_url": "https://www.channel4.com/programmes/typed-slug",
    "cbs_slug": "",
    "disney_url": "",
    "hbo_url": "",
    "links": [
     {
      "label": "TMDB",
      "url": "https://www.themoviedb.org/tv/121"
     }
    ],
    "network_rule": "Channel 4",
    "network_used": "Channel 4",
    "pplus_url": "",
    "sources": [
     "z",
     "channel4",
     "tmdb",
     "tvmaze",
     "frame"
    ],
    "stan_url": "",
    "tip": "Channel 4 images: paste the show's channel4.com/programmes page in the show settings if its title differs.",
    "wikisimpsons": false
   }
  },
  "22": {
   "again": [],
   "auto": [
    "hbomax",
    "tmdb",
    "tvmaze"
   ],
   "cands": {
    "errors": [],
    "list": [
     [
      "tmdb",
      "TMDB Pilot",
      "http://tmdb/122/1/2"
     ],
     [
      "hbomax",
      "HBO Max: Pilot",
      "https://img.hbo/1.jpg?w=3840&h=100"
     ],
     [
      "tvmaze",
      "TVmaze",
      "http://tvmaze/7/2"
     ]
    ],
    "notes": []
   },
   "kept": {
    "hbo_resolved": {
     "id": "0a1b2c3d-1111-2222-3333-444455556666",
     "key": "https://www.hbomax.com/shows/some-name/0a1b2c3d-1111-2222-3333-444455556666"
    }
   },
   "requests": [],
   "show": {
    "apple_url": "",
    "bbc_url": "",
    "c4_url": "",
    "cbs_slug": "",
    "disney_url": "",
    "hbo_url": "https://www.hbomax.com/shows/some-name/0a1b2c3d-1111-2222-3333-444455556666",
    "links": [
     {
      "label": "TMDB",
      "url": "https://www.themoviedb.org/tv/122"
     }
    ],
    "network_rule": "*",
    "network_used": "Netflix",
    "pplus_url": "",
    "sources": [
     "z",
     "tmdb",
     "tvmaze",
     "frame"
    ],
    "stan_url": "",
    "tip": "",
    "wikisimpsons": false
   }
  },
  "3": {
   "again": [],
   "auto": [
    "tmdb",
    "tvmaze"
   ],
   "cands": {
    "errors": [],
    "list": [
     [
      "tmdb",
      "TMDB Pilot",
      "http://tmdb/103/1/2"
     ],
     [
      "tvmaze",
      "TVmaze",
      "http://tvmaze/7/2"
     ]
    ],
    "notes": []
   },
   "kept": {},
   "requests": [],
   "show": {
    "apple_url": "",
    "bbc_url": "",
    "c4_url": "",
    "cbs_slug": "",
    "disney_url": "",
    "hbo_url": "",
    "links": [
     {
      "label": "TMDB",
      "url": "https://www.themoviedb.org/tv/103"
     }
    ],
    "network_rule": "*",
    "network_used": "Netflix",
    "pplus_url": "",
    "sources": [
     "z",
     "tmdb",
     "tvmaze",
     "frame"
    ],
    "stan_url": "",
    "tip": "",
    "wikisimpsons": false
   }
  },
  "4": {
   "again": [
    "https://www.cbs.com/shows/sweet/xhr/episodes/page/0/size/50/xs/0/season/1/"
   ],
   "auto": [
    "paramount",
    "cbs",
    "tmdb",
    "tvmaze"
   ],
   "cands": {
    "errors": [],
    "list": [
     [
      "tmdb",
      "TMDB Pilot",
      "http://tmdb/104/1/2"
     ],
     [
      "paramount",
      "Paramount+: Pilot",
      "https://img.pplus/sweet-show/1.jpg"
     ],
     [
      "paramount",
      "Paramount+: Second",
      "https://img.pplus/sweet-show/2.jpg"
     ],
     [
      "tvmaze",
      "TVmaze",
      "http://tvmaze/7/2"
     ],
     [
      "cbs",
      "CBS: Second",
      "https://img.cbs/sweet/2.jpg"
     ]
    ],
    "notes": []
   },
   "kept": {},
   "requests": [
    "https://www.cbs.com/shows/sweet/xhr/episodes/page/0/size/50/xs/0/season/1/",
    "https://www.paramountplus.com/shows/sweet-show/xhr/episodes/page/0/size/100/xs/0/season/1/"
   ],
   "show": {
    "apple_url": "",
    "bbc_url": "",
    "c4_url": "",
    "cbs_slug": "sweet",
    "disney_url": "",
    "hbo_url": "",
    "links": [
     {
      "label": "TMDB",
      "url": "https://www.themoviedb.org/tv/104"
     }
    ],
    "network_rule": "Paramount",
    "network_used": "Paramount+",
    "pplus_url": "",
    "sources": [
     "z",
     "paramount",
     "cbs",
     "tmdb",
     "tvmaze",
     "frame"
    ],
    "stan_url": "",
    "tip": "",
    "wikisimpsons": false
   }
  },
  "5": {
   "again": [
    "https://www.cbs.com/shows/oddslug/xhr/episodes/page/0/size/50/xs/0/season/1/"
   ],
   "auto": [
    "cbs",
    "tmdb",
    "tvmaze"
   ],
   "cands": {
    "errors": [],
    "list": [
     [
      "tmdb",
      "TMDB Pilot",
      "http://tmdb/105/1/2"
     ],
     [
      "tvmaze",
      "TVmaze",
      "http://tvmaze/7/2"
     ],
     [
      "cbs",
      "CBS: Second",
      "https://img.cbs/oddslug/2.jpg"
     ]
    ],
    "notes": []
   },
   "kept": {},
   "requests": [
    "https://www.cbs.com/shows/oddslug/xhr/episodes/page/0/size/50/xs/0/season/1/"
   ],
   "show": {
    "apple_url": "",
    "bbc_url": "",
    "c4_url": "",
    "cbs_slug": "oddslug",
    "disney_url": "",
    "hbo_url": "",
    "links": [
     {
      "label": "TMDB",
      "url": "https://www.themoviedb.org/tv/105"
     }
    ],
    "network_rule": "*",
    "network_used": "Netflix",
    "pplus_url": "",
    "sources": [
     "z",
     "tmdb",
     "tvmaze",
     "frame"
    ],
    "stan_url": "",
    "tip": "",
    "wikisimpsons": false
   }
  },
  "6": {
   "again": [
    "https://simpsonswiki.com/w/api.php?[('action', 'parse'), ('format', 'json'), ('page', 'Pilot'), ('prop', 'images'), ('redirects', 1)]",
    "https://simpsonswiki.com/w/api.php?[('action', 'query'), ('format', 'json'), ('iiprop', 'url|size'), ('prop', 'imageinfo'), ('titles', 'File:Pilot_1.png|File:Small.jpg')]",
    "https://www.cbs.com/shows/wannabe/xhr/episodes/page/0/size/50/xs/0/season/1/"
   ],
   "auto": [
    "cbs",
    "tmdb",
    "tvmaze"
   ],
   "cands": {
    "errors": [],
    "list": [
     [
      "tmdb",
      "TMDB Pilot",
      "http://tmdb/106/1/2"
     ],
     [
      "tvmaze",
      "TVmaze",
      "http://tvmaze/7/2"
     ],
     [
      "cbs",
      "CBS: Second",
      "https://img.cbs/wannabe/2.jpg"
     ],
     [
      "wikisimpsons",
      "Wikisimpsons 1920x1080",
      "https://wiki/Pilot_1.png"
     ]
    ],
    "notes": []
   },
   "kept": {},
   "requests": [
    "https://simpsonswiki.com/w/api.php?[('action', 'parse'), ('format', 'json'), ('page', 'Pilot'), ('prop', 'images'), ('redirects', 1)]",
    "https://simpsonswiki.com/w/api.php?[('action', 'query'), ('format', 'json'), ('iiprop', 'url|size'), ('prop', 'imageinfo'), ('titles', 'File:Pilot_1.png|File:Small.jpg')]",
    "https://www.cbs.com/shows/wannabe/xhr/episodes/page/0/size/50/xs/0/season/1/"
   ],
   "show": {
    "apple_url": "",
    "bbc_url": "",
    "c4_url": "",
    "cbs_slug": "wannabe",
    "disney_url": "",
    "hbo_url": "",
    "links": [
     {
      "label": "CBS",
      "url": "https://www.cbs.com/shows/wannabe/"
     },
     {
      "label": "TMDB",
      "url": "https://www.themoviedb.org/tv/106"
     }
    ],
    "network_rule": "CBS",
    "network_used": "CBS All Access",
    "pplus_url": "",
    "sources": [
     "z",
     "cbs",
     "tmdb",
     "tvmaze",
     "frame"
    ],
    "stan_url": "",
    "tip": "CBS stills: set the show's CBS slug (the part after cbs.com/shows/).",
    "wikisimpsons": false
   }
  },
  "7": {
   "again": [],
   "auto": [
    "appletv",
    "tmdb",
    "tvmaze"
   ],
   "cands": {
    "errors": [],
    "list": [
     [
      "tmdb",
      "TMDB Pilot",
      "http://tmdb/107/1/2"
     ],
     [
      "appletv",
      "Apple TV 3840x2160",
      "https://is1.mzstatic.com/image/thumb/Video/v4/umc.cmc.idapples/p1/img.jpg/3840x2160jpg"
     ],
     [
      "appletv",
      "Apple TV 1920x1080",
      "https://is1.mzstatic.com/image/thumb/Video/v4/umc.cmc.idapples/c1/img.jpg/1920x1080jpg"
     ],
     [
      "tvmaze",
      "TVmaze",
      "http://tvmaze/7/2"
     ]
    ],
    "notes": []
   },
   "kept": {
    "apple_resolved": {
     "id": "umc.cmc.idapples",
     "key": ""
    }
   },
   "requests": [
    "https://tv.apple.com/api/uts/v3/shows/umc.cmc.idapples/episodes?[('caller', 'web'), ('locale', 'en-AU'), ('nextToken', '0:100'), ('pfm', 'web'), ('sf', '143460'), ('utscf', 'u1'), ('utsk', 'key1'), ('v', '58')]",
    "https://tv.apple.com/us/search?term=Apple Show",
    "https://tv.apple.com/us/show/x/umc.cmc.idapples"
   ],
   "show": {
    "apple_url": "",
    "bbc_url": "",
    "c4_url": "",
    "cbs_slug": "",
    "disney_url": "",
    "hbo_url": "",
    "links": [
     {
      "label": "TMDB",
      "url": "https://www.themoviedb.org/tv/107"
     }
    ],
    "network_rule": "Apple TV",
    "network_used": "Apple TV+",
    "pplus_url": "",
    "sources": [
     "z",
     "appletv",
     "tmdb",
     "tvmaze",
     "frame"
    ],
    "stan_url": "",
    "tip": "",
    "wikisimpsons": false
   }
  },
  "8": {
   "again": [],
   "auto": [
    "hbomax",
    "tmdb",
    "tvmaze"
   ],
   "cands": {
    "errors": [],
    "list": [
     [
      "tmdb",
      "TMDB Pilot",
      "http://tmdb/108/1/2"
     ],
     [
      "hbomax",
      "HBO Max: Pilot",
      "https://img.hbo/1.jpg?w=3840&h=100"
     ],
     [
      "tvmaze",
      "TVmaze",
      "http://tvmaze/7/2"
     ]
    ],
    "notes": []
   },
   "kept": {
    "hbo_resolved": {
     "id": "0a1b2c3d-1111-2222-3333-444455556666",
     "key": ""
    }
   },
   "requests": [
    "https://www.hbo.com/max-show",
    "https://www.hbomax.com/show/0a1b2c3d-1111-2222-3333-444455556666/s1"
   ],
   "show": {
    "apple_url": "",
    "bbc_url": "",
    "c4_url": "",
    "cbs_slug": "",
    "disney_url": "",
    "hbo_url": "",
    "links": [
     {
      "label": "TMDB",
      "url": "https://www.themoviedb.org/tv/108"
     }
    ],
    "network_rule": "HBO",
    "network_used": "HBO",
    "pplus_url": "",
    "sources": [
     "z",
     "hbomax",
     "tmdb",
     "tvmaze",
     "frame"
    ],
    "stan_url": "",
    "tip": "",
    "wikisimpsons": false
   }
  },
  "9": {
   "again": [],
   "auto": [
    "paramount",
    "tmdb",
    "tvmaze"
   ],
   "cands": {
    "errors": [],
    "list": [
     [
      "tmdb",
      "TMDB Pilot",
      "http://tmdb/109/1/2"
     ],
     [
      "paramount",
      "Paramount+: Pilot",
      "https://img.pplus/comedy-show/1.jpg"
     ],
     [
      "paramount",
      "Paramount+: Second",
      "https://img.pplus/comedy-show/2.jpg"
     ],
     [
      "tvmaze",
      "TVmaze",
      "http://tvmaze/7/2"
     ]
    ],
    "notes": []
   },
   "kept": {},
   "requests": [
    "https://www.paramountplus.com/shows/comedy-show/xhr/episodes/page/0/size/100/xs/0/season/1/"
   ],
   "show": {
    "apple_url": "",
    "bbc_url": "",
    "c4_url": "",
    "cbs_slug": "",
    "disney_url": "",
    "hbo_url": "",
    "links": [
     {
      "label": "TMDB",
      "url": "https://www.themoviedb.org/tv/109"
     }
    ],
    "network_rule": "Comedy Central",
    "network_used": "Comedy Central",
    "pplus_url": "",
    "sources": [
     "z",
     "paramount",
     "tmdb",
     "tvmaze",
     "frame"
    ],
    "stan_url": "",
    "tip": "Comedy Central shows are looked up on Paramount+ by title; paste the show's Paramount+ page in the show settings if that fails.",
    "wikisimpsons": false
   }
  }
 },
 "table": [
  {
   "links": [
    {
     "label": "CBS",
     "url": "https://www.cbs.com/shows/{cbs}/"
    }
   ],
   "match": "CBS",
   "sources": [
    "z",
    "cbs",
    "tmdb",
    "tvmaze",
    "frame"
   ],
   "tip": "CBS stills: set the show's CBS slug (the part after cbs.com/shows/)."
  },
  {
   "links": [],
   "match": "Paramount",
   "sources": [
    "z",
    "paramount",
    "cbs",
    "tmdb",
    "tvmaze",
    "frame"
   ],
   "tip": ""
  },
  {
   "links": [],
   "match": "Comedy Central",
   "sources": [
    "z",
    "paramount",
    "tmdb",
    "tvmaze",
    "frame"
   ],
   "tip": "Comedy Central shows are looked up on Paramount+ by title; paste the show's Paramount+ page in the show settings if that fails."
  },
  {
   "links": [],
   "match": "HBO",
   "sources": [
    "z",
    "hbomax",
    "tmdb",
    "tvmaze",
    "frame"
   ],
   "tip": ""
  },
  {
   "links": [],
   "match": "Apple TV",
   "sources": [
    "z",
    "appletv",
    "tmdb",
    "tvmaze",
    "frame"
   ],
   "tip": ""
  },
  {
   "links": [],
   "match": "Channel 4",
   "sources": [
    "z",
    "channel4",
    "tmdb",
    "tvmaze",
    "frame"
   ],
   "tip": "Channel 4 images: paste the show's channel4.com/programmes page in the show settings if its title differs."
  },
  {
   "links": [],
   "match": "BBC",
   "sources": [
    "z",
    "bbc",
    "tmdb",
    "tvmaze",
    "frame"
   ],
   "tip": "BBC images: found by the show's exact title on the BBC A to Z; paste its bbc.co.uk/programmes page in the show settings if that fails."
  },
  {
   "links": [],
   "match": "Disney",
   "sources": [
    "z",
    "tmdb",
    "tvmaze",
    "frame"
   ],
   "tip": "Disney+: paste the show's Disney+ page in the show settings (only that page is read)."
  },
  {
   "links": [],
   "match": "*",
   "sources": [
    "z",
    "tmdb",
    "tvmaze",
    "frame"
   ],
   "tip": ""
  }
 ],
 "width": {
  "measured": [
   [
    "appletv",
    "Apple TV 1920x1080",
    1920,
    1080
   ],
   [
    "hbomax",
    "HBO Max: Pilot",
    1920,
    1080
   ],
   [
    "tmdb",
    "TMDB 100x50",
    100,
    50
   ],
   [
    "appletv",
    "Apple TV 1x1",
    1,
    1
   ]
  ],
  "not measured": [
   [
    "appletv",
    "Apple TV",
    0,
    0
   ],
   [
    "hbomax",
    "HBO Max: Pilot",
    0,
    0
   ],
   [
    "tmdb",
    "TMDB 100x50",
    100,
    50
   ],
   [
    "appletv",
    "Apple TV 1x1",
    1,
    1
   ]
  ]
 }
}
""")

if __name__ == "__main__" and "--record" in sys.argv:
    full = snapshot(deep=True)
    full["width"] = width_handling()
    print(json.dumps(full, indent=1, sort_keys=True))
    sys.exit(0)

ALL = ("cbs", "wikisimpsons", "appletv", "hbomax", "paramount", "stan", "channel4", "bbc", "disney")  # in the order of their `order` numbers
PLUGGED = [p for p in ALL if plugins is not None and plugins.get(p) is not None]  # the ones that are plugins in this tree
if plugins is not None and plugins.get("titlecards") is not None:  # the later, video-frame source: these recordings are of the nine site sources only (scripts/test_titlecards_video.py)
    plugins.set_enabled("titlecards", False)
SEVEN = ("appletv", "hbomax", "paramount", "stan", "channel4", "bbc", "disney")
NAME = {"cbs": "CBS", "wikisimpsons": "Wikisimpsons", "appletv": "Apple TV", "hbomax": "HBO Max", "paramount": "Paramount+", "stan": "Stan",
        "channel4": "Channel 4", "bbc": "BBC", "disney": "Disney+"}
FIELD = {"cbs": "cbs_slug", "wikisimpsons": "wikisimpsons", "appletv": "apple_url", "hbomax": "hbo_url", "paramount": "pplus_url", "stan": "stan_url",
         "channel4": "c4_url", "bbc": "bbc_url", "disney": "disney_url"}
HOST = {"cbs": "cbs.com", "wikisimpsons": "simpsonswiki", "appletv": "apple.com", "hbomax": "hbo", "paramount": "paramountplus.com", "stan": "stan.com.au",
        "channel4": "channel4.com", "bbc": "bbc.co.uk", "disney": "disneyplus.com"}
OWNER = {"CBS": "cbs", "Paramount": "paramount", "Comedy Central": "paramount", "HBO": "hbomax", "Apple TV": "appletv", "Channel 4": "channel4",
         "BBC": "bbc", "Disney": "disney"}  # a network row belongs to the plugin that made it: it goes when the plugin is off
ORD = {"cbs": 100, "wikisimpsons": 110, "appletv": 20, "hbomax": 30, "paramount": 40, "stan": 50, "channel4": 60, "bbc": 80, "disney": 70}
STAR = {"match": "*", "sources": ["z", "tmdb", "tvmaze", "frame"], "tip": "", "links": [{"label": "TMDB", "url": "https://www.themoviedb.org/tv/{tmdb}"}]}
NOTE = "{} images need the {} plugin; turn it on in Settings → Plugins"
# when a show would use each source, as the old core code decided (from the network, the title or the saved setting); notes follow the same rule
USES = {"cbs": lambda net, title, cfg: "cbs" in net or "paramount" in net or bool(cfg.get("cbs_slug")),
        "wikisimpsons": lambda net, title, cfg: "simpsons" in title.lower(),  # (the old code never looked at the saved flag)
        "appletv": lambda net, title, cfg: "apple tv" in net or bool(cfg.get("apple_url")),
        "hbomax": lambda net, title, cfg: "hbo" in net or bool(cfg.get("hbo_url")),
        "paramount": lambda net, title, cfg: "paramount" in net or "comedy central" in net or bool(cfg.get("pplus_url")),
        "stan": lambda net, title, cfg: net == "stan" or bool(cfg.get("stan_url")),
        "channel4": lambda net, title, cfg: "channel 4" in net or bool(cfg.get("c4_url")),
        "bbc": lambda net, title, cfg: "bbc" in net or bool(cfg.get("bbc_url")),
        "disney": lambda net, title, cfg: bool(cfg.get("disney_url"))}


def tmdb_link(sid):
    return {"label": "TMDB", "url": f"https://www.themoviedb.org/tv/{100 + int(sid)}"}  # api_show fills in the show's TMDB id (100 + id here)


def strip_deep(snap):
    """What the later phases compare: no request lists and no kept ids (the caches from the first pass make those differ), no size handling."""
    s = copy.deepcopy(snap)
    s.pop("width", None)
    for sh in s["shows"].values():
        for k in ("requests", "again", "kept"):
            sh.pop(k, None)
    return s


def table_view(rows):
    """The network table. While some of the sources are still written into the core their rows sit where the core keeps them, so the
    order is compared only once all seven are plugins."""
    return rows if all(p in PLUGGED for p in SEVEN) else sorted(rows, key=lambda r: r["match"])


def expect(base, off):
    """What the pages say with the plugins in `off` switched off: BEFORE's snapshot, minus their sources, their network rows, the settings
    they own, plus a plain note for each show that would have used them."""
    want = copy.deepcopy(base)
    for k in off:
        want["names"].pop(k, None)
    gone = lambda match: OWNER.get(match) in off  # noqa: E731
    for name, r in list(want["rules"].items()):
        r["sources"] = [x for x in r["sources"] if x not in off]
        if gone(r["match"]):  # the row belonged to a plugin that is off: the catch-all row answers instead
            want["rules"][name] = dict(STAR)
    want["table"] = [dict(r, sources=[x for x in r["sources"] if x not in off]) for r in want["table"] if not gone(r["match"])]
    for sid, sh in want["shows"].items():
        net, title = sh["show"]["network_used"].lower(), SERIES[int(sid)]["title"]
        cfg = M.show_cfg(int(sid))
        notes = [NOTE.format(NAME[p], NAME[p]) for p in sorted(off, key=lambda p: (ORD[p], p)) if USES[p](net, title, cfg)]
        for key in [k for k in sh if k.startswith("cands")]:
            sh[key]["list"] = [c for c in sh[key]["list"] if c[0] not in off]
            sh[key]["notes"] = notes
            sh[key]["errors"] = [e for e in sh[key]["errors"] if not any(e.startswith(NAME[p] + ":") for p in off)]  # its failure goes with it
        sh["auto"] = [x for x in sh["auto"] if x not in off]
        b = sh["show"]
        for p in off:
            b[FIELD[p]] = None  # a plugin's settings are not reported while it is off
        b["sources"] = [x for x in b["sources"] if x not in off]
        if gone(b["network_rule"]):
            b.update(sources=STAR["sources"], tip="", network_rule="*", links=[tmdb_link(sid)])
            if sid == "1":  # TMDB's homepage (cbs.com/shows/ncis/) is no longer a plugin's CBS link, so it shows as the show's own link
                b["links"] = [{"label": "CBS", "url": HOME[1]}, tmdb_link(sid)]
    return want


def same(label, got, want):
    check(label + ": names, rules and table", {"names": got["names"], "rules": got["rules"], "table": table_view(got["table"])},
          {"names": want["names"], "rules": want["rules"], "table": table_view(want["table"])})
    for sid in SERIES:
        check(f"{label}, show {sid} ({SERIES[sid]['title']})", got["shows"][str(sid)], want["shows"][str(sid)])


# 1. every plugin on: exactly what it was (the plugin sources have a name in the names list, as before)
want_on = copy.deepcopy(BEFORE)
# The one deliberate difference in the names: the old SOURCE_NAMES had no Wikisimpsons, so Automatic cards showed its raw id "wikisimpsons";
# now it says "Wikisimpsons". Every other plugin source had its name before and must keep it.
check("the old names had every plugin source but Wikisimpsons, under the same names", {k: v for k, v in NAME.items() if BEFORE["names"].get(k) != v}, {"wikisimpsons": "Wikisimpsons"})
want_on["names"]["wikisimpsons"] = "Wikisimpsons"
got_on = snapshot(deep=True)
got_on["width"] = width_handling()
check("size handling (Apple TV's label says the size that was measured)", got_on.pop("width"), want_on.pop("width"))
same("all on, same as before", got_on, want_on)
check("the recorded pictures are not empty (every site's stand-in was read)",
      sorted({c[0] for sh in got_on["shows"].values() for c in sh["cands"]["list"]}),
      ["appletv", "bbc", "cbs", "channel4", "disney", "hbomax", "paramount", "stan", "tmdb", "tvmaze", "wikisimpsons"])
got_on = strip_deep(got_on)
want_on = strip_deep(want_on)

# 2. a plugin switched off: its source vanishes with a plain note, nothing else changes, and its site is never asked
for off in [list(PLUGGED)] + [[p] for p in PLUGGED]:
    for pid in off:
        plugins.set_enabled(pid, False)
    CALLS.clear()
    got_off = strip_deep(snapshot(deep=False))
    asked = [c for c in CALLS if any(HOST[p] in c for p in off)]
    for pid in off:
        plugins.set_enabled(pid, True)
    label = "all " + str(len(off)) + " off" if len(off) > 1 else off[0] + " off"
    same(label, got_off, expect(want_on, set(off)))
    check(label + ": no request to its site", asked, [])
back = strip_deep(snapshot(deep=False))
check("switched back on: as before", dict(back, table=table_view(back["table"])), dict(want_on, table=table_view(want_on["table"])))

if PLUGGED:
    # 3. the plugin pieces the show page reads
    from starlette.testclient import TestClient  # noqa: E402
    M.setup.is_complete = lambda: True  # about these routes, not first-run setup
    c = TestClient(M.app, headers={"X-CardForge": "1"})
    rows = {r["id"]: r for r in c.get("/api/plugins/sources").json()}
    check("GET /api/plugins/sources lists them all, in list order",
          [(r["id"], r["name"], r["plugin"], r["plugin_name"], r["order"]) for r in c.get("/api/plugins/sources").json()],
          [(p, NAME[p], p, NAME[p], ORD[p]) for p in sorted(PLUGGED, key=lambda p: (ORD[p], p))])
    check("CBS row data", (rows["cbs"]["networks"], rows["cbs"]["fields"], rows["cbs"]["links"], rows["cbs"]["url_field"]),
          (["CBS", "Paramount"], {"cbs_slug": ""}, [{"label": "CBS", "url": "https://www.cbs.com/shows/{cbs}/"}], None))
    check("the plugins list says what each provides", sorted((p["id"], p["provides"][0]) for p in c.get("/api/plugins").json() if p["id"] in PLUGGED),
          sorted((p, "Finds episode pictures on " + NAME[p] + ".") for p in PLUGGED))
    plugins.set_enabled("cbs", False)
    check("a plugin that is off is not offered", [r["id"] for r in c.get("/api/plugins/sources").json() if r["id"] == "cbs"], [])
    plugins.set_enabled("cbs", True)
    SH.put_show(5, {"cbs_slug": "other", "wikisimpsons": True})
    check("show settings keep the plugin's fields while it is on", (M.show_cfg(5)["cbs_slug"], M.show_cfg(5)["wikisimpsons"]), ("other", True))
    plugins.set_enabled("cbs", False)
    SH.put_show(5, {"cbs_slug": "ignored"})
    check("show settings ignore the fields of a plugin that is off", M.show_cfg(5)["cbs_slug"], "other")
    plugins.set_enabled("cbs", True)
    M.save_show_cfg(5, {"cbs_slug": "oddslug"})

    # the setting names the core owns: plugins.CORE_SHOW_KEYS must hold everything GET and PUT /api/show/{id} use themselves
    plugin_keys = set(plugins.show_fields({}))
    got_keys = set(SH.api_show(1)) - plugin_keys
    check("every key GET /api/show/{id} reports on its own is in plugins.CORE_SHOW_KEYS", sorted(got_keys - plugins.CORE_SHOW_KEYS), [])
    check("every setting PUT /api/show/{id} accepts on its own is in plugins.CORE_SHOW_KEYS", sorted(set(SH.SHOW_PUT_KEYS) - plugins.CORE_SHOW_KEYS), [])
    check("no plugin setting uses a core name", sorted(plugin_keys & plugins.CORE_SHOW_KEYS), [])

    # Wikisimpsons: only a title with "simpsons" asks the wiki; the saved flag on another show changes nothing (as before the plugin)
    M.save_show_cfg(3, {"wikisimpsons": True})
    CALLS.clear()
    flagged = cands(3)
    check("a show with the Wikisimpsons flag but no Simpsons in its title does not ask the wiki",
          ([c_[0] for c_ in flagged["list"]], [c_ for c_ in CALLS if "simpsonswiki" in c_]), (["tmdb", "tvmaze"], []))
    plugins.set_enabled("wikisimpsons", False)
    check("and is not told the plugin is needed while it is off", cands(3)["notes"], [])
    check("a Simpsons show is", cands(2)["notes"], [NOTE.format("Wikisimpsons", "Wikisimpsons")])
    plugins.set_enabled("wikisimpsons", True)
    CALLS.clear()
    check("a title with Simpsons still asks it", ("wikisimpsons" in [c_[0] for c_ in cands(2)["list"]], any("simpsonswiki" in c_ for c_ in CALLS)), (True, True))
    M.save_show_cfg(3, {})

    # the paste-a-link panel: what show.js held for each service before the move (label, key, host and path patterns, example, many)
    OLD_PANEL = {
        "appletv": ("Apple TV", "apple_url", r"(^|\.)tv\.apple\.com$", r"umc\.cmc\.[a-z0-9]+", "tv.apple.com/…/show/…/umc.cmc.…", False, "tv.apple.com"),
        "hbomax": ("HBO Max", "hbo_url", r"(^|\.)hbomax\.com$", r"\/shows?\/(?:[a-z0-9-]+\/)?[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
                   "hbomax.com/shows/…", False, "hbomax.com"),
        "paramount": ("Paramount+", "pplus_url", r"(^|\.)paramountplus\.com$", r"\/shows\/[a-z0-9-]+", "paramountplus.com/shows/…", False, "paramountplus.com"),
        "disney": ("Disney+", "disney_url", r"(^|\.)disneyplus\.com$", r"\/browse\/entity-[0-9a-f-]+", "disneyplus.com/…/browse/entity-…", True, "disneyplus.com"),
        "bbc": ("BBC", "bbc_url", r"(^|\.)bbc\.co\.uk$", r"\/(?:programmes|iplayer\/episodes?)\/(?:[a-z0-9-]+\/)?[a-z0-9]{8}", "bbc.co.uk/programmes/…", False, "bbc.co.uk"),
        "channel4": ("Channel 4", "c4_url", r"(^|\.)channel4\.com$", r"\/programmes\/[a-z0-9-]+", "channel4.com/programmes/…", False, "channel4.com"),
        "stan": ("Stan", "stan_url", r"(^|\.)stan\.com\.au$", r"\/watch\/[a-z0-9-]+", "stan.com.au/watch/…", False, "stan.com.au"),
    }
    ROW = ("appletv", "hbomax", "paramount", "disney", "bbc", "channel4", "stan")  # the order the saved links were listed in
    LIST = ("appletv", "hbomax", "paramount", "channel4", "bbc", "disney", "stan")  # the order of "paste a link from A, B or C"
    done = [p for p in SEVEN if p in PLUGGED]
    for p in done:
        u = rows[p]["url_field"]
        label, key, host, ok, eg, many, site = OLD_PANEL[p]
        check(f"{p}: the paste-a-link box says what it said", (u["label"], u["key"], u["example"], u["many"], u["site"]), (label, key, eg, many, site))
        check(f"{p}: its settings key", list(rows[p]["fields"]), [key])
    check("the saved links are listed in the old order", sorted(done, key=lambda p: rows[p]["url_field"].get("row", 0)), [p for p in ROW if p in done])
    check("the site list reads in the old order", sorted(done, key=lambda p: rows[p]["url_field"].get("list", 0)), [p for p in LIST if p in done])
    # the address patterns act the same: the old ones and the plugins' ones are run by node on the same addresses
    import subprocess  # noqa: E402
    hosts = ["tv.apple.com", "www.tv.apple.com", "xtv.apple.com", "hbomax.com", "play.hbomax.com", "paramountplus.com", "www.paramountplus.com", "disneyplus.com",
             "bbc.co.uk", "www.bbc.co.uk", "channel4.com", "stan.com.au", "www.stan.com.au", "example.com", "stan.com", "bbc.com", "apple.com"]
    paths = ["/au/show/x/umc.cmc.abc", "/shows/abc-def", "/shows/some-name/0a1b2c3d-1111-2222-3333-444455556666", "/show/0a1b2c3d-1111-2222-3333-444455556666",
             "/en-au/browse/entity-abc-123", "/programmes/b0000001", "/iplayer/episodes/b0000001", "/iplayer/episode/foo/b0000001", "/iplayer/episodes/foo-bar/b0000001",
             "/programmes/abc", "/watch/foo-bar", "/", "/au/search", "/shows/", "/watch/"]
    js = ("const [oldp, newp, hosts, paths] = JSON.parse(process.argv[1]);"
          "const run = (p) => hosts.map(h => paths.map(x => [new RegExp(p.host).test(h), new RegExp(p.ok, 'i').test(x)]));"
          "console.log(JSON.stringify([oldp.map(run), newp.map(run)]));")
    try:
        old = [{"host": OLD_PANEL[p][2], "ok": OLD_PANEL[p][3]} for p in done]
        new = [{"host": rows[p]["url_field"]["host"], "ok": rows[p]["url_field"]["ok"]} for p in done]
        res = json.loads(subprocess.run(["node", "-e", js, json.dumps([old, new, hosts, paths])], capture_output=True, text=True, check=True).stdout)
        check("the address patterns of the plugins match exactly what the old ones matched (node, every host and path)", res[1], res[0])
    except (OSError, subprocess.CalledProcessError) as ex:
        print("skip  address patterns (node is not available):", ex.__class__.__name__)

    # a made-up plugin with every part: the paste-a-link box, ids, its own use rule, the network table, hooks and ordering
    from fastapi import FastAPI  # noqa: E402
    dirs = os.path.join(tmp, "p")
    for pid, py in {"stand": """
def register(api):
    def stills(ctx, season, episode, title):
        return [api.cand("stand", "http://stand/%s/%s" % (ctx.id, episode), "Stand: " + title)]
    api.image_source("stand", "Stand", stills, order=5, auto_order=45,
        networks=("Standnet", "Paramount", {"match": "Standtwo", "tip": "Own tip", "rank": 3, "listed": False}, {"match": "Nothere", "create": False}),
        fields={"stand_url": ""},
        url_field={"key": "stand_url", "label": "Stand", "host": r"(^|\\.)stand\\.example$", "ok": "/show/[a-z]+", "example": "stand.example/show/…",
                   "nets": ["stand", "=exact"], "row": 5, "list": 6},
        find_id=lambda ctx: ctx.kept("stand_id") or ctx.cfg.get("stand_url") and ctx.cfg["stand_url"].rsplit("/", 1)[-1],
        relabel=lambda cand, w, h: "Stand %dx%d" % (w, h),
        tip="Stand tip", links=({"label": "Stand", "url": "https://stand.example/{stand}"},))
"""}.items():
        os.makedirs(os.path.join(dirs, pid))
        json.dump({"id": pid, "name": "Stand In", "version": "1", "api": 1, "provides": ["an image source: Stand"]}, open(os.path.join(dirs, pid, "plugin.json"), "w"))
        open(os.path.join(dirs, pid, "plugin.py"), "w").write(py)
    real_dirs = [(extplugins.baseline(), "built in")]
    from app import pluginsafety  # noqa: E402
    plugins.trust("stand", pluginsafety.fingerprint(os.path.join(dirs, "stand")))  # an added plugin is only loaded once it is trusted and switched on
    plugins.set_enabled("stand", True)
    plugins.load_all(FastAPI(), real_dirs + [(dirs, "added")])
    check("a made-up plugin loads next to the real ones", (plugins.get("stand") or {"error": "missing"})["error"], "")
    pan = {r["id"]: r for r in plugins.panel()}
    check("its paste-a-link box is declared", pan["stand"]["url_field"], {"key": "stand_url", "label": "Stand", "host": r"(^|\.)stand\.example$",
          "ok": "/show/[a-z]+", "example": "stand.example/show/…", "many": False, "site": "stand.example", "nets": ["stand", "=exact"], "row": 5, "list": 6})
    check("order puts it first", [r["id"] for r in plugins.panel()], ["stand"] + sorted(PLUGGED, key=lambda p: (ORD[p], p)))
    table = {r["match"]: r["sources"] for r in M.default_networks()}
    after = ["stand", "paramount", "cbs"] if "paramount" in PLUGGED else ["paramount", "stand", "cbs"]
    check("its own network gets a row, Paramount's row gains it before TMDB", (table["Standnet"], table["Paramount"]),
          (["z", "stand", "tmdb", "tvmaze", "frame"], ["z"] + after + ["tmdb", "tvmaze", "frame"]))
    check("the new rows come before the core's, smallest rank first", [r["match"] for r in M.default_networks()][:3], ["Standnet", "CBS", "Standtwo"])
    check("a row of its own can carry its own hint and not list the source; a name with create off makes no row",
          ({r["match"]: (r["sources"], r["tip"]) for r in M.default_networks()}["Standtwo"], "Nothere" in table),
          ((["z", "tmdb", "tvmaze", "frame"], "Own tip"), False))
    check("its name still counts for the note when the plugin is off", plugins.matches(pan["stand"], {}, "x", "Nothere"), True)
    rl = plugins.relabeler()
    check("relabel is asked only for its own source", (rl("stand", {}, 3, 4), rl("tmdb", {}, 3, 4)), ("Stand 3x4", None))
    SH.probe_size = lambda client, url, deadline: (1920, 1080)
    lst = [sources.cand("stand", "http://stand/x.jpg", "Stand: x")]
    REAL_MEASURE(lst)
    check("measuring words the label by the measured size", lst[0]["label"], "Stand 1920x1080")
    M.save_show_cfg(3, {"stand_url": "https://stand.example/show/abc"})
    check("a filled-in setting means the source is used, and its id reaches stills", [c_[2] for c_ in cands(3)["list"] if c_[0] == "stand"], ["http://stand/abc/2"])
    check("its setting is reported and accepted", (SH.api_show(3)["stand_url"], "stand_url" in plugins.show_field_keys()), ("https://stand.example/show/abc", True))
    check("it comes first in Download images' list of sources", [k for k, _n, _f in SH.online_sources(3, 1, SH.ep_for_render(3, 1, "S01E02"), SH.api_show(3))][:2], ["stand", "tmdb"])
    full = dict(M.show_cfg(15))
    M.save_show_cfg(15, dict(full, stand_url="https://stand.example/show/abc"))
    check("Download images puts it in by its auto_order, among the others the show uses", autofill_order(15),
          ["appletv", "paramount", "stand", "stan", "channel4", "bbc", "disney", "tmdb", "tvmaze"])
    M.save_show_cfg(15, dict(full, stand_url="https://stand.example/show/abc", image_source="tmdb"))
    check("his choice of TMDB is tried first, the rest follow in their order", autofill_order(15),
          ["tmdb", "appletv", "paramount", "stand", "stan", "channel4", "bbc", "disney", "tvmaze"])
    check("the choice is reported, with TMDB, TVmaze and the plugin sources that fit the show",
          (SH.api_show(15)["image_source"], [c_["id"] for c_ in SH.api_show(15)["image_choices"]][:2], "stand" in [c_["id"] for c_ in SH.api_show(15)["image_choices"]]), ("tmdb", ["tmdb", "tvmaze"], True))
    M.save_show_cfg(15, dict(full, stand_url="https://stand.example/show/abc", image_source="stand"))
    check("choosing a plugin source puts it first", autofill_order(15)[0], "stand")
    M.save_show_cfg(15, full)
    M.save_show_cfg(3, {})
    check("without it set, a show on another network does not use it", [c_[0] for c_ in cands(3)["list"]], ["tmdb", "tvmaze"])
    plugins.set_enabled("stand", False)
    check("off: gone from the table, the panel and the names", ([r["match"] for r in M.default_networks()][:1], [r["id"] for r in plugins.panel()], "stand" in M.source_names()),
          (["CBS"], sorted(PLUGGED, key=lambda p: (ORD[p], p)), False))
    plugins.set_enabled("stand", True)

    # 4. the video-frame source switched ON: its own new row in /api/plugins/sources, and nothing else changes (no new image choice either)
    if plugins.get("titlecards") is not None:
        src_off = [r["id"] for r in c.get("/api/plugins/sources").json()]
        ch_off = [x["id"] for x in SH._image_choices({}, {"title": "Taskmaster"}, "")]
        plugins.set_enabled("titlecards", True)
        src_on = [r["id"] for r in c.get("/api/plugins/sources").json()]
        ch_on = [x["id"] for x in SH._image_choices({}, {"title": "Taskmaster"}, "")]
        check("Title card frames on: only its own new row in /api/plugins/sources", [x for x in src_on if x not in src_off] + [len(src_on) - len(src_off)], ["titlecards", 1])
        check("Title card frames on: no new row in image_choices (it is never run by Download images)", ch_on, ch_off)
        plugins.set_enabled("titlecards", False)

# Show settings -> Preferred network -> None: no network's image sources, links or plugin match; the default row only
if plugins is not None:
    cfg4 = dict(M.show_cfg(4))
    before4 = (SH.api_show(4)["network_used"], "paramount" in autofill_order(4))
    M.save_show_cfg(4, dict(cfg4, preferred_network=SH.NO_NETWORK))
    try:
        s4 = SH.api_show(4)
        check("None as the preferred network: the show's own network is not used", (before4, s4["network_used"], s4["network_rule"], s4["network"]),
              ((("Paramount+", True)), "", "*", "Paramount+"))
        check("None as the preferred network: Download images doesn't try the network's plugin source or read a video", "paramount" in autofill_order(4) or "frame" in autofill_order(4), False)
    finally:
        M.save_show_cfg(4, cfg4)

if fails:
    print(len(fails), "failed")
    sys.exit(1)
print("image sources: all passed" + ("" if len(PLUGGED) == 9 else f" ({len(PLUGGED)} of 9 are plugins so far)"))
