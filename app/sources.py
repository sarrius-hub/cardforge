"""Where stills come from: Z (already saved), TMDB, TVmaze, frames from the video, upload and any image URL. The streaming sites and
other site-specific sources are plugins (kept in external-plugins/ and added by zip). Chosen images are kept in /data/stills as the
original bytes, so saving a still to Z keeps its original quality."""
from __future__ import annotations

import hashlib
import os
import re
import subprocess

import httpx
import numpy as np

from . import ffmpegtool, settings, webclient

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"}
IMG_EXT = (".jpg", ".jpeg", ".png", ".webp")


def _dir(*p) -> str:
    d = os.path.join(settings.DATA, *p)
    os.makedirs(d, exist_ok=True)
    return d


def stills_dir() -> str:
    """Images chosen for episodes (downloaded, uploaded or taken from the video). Kept: cards are made from them."""
    return _dir("stills")


def lookup_dir() -> str:
    """Streaming-service episode lists (refetched after a day). Disposable: part of the image cache."""
    return _dir("imgcache", "lookups")


def cache_bytes(data: bytes, ext: str) -> str:
    h = hashlib.sha1(data).hexdigest()[:20]
    p = os.path.join(stills_dir(), h + ext)
    if not os.path.exists(p):
        with open(p, "wb") as f:
            f.write(data)
    return p


def ext_from(url: str, ctype: str = "") -> str:
    if "png" in ctype:
        return ".png"
    if "webp" in ctype:
        return ".webp"
    m = re.search(r"\.(jpe?g|png|webp)(?:$|\?)", url.lower())
    return "." + m.group(1).replace("jpeg", "jpg") if m else ".jpg"


def fetch(url: str, timeout: float = 60) -> str:
    with httpx.Client(headers=UA, follow_redirects=True, timeout=timeout) as c:
        r = c.get(url)
        r.raise_for_status()
        ctype = r.headers.get("content-type", "")
        if not ctype.startswith("image/"):
            raise ValueError(f"not an image ({ctype})")
        return cache_bytes(r.content, ext_from(url, ctype))


def side_bars(path: str) -> float:
    """The share of the picture's width that is black bar on the left and right (a 4:3 picture padded to 16:9), or 0.0.
    Looks only at a small copy of a local file. 0.0 unless the picture is wider than 1.6:1, both bars are black the whole height,
    they are about the same width and at least 3% of the width each, and at least 40% of the width is left."""
    try:
        import numpy as np
        from PIL import Image
        with Image.open(path) as im:
            if im.width < 1.6 * im.height:
                return 0.0
            im.draft("RGB", (960, 540))  # a JPEG is decoded at reduced size
            small = im.convert("RGB")
            small.thumbnail((960, 540))
        a = np.asarray(small).max(axis=2)
        lit = (a > 24).mean(axis=0) > 0.005  # a column with more than 0.5% lit pixels is picture
        w = len(lit)
        if not lit.any():
            return 0.0
        left, right = int(np.argmax(lit)), int(np.argmax(lit[::-1]))
        if left < 0.03 * w or right < 0.03 * w or abs(left - right) > 0.01 * w or (w - left - right) < 0.4 * w:
            return 0.0
        return (left + right) / w
    except Exception:
        return 0.0


def cand(source: str, path_or_url: str, label: str = "", width: int = 0, height: int = 0, **extra) -> dict:
    d = {"source": source, "ref": path_or_url, "label": label, "width": width, "height": height}
    d.update(extra)
    return d


# ---------------------------------------------------------------- Z (existing still)
# A show's sub-folders in the Backup folder\<show>: today's name first, then the earlier names (still read; a save
# goes into whichever of them the show already has, else today's).
ZSUB = {
    "template": ("Template", "00 Template", "00 Templates"),  # the show's PSDs
    "posters": ("Posters", "01 Posters", "01 Poster"),
    "cards": ("Cards", "02 Title Cards"),
    "stills": ("Stills", "03 Thumbnails", "03 Episode Thumbs", "03 Episode Thumbnails"),  # downloaded episode images
    "art": ("Art", "04 Background", "04 Backgrounds", "Background", "Backgrounds"),  # fanart.jpg, clearlogo.png, theme.mp3
    "fonts": ("Fonts",),  # the fonts the show's templates use (CardForge looks here and in Template)
}


def zdirs(z_show: str, kind: str, *more: str) -> list[str]:
    """Every place a show's kind of folder can be (today's name first), with *more joined on (e.g. "Season 03")."""
    return [os.path.join(settings.COVERS, z_show, name, *more) for name in ZSUB[kind]]


def zdir(z_show: str, kind: str, *more: str) -> str:
    """Where to save: under the first of the kind's folders the show already has, else under today's name."""
    for name in ZSUB[kind]:
        if os.path.isdir(os.path.join(settings.COVERS, z_show, name)):
            return os.path.join(settings.COVERS, z_show, name, *more)
    return os.path.join(settings.COVERS, z_show, ZSUB[kind][0], *more)


def zfile(z_show: str, kind: str, *more: str) -> str:
    """A file in a show's folder: the first place it's found, else where it would be saved."""
    return next((p for p in zdirs(z_show, kind, *more) if os.path.isfile(p)), zdir(z_show, kind, *more))


_STILL_NAME = re.compile(r"^s(\d{1,3})e(\d{1,3})(?:-(\d{2,3}))?([a-z])?(-alt)?\.(?:jpg|jpeg|png|webp)$")


def still_name(name: str) -> dict | None:
    """A saved still's file name in the standard form SxxExx[-xx][a-z][-alt].ext: {season, first, last, letter, alt}
    (letter "" when none, last = first when it isn't a double episode), else None."""
    m = _STILL_NAME.match(name.lower())
    if not m:
        return None
    first = int(m.group(2))
    return {"season": int(m.group(1)), "first": first, "last": max(first, int(m.group(3) or first)),
            "letter": m.group(4) or "", "alt": bool(m.group(5))}


def z_still_index(z_show: str | None, folders: list[str]) -> dict:
    """Every file name in a season's Stills folders, read once: {folder path: sorted names}. Pass it to z_still (listing=) to
    look up many episodes of the season without listing the folders again; the answers are the same."""
    out: dict = {}
    for name in folders:
        for d in (zdirs(z_show, "stills", name) if z_show else []):
            if os.path.isdir(d):
                out[d] = sorted(os.listdir(d))
    return out


def z_still(z_show: str | None, season: int, episode: int, folders: list[str] | None = None, alts: bool = True,
            exact: bool = False, listing: dict | None = None) -> list[dict]:
    """A show's saved stills for an episode. `folders`: the season's folder names to look in (Settings → File names →
    Season folder, then the standard "Season 03"); without it, the standard one. Standard names (S01E03.jpg,
    S01E03-alt.jpg, S01E01a.jpg, S06E01-02.jpg) are matched by number, a double episode for each of its episodes;
    other names that start with the code still count, unless a digit follows it. The main still comes first, then
    letters, then -alt. Alternates (a letter or -alt) carry alt=True; `alts=False` returns only the main stills.
    `exact=True` is the old rule only (a file counts for the episode its name starts with, never through a double
    episode's range or a looser number): use it wherever a file might be replaced or removed."""
    if not z_show:
        return []
    out = []
    tag = f"s{season:02d}e{episode:02d}"
    for name in folders or [f"Season {season:02d}"]:
        for d in zdirs(z_show, "stills", name):
            if (d not in listing) if listing is not None else not os.path.isdir(d):
                continue
            found = []
            for f in (listing[d] if listing is not None else sorted(os.listdir(d))):
                low = f.lower()
                if not low.endswith(IMG_EXT):
                    continue
                info = still_name(f)
                starts = low.startswith(tag) and not low[len(tag):len(tag) + 1].isdigit()
                if exact and not starts:
                    continue
                if info:
                    if not exact and (info["season"] != season or not info["first"] <= episode <= info["last"]):
                        continue
                    alt = bool(info["letter"] or info["alt"])
                    kind = 3 if info["alt"] else 2 if info["letter"] else 0 if starts else 1  # a looser number (S1E3) ranks with old-style names
                    rank = (kind, info["letter"], low)
                elif starts:
                    alt, rank = False, (1, "", low)
                else:
                    continue
                if alt and not alts:
                    continue
                found.append((rank, f, alt))
            for _, f, alt in sorted(found):
                out.append(cand("z", os.path.join(d, f), f"Alternate: {f}" if alt else f"Saved still {f}", **({"alt": True} if alt else {})))
    return out


# ---------------------------------------------------------------- TMDB
def tmdb_get(path: str, **params) -> dict:
    key = settings.TMDB_KEY
    if not key:
        raise ValueError("TMDB key not set (Settings).")
    headers = dict(UA)
    if len(key) > 40:  # v4 read access token
        headers["Authorization"] = f"Bearer {key}"
    else:
        params["api_key"] = key
    try:
        r = webclient.client("tmdb").get(f"https://api.themoviedb.org/3{path}", params=params, headers=headers, timeout=30)
    except httpx.HTTPError:
        raise ValueError("TMDB didn't answer") from None
    if r.status_code == 404:
        raise LookupError("not on TMDB")
    if r.status_code in (401, 403):
        raise ValueError("TMDB refused the key (check it in Settings)")
    if r.status_code >= 400:
        raise ValueError(f"TMDB error {r.status_code}")  # never echo the URL: it contains the key
    return r.json()


_tmdb_seasons: dict = {}


def tmdb_season(tmdb_id: int, season: int) -> list[dict]:
    key = (tmdb_id, season)
    if key not in _tmdb_seasons:
        try:
            _tmdb_seasons[key] = tmdb_get(f"/tv/{tmdb_id}/season/{season}").get("episodes", [])
        except LookupError:
            _tmdb_seasons[key] = []
    return _tmdb_seasons[key]


def tmdb_match(tmdb_id: int, season: int, episode: int, title: str) -> tuple[int, int] | None:
    """Sonarr numbers episodes the TVDB way; TMDB sometimes differs (e.g. a two-part pilot that
    TMDB counts as one). Match by title first, then fall back to the same number. The exact title is looked for in
    the neighbouring seasons too; a title that only contains the other (or is contained in it) must be in the same
    season and longer than a few letters, so "Australia v New Zealand Leg 1" (Season 3) isn't matched to
    Season 2's "Leg 1"."""
    want = norm(title.split(" + ")[0])
    seasons = [season] + [s for s in (season - 1, season + 1) if s >= 0]
    for sn in seasons:
        for e in tmdb_season(tmdb_id, sn):
            n = norm(e.get("name", ""))
            if want and n and (n == want or (sn == season and min(len(n), len(want)) > 5 and (want in n or n in want))):
                return sn, e["episode_number"]
    if any(e["episode_number"] == episode for e in tmdb_season(tmdb_id, season)):
        return season, episode
    return None


def tmdb_stills(tmdb_id: int | None, season: int, episode: int, title: str = "") -> list[dict]:
    if not tmdb_id:
        return []
    m = tmdb_match(tmdb_id, season, episode, title)
    if not m:
        raise LookupError(f"TMDB has no episode matching S{season:02d}E{episode:02d} “{title}”")
    try:
        j = tmdb_get(f"/tv/{tmdb_id}/season/{m[0]}/episode/{m[1]}/images")
    except LookupError:
        return []
    note = "" if m == (season, episode) else f" (TMDB S{m[0]:02d}E{m[1]:02d})"
    ep_note = "" if m == (season, episode) else f"S{m[0]:02d}E{m[1]:02d}"
    out = []
    for s in sorted(j.get("stills", []), key=lambda s: -(s.get("width") or 0)):
        url = "https://image.tmdb.org/t/p/original" + s["file_path"]
        out.append(cand("tmdb", url, f"TMDB {s.get('width')}x{s.get('height')}{note}",
                        s.get("width", 0), s.get("height", 0),
                        thumb="https://image.tmdb.org/t/p/w300" + s["file_path"], note=ep_note))
    return out


# ---------------------------------------------------------------- TVmaze (free, no key)
_tvmaze_eps: dict = {}


def tvmaze_show_id(tvmaze_id: int | None, tvdb_id: int | None = None, imdb_id: str | None = None) -> int | None:
    if tvmaze_id:
        return tvmaze_id
    for k, v in (("thetvdb", tvdb_id), ("imdb", imdb_id)):
        if v:
            r = httpx.get("https://api.tvmaze.com/lookup/shows", params={k: v}, headers=UA, timeout=20, follow_redirects=True)
            if r.status_code == 200:
                return r.json().get("id")
    return None


def tvmaze_stills(show_id: int | None, season: int, episode: int, title: str = "") -> list[dict]:
    """Episode image from TVmaze, matched by title first (numbering can differ), then number."""
    if not show_id:
        return []
    if show_id not in _tvmaze_eps:
        r = httpx.get(f"https://api.tvmaze.com/shows/{show_id}/episodes", params={"specials": 1}, headers=UA, timeout=30)
        if r.status_code == 404:
            _tvmaze_eps[show_id] = []
        else:
            r.raise_for_status()
            _tvmaze_eps[show_id] = r.json()
    eps = _tvmaze_eps[show_id]
    want = norm(title.split(" + ")[0])
    hit = next((e for e in eps if want and norm(e.get("name")) == want), None)
    if not hit and want and len(want) > 5:  # as tmdb_match: the shorter title must be more than a few letters
        hit = next((e for e in eps if e.get("season") == season and len(norm(e.get("name"))) > 5
                    and (want in norm(e.get("name")) or norm(e.get("name")) in want)), None)
    if not hit:
        hit = next((e for e in eps if e.get("season") == season and e.get("number") == episode), None)
    img = (hit or {}).get("image") or {}
    if not img.get("original"):
        return []
    note = "" if (hit["season"], hit.get("number")) == (season, episode) else f" (TVmaze S{hit['season']:02d}E{(hit.get('number') or 0):02d})"
    ep_note = "" if (hit["season"], hit.get("number")) == (season, episode) else f"S{hit['season']:02d}E{(hit.get('number') or 0):02d}"
    return [cand("tvmaze", img["original"], "TVmaze" + note, thumb=img.get("medium") or img["original"], note=ep_note)]


# ---------------------------------------------------------------- frames from the video
def duration(video: str) -> float:
    return ffmpegtool.duration(video)


def grab(video: str, t: float, width: int | None = None) -> str:
    """Extract one frame at t seconds. Full size frames are PNG (lossless)."""
    key = hashlib.sha1(f"{video}|{t:.3f}|{width}".encode()).hexdigest()[:20]
    ext = ".jpg" if width else ".png"
    p = os.path.join(_dir("imgcache", "frames") if width else stills_dir(), f"f_{key}{ext}")  # small previews are disposable
    if os.path.exists(p):
        return p
    vf = ["-vf", f"scale={width}:-2"] if width else []
    q = ["-q:v", "3"] if width else []
    subprocess.run([ffmpegtool.require(), "-v", "error", "-ss", f"{t:.3f}", "-i", video, "-frames:v", "1", *vf, *q, "-y", p],
                   check=True, timeout=120)
    return p


def gray_frames(video: str, start: float, end: float, fps: float, width: int, crop: tuple | None = None) -> "np.ndarray":
    """Greyscale frames from start to end seconds at fps, `width` pixels wide, as a uint8 array (n, h, w). crop = (top, bottom) fractions of
    the height kept before scaling (0.7, 1.0 = the bottom 30%). Raises ValueError for a span over about 200 MB."""
    span, fps, width = float(end) - float(start), float(fps), int(width)
    if span <= 0 or fps <= 0 or width < 2:
        raise ValueError("gray: start, end, fps and width must make a span")
    if crop:
        top, bot = float(crop[0]), float(crop[1])
        if not 0 <= top < bot <= 1:
            raise ValueError("gray: crop must be (top, bottom) between 0 and 1")
        flt = f"fps={fps:g},crop=iw:trunc(ih*{bot - top:.6f}/2)*2:0:trunc(ih*{top:.6f}/2)*2,scale={width}:-2,format=gray"
    else:
        flt = f"fps={fps:g},scale={width}:-2,format=gray"
    ff = ffmpegtool.require()
    kept = (float(crop[1]) - float(crop[0])) if crop else 1.0
    if span * fps * width * (width * 9 / 16) * kept > 200e6:  # sized for a 16:9 picture
        raise ValueError("gray: that span is too long")
    r = subprocess.run([ff, "-v", "error", "-ss", f"{start:.3f}", "-t", f"{span:.3f}", "-i", video, "-an", "-vf", flt,
                        "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, timeout=600)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg could not read frames from the video: " + (r.stderr or b"").decode("utf-8", "replace").strip()[-200:])
    # the height is whatever ffmpeg made: ask once with a one-frame run of the same filter
    p = subprocess.run([ff, "-v", "error", "-ss", f"{start:.3f}", "-i", video, "-an", "-vf", flt, "-frames:v", "1", "-f", "image2pipe", "-vcodec", "bmp", "-"],
                       capture_output=True, timeout=120)
    if p.returncode != 0 and not p.stdout:
        raise RuntimeError("ffmpeg could not read frames from the video: " + (p.stderr or b"").decode("utf-8", "replace").strip()[-200:])
    if len(r.stdout) == 0 or len(p.stdout) < 26:
        return np.zeros((0, 0, 0), np.uint8)
    h = abs(int.from_bytes(p.stdout[22:26], "little", signed=True))
    n = len(r.stdout) // (width * h)
    return np.frombuffer(r.stdout[: n * width * h], np.uint8).reshape(n, h, width)


def grab_gray(video: str, t: float, width: int = 640) -> "np.ndarray | None":
    """One greyscale frame at t seconds, `width` pixels wide (like scale=width:-2), as a uint8 array (h, w); None when ffmpeg gives
    no frame there. The seek is before the input, so only the part of the video near t is read."""
    r = subprocess.run([ffmpegtool.require(), "-v", "error", "-ss", f"{t:.3f}", "-i", video, "-frames:v", "1", "-an",
                        "-vf", f"scale={int(width)}:-2,format=gray", "-f", "image2pipe", "-vcodec", "pgm", "-"],
                       capture_output=True, timeout=120)
    d = r.stdout
    if not d.startswith(b"P5"):
        return None
    try:
        parts = d.split(maxsplit=4)  # P5 width height maxval, then one whitespace byte and the pixels
        w, h = int(parts[1]), int(parts[2])
        data = d[len(d) - w * h:]
        if len(data) != w * h:
            return None
        return np.frombuffer(data, np.uint8).reshape(h, w)
    except (ValueError, IndexError):
        return None


# ---------------------------------------------------------------- best frames (a cut-down take on Netflix's AVA)
_SW, _SH = 192, 108  # small grey copy used for scoring


def _probe(video: str, t: float) -> "np.ndarray | None":
    """Two small grey frames, ~0.3s apart, starting at t (the second spots scene cuts and fast motion)."""
    r = subprocess.run([ffmpegtool.require(), "-v", "error", "-ss", f"{t:.3f}", "-i", video, "-frames:v", "9", "-an",
                        "-vf", f"scale={_SW}:{_SH},format=gray", "-f", "rawvideo", "-"], capture_output=True, timeout=120)
    n = len(r.stdout) // (_SW * _SH)
    if n < 1:
        return None
    a = np.frombuffer(r.stdout[: n * _SW * _SH], np.uint8).reshape(n, _SH, _SW).astype(np.float32)
    return a[[0, n - 1]]


def _features(pair) -> dict:
    g, g2 = pair
    lap = g[:-2, 1:-1] + g[2:, 1:-1] + g[1:-1, :-2] + g[1:-1, 2:] - 4 * g[1:-1, 1:-1]
    return {"bright": float(g.mean()), "contrast": float(g.std()), "sharp": float(lap.var()),
            "change": float(np.abs(g - g2).mean()),
            "sig": g.reshape(9, _SH // 9, 16, _SW // 16).mean(axis=(1, 3)).ravel()}  # 9x16 layout for diversity


def best_frames(video: str, count: int = 24, sample: int = 120) -> list[dict]:
    """Sample the episode, drop dark/washed-out/blurry/mid-transition frames, rank the rest on
    sharpness, contrast and exposure, then keep a varied set. Returned in time order, best one flagged."""
    from concurrent.futures import ThreadPoolExecutor
    dur = duration(video)
    if dur <= 0:
        return []
    lo, hi = dur * 0.03, dur * 0.92  # skip the very start and the end credits
    times = [lo + (hi - lo) * (i + 0.5) / sample for i in range(sample)]
    with ThreadPoolExecutor(4) as ex:
        pairs = list(ex.map(lambda t: _probe(video, t), times))
    rows = [dict(_features(p), t=t) for t, p in zip(times, pairs) if p is not None]
    if not rows:
        return []
    def exposure_ok(r):
        return 28 <= r["bright"] <= 225 and r["contrast"] >= 18
    usable = [r["sharp"] for r in rows if exposure_ok(r)] or [r["sharp"] for r in rows]
    med = float(np.median(usable)) or 1.0  # the episode's typical sharpness (cartoons are naturally lower)
    for r in rows:
        rel = r["sharp"] / med
        score = float(np.log2(max(rel, 1e-3))) + min(r["contrast"], 70) / 35 - abs(r["bright"] - 115) / 45
        bad = []
        if r["bright"] < 28 or r["bright"] > 225:
            bad.append("too dark" if r["bright"] < 28 else "washed out")
        if r["contrast"] < 18:
            bad.append("flat")
        if r["change"] > 28:
            bad.append("scene cut or fast motion")
        if rel < 0.25:
            bad.append("blurry")
        r["score"], r["bad"] = score - 3 * len(bad), bad
    rows.sort(key=lambda r: -r["score"])
    picked, gap = [], (hi - lo) / (count * 2.5)
    # pass 1: good and varied; pass 2: good but similar; pass 3: anything (only if the episode is short on good frames)
    for no_bad, varied in ((True, True), (True, False), (False, False)):
        for r in rows:
            if len(picked) >= count:
                break
            if any(r is q for q in picked) or (no_bad and r["bad"]):
                continue
            if any(abs(r["t"] - q["t"]) < gap or (varied and np.abs(r["sig"] - q["sig"]).mean() < 6) for q in picked):
                continue
            picked.append(r)
    best_t = picked[0]["t"] if picked else None
    out = []
    for r in sorted(picked, key=lambda r: r["t"]):
        t = r["t"]
        lab = f"{int(t // 60)}:{int(t % 60):02d}" + (" ★ best" if t == best_t else "") + (f" · {r['bad'][0]}" if r["bad"] else "")
        out.append(cand("frame", f"{t:.3f}", lab, thumb_path=grab(video, t, 320), t=t, score=round(r["score"], 2), best=t == best_t, bad=r["bad"]))
    return out


def best_frame_time(video: str) -> float | None:
    """For auto-pull: the top-scoring moment (smaller sample to keep it quick)."""
    f = [c for c in best_frames(video, count=1, sample=40)]
    return f[0]["t"] if f else None


# ---------------------------------------------------------------- shared by the site plugins (api.slugify)
def _slugify(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", re.sub(r"\(\d{4}\)|['’]", "", (title or "").lower())).strip("-")


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def resolve(c: dict, video: str | None) -> str:
    """Turn a chosen candidate into a local file path (downloaded/extracted at full quality)."""
    src, ref = c["source"], c["ref"]
    if src in ("z", "upload", "cache"):
        return ref
    if src == "frame" or c.get("frame") is True:  # a plugin's video frame says so with frame=True (ref = the seconds)
        if not video:
            raise ValueError("No video file for this episode.")
        return grab(video, float(ref))
    return fetch(ref)
