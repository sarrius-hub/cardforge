"""Tests for Settings -> Automation's one choice (continuing / manual / off): python3 scripts/test_autoscope.py
A temporary DATA_DIR and stand-ins for Sonarr's show list and the episode work; no server, Sonarr or NAS."""
import io, os, sys, tempfile, contextlib, json, threading
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
os.environ["SETUP_CODE"] = "ABC123"
for k in ("SONARR_URL", "SONARR_API_KEY", "RESET_PASSWORD"):
    os.environ.pop(k, None)
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="cfautoscope_")
from starlette.testclient import TestClient

fails = []
def check(label, ok, extra=""):
    print(("ok    " if ok else "FAIL  ") + label + (f"  [{extra}]" if extra else ""))
    if not ok: fails.append(label)

with contextlib.redirect_stdout(io.StringIO()):
    from app import main as M, autocards as AC, settings, showroutes, pushroutes
    c = TestClient(M.app, headers={"X-CardForge": "1"}); c.__enter__()
c.post("/api/setup/verify", json={"code": "ABC123"})
M.settings.save({"SETUP_DONE": "1"})

# ---- settings.auto_scope: the one reader
check("unset: manual", settings.auto_scope({}) == "manual")
check("older pause switch: off", settings.auto_scope({"AUTO_PAUSED": "1"}) == "off")
check("empty pause, empty scope: manual", settings.auto_scope({"AUTO_PAUSED": "", "AUTO_SCOPE": ""}) == "manual")
check("the three values", [settings.auto_scope({"AUTO_SCOPE": v}) for v in ("continuing", "manual", "off")] == ["continuing", "manual", "off"])
check("scope wins over the pause switch", settings.auto_scope({"AUTO_SCOPE": "continuing", "AUTO_PAUSED": "1"}) == "continuing")
check("a bad scope falls back (paused: off, else manual)", settings.auto_scope({"AUTO_SCOPE": "x", "AUTO_PAUSED": "1"}) == "off" and settings.auto_scope({"AUTO_SCOPE": "x"}) == "manual")
real_load = settings.load
settings.load = lambda: {"AUTO_MODE": "ask"}  # a stand-in without the keys (as test_plugin_block.py)
check("settings.load without the keys: manual", settings.auto_scope() == "manual" and AC.scope() == "manual")
settings.load = real_load

def tpl(name, **kw):
    M.write_json(os.path.join(M.recipe_dir(), M.safe(name) + ".json"), {"width": 1280, "height": 720, **kw})

tpl("Own"); tpl("Star Trek: Picard"); tpl("Needs", profile="ghostlayout")
SHOWS = [(1, "Zed", "continuing", {"recipe": "Own"}),
         (2, "alpha", "Continuing", {"recipe": "Star Trek: Picard"}),
         (3, "Ended", "ended", {"recipe": "Own"}),
         (4, "NoRecipe", "continuing", {}),
         (5, "DefaultT", "continuing", {"recipe": "Default"}),
         (6, "Gone", "continuing", {"recipe": "Deleted one"}),
         (7, "AlreadyOn", "continuing", {"recipe": "Own", "auto": True, "auto_since": "2020-01-01T00:00:00Z"}),
         (8, "Finished", "continuing", {"recipe": "Own", "finished": True}),
         (9, "Held", "continuing", {"recipe": "Needs"}),
         (10, "NoFile", "continuing", None),
         (11, "Soon", "upcoming", {"recipe": "Own"})]
for sid, _t, _s, cfg in SHOWS:
    if cfg is not None:
        M.save_show_cfg(sid, {"episodes": {}, **cfg})
M.all_series = lambda *a, **k: [{"id": s, "title": t, "status": st} for s, t, st, _ in SHOWS]

started = []
real_thread = threading.Thread
class T(real_thread):
    def start(self):
        started.append((self._target, self._args))
threading.Thread = T
saved_file = lambda: json.load(open(os.path.join(os.environ["DATA_DIR"], "settings.json")))

# ---- PUT /api/auto
r = c.get("/api/auto"); j = r.json()
check("default scope is manual, not paused", r.status_code == 200 and j["scope"] == "manual" and j["paused"] is False)
check("manual: shows = the shows with Auto Create on", [x["sid"] for x in j["shows"]] == [7], str(j["shows"]))
check("a bad scope is 400", c.put("/api/auto", json={"scope": "all"}).status_code == 400)
j = c.put("/api/auto", json={"scope": "off"}).json()
sf = saved_file()
check("off: both keys written (an older image still sees it paused)", sf.get("AUTO_SCOPE") == "off" and sf.get("AUTO_PAUSED") == "1", str(sf))
check("off: answer says so, no shows listed", j["scope"] == "off" and j["paused"] is True and j["shows"] == [])
check("switching to off starts no pass", started == [], str(started))
j = c.put("/api/auto", json={"scope": "continuing"}).json()
sf = saved_file()
check("continuing: AUTO_SCOPE set and AUTO_PAUSED empty", sf.get("AUTO_SCOPE") == "continuing" and not sf.get("AUTO_PAUSED"), str(sf))
check("a pass is started when the scope changes to continuing", len(started) == 1 and started[0][0] is AC.auto_run, str(started))
c.put("/api/auto", json={"scope": "continuing"})
check("same scope again starts nothing more", len(started) == 1)
c.put("/api/auto", json={"mode": "save"})
check("changing only the mode starts nothing and keeps the scope", len(started) == 1 and AC.scope() == "continuing" and saved_file()["AUTO_MODE"] == "save")
c.put("/api/auto", json={"mode": "ask"})
c.put("/api/auto", json={"scope": "manual"})
check("manual: pass started, pause empty", len(started) == 2 and saved_file().get("AUTO_SCOPE") == "manual" and not saved_file().get("AUTO_PAUSED"))
c.put("/api/auto", json={"scope": "continuing"})
check("back to continuing starts a pass", len(started) == 3)

# ---- continuing eligibility, in /api/auto
j = c.get("/api/auto").json()
check("continuing + upcoming with their own template (A-Z); already-on counts; ended, Default, none, missing file, finished, plugin-held don't",
      [x["title"] for x in j["shows"]] == ["alpha", "AlreadyOn", "Soon", "Zed"], str(j["shows"]))
check("rows are sid and title", all(set(x) == {"sid", "title"} for x in j["shows"] + j["held"]))
check("template needing a missing plugin is held, not listed", [x["sid"] for x in j["held"]] == [9], str(j["held"]))
check("no error flag", j["shows_error"] is False)
check("GET changed no show's own switch", not M.show_cfg(1).get("auto") and M.show_cfg(7).get("auto") is True)
def down(*a, **k): raise RuntimeError("Sonarr is down")
real_series = M.all_series
M.all_series = down
r = c.get("/api/auto"); j = r.json()
check("Sonarr down, continuing: still 200, nothing listed, flagged", r.status_code == 200 and j["shows"] == [] and j["shows_error"] is True, str(j)[:200])
check("Sonarr down: automated() says no", AC.automated(1, M.show_cfg(1), "continuing") is False)
M.all_series = real_series

# ---- show page: what it says about the show
check("show_state: qualifies", AC.show_state(M.show_cfg(1), "continuing") == {"scope": "continuing", "by_scope": True, "why": ""})
check("show_state: upcoming qualifies", AC.show_state(M.show_cfg(11), "Upcoming")["by_scope"] is True)
check("show_state: reasons", [AC.show_state(M.show_cfg(i), s)["why"] for i, s in ((3, "ended"), (4, "continuing"), (8, "continuing"), (9, "continuing"))]
      == ["Sonarr doesn't list it as continuing or upcoming", "it has no template of its own", "it is marked as Complete", "its template needs a plugin that isn't running"],
      str([AC.show_state(M.show_cfg(i), s)["why"] for i, s in ((3, "ended"), (4, "continuing"), (8, "continuing"), (9, "continuing"))]))
c.put("/api/auto", json={"scope": "manual"})
check("show_state outside continuing: scope only", AC.show_state(M.show_cfg(1), "continuing") == {"scope": "manual", "by_scope": False, "why": ""})
c.put("/api/auto", json={"scope": "continuing"})

# ---- the pass: who is automated, backlog, auto_scope_since
work, flushed = [], []
M.progress_one = lambda sid, save=False: {"title": f"T{sid}", "due": [
    {"season": 1, "code": "S01E01", "aired": "2021-05-01T00:00:00Z", "title": "old"},
    {"season": 1, "code": "S01E02", "aired": "2999-01-01T00:00:00Z", "title": "new"}]}
AC._auto_episode = lambda sid, d, jobs, title: work.append((sid, d["code"]))
AC._auto_flush = lambda sid, title: flushed.append(sid)
M.write_json(M.dpath("auto", "jobs.json"), {})
AC.auto_run()
done = sorted({s for s, _ in work})
check("continuing pass works on the qualifying shows only", done == [1, 2, 7, 11], str(done))
check("a stale auto_since is not reused: auto_scope_since is stamped", M.show_cfg(7).get("auto_scope_since") and M.show_cfg(7)["auto_since"] == "2020-01-01T00:00:00Z")
check("no backlog: the episode that aired before the stamp is skipped, the later one taken", all(code == "S01E02" for _, code in work), str(work))
check("a show not automated gets no stamp", "auto_scope_since" not in M.show_cfg(3) and "auto_scope_since" not in M.show_cfg(9))
stamp1 = M.show_cfg(1)["auto_scope_since"]
work.clear(); AC.auto_run()
check("the stamp is never moved by a later pass", M.show_cfg(1)["auto_scope_since"] == stamp1)
# manual mode keeps using auto_since and ignores the continuing stamp
c.put("/api/auto", json={"scope": "manual"})
work.clear(); AC.auto_run()
check("manual pass: only the show with its own switch, from its auto_since (2020): both episodes", sorted(work) == [(7, "S01E01"), (7, "S01E02")], str(work))
M.save_show_cfg(1, {**M.show_cfg(1), "auto": True}); M.save_show_cfg(1, {**M.show_cfg(1), "auto_since": None})
work.clear(); AC.auto_run(1)
check("manual: auto_run(only) fills auto_since when missing", bool(M.show_cfg(1).get("auto_since")))
cfg1 = M.show_cfg(1); cfg1["auto"] = False; M.save_show_cfg(1, cfg1)

# ---- undated episodes: skipped under continuing, still taken under manual
M.progress_one = lambda sid, save=False: {"title": f"T{sid}", "due": [
    {"season": 1, "code": "S01E01", "aired": "2021-05-01T00:00:00Z", "title": "old"},
    {"season": 1, "code": "S01E02", "aired": "2999-01-01T00:00:00Z", "title": "new"},
    {"season": 1, "code": "S01E03", "aired": None, "title": "undated"}]}
M.write_json(M.dpath("auto", "jobs.json"), {"1:S01E03": {"key": "1:S01E03", "sid": 1, "show": "Zed", "season": 1, "code": "S01E03", "step": "needs", "note": "x", "title": "", "first": 1}})
c.put("/api/auto", json={"scope": "continuing"}); work.clear()
AC.auto_run(1)
check("continuing: undated skipped, aired after the stamp taken", work == [(1, "S01E02")], str(work))
check("continuing: an existing job for an undated episode is left in place", "1:S01E03" in M.read_json(M.dpath("auto", "jobs.json"), {}))
M.write_json(M.dpath("auto", "jobs.json"), {})
c.put("/api/auto", json={"scope": "manual"}); work.clear()
AC.auto_run(7)
check("manual: undated still taken as before (aired after auto_since and undated; the 2021 one too, auto_since is 2020)", sorted(work) == [(7, "S01E01"), (7, "S01E02"), (7, "S01E03")], str(work))
c.put("/api/auto", json={"scope": "continuing"})

# ---- webhook, card save, auto_run(only) honour the scope
runs = []
real_run = AC.auto_run
AC.auto_run = lambda *a, **k: runs.append(a)
M.progress_one = lambda sid, save=False: runs.append(("progress", sid)) or {}
import app.autoposters as AP
AP.run = lambda sid: None
def hook(sid): pushroutes._hook_recheck(sid)
def kick(sid):
    started.clear(); showroutes.auto_kick(sid); return [a for _, a in started]
for scp, sid, want_hook, want_kick in (("manual", 1, False, False), ("manual", 7, True, True), ("continuing", 1, True, True),
                                       ("continuing", 3, False, False), ("continuing", 9, False, False), ("off", 7, False, False)):
    c.put("/api/auto", json={"scope": scp}); runs.clear()
    hook(sid)
    ran = runs == [(sid,)]
    check(f"webhook under {scp}, show {sid}: {'auto pass' if want_hook else 'counts only'}", ran == want_hook and (want_hook or runs == [("progress", sid)]), str(runs))
    check(f"card save under {scp}, show {sid}: pass {'started' if want_kick else 'not started'}", bool(kick(sid)) == want_kick)
AC.auto_run = real_run
M.progress_one = lambda sid, save=False: {"title": f"T{sid}", "due": [{"season": 1, "code": "S01E02", "aired": "2999-01-01T00:00:00Z", "title": "new"}]}
for scp, sid, n in (("off", 7, 0), ("manual", 1, 0), ("manual", 7, 1), ("continuing", 1, 1), ("continuing", 3, 0), ("continuing", 9, 0)):
    c.put("/api/auto", json={"scope": scp}); work.clear()
    AC.auto_run(sid)
    check(f"auto_run(only={sid}) under {scp}: {n} episode(s)", len(work) == n, str(work))
c.put("/api/auto", json={"scope": "continuing"}); work.clear()
M.all_series = down
AC.auto_run()
check("continuing and Sonarr down: the pass is skipped, never read as no shows", work == [])
M.all_series = real_series

# ---- Clear
jobs = {"1:S01E02": {"key": "1:S01E02", "sid": 1, "show": "Zed", "season": 1, "code": "S01E02", "step": "needs", "note": "x", "title": "", "first": 1},
        "7:S01E02": {"key": "7:S01E02", "sid": 7, "show": "AlreadyOn", "season": 1, "code": "S01E02", "step": "needs", "note": "x", "title": "", "first": 1}}
M.write_json(M.dpath("auto", "jobs.json"), jobs)
cfg1 = M.show_cfg(1); cfg1["auto_scope_since"] = "2020-02-02T00:00:00Z"; cfg1["auto"] = True; M.save_show_cfg(1, cfg1)
r = c.post("/api/auto/clear", json={"sid": 1}).json()
check("Clear in continuing: that show's list emptied, the other's kept", r["cleared"] == 1 and list(M.read_json(M.dpath("auto", "jobs.json"), {})) == ["7:S01E02"], str(r))
check("Clear in continuing: stamp moved to now, own switch and auto_since untouched", M.show_cfg(1)["auto_scope_since"] > "2020-02-02T00:00:00Z" and M.show_cfg(1)["auto"] is True)
c.put("/api/auto", json={"scope": "manual"})
r = c.post("/api/auto/clear", json={"sid": 7}).json()
check("Clear in manual: as before (list emptied, Auto Create off, auto_since gone)", r["cleared"] == 1 and M.show_cfg(7)["auto"] is False and "auto_since" not in M.show_cfg(7))
check("Clear in manual leaves the continuing stamp alone", M.show_cfg(1)["auto_scope_since"] > "2020-02-02T00:00:00Z")

# ---- retry under off
M.write_json(M.dpath("auto", "jobs.json"), {"1:S01E02": jobs["1:S01E02"]})
c.put("/api/auto", json={"scope": "off"})
r = c.post("/api/auto/retry", json={"sid": 1, "code": "S01E02"})
check("retry under off: 409 'Automation is off'", r.status_code == 409 and "Automation is off" in r.text, r.text)
check("the removed routes are gone", c.get("/api/auto/continuing").status_code in (404, 405) and c.post("/api/auto/continuing", json={"sids": []}).status_code in (404, 405))
threading.Thread = real_thread
print("autoscope: %s" % ("all passed" if not fails else "%d failed" % len(fails)))
sys.exit(1 if fails else 0)
