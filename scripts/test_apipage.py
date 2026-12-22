"""Test: Settings -> API (settings-pages.js). Reads the front-end file as text (no browser) and checks that the addresses it lists are the
dev kit's real routes, that the section sits in the Add-ons group right after Plugins, and that the "Copy for an AI" brief says what the
code does (X-CardForge on POSTs, the login rule). Looks and layout are checked with Playwright by hand, not here.
Run: python3 scripts/test_apipage.py  (from the repo root, or anywhere with PYTHONPATH=/srv inside the image)"""
import os
import re
import sys
import tempfile

root = tempfile.mkdtemp()
os.environ.update(DATA_DIR=os.path.join(root, "data"), TV_DIR=os.path.join(root, "tv"))
os.makedirs(os.environ["TV_DIR"])
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, ".."))

from app import main as M  # noqa: E402
from app import csrf  # noqa: E402

fails = []


def check(label, ok, detail=""):
    if not ok:
        fails.append(label)
        print("FAIL", label, detail)


src = open(os.path.join(os.path.dirname(M.__file__), "static", "settings-pages.js"), encoding="utf-8").read()
kit = re.search(r"const DEV_KIT = \[(.*?)\n\];", src, re.S)
check("DEV_KIT is in settings-pages.js", bool(kit))
rows = re.findall(r"\['(GET|POST)', '([^']+)'", kit.group(1)) if kit else []

# the routes the app really has under /api/plugin-dev
real = set()
for r in M.app.routes:
    if getattr(r, "path", "").startswith("/api/plugin-dev"):
        for m in r.methods - {"HEAD"}:
            real.add((m, r.path.replace("{pid}", "{id}")))  # the page words the example form as {id}
check("every listed address is a real route", set(rows) == real, f"\n   page {sorted(rows)}\n   app  {sorted(real)}")
check("no address is listed twice", len(rows) == len(set(rows)))
posts = [p for m, p in rows if m == "POST"]
check("the POST rows need the X-CardForge header (csrf.needs_check)", bool(posts) and all(csrf.needs_check("POST", p) for p in posts))
check("the GET rows need no header", all(not csrf.needs_check("GET", p) for m, p in rows if m == "GET"))

# the section: id, icon that exists, Add-ons group right after plugins
sec = re.search(r"\{id: 'api', name: 'API', icon: '(\w+)', note: '[^']+', body: \(\) => apiPanel\(\)\}", src)
check("the API section is defined", bool(sec))
icons = open(os.path.join(os.path.dirname(M.__file__), "static", "app.js"), encoding="utf-8").read()
check("its icon exists in app.js", bool(sec) and re.search(rf"^\s+{sec.group(1)}: '<", icons, re.M) is not None)
check("it comes right after Plugins in the section list", src.index("{id: 'plugins', name: 'Plugins'") < src.index("{id: 'api', name: 'API'") < src.index("...CFPlugins.settingsSections()"))
check("it is in the Add-ons group after plugins and the pages plugins add", "['Add-ons', ['plugins', ...sections.filter(x => x.plugin).map(x => x.id), 'api']]" in src)

# the brief
brief = re.search(r"function devKitLiveBrief\(base\) \{(.*?)\n\}\n", src, re.S)
b = brief.group(1) if brief else ""
check("the brief names the X-CardForge header", "X-CardForge: 1" in b)
check("the brief says validate before handing back", "Before you hand the plugin back" in b and b.index("/guide") < b.index("/schema") < b.index("/validate-files"))
check("the brief states the login rule the code has (auth.blocked)", "cf_session" in b and "home-network" in b)
check("the brief names Settings -> Plugins for the zip", "Settings → Plugins → Add plugin" in b)
check("the cookie name is the real one", "cf_session" in b and M.auth.COOKIE == "cf_session")
# the public brief ("Copy for an AI") points at the public kit repo, not at this site
pub = re.search(r"function devKitBrief\(base\) \{(.*?)\n\}\n", src, re.S)
pb = pub.group(1) if pub else ""
check("the public brief reads the guide, then the schema, then the example", "KIT_RAW}/docs/guide.md" in pb and pb.index("guide.md") < pb.index("plugin.schema.json") < pb.index("examples/cbs"))
check("the public brief names the checker and the Add plugin step", "validator/check_plugin.py" in pb and "Settings → Plugins → Add plugin" in pb)
check("the public brief has no address of this site", "${base}" not in pb)
check("the kit repo address is the public one", "const KIT_REPO = 'https://github.com/sarrius-hub/cardforge-plugin-kit'" in src and "KIT_RAW = 'https://raw.githubusercontent.com/sarrius-hub/cardforge-plugin-kit/main'" in src)
check("the section links to Settings -> Plugins", "href: '#/settings/plugins'" in src[src.index("async function apiPanel"):])

if fails:
    print(f"{len(fails)} failed")
    sys.exit(1)
print("all passed")
