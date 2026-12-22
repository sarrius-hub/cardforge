"""Checks for the guided tour (app/static/tour.js) that need no browser: it is loaded before boot.js, Finish setup and Settings
start it, and every class a step points at still exists in the page code. Run: python3 scripts/test_tour.py"""
import os, re, sys
S = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "static")
rd = lambda n: open(os.path.join(S, n), encoding="utf-8").read()
fails = []
def check(label, ok, extra=""):
    print(("ok    " if ok else "FAIL  ") + label + (f"  [{extra}]" if extra else ""))
    if not ok: fails.append(label)

index, tour = rd("index.html"), rd("tour.js")
check("tour.js is listed before boot.js", 0 <= index.find('src="tour.js') < index.find('src="boot.js'))
check("tour.js is not named like app.js (the build stamp finder)", "app.js" not in "tour.js")
check("Finish setup offers the tour", "tourOffer()" in rd("setup.js"))
check("Settings has a Guided tour section that starts it", "id: 'tour'" in rd("settings-pages.js") and "tourStart()" in rd("settings-pages.js"))
check("the Settings sidebar lists the tour section", re.search(r"\['About', \['tour', 'credits'\]\]", rd("settings-pages.js")) is not None)
code = "\n".join(rd(f) for f in os.listdir(S) if f.endswith(".js") and f != "tour.js") + rd("style.css")
steps = re.findall(r"\{hash: '([^']*)', wait: '([^']*)', target: '([^']*)'", tour)
check("the tour has steps", len(steps) >= 6, str(len(steps)))
for hsh, wait, target in steps:
    for sel in (wait, target):
        for cls in re.findall(r"\.([A-Za-z][\w-]*)", sel):
            check(f"class .{cls} (step {target}) exists in the page code", cls in code)
for cls in ("tour-ring", "tour-pop", "tour-block", "touring"):
    check(f"style.css has {cls}", cls in rd("style.css"))
check("page scrolling is locked during the tour", "touchmove" in tour and "wheel" in tour)
print("\n%d failed" % len(fails) if fails else "\nall passed")
sys.exit(1 if fails else 0)
