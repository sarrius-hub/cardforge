"""Writes the files of the public plugin kit repo from this CardForge's own code: python3 scripts/export_plugin_kit.py OUTDIR [--repo OWNER/NAME]

Nothing here changes CardForge and nothing is pushed anywhere; it only writes into OUTDIR (which must be empty or not exist).
What comes out (see README.md in the output):
  docs/guide.md, schema/plugin.schema.json, kit.json   made by app/plugindev.py (guide(), schema(), limits()), so they match this version
  examples/cbs/                                        the CBS plugin from external-plugins/ (the only example; the other plugins are not published)
  validator/                                           the real plugindev / plugininstall / plugins / pluginsafety files, copied unchanged, run
                                                       with small stand-ins for the web framework and CardForge's settings (never imports a plugin)
  action.yml, .github/workflows/, site/, LICENSE, README.md
The licence is MIT, copyright "CardForge contributors". Run scripts/test_plugin_kit_export.py to check the copy answers exactly like the app."""
import argparse
import json
import os
import shutil
import sys
import tempfile

here = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(here, ".."))
sys.path.insert(0, ROOT)

COPIED = ("plugindev.py", "plugininstall.py", "plugins.py", "pluginsafety.py")
EXAMPLE = "cbs"
EXAMPLE_ROOT = os.path.join(ROOT, "external-plugins")   # the example is kept here now; no plugin ships in the image

# the one step of the app's guide that points at a running CardForge; the public copy points at the validator instead
STEP2_OLD = ("2. Check them: `POST /api/plugin-dev/validate-files` with `{\"files\": {\"plugin.json\": \"...\", \"plugin.py\": \"...\"}}`, or `POST /api/plugin-dev/validate` with the .zip. "
             "Both need the header `X-CardForge: 1`. The check reads the files only; it never runs them.\n")
STEP2_NEW = ("2. Check them with the validator in this repo: `python3 validator/check_plugin.py <folder or .zip>` (add `--json` for a machine-readable answer). "
             "A running CardForge also offers the same check at `POST /api/plugin-dev/validate`, but you do not need one. The check reads the files only; it never runs them.\n")

LICENSE = """MIT License

Copyright (c) CardForge contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

# ---- stand-ins so the copied files import without CardForge or FastAPI -----------------------------------------------------------
STUB_FASTAPI = '''"""Stand-in for the few FastAPI names the copied files import. Only the validator's check runs; no route is ever served."""
class HTTPException(Exception):
    def __init__(self, status_code=500, detail=""):
        super().__init__(detail)
        self.status_code, self.detail = status_code, detail
class APIRouter:
    def _deco(self, *a, **k):
        return lambda fn: fn
    get = post = put = delete = _deco
def Depends(x=None):
    return x
class Request:
    pass
class PlainTextResponse:
    pass
'''
STUB_STARLETTE = '''async def run_in_threadpool(fn, *a, **k):
    return fn(*a, **k)
'''
RENDER_NAMES = ("get_font", "cover", "text_block", "line_width", "word_gap", "reword_season", "hex_rgb", "glyph_safe", "font_index")
STUB_NOOPS = '''"""Stand-in for CardForge's %s: the checker only reads which names api.draw / api.poster offer, it never draws."""
%s
'''
STUB_SETTINGS = '''"""Stand-in for CardForge's settings: only a scratch folder (set by check_plugin.py) where a plugin is unpacked and removed again."""
DATA = ""
'''
STUB_ACTIVITY = '''"""Stand-in for CardForge's activity log: the validator writes nothing."""
def add(*a, **k):
    pass
def add_once(*a, **k):
    pass
'''

CLI = '''#!/usr/bin/env python3
"""Checks a CardForge plugin (a folder or a .zip) without running it: python3 check_plugin.py PATH [--json] [--as-example]

It is CardForge's own check (plugininstall.check_zip, the code reading in plugindev.py and the hints in pluginsafety.py, copied unchanged from
the CardForge version named in ../kit.json). Nothing of the plugin is imported or run. Exit code 0 = no errors, 1 = errors, 2 = could not start."""
import json
import os
import shutil
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "stubs"))   # fastapi, starlette stand-ins
sys.path.insert(0, HERE)

# CardForge's own ids a plugin may not take (the plugins that ship with it: none at present); only their names are needed
SHIPPED_IDS = %(shipped)s


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    as_json = "--json" in argv
    ids = [] if "--as-example" in argv else SHIPPED_IDS   # --as-example: for the shipped example itself, whose id CardForge already has
    if len(args) != 1:
        print(__doc__)
        return 2
    target = args[0]
    work = tempfile.mkdtemp(prefix="cfcheck_")
    try:
        from app import plugininstall, plugins, plugindev, settings
        settings.DATA = work
        shipped = os.path.join(work, "shipped")
        for pid in ids:
            os.makedirs(os.path.join(shipped, pid))
        plugins.builtin_dir = lambda: shipped
        zpath = target
        if os.path.isdir(target):
            zpath = os.path.join(work, "folder.zip")
            with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as zf:
                for root, dirs, names in os.walk(target):
                    dirs[:] = sorted(d for d in dirs if d not in (".git", "__pycache__", "node_modules"))
                    for n in sorted(names):
                        p = os.path.join(root, n)
                        if not os.path.islink(p):
                            zf.write(p, os.path.relpath(p, target).replace(os.sep, "/"))
        elif not os.path.isfile(target):
            print(f"No such file or folder: {target}")
            return 2
        stage = plugininstall.new_stage()
        try:
            res = plugindev.check(zpath, stage)
        finally:
            plugininstall.drop(stage)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if as_json:
        print(json.dumps(res, indent=2))
    else:
        p = res.get("plugin")
        print(f"{p['name']} ({p['id']}) version {p['version']}, plugin API {p['api']}" if p else "Plugin not readable")
        for title, key in (("Errors", "errors"), ("Warnings", "warnings")):
            if res[key]:
                print(f"\\n{title}:")
                for m in res[key]:
                    print("  - " + m)
        h = (res.get("hints") or {}).get("lines") or []
        if h:
            print("\\nCode hints (" + res["hints"]["note"] + "):")
            for m in h:
                print("  - " + m)
        print("\\n" + ("OK: no errors." if res["ok"] else "Not OK.") + " " + res["next"])
        print("(" + res["not_checked"] + ")")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
'''

ACTION = """name: Check a CardForge plugin
description: Checks a CardForge plugin folder or .zip with CardForge's own plugin check. Nothing of the plugin is imported or run.
inputs:
  path:
    description: The plugin folder (holding plugin.json) or a .zip of it, relative to the repository.
    required: true
  args:
    description: Extra options for the check, such as --json.
    required: false
    default: ""
runs:
  using: composite
  steps:
    - uses: actions/setup-python@v5
      with:
        python-version: "3.12"
    - shell: bash
      env:
        CF_PATH: ${{ inputs.path }}
        CF_ARGS: ${{ inputs.args }}
      run: python3 "${{ github.action_path }}/validator/check_plugin.py" "$CF_PATH" $CF_ARGS
"""

WORKFLOW_CHECK = """name: Check
on:
  push:
  pull_request:
permissions:
  contents: read
jobs:
  examples:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - name: The example plugin passes the validator
        run: python3 validator/check_plugin.py examples/cbs --as-example
      - name: A broken plugin is refused
        run: |
          mkdir -p /tmp/broken && echo '{"id": "x"}' > /tmp/broken/plugin.json
          if python3 validator/check_plugin.py /tmp/broken --as-example; then echo "should have failed"; exit 1; fi
      - name: Use the action from this repo
        uses: ./
        with:
          path: examples/cbs
          args: --as-example
"""

WORKFLOW_PAGES = """name: Pages
on:
  push:
    branches: [main]
permissions:
  contents: read
  pages: write
  id-token: write
concurrency:
  group: pages
  cancel-in-progress: true
jobs:
  deploy:
    runs-on: ubuntu-latest
    environment:
      name: github-pages
      url: ${{ steps.deployment.outputs.page_url }}
    steps:
      - uses: actions/checkout@v4
      - name: Collect the site
        run: |
          mkdir _site
          cp site/index.html _site/
          cp docs/guide.md kit.json _site/
          cp schema/plugin.schema.json _site/
      - uses: actions/configure-pages@v5
      - uses: actions/upload-pages-artifact@v3
        with:
          path: _site
      - id: deployment
        uses: actions/deploy-pages@v4
"""

SITE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CardForge plugin guide</title>
<style>
  body { font: 16px/1.55 system-ui, sans-serif; max-width: 52rem; margin: 0 auto; padding: 1rem 16px 4rem; color: #1b1b1f; background: #fff; }
  pre { overflow-x: auto; background: #f3f3f6; padding: .75rem; border-radius: 6px; }
  code { font-size: .92em; }
  a { color: #3b5bdb; }
  @media (prefers-color-scheme: dark) { body { color: #e6e6ea; background: #15151a; } pre { background: #22222a; } a { color: #8fa8ff; } }
</style>
</head>
<body>
<p><a href="guide.md">guide.md</a> · <a href="plugin.schema.json">plugin.schema.json</a> · <a href="kit.json">kit.json</a></p>
<div id="out">Loading the guide…</div>
<script src="https://cdnjs.cloudflare.com/ajax/libs/marked/12.0.2/marked.min.js"></script>
<script>
fetch('guide.md').then(r => r.text()).then(t => {
  const out = document.getElementById('out');
  if (window.marked) out.innerHTML = marked.parse(t); else { const p = document.createElement('pre'); p.textContent = t; out.replaceChildren(p); }
}).catch(() => { document.getElementById('out').textContent = 'The guide could not be loaded. Open guide.md directly.'; });
</script>
</body>
</html>
"""

README = """# CardForge plugin kit

Everything an AI model or a person needs to write a plugin for CardForge (a private, self-hosted app for making TV title cards), as plain files. CardForge itself is private; this repo holds only the plugin help and a checker.

## For an AI model: start here

1. Read the guide: https://raw.githubusercontent.com/{repo}/main/docs/guide.md
2. The `plugin.json` JSON Schema: https://raw.githubusercontent.com/{repo}/main/schema/plugin.schema.json
3. A complete small example (an image source): `examples/cbs/` (https://github.com/{repo}/tree/main/examples/cbs)
4. Limits and the plugin API version: https://raw.githubusercontent.com/{repo}/main/kit.json
5. Check the plugin before handing it back (a model that can run Python): `python3 validator/check_plugin.py <folder or .zip>`. Fix every error and run it again.

The person then adds the zip in CardForge under Settings → Plugins → Add plugin.

## Check a plugin

```
python3 validator/check_plugin.py path/to/my-plugin        # a folder with plugin.json at its top
python3 validator/check_plugin.py my-plugin.zip --json
```

Needs Python 3.10 or newer and nothing else. It is CardForge's own check, copied unchanged, so it finds what Add plugin would refuse, reads the code without running it and lists hints. It never imports or runs the plugin. It cannot tell whether `register(api)` works when it really runs, whether a site answers, or how a card looks.

### In GitHub Actions

```yaml
- uses: actions/checkout@v4
- uses: {repo}@main
  with:
    path: my-plugin
```

## What is here

| Path | What |
|---|---|
| `docs/guide.md` | The plugin guide, written from CardForge's code |
| `schema/plugin.schema.json` | JSON Schema for `plugin.json` |
| `kit.json` | The plugin API version, size limits and which CardForge version this came from |
| `examples/cbs/` | A small example plugin (an image source) |
| `validator/` | The checker |
| `action.yml` | The GitHub Action |
| `site/` | The page published on GitHub Pages |

## Kept up to date

These files are generated from CardForge's own code (`scripts/export_plugin_kit.py`), so they are replaced as a whole with each CardForge change that touches the plugin API. Do not edit them by hand. Generated from CardForge {version}, plugin API {api}.

## Licence

MIT, copyright CardForge contributors. See LICENSE.
"""


def _git_short() -> str:
    import subprocess
    try:
        return subprocess.run(["git", "rev-parse", "--short=7", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def build(out: str, repo: str) -> None:
    os.environ.setdefault("SETUP_CODE", "export")
    scratch = tempfile.mkdtemp(prefix="cfexport_")
    os.environ["DATA_DIR"] = scratch
    from app import plugindev, plugins
    version = os.environ.get("APP_VERSION") or _git_short() or "dev"
    try:
        os.makedirs(out, exist_ok=True)
        if os.listdir(out):
            raise SystemExit(f"{out} is not empty.")
        W = lambda rel, text: (os.makedirs(os.path.dirname(os.path.join(out, rel)) or out, exist_ok=True),
                               open(os.path.join(out, rel), "w", encoding="utf-8", newline="\n").write(text))
        guide = plugindev.guide(EXAMPLE_ROOT)
        if STEP2_OLD not in guide:
            raise SystemExit("The app's guide no longer has the step this exporter rewrites; update STEP2_OLD in scripts/export_plugin_kit.py.")
        W("docs/guide.md", guide.replace(STEP2_OLD, STEP2_NEW))
        W("schema/plugin.schema.json", json.dumps(plugindev.schema(), indent=2) + "\n")
        kit = {"cardforge_version": version, **plugindev.limits()}
        W("kit.json", json.dumps(kit, indent=2) + "\n")
        files = plugindev.example_files(EXAMPLE, EXAMPLE_ROOT)
        if not files:
            raise SystemExit(f"The example plugin {EXAMPLE!r} was not found in {EXAMPLE_ROOT}.")
        for name, text in files.items():
            W(f"examples/{EXAMPLE}/{name}", text)
        os.makedirs(os.path.join(out, "validator", "app"), exist_ok=True)
        for fn in COPIED:
            shutil.copyfile(os.path.join(ROOT, "app", fn), os.path.join(out, "validator", "app", fn))
        W("validator/app/__init__.py", "")
        W("validator/app/settings.py", STUB_SETTINGS)
        # api.draw / api.poster only need to exist so the checker can read their member names: stand-ins with the same names
        from app import postertemplates as PT
        W("validator/app/render.py", STUB_NOOPS % ("render.py", "\n".join(f"def {n}(*a, **k):\n    raise RuntimeError('stand-in')\n" for n in RENDER_NAMES)))
        W("validator/app/psdimport.py", STUB_NOOPS % ("psdimport.py", "def _text_spec(*a, **k):\n    raise RuntimeError('stand-in')\n"))
        W("validator/app/postertemplates.py", STUB_NOOPS % ("postertemplates.py",
          f"W, H = {PT.W}, {PT.H}\n\ndef picture_ok(*a, **k):\n    raise RuntimeError('stand-in')\n\ndef tdir():\n    raise RuntimeError('stand-in')\n"))
        W("validator/app/ffmpegtool.py", STUB_NOOPS % ("ffmpegtool.py", "def available(*a, **k):\n    raise RuntimeError('stand-in')\n"))
        W("validator/app/sources.py", STUB_NOOPS % ("sources.py", "\n".join(f"def {n}(*a, **k):\n    raise RuntimeError('stand-in')\n" for n in ("duration", "grab", "gray_frames"))))
        W("validator/app/activitylog.py", STUB_ACTIVITY)
        W("validator/stubs/fastapi/__init__.py", STUB_FASTAPI)
        W("validator/stubs/fastapi/responses.py", "class PlainTextResponse:\n    pass\n")
        W("validator/stubs/starlette/__init__.py", "")
        W("validator/stubs/starlette/concurrency.py", STUB_STARLETTE)
        shipped = [e["id"] for e in plugindev._shipped()]
        W("validator/check_plugin.py", CLI % {"shipped": repr(shipped)})
        W("action.yml", ACTION)
        W(".github/workflows/check.yml", WORKFLOW_CHECK)
        W(".github/workflows/pages.yml", WORKFLOW_PAGES)
        W("site/index.html", SITE)
        W("LICENSE", LICENSE)
        W("README.md", README.format(repo=repo, version=version, api=plugins.API_VERSION).replace("OWNER/REPO", repo))
        W(".gitignore", "__pycache__/\n*.pyc\n")
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--repo", default="OWNER/REPO", help="the public repo, owner/name, written into the README's links")
    a = ap.parse_args()
    build(a.out, a.repo)
    print("written to", a.out)
