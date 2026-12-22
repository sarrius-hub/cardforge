"""Automatic cards (Auto Create): one pass over the shows that have it on, the notification and the background loop (moved out of main.py)."""
from __future__ import annotations

import os
import threading
import time



from . import plugins, push, settings, showroutes


# For shows with "Auto Create" on: each episode in Ready for cards gets its image and card made
# without being asked, then is saved (AUTO_MODE "save") or left for a one-tap OK (AUTO_MODE "ask", the default).
# Runs right after Sonarr's webhook and every hour. One job per episode in DATA/auto/jobs.json:
#   title   waiting for Sonarr's real title (not TBA)
#   image   waiting for an official image (hourly tries; video frames are never used automatically)
#   review  card made, waiting for your OK (Save card)
#   saved   saved automatically
#   needs   stopped: needs you (no image or title after AUTO_WAIT, a missing font or picture, a title too long)
AUTO_WAIT = 2 * 86400          # how long to keep trying for a title or an image before asking


AUTO_RETRY = 3600              # between tries


_AUTO_LOCK = threading.Lock()


_AUTO_AGAIN: set = set()       # shows asked for while a run was busy


_AUTO_STOP = ("Font not found", "Title is too long", "Overlay image not found", "Texture image not found", plugins.NEEDS_PREFIX)  # the last: the template's plugin is off or missing


# ---- which shows are automated (Settings → Automation): one place, asked by the pass, the Sonarr webhook, a card save, the lists and the show page
def scope() -> str:
    """"continuing", "manual" or "off" (settings.auto_scope: AUTO_SCOPE, else the older pause switch, else manual)."""
    return settings.auto_scope()


def _qualify_text(cfg: dict, status: str) -> tuple[str, str]:
    """For the "continuing" scope: ("", "") when a show gets automatic cards, else (code, plain reason): its own template (not Default, the
    file exists), not marked finished, Sonarr says continuing or upcoming, and its template isn't blocked by a plugin that isn't running."""
    from . import main as M
    name = cfg.get("recipe")
    if not name or name == "Default" or not os.path.exists(os.path.join(M.recipe_dir(), M.safe(name) + ".json")):
        return "template", "it has no template of its own"
    if cfg.get("finished") is True:
        return "finished", "it is marked as Complete"
    if (status or "").lower() not in ("continuing", "upcoming"):
        return "status", "Sonarr doesn't list it as continuing or upcoming"
    try:
        block = plugins.card_block(M.load_recipe(name))
    except Exception:
        return "template", "its template can't be read"
    if block:
        return "plugin", "its template needs a plugin that isn't running"
    return "", ""


def _status_of(sid: int) -> str:
    from . import main as M
    return next((s.get("status") or "" for s in M.all_series() if s.get("id") == sid), "")


def automated(sid: int, cfg: dict, scp: str | None = None, status: str | None = None) -> bool:
    """Does this show get automatic cards under the scope? manual: its own Auto Create switch; continuing: it qualifies (see
    _qualify_text; Sonarr's status is looked up unless the caller has it, and Sonarr being down means no); off: never."""
    scp = scp or scope()
    if scp == "off":
        return False
    if scp == "manual":
        return bool(cfg.get("auto"))
    try:
        return not _qualify_text(cfg, _status_of(sid) if status is None else status)[0]
    except Exception:
        return False


def show_state(cfg: dict, status: str) -> dict:
    """What the show page says about automation: {scope, by_scope, why}. by_scope is true only under "continuing" when the show qualifies;
    why is the reason it doesn't (a plain phrase) or ""."""
    scp = scope()
    if scp != "continuing":
        return {"scope": scp, "by_scope": False, "why": ""}
    try:
        code, text = _qualify_text(cfg, status)
    except Exception:
        code, text = "template", "its template can't be read"
    return {"scope": scp, "by_scope": not code, "why": text}


def continuing_shows() -> tuple[list, list]:
    """(automated, held) under the "continuing" scope, each A-Z: rows {sid, title, recipe} (held rows add reason). Raises when Sonarr can't be
    read (callers decide what that means)."""
    from . import main as M
    ok, held = [], []
    for s in M.all_series():
        sid = s["id"]
        if not os.path.exists(M.dpath("shows", f"{sid}.json")):
            continue
        cfg = M.show_cfg(sid)
        try:
            code, text = _qualify_text(cfg, s.get("status") or "")
        except Exception:
            continue
        row = {"sid": sid, "title": s.get("title") or "", "recipe": cfg.get("recipe") or ""}
        if not code:
            ok.append(row)
        elif code == "plugin":
            held.append({**row, "reason": text})
    key = lambda r: (r["title"].lower(), r["sid"])
    return sorted(ok, key=key), sorted(held, key=key)


def _auto_jobs() -> dict:
    from . import main as M
    return M.read_json(M.dpath("auto", "jobs.json"), {})


def _auto_log(job: dict, text: str):
    from . import main as M
    log = M.read_json(M.dpath("auto", "log.json"), [])
    log.insert(0, {"at": time.strftime("%Y-%m-%d %H:%M"), "sid": job["sid"], "show": job["show"], "code": job["code"],
                   "title": job.get("title", ""), "text": text})
    M.write_json(M.dpath("auto", "log.json"), log[:300])


def _auto_notify(job: dict, text: str):
    try:
        t = job.get("title") or ""
        t = "" if not t.strip(" +") or t.strip().upper() == "TBA" else " " + t  # leave Sonarr's placeholder out
        push.send(job["show"], f"{job['code']}{t}: {text}",
                  f"/#/show/{job['sid']}/s/{job['season']}/e/{job['code']}", f"auto-{job['sid']}-{job['code']}")
    except Exception as ex:
        print("CardForge: notification failed:", ex, flush=True)


_AUTO_OUTBOX: list | None = None  # during a pass: the notifications for the show being worked on


AUTO_GROUP = 3                    # more than this many for one show in one pass: one notification for the show


def _auto_flush(sid: int, show: str):
    """Send the show's notifications from this pass: each one, or (more than AUTO_GROUP) one for the show."""
    global _AUTO_OUTBOX
    out, _AUTO_OUTBOX = _AUTO_OUTBOX or [], None
    if len(out) <= AUTO_GROUP:
        for job, text in out:
            _auto_notify(job, text)
        return
    n = {}
    for job, _ in out:
        n[job.get("step")] = n.get(job.get("step"), 0) + 1
    parts = [f"{n[k]} {w}" for k, w in (("review", "built, awaiting approval"), ("saved", "saved automatically"),
                                          ("needs", "needs attention" if n.get("needs") == 1 else "need attention")) if n.get(k)]
    try:
        push.send(show, f"{len(out)} automatic cards: " + " · ".join(parts), "/#/settings/auto", f"auto-{sid}")
    except Exception as ex:
        print("CardForge: notification failed:", ex, flush=True)


def _auto_set(jobs: dict, job: dict, step: str, note: str, notify: str = "", log: str = ""):
    """Move a job to a step; log and notify only when the step actually changes (during a pass the notification
    waits for _auto_flush, so many cards for one show become one notification)."""
    changed = job.get("step") != step or job.get("note") != note
    job.update(step=step, note=note, updated=time.strftime("%Y-%m-%d %H:%M"))
    jobs[job["key"]] = job
    if changed:
        _auto_log(job, log or note)
        if notify and _AUTO_OUTBOX is not None:
            _AUTO_OUTBOX.append((job, notify))
        elif notify:
            _auto_notify(job, notify)


def _auto_episode(sid: int, d: dict, jobs: dict, show_title: str):
    """Take one Ready for cards episode as far as it can go now."""
    from . import main as M
    key, now = f"{sid}:{d['code']}", time.time()
    job = jobs.get(key) or {"key": key, "sid": sid, "show": show_title, "season": d["season"], "code": d["code"],
                            "first": now, "tries": 0}
    job["title"] = d.get("title") or job.get("title") or ""
    down = plugins.down_plugins()  # a plugin that declares card layouts is installed but not running (empty for everyone else)
    if job.get("step") == "needs" and job.get("note") == plugins.DOWN_AUTO and not down:
        job.pop("step", None)  # it was only paused: the plugin runs again, so this episode goes on
    if job.get("step") in ("review", "saved", "needs") or now < job.get("next", 0):
        jobs[key] = job
        return
    if down and settings.load().get("AUTO_MODE") == "save":  # cards would be saved plain without the plugin's layouts: nothing is made or saved
        jobs[key] = job
        return _auto_set(jobs, job, "needs", plugins.DOWN_AUTO, "automatic cards are paused: a plugin that draws card layouts is not running")
    late = now - job["first"] > AUTO_WAIT
    if d.get("tba"):  # never a card with Sonarr's placeholder title
        if late:
            return _auto_set(jobs, job, "needs", "Title still TBA after 2 days", "title still TBA after 2 days; needs attention")
        job["next"] = now + AUTO_RETRY
        return _auto_set(jobs, job, "title", "Awaiting the episode title")
    ep = next((e for e in M.season_episodes(sid, d["season"]) if e["code"] == d["code"]), None)
    if ep is None:
        return
    if not ep["still"]:  # the same search as Download images, without video frames
        info = showroutes.api_show(sid)
        order = [o for o in (info["sources"] or ["z", "tmdb"]) if o != "frame"]
        job["tries"] = job.get("tries", 0) + 1
        showroutes.api_autofill(sid, d["season"], {"codes": [d["code"]], "order": order})
        ep = next((e for e in M.season_episodes(sid, d["season"]) if e["code"] == d["code"]), None)
        if not ep or not ep["still"]:
            if late:
                return _auto_set(jobs, job, "needs", "No episode image found within 2 days", "no episode image found within 2 days; needs attention")
            job["next"] = now + AUTO_RETRY
            return _auto_set(jobs, job, "image", "Awaiting an episode image")
    if not os.path.exists(ep["still"].get("path") or ""):  # chosen, but the file is gone: never draw or save a blank card
        return _auto_set(jobs, job, "needs", "The episode's image file is missing", "the episode's image file is missing; needs attention")
    src = ep["still"].get("source", "")
    job["source"] = M.source_names().get(src, src or "chosen by you")
    img, warn = M.render_ep(sid, ep)
    stop = [w for w in warn if w.startswith(_AUTO_STOP)]
    if stop:
        return _auto_set(jobs, job, "needs", stop[0], "card needs attention: " + stop[0].split(" (")[0].rstrip("."))
    if settings.load().get("AUTO_MODE") == "save":
        M.save_one(sid, ep, replace_still=False)  # Automatic cards never overwrite a still already in Backup
        plex = M.plex_refresh(sid, d["season"], [d["code"]])
        return _auto_set(jobs, job, "saved", f"Saved automatically (image: {job['source']})", "card saved automatically",
                         f"Saved automatically to {M.save_places()} (image: {job['source']}). {plex}")
    _auto_set(jobs, job, "review", f"Card built (image: {job['source']}); awaiting approval",
              "card built; tap to review and save" + (" " + plugins.DOWN_AUTO if down else ""))


def auto_run(only: int | None = None):
    """One pass over the shows with automatic cards on (or just one show). One pass at a time: a request
    that arrives while a pass is running is done right after it."""
    from . import main as M
    if not _AUTO_LOCK.acquire(blocking=False):
        _AUTO_AGAIN.add(only or 0)
        return
    global _AUTO_OUTBOX
    try:
        while True:
            sc = scope()
            if sc == "off":
                return
            smap = None
            if sc == "continuing":
                try:
                    smap = {s["id"]: s.get("status") or "" for s in M.all_series()}
                except Exception as ex:  # never read "Sonarr didn't answer" as "no shows"
                    print(f"CardForge: automatic cards pass skipped, Sonarr's show list couldn't be read: {ex}", flush=True)
                    return
            jobs = _auto_jobs()
            sdir = os.path.join(settings.DATA, "shows")
            shows = [only] if only else sorted(int(p[:-5]) for p in (os.listdir(sdir) if os.path.isdir(sdir) else [])
                                               if p.endswith(".json") and p[:-5].isdigit())
            for sid in shows:
                cfg = M.show_cfg(sid)
                if not automated(sid, cfg, sc, None if smap is None else smap.get(sid, "")):
                    continue
                # manual: when its own switch went on; continuing: when it first qualified (never moved after, except by Clear), so a stale
                # auto_since from an earlier manual spell never brings back a backlog
                skey = "auto_scope_since" if sc == "continuing" else "auto_since"
                if not cfg.get(skey):  # first seen (or switched on before this was recorded): from now on
                    cfg[skey] = M._utc_now()
                    M.save_show_cfg(sid, cfg)
                since, rec = cfg[skey], {}
                _AUTO_OUTBOX = []
                try:
                    rec = M.progress_one(sid, save=True)
                    due = {d["code"]: d for d in rec.get("due", [])}
                    for key in [k for k, j in jobs.items() if j["sid"] == sid and j["code"] not in due]:
                        j = jobs.pop(key)  # carded since (by you or automatically): the job is finished
                        if j.get("step") not in ("saved",):
                            _auto_log(j, "Card saved" if j.get("step") == "review" else "No longer awaiting action")
                    for d in due.values():
                        if d["season"] == 0:
                            continue
                        # never the backlog: an episode that aired before Auto Create was switched on is left for you
                        if f"{sid}:{d['code']}" not in jobs and d.get("aired") and d["aired"] < since:
                            continue
                        # continuing scope: only what has aired on or after the stamp. One with no air date in Sonarr can't be told apart
                        # from the backlog, so it is skipped (an existing job for it is left as it is, never deleted). Manual scope still
                        # includes an undated episode, as before.
                        if sc == "continuing" and not d.get("aired"):
                            continue
                        try:
                            _auto_episode(sid, d, jobs, rec["title"])
                        except Exception as ex:
                            key = f"{sid}:{d['code']}"
                            j = jobs.get(key) or {"key": key, "sid": sid, "show": rec["title"], "season": d["season"],
                                                  "code": d["code"], "first": time.time(), "title": d.get("title", "")}
                            _auto_set(jobs, j, "needs", f"Error: {str(ex)[:160]}", "an error occurred; needs attention")
                except Exception as ex:
                    print(f"CardForge: automatic cards skipped show {sid}: {ex}", flush=True)
                M.write_json(M.dpath("auto", "jobs.json"), jobs)
                _auto_flush(sid, rec.get("title") or cfg.get("title") or f"Show {sid}")
            if not _AUTO_AGAIN:
                return
            nxt = _AUTO_AGAIN.pop()
            only = nxt or None
    finally:
        _AUTO_OUTBOX = None
        _AUTO_LOCK.release()


def _auto_loop():
    time.sleep(60)  # let the NAS settle after a restart
    while True:
        try:
            auto_run()
        except Exception as ex:
            print("CardForge: automatic cards pass failed:", ex, flush=True)
        time.sleep(AUTO_RETRY)
