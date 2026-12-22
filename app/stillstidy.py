"""Stills tidy: finds kept pictures (data/stills) that the Backup folder already holds and drops those copies; used by Clear image cache and the Image cache page (moved out of main.py)."""
from __future__ import annotations

import json
import os
import re
import threading
import time

from fastapi import HTTPException

from . import settings, sources


_IMG_NAME = re.compile(r"[A-Za-z0-9_.\-]+\.(?:jpe?g|png|webp)", re.I)


_TIDY_SKIP_DIRS = ("stills", "imgcache", "push", "models", "backups")  # images, disposable files, secrets, model files, copies of the data: no references in them


_SAME_MEMO: dict = {}  # (a's stat signature, b's stat signature) -> (same?, when): a pair already compared by a recent check


_SAME_MEMO_TTL = 600


_SAME_MEMO_MAX = 4000


_SAME_LOCK = threading.Lock()


def _file_sig(path: str):
    """Who a file is right now: (device, inode, size, modified and changed times in ns). Anything that rewrites the
    file changes at least the changed time, so an equal signature means the same bytes."""
    st = os.stat(path)
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _same_file(a: str, b: str, fresh: bool = False) -> bool:
    """Same size, then (only then) same bytes: hashing is slow on the NAS. A pair compared a few minutes ago (the check
    before Clear) is not read again while neither file has been touched. fresh: always read both files now (the last
    check before a file is removed); the answer is not remembered."""
    from . import main as M
    try:
        sa, sb = _file_sig(a), _file_sig(b)
        if sa[2] != sb[2]:
            return False
        key = (sa, sb)
        if not fresh:
            with _SAME_LOCK:
                hit = _SAME_MEMO.get(key)
            if hit and time.time() - hit[1] < _SAME_MEMO_TTL:
                return hit[0]
        same = M._sha1_file(a) == M._sha1_file(b)
        if not fresh:
            with _SAME_LOCK:
                if len(_SAME_MEMO) >= _SAME_MEMO_MAX:
                    _SAME_MEMO.clear()
                _SAME_MEMO[key] = (same, time.time())
        return same
    except OSError:
        return False


def _stills_refs(sroot: str, names: dict) -> dict:
    """Everything in DATA_DIR's JSON files that points into data/stills: {realpath: [referrer, ...]}. A referrer is
    ("ep", show id, code, "path" | "ref") for an episode's still and ("other",) for anything else (poster art and
    logos, templates, auto jobs, any string at all that names the file)."""
    from . import main as M
    refs: dict = {}

    def note(rp, who):
        refs.setdefault(rp, []).append(who)

    def look(v, who):
        if isinstance(v, str):
            if os.path.isabs(v):
                rp = os.path.realpath(v)
                if rp.startswith(sroot + os.sep):
                    return note(rp, who)
            for tok in set(_IMG_NAME.findall(v)):  # a relative name, or a path inside a longer string
                for rp in names.get(tok, ()):
                    note(rp, ("other",))
        elif isinstance(v, dict):
            for k, x in v.items():
                look(x, who if who[0] != "ep" else ("other",))
        elif isinstance(v, list):
            for x in v:
                look(x, ("other",))

    for top, dirs, files in os.walk(settings.DATA):
        dirs[:] = [d for d in dirs if not (top == settings.DATA and (d in _TIDY_SKIP_DIRS or d.startswith(M._CLEARING_PREFIX)))]
        for fn in files:
            if not fn.endswith(".json"):
                continue
            path = os.path.join(top, fn)
            try:
                with open(path, "rb") as f:
                    raw = f.read().decode("utf-8", "replace")
            except OSError:
                raise RuntimeError(f"couldn't read {fn}")
            try:
                doc = json.loads(raw)
            except ValueError:  # can't be read as JSON: any stills name in its text counts
                for tok in set(_IMG_NAME.findall(raw)):
                    for rp in names.get(tok, ()):
                        note(rp, ("other",))
                continue
            sid = fn[:-5]
            if top == os.path.join(settings.DATA, "shows") and sid.isdigit() and isinstance(doc, dict):
                for code, ep in (doc.get("episodes") or {}).items():
                    for k, v in ((ep or {}).items() if isinstance(ep, dict) else ()):
                        if k == "still" and isinstance(v, dict):
                            for kk, vv in v.items():
                                look(vv, ("ep", int(sid), code, kk) if kk in ("path", "ref") else ("other",))
                        else:
                            look(v, ("other",))
                for k, v in doc.items():
                    if k != "episodes":
                        look(v, ("other",))
            else:
                look(doc, ("other",))
    return refs


def _tidy_copy(sid: int, cfg: dict, code: str, st: dict, rp: str, sroot: str) -> tuple[str | None, str]:
    """The Backup copy of an episode's kept still, found the way Save finds it: (its path, "") or (None, why not)."""
    from . import main as M
    if st.get("logo_removed"):
        return None, "Logo removed (Save copies this one to Backup)"
    ref = st.get("ref")
    if isinstance(ref, str) and os.path.isabs(ref) and os.path.realpath(ref).startswith(sroot + os.sep) and os.path.realpath(ref) != rp:
        return None, "Also used elsewhere"
    m = M._EP_CODE.match(code)
    if not m:
        return None, "Episode not recognised"
    season, first = int(m.group(1)), int(m.group(2))
    try:
        z = M.z_folder(sid, cfg)
        found = sources.z_still(z, season, first, M.season_folders(sid, season), alts=False, exact=True) if z else []
    except HTTPException:
        return None, "Sonarr didn't answer"
    if not found:
        return None, "No copy in Backup"
    for c in found:
        if os.path.splitext(c["ref"])[1].lower() in sources.IMG_EXT and _same_file(rp, c["ref"]):
            return c["ref"], ""
    return None, "Backup copy differs"


def stills_tidy(apply: bool) -> dict:
    """Kept images (data/stills) that an episode's still points at, when the show's Backup Stills folder holds the
    identical file: the episode is pointed at the Backup copy and the data/stills one removed (apply), or just counted
    (preview). Nothing else in data/stills is touched. Returns {files, bytes, kept: {reason: episodes}, note}."""
    from . import autocards as AC
    from . import main as M
    out = {"files": 0, "bytes": 0, "kept": {}, "note": "", "switched": 0, "backup_set": settings.backup_on()}
    if not settings.backup_on() or not os.path.isdir(settings.COVERS):
        out["note"] = "Backup isn't set or can't be reached."
        return out
    if not apply:  # a preview changes nothing, so it blocks nothing: no save or automatic pass waits for it
        try:
            _stills_tidy_run(False, out)
        except (OSError, RuntimeError, HTTPException) as ex:
            out.update(files=0, bytes=0, kept={}, note=f"Couldn't check the saved images: {getattr(ex, 'detail', ex)}.")
        return out
    if not AC._AUTO_LOCK.acquire(timeout=10):
        out["note"] = "Automatic cards are running; try again in a few minutes."
        return out
    try:
        with M._SAVING_LOCK:
            if M._SAVING["n"]:
                out["note"] = "A save is running; try again when it has finished."
                return out
            M._SAVING["tidy"] = True
        try:
            _stills_tidy_run(apply, out)
        except (OSError, RuntimeError, HTTPException) as ex:  # stopped part-way: say what was done, not more or less
            why = getattr(ex, "detail", ex)
            out["note"] = (f"Stopped part-way ({why}). {M.plural_(out['switched'], 'episode')} now use their Backup copy and "
                           f"{M.plural_(out['files'], 'saved image')} {'was' if out['files'] == 1 else 'were'} removed."
                           if out["switched"] or out["files"] else f"Nothing was removed ({why}).")
        finally:
            with M._SAVING_LOCK:
                M._SAVING["tidy"] = False
    finally:
        AC._AUTO_LOCK.release()
        if AC._AUTO_AGAIN:  # a pass asked for while this ran
            threading.Thread(target=AC.auto_run, args=(AC._AUTO_AGAIN.pop() or None,), daemon=True).start()
    return out


def _stills_tidy_run(apply: bool, out: dict):
    from . import main as M
    sroot = os.path.realpath(sources.stills_dir())
    names: dict = {}
    for r, _, fs in os.walk(sroot):
        for f in fs:
            names.setdefault(f, []).append(os.path.realpath(os.path.join(r, f)))
    refs = _stills_refs(sroot, names)
    kept = out["kept"]

    def keep(why, n=1):
        kept[why] = kept.get(why, 0) + n

    # 1. which episodes qualify: still in data/stills, with the identical file in the show's Backup Stills folder
    plan: dict = {}   # show id -> {code: (old realpath, Backup path)}
    qual: dict = {}   # (show id, code) -> old realpath
    sdir = os.path.join(settings.DATA, "shows")
    for fn in sorted(os.listdir(sdir) if os.path.isdir(sdir) else []):
        if not (fn.endswith(".json") and fn[:-5].isdigit()):
            continue
        sid = int(fn[:-5])
        cfg = M.show_cfg(sid)
        mine = {}
        for code, ep in (cfg.get("episodes") or {}).items():
            st = (ep or {}).get("still") if isinstance(ep, dict) else None
            p = st.get("path") if isinstance(st, dict) else None
            if isinstance(p, str) and os.path.realpath(p).startswith(sroot + os.sep):
                mine[code] = (st, os.path.realpath(p), p)
        if not mine:
            continue
        seasons = {}
        try:  # each season's list once (the light one: no file checks): with Sonarr down this show is left alone
            for season in sorted({int(m.group(1)) for m in map(M._EP_CODE.match, mine) if m}):
                seasons[season] = {e["code"]: e for e in M.season_light(sid, season, cfg)}
        except HTTPException:
            keep("Sonarr didn't answer", len(mine))
            continue
        for code, (st, rp, p) in mine.items():
            if os.path.islink(p) or os.path.islink(rp) or not os.path.isfile(rp):
                keep("Not a plain file")
                continue
            season = int(M._EP_CODE.match(code).group(1)) if M._EP_CODE.match(code) else -1
            if code not in seasons.get(season, {}):
                keep("Not in Sonarr")
                continue
            bk, why = _tidy_copy(sid, cfg, code, st, rp, sroot)
            if bk:
                plan.setdefault(sid, {})[code] = (rp, bk)
                qual[(sid, code)] = rp
            else:
                keep(why)

    # 2. a file goes only if every reference to it is a qualifying episode's own still
    def deletable(rp):
        return all(w[0] == "ep" and qual.get((w[1], w[2])) == rp for w in refs.get(rp, []))

    todo = {}  # old realpath -> Backup path (the same file's copy for each episode that uses it)
    for sid, codes in plan.items():
        for code, (rp, bk) in list(codes.items()):
            if deletable(rp):
                todo.setdefault(rp, set()).add(bk)
            else:
                del codes[code]
                keep("Also used elsewhere")
    if not apply:
        for rp in todo:
            out["files"] += 1
            out["bytes"] += os.path.getsize(rp)
        return

    # 3. apply, a show at a time. The slow work (Sonarr's episode lists, comparing the files) is done first; then the show's
    # settings are read again and only the episodes still exactly as they were are changed, so an edit made meanwhile is
    # kept. Still racy, and left so: the instant between that read and the write (nothing locks the show file), the open
    # card editor's Cancel (it puts back the episode's earlier settings, which may name the removed file), and choosing a
    # poster picture while the tidy runs. The kept file is only removed afterwards (step 4).
    done: dict = {}  # old realpath -> Backup paths now used
    for sid, codes in plan.items():
        codes = {c: v for c, v in codes.items() if v[0] in todo}
        if not codes:
            continue
        try:
            cfg0 = M.show_cfg(sid)
            snap = {c: json.dumps((cfg0.get("episodes") or {}).get(c), sort_keys=True) for c in codes}
            seasons = {}  # built from the same settings as snap, so what is changed below is judged on what was snapshotted
            for season in sorted({int(M._EP_CODE.match(c).group(1)) for c in codes}):
                seasons[season] = {e["code"]: e for e in M.season_light(sid, season, cfg0)}
            ready = {}
            for code, (rp, bk) in codes.items():
                if _same_file(rp, bk):
                    ready[code] = (rp, bk)
                else:
                    keep("Backup copy differs")
            cfg = M.show_cfg(sid)  # read again, just before writing
            changed = {}
            for code, (rp, bk) in ready.items():
                ep = (cfg.get("episodes") or {}).get(code) or {}
                st = ep.get("still") or {}
                if json.dumps(ep or None, sort_keys=True) != snap[code] or os.path.realpath(st.get("path") or "") != rp or st.get("logo_removed"):
                    keep("Changed while clearing")
                    continue
                full = seasons[int(M._EP_CODE.match(code).group(1))].get(code)
                if not full:
                    keep("Not in Sonarr")
                    continue
                old_key = M.design_key(sid, full, cfg)
                before = (dict(st), ep.get("saved_key"))  # to put back if the Backup copy turns out to have changed
                new_st = dict(st, path=bk, ref=bk, source="z", was_source=st.get("source"))
                if ep.get("saved_key") and ep["saved_key"] == old_key:  # not Changed before: not Changed after
                    ep["saved_key"] = M.design_key(sid, dict(full, still=dict(full["still"], path=bk, ref=bk, source="z")), cfg)
                ep["still"] = new_st
                changed[code] = (rp, bk, before)
            if not changed:
                continue
            M.save_show_cfg(sid, cfg)
            out["switched"] += len(changed)
            for code, (rp, bk, before) in changed.items():
                done.setdefault(rp, []).append((sid, code, bk, before))
        except HTTPException:
            keep("Sonarr didn't answer", len(codes))
        except OSError:
            keep("Couldn't update", len(codes))
    # 4. delete last: the Backup copy must still be there and the same, and nothing else may point at the file
    refs = _stills_refs(sroot, names)
    for rp, users in done.items():
        bad = [u for u in users if not _same_file(rp, u[2], fresh=True)]  # both files read now, never from memory
        if bad:  # the Backup copy changed meanwhile: put those episodes back on the kept file (it is still there)
            cfg_by_show: dict = {}
            for sid, code, bk, before in bad:
                cfg = cfg_by_show.setdefault(sid, M.show_cfg(sid))
                ep = (cfg.get("episodes") or {}).get(code) or {}
                if (ep.get("still") or {}).get("path") == bk:
                    ep["still"], ep["saved_key"] = before
                    if ep["saved_key"] is None:
                        ep.pop("saved_key")
            for sid, cfg in cfg_by_show.items():
                M.save_show_cfg(sid, cfg)
            keep("Backup copy changed", len(bad))
            continue
        if refs.get(rp):
            keep("Also used elsewhere", len(users))
            continue
        try:
            size = os.path.getsize(rp)
            os.remove(rp)
            out["files"] += 1
            out["bytes"] += size
        except OSError:
            keep("Couldn't remove", 1)
