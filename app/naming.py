"""File and folder names from templates (Settings → File names), after AURA's Images → File Names.

A template is plain text with {{Tokens}}, for example "{{EpisodeFileName}}". Empty means the standard name.
Pure functions only (no Sonarr, no disk): main.py and posters.py supply the values and the folders.

Rules (AURA's, plus tidy-ups):
- Token values lose  / \\ : * ? " < > |  and are trimmed; EpisodeFileName is an existing file name and is kept as it is.
- A "/" inside a template makes sub-folders; a leading "/" means "from the top of the place's folder" (Backup and
  Mediux Upload only; TV Shows ignores it).
- ".." never escapes. An unknown or unsuitable {{Token}}, a ".." or an empty result means the standard name is used.
- A missing value (no year) is empty, and the "()" or double space it leaves is tidied away (AURA prints 0 and leaves them).
"""
import os
import re

TOKENS = ["Title", "Year", "TMDBID", "SeasonNumber", "EpisodeNumber", "EpisodeFileName"]

# which tokens each template may use
_SHOW = ("Title", "Year", "TMDBID")
ALLOWED = {
    "poster": _SHOW,
    "season_poster": _SHOW + ("SeasonNumber",),
    "specials_poster": _SHOW,
    "titlecard": TOKENS,
    "folder_backup": _SHOW,
    "folder_mediux": _SHOW,
    "folder_season": _SHOW + ("SeasonNumber",),
}
LABELS = {
    "poster": "Poster", "season_poster": "Season poster", "specials_poster": "Specials season poster",
    "titlecard": "Title card", "folder_backup": "Show folder in Backup", "folder_mediux": "Show folder in Mediux Upload",
    "folder_season": "Season folder",
}
# the standard names (what CardForge has always used), shown as the field's hint; {…} stand for the real values
STANDARD = {
    "poster": "poster", "season_poster": "Season{{SeasonNumber}}", "specials_poster": "season-specials-poster",
    "titlecard": "{{EpisodeFileName}}", "folder_backup": "{{Title}}", "folder_mediux": "{{Title}}",
    "folder_season": "Season {{SeasonNumber}}",
}
SETTING_KEYS = {
    "poster": "NAME_POSTER", "season_poster": "NAME_SEASON_POSTER", "specials_poster": "NAME_SPECIALS_POSTER",
    "titlecard": "NAME_TITLECARD", "folder_backup": "FOLDER_BACKUP", "folder_mediux": "FOLDER_MEDIUX",
    "folder_season": "FOLDER_SEASON",
}

_VAR = re.compile(r"\{\{\s*([A-Za-z]+)\s*\}\}")
_UNSAFE = re.compile(r'[\\/:*?"<>|]')
_BAD_IN_TEMPLATE = re.compile(r'[:*?"<>|]')


def _clean_value(v) -> str:
    return _UNSAFE.sub("", str(v if v is not None else "")).strip()


def problem(template: str, kind: str) -> str:
    """Why this template can't be used ("" when it's fine or empty). The page shows it under the field."""
    t = (template or "").strip()
    if not t:
        return ""
    used = _VAR.findall(t)
    allowed = ALLOWED[kind]
    for name in used:
        if name not in TOKENS:
            return f"{{{{{name}}}}} isn't a name part CardForge knows"
        if name not in allowed:
            return f"{{{{{name}}}}} can't be used in {LABELS[kind].lower()}"
    left = _VAR.sub("", t)
    if "{{" in left or "}}" in left:
        return "a {{ or }} is unmatched"
    if _BAD_IN_TEMPLATE.search(left):
        return 'a name can\'t contain : * ? " < > |'
    if any(s == ".." for s in re.split(r"[\\/]", left)) or ".." in t.split("/"):
        return ".. isn't allowed"
    if kind.startswith("folder_") and ("/" in t or "\\" in t):
        return "a folder name is one folder: it can't contain / or \\"
    if kind == "titlecard" and "EpisodeFileName" not in used and not ("SeasonNumber" in used and "EpisodeNumber" in used):
        return "needs {{EpisodeFileName}}, or both {{SeasonNumber}} and {{EpisodeNumber}}, so CardForge can find its cards"
    return ""


def _tidy(s: str) -> str:
    s = re.sub(r"\(\s*\)|\[\s*\]", "", s)  # a missing year leaves "()"
    s = re.sub(r"[ \t]{2,}", " ", s)
    return s.strip()


def render(template: str, values: dict, kind: str) -> tuple[str, bool, bool]:
    """-> (name, from_top, custom). `name` has no extension and uses "/" between sub-folders; `from_top` is a leading "/";
    `custom` is False when the standard name is used (empty, or the template has a problem): then `name` is "" and the
    caller builds its own standard name (they differ by place)."""
    t = (template or "").strip()
    if not t or problem(t, kind):
        return "", False, False
    top = t.startswith(("/", "\\"))

    def sub(m):
        name = m.group(1)
        v = values.get(name)
        return str(v if v is not None else "") if name == "EpisodeFileName" else _clean_value(v if name != "Year" or v else "")

    out = _VAR.sub(sub, t.replace("\\", "/"))
    segs = []
    for seg in out.split("/"):
        seg = _tidy(seg).rstrip(". ")
        if seg and seg != ".":
            segs.append(seg)
    name = "/".join(segs)
    if not name or ".." in segs:
        return "", False, False
    return name, top, True


def place_file(place: str, base: str, root: str, name: str, from_top: bool, ext: str) -> str:
    """Where a named file goes. `base` is the folder it normally lives in (a season folder, the show folder), `root` the
    place's top folder. A leading "/" puts it at the top of Backup / Mediux Upload; TV Shows ignores that. The result
    can't leave its folder."""
    top = root if (from_top and place in ("backup", "mediux") and root) else base
    path = os.path.normpath(os.path.join(top, *name.split("/")) + ext)
    guard = os.path.normpath(top)
    if os.path.commonpath([path, guard]) != guard:
        return os.path.join(base, os.path.basename(name) + ext)
    return path
