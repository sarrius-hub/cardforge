#!/bin/sh
# ---------------------------------------------------------------------------
# CardForge - deploy the latest image. Run on the NAS from the project folder:
#     sudo sh deploy.sh
#
# Why not just "compose up -d"? Synology's docker-compose (v1) has a known bug
# when *recreating* a container on newer Docker: it renames the old container
# to <id>_cardforge, then crashes before starting the new one - leaving the
# site down (Bad Gateway) and a ghost container behind. So instead this script
# stops and removes the old container first, clears any leftovers from an
# earlier failed run, then creates a fresh one. Data lives in ./data, so
# removing the container never touches settings, templates or fonts.
# ---------------------------------------------------------------------------
set -u
# Synology keeps docker and docker-compose in /usr/local/bin, which isn't on
# the PATH when this runs as a remote command, so set
# it explicitly.
export PATH="/usr/local/bin:/usr/local/sbin:/usr/bin:/usr/sbin:/bin:/sbin:$PATH"
cd "$(dirname "$0")" || exit 1

if ! command -v docker >/dev/null 2>&1; then
  echo "docker not found - is Container Manager running?"; exit 1
fi

if docker compose version >/dev/null 2>&1; then
  DC="docker compose"
else
  DC="docker-compose"
fi

# Container Manager refuses to start if a bind-mounted folder is missing.
mkdir -p data

echo "== Pulling latest image..."
$DC pull cardforge || { echo "Pull failed - site left running on the current version."; exit 1; }

echo "== Stopping and removing the old container..."
$DC stop cardforge >/dev/null 2>&1
$DC rm -f cardforge >/dev/null 2>&1
# Clear anything left over from an earlier failed recreate (e.g. 9d7f..._cardforge).
for id in $(docker ps -aq --filter "name=cardforge"); do
  name=$(docker inspect -f '{{.Name}}' "$id" | sed 's#^/##')
  case "$name" in
    cardforge|*_cardforge) echo "   removing leftover: $name"; docker rm -f "$id" >/dev/null ;;
  esac
done

echo "== Starting fresh container..."
$DC up -d cardforge || { echo "Start FAILED - see the error above."; exit 1; }

echo "== Waiting for it to report healthy..."
i=0
while [ $i -lt 30 ]; do
  status=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' cardforge 2>/dev/null)
  [ "$status" = "healthy" ] && break
  sleep 2; i=$((i+1))
done

echo
docker logs --tail 3 cardforge
echo
if [ "$status" != "healthy" ]; then
  echo "WARNING: cardforge status is '$status' after 60s - check the log above."
  exit 1
fi
echo "Deploy OK - cardforge is healthy."

# Remove the old CardForge image this deploy replaced (Watchtower does the same
# after its updates). Only untagged images carrying CardForge's own source label
# are removed, so other apps' images are never touched.
docker image prune -f --filter "label=org.opencontainers.image.source=https://github.com/sarrius-hub/cardforge" >/dev/null 2>&1

