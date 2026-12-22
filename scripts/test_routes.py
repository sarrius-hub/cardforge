"""Every URL the app answers, by method and path. A split of main.py into routers must not lose, rename or double up a route
(a path registered twice is silently shadowed): run after a split and any difference is shown.
To add or remove a route on purpose, edit ROUTES below (the failure prints the lines to change).
Run: python3 scripts/test_routes.py  (from the repo root, or from anywhere with PYTHONPATH=/srv inside the image)"""
import collections
import os
import sys
import tempfile

root = tempfile.mkdtemp()
os.environ.update(DATA_DIR=os.path.join(root, "data"), TV_DIR=os.path.join(root, "tv"))
os.makedirs(os.environ["TV_DIR"])
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from app import main as M  # noqa: E402

ROUTES = """
DELETE /api/auth/password
DELETE /api/fonts/{name}
DELETE /api/imgcache
DELETE /api/logs/{cat}
DELETE /api/mediux
DELETE /api/plugins/{pid}
DELETE /api/poster-templates/{name}
DELETE /api/pull/{job_id}
DELETE /api/recipes/{name}
DELETE /api/tools/{key}
GET /api/arr-status
GET /api/asset-size
GET /api/asset-thumb
GET /api/assets
GET /api/auth/status
GET /api/auto
GET /api/cutout/status
GET /api/file
GET /api/font-find/logo
GET /api/fonts
GET /api/fonts/export-all
GET /api/fonts/preview.png
GET /api/health
GET /api/img
GET /api/imgcache
GET /api/imgcache/clearable
GET /api/imgcache/stills
GET /api/locations
GET /api/locations/browse
GET /api/logs
GET /api/logs/export
GET /api/mediux
GET /api/mediux.zip
GET /api/mediux/show.zip
GET /api/names
GET /api/networks
GET /api/plugin-dev
GET /api/plugin-dev/examples
GET /api/plugin-dev/examples/{pid}
GET /api/plugin-dev/guide
GET /api/plugin-dev/schema
GET /api/plugins
GET /api/plugins/safe-mode
GET /api/plugins/sources
GET /api/plugins/{pid}/mark-templates
GET /api/plugins/{pid}/review
GET /api/pull
GET /api/plugins/{pid}/static/{path:path}
GET /api/poster-library
GET /api/poster-search
GET /api/poster-set/{key}
GET /api/poster-sets
GET /api/poster-templates
GET /api/poster-templates/export-all
GET /api/poster-templates/{name}
GET /api/poster-templates/{name}/download
GET /api/poster-templates/{name}/json
GET /api/poster-templates/{name}/thumb.jpg
GET /api/poster-thumb/{key}
GET /api/poster/{key}
GET /api/poster/{key}/art
GET /api/poster/{key}/logos
GET /api/poster/{key}/logos/fanart
GET /api/poster/{key}/poster.jpg
GET /api/poster/{key}/target
GET /api/posters
GET /api/posterthumbs/status
GET /api/progress
GET /api/progress/scan
GET /api/push
GET /api/radarr-folders
GET /api/restart
GET /api/recipes
GET /api/recipes/export-all
GET /api/recipes/{name}
GET /api/recipes/{name}/download
GET /api/recipes/{name}/font-check-shows
GET /api/recipes/{name}/saved-cards
GET /api/recipes/{name}/thumb.jpg
GET /api/series
GET /api/settings
GET /api/setup/status
GET /api/show/{sid}
GET /api/show/{sid}/ep/{season}/{code}/candidates
GET /api/show/{sid}/ep/{season}/{code}/card.jpg
GET /api/show/{sid}/ep/{season}/{code}/frames
GET /api/show/{sid}/ep/{season}/{code}/raw
GET /api/show/{sid}/logo-spots
GET /api/show/{sid}/season/{season}
GET /api/show/{sid}/season/{season}/mediux
GET /api/show/{sid}/season/{season}/mediux.zip
GET /api/show/{sid}/season/{season}/sheet.jpg
GET /api/sonarr-folders
GET /api/templates/plugins
GET /api/templates/thumbkeys
GET /api/templates/usage
GET /api/thumb
GET /api/tools
GET /api/tv-folders/unmatched
GET /api/tvfolders
GET /api/version
GET /api/zfolders
GET /docs
GET /docs/oauth2-redirect
GET /openapi.json
GET /redoc
POST /api/assets
POST /api/auth/login
POST /api/auth/logout
POST /api/auto/clear
POST /api/auto/log/clear
POST /api/auto/retry
POST /api/cutout/prepare
POST /api/font-find
POST /api/fonts
POST /api/fonts/find-missing
POST /api/fonts/{name}/rename
POST /api/hooks/radarr
POST /api/hooks/sonarr
POST /api/logo/warm
POST /api/mediaserver/test
POST /api/names/preview
POST /api/plugin-dev/validate
POST /api/plugin-dev/validate-files
POST /api/plugins/install
POST /api/plugins/safe-mode
POST /api/plugins/{pid}/mark-templates
POST /api/plugins/{pid}/replace
POST /api/plugins/{pid}/trust
POST /api/plugins/{pid}/enabled
POST /api/poster-templates
POST /api/poster-templates/new
POST /api/poster-templates/{name}/cutout
POST /api/poster-templates/{name}/cutout/mask
POST /api/poster-templates/{name}/duplicate
POST /api/poster-templates/{name}/font
POST /api/poster-templates/{name}/picture
POST /api/poster-templates/{name}/rename
POST /api/poster-templates/{name}/auto-posters
POST /api/poster-templates/{name}/create-missing
POST /api/poster-templates/{name}/update-posters
POST /api/poster/colours
POST /api/poster/preview
POST /api/poster/preview-part
POST /api/poster/{key}/choose
POST /api/poster/{key}/plex
POST /api/poster/{key}/save
POST /api/poster/{key}/save-as-template
POST /api/poster/{key}/template
POST /api/poster/{key}/upload
POST /api/posterthumbs/build
POST /api/preview
POST /api/progress/refresh
POST /api/push/subscribe
POST /api/push/test
POST /api/push/unsubscribe
POST /api/radarr/scan
POST /api/restart
POST /api/recipes/import
POST /api/recipes/psd-layers
POST /api/recipes/{name}/copy
POST /api/recipes/{name}/font-check
POST /api/recipes/{name}/rename
POST /api/settings/export
POST /api/settings/import
POST /api/settings/import/check
POST /api/setup/finalize
POST /api/setup/test/folder
POST /api/setup/test/media
POST /api/setup/test/plex
POST /api/setup/test/radarr
POST /api/setup/test/sonarr
POST /api/setup/test/tmdb
POST /api/setup/verify
POST /api/show/{sid}/ep/{season}/{code}/choose
POST /api/show/{sid}/ep/{season}/{code}/logo/apply
POST /api/show/{sid}/ep/{season}/{code}/logo/preview
POST /api/show/{sid}/ep/{season}/{code}/logo/undo
POST /api/show/{sid}/ep/{season}/{code}/save
POST /api/show/{sid}/ep/{season}/{code}/upload
POST /api/pull/stop
POST /api/save-job
POST /api/show/{sid}/pull
POST /api/show/{sid}/reset
POST /api/show/{sid}/save-plan
POST /api/show/{sid}/season/{season}/autofill
POST /api/show/{sid}/season/{season}/bulk
POST /api/show/{sid}/season/{season}/plex
POST /api/show/{sid}/season/{season}/save
POST /api/show/{sid}/template
POST /api/show/{sid}/tv-folder
POST /api/show/{sid}/warm
POST /api/template-preview
POST /api/template-warm
POST /api/tools/{key}/download
POST /api/tools/{key}/stop
PUT /api/auth/home
PUT /api/auth/password
PUT /api/auto
PUT /api/locations
PUT /api/names
PUT /api/networks
PUT /api/poster-set/{key}
PUT /api/poster-templates/{name}/json
PUT /api/poster/{key}
PUT /api/recipes/{name}
PUT /api/settings
PUT /api/show/{sid}
PUT /api/show/{sid}/ep/{season}/{code}
PUT /api/show/{sid}/ep/{season}/{code}/raw
PUT /api/show/{sid}/logo-spots
""".split("\n")
ROUTES = [r for r in ROUTES if r]
OTHER = ['Mount ']

found = [f"{m} {r.path}" for r in M.app.routes if getattr(r, "methods", None) for m in sorted(r.methods) if m != "HEAD"]
other = sorted(f"{type(r).__name__} {r.path}" for r in M.app.routes if not getattr(r, "methods", None))
fails = []
dups = [k for k, n in collections.Counter(found).items() if n > 1]
if dups:
    fails.append("registered twice (the second never answers): %s" % dups)
lost = sorted(set(ROUTES) - set(found))
new = sorted(set(found) - set(ROUTES))
if lost:
    fails.append("routes gone: %s" % lost)
if new:
    fails.append("routes not in the list (add them if wanted): %s" % new)
if other != OTHER:
    fails.append("mounts / websockets changed: got %s, want %s" % (other, OTHER))
for f in fails:
    print("FAIL", f)
print("routes: %d answered, %s" % (len(set(found)), "all passed" if not fails else "%d problems" % len(fails)))
sys.exit(1 if fails else 0)
