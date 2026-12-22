# Getting started

This page covers installing CardForge, the folders it needs, the first-run setup, updating and rolling back, and the
environment variables. For a tour of every page, see the [User guide](USER_GUIDE.md).

---

## Before you start

- Docker with Docker Compose, on a machine that can see your TV library.
- [Sonarr](https://sonarr.tv/) and a [TMDB](https://www.themoviedb.org/settings/api) API key. Both are required.
- Optional: a media server (Plex, Jellyfin or Emby; Plex is the default), [Radarr](https://radarr.video/) for movie and
  collection posters, a WhatFontIs API key for *Find font*, and a fanart.tv personal key for clear logos.

## Install

Every push to `main` builds `ghcr.io/sarrius-hub/cardforge:latest` with
GitHub Actions. The repository has no compose file: write your own, as below.

1. Write a `docker-compose.yml` in a folder of its own (an example follows these steps), with a `.env` made from `.env.example` (Sonarr, Radarr, TMDB and Plex
   details; each can also be set later in Settings → Connections) and an empty `data` folder.
2. Edit the `volumes:` lines so each folder CardForge uses is mounted (see [Folders](#folders)).
3. Start it: `docker compose up -d`.
4. Open `http://<your-server>:8765`. The first time, the setup wizard opens (see [First-run setup](#first-run-setup)).

An example `docker-compose.yml` to start from (change the paths, keep the container paths on the right; remove the `#` of each
optional folder you use):

```yaml
services:
  cardforge:
    image: ghcr.io/sarrius-hub/cardforge:latest
    container_name: cardforge
    labels:
      - "com.centurylinklabs.watchtower.enable=true"   # only if you run Watchtower
    network_mode: host          # CardForge listens on port 8765
    environment:
      - TZ=Your/Timezone
      - SONARR_URL=${SONARR_URL:-}
      - SONARR_API_KEY=${SONARR_API_KEY:-}
      - RADARR_URL=${RADARR_URL:-}
      - RADARR_API_KEY=${RADARR_API_KEY:-}
      - TMDB_KEY=${TMDB_KEY:-}
      - PLEX_URL=${PLEX_URL:-}
      - PLEX_TOKEN=${PLEX_TOKEN:-}
      # Only if Sonarr or Radarr see your files at another path, written "their path=/container path":
      # - SONARR_PATH_MAP=/their/tv=/tv
    volumes:
      - /path/to/TV Shows:/tv          # TV Shows (required while Sonarr is connected)
      # - /path/to/tv-backup:/covers   # TV Shows backup (optional)
      # - /path/to/Movies:/movies      # Movies (required while Radarr is connected)
      # - /path/to/film-backup:/film   # Movies backup and Collections backup (optional)
      # - /path/to/mediux:/mediux      # Mediux Upload (optional)
      - ./data:/data                   # settings, templates, fonts
    restart: unless-stopped
```

The `./data` folder holds settings, templates and fonts. Updates never touch it, and CardForge never deletes or rewrites it
when it starts. If `/data` is not a mounted volume, the log says so (settings would be lost when the container is replaced).

The container serves on port 8765 and has a health check at `/api/health`. The example above uses host
networking; if you remove that, publish port 8765 yourself.

## Folders

Settings → Folders shows each folder as the container sees it. A folder appears there only when what it serves is connected
(Mediux Upload always appears).

| Folder | Mounted at (default) | Needed? |
|---|---|---|
| TV Shows | `/tv` | Required while Sonarr is connected: your TV episodes |
| TV Shows backup | `/covers` | Optional: a folder per show with `Template`, `Fonts`, `Posters`, `Cards`, `Stills` and `Art` |
| Mediux Upload | `/mediux` | Optional: upload-ready copies for [Mediux](MEDIUX.md) |
| Movies | `/movies` | Required while Radarr is connected: your movie folders |
| Movies backup, Collections backup | `/film` | Optional: a letter folder, then a folder per title. They may be the same folder, as they start out |
| Shared fonts | `/mediacovers` (read-only) | Optional: searched by Design → Fonts → *Find missing fonts* for a `00 Template…` folder. Nothing happens when it isn't mounted |

The compose file's environment lines give the starting values. *Choose…* in Settings → Folders lists what is mounted. To use
another optional folder, add a line for it under `volumes:` and run `docker compose up -d` again.

If Sonarr or Radarr see your files at a different path than CardForge does, set `SONARR_PATH_MAP` or `RADARR_PATH_MAP`,
written `their path=/container path`. Settings → Folders also offers the same choice.

## First-run setup

A brand-new install (nothing saved yet) opens a setup wizard. It asks for the **setup code**, which CardForge prints in its log
when it starts (or the value of `SETUP_CODE`, if you set one). An install that already has settings, shows or templates is
never asked again.

The wizard's steps, in order:

| Step | Group | What it asks |
|---|---|---|
| Welcome | Get started | The setup code |
| Sonarr › TV Shows | Required | Sonarr's address and API key, and the TV Shows folder |
| TMDB | Required | Your TMDB key |
| Media server | Optional | Plex, Jellyfin or Emby |
| Backup | Optional | The TV Shows backup folder |
| Radarr › Movies | Optional | Radarr and the Movies folder |
| Mediux Upload | Optional | The Mediux Upload folder |
| Fonts | Optional | Upload the fonts your templates use |
| Notifications | Optional | Turn on notifications for this device |
| Access | Optional | Set a password |
| Extras | Optional | Find font and clear-logo keys |
| Plugins | Optional | Add plugin zips (they arrive switched off) |
| Review & finish | Finish | Check and finish |

When setup finishes it offers a short guided tour; Settings → Guided tour runs it again. Everything in the wizard can be
changed later in Settings. If a folder isn't mounted, the page says "CardForge can't see it": leave the box empty to skip it
and add it later in Settings → Folders.

After setup, run **Settings → Library → Scan Sonarr now** once. After that CardForge scans every night at 3:00, and again after
each import Sonarr reports through the [webhook](WEBHOOKS.md).

## Updates and rolling back

- If your compose file gives the container the `com.centurylinklabs.watchtower.enable=true` label. If you run Watchtower, it
  replaces the `cardforge` container with the newest image (the repository's notes say it checks every 5 minutes).
- `deploy.sh` (on the server) updates by hand.
- Every push is checked first: the code compiles, the tests pass, the image starts and the Default template draws a card. If a
  check fails, nothing is published and the server keeps the version it has.
- **Rolling back:** GitHub → Actions → *Roll back* → *Run workflow*, and enter the build code to return to. The running build is
  shown at the bottom of the Settings list.
- When the build changes, CardForge copies `shows/`, `recipes/`, the font lists, the poster designs and poster templates into
  `data/backups/before-<version>-<date time>/` (it keeps the newest 5).

## Environment variables

Everything below can also be set in Settings. A value saved in Settings wins over the environment.

| Variable | Meaning |
|---|---|
| `TZ` | Time zone for the nightly scan and times shown. Falls back to UTC |
| `DATA_DIR` | Where settings, templates and fonts live (default `/data`) |
| `TV_DIR`, `BACKUP_DIR` (older name `COVERS_DIR`), `MEDIUX_DIR`, `MOVIES_DIR`, `FILM_DIR` | The starting values of the folders above. `FILM_DIR` is the older single Film folder, used as the start of Movies backup and Collections backup |
| `MEDIA_COVERS_DIR` | The shared fonts folder (default `/mediacovers`) |
| `FONTS_DIR`, `ASSETS_DIR` | Where uploaded fonts and pictures are kept (defaults `/data/fonts`, `/data/assets`) |
| `SONARR_URL`, `SONARR_API_KEY`, `SONARR_PATH_MAP` | Sonarr |
| `RADARR_URL`, `RADARR_API_KEY`, `RADARR_PATH_MAP` | Radarr |
| `TMDB_KEY` | TMDB API key or read access token |
| `MEDIA_SERVER` | `plex` (default), `jellyfin` or `emby` |
| `PLEX_URL`, `PLEX_TOKEN`, `JELLYFIN_URL`, `JELLYFIN_KEY`, `EMBY_URL`, `EMBY_KEY` | The media servers |
| `WHATFONTIS_API_KEY`, `FANART_API_KEY` | *Find font* and its clear logos |
| `SETUP_CODE` | Fixes the first-run setup code instead of a random one |
| `RESET_PASSWORD=1` | Removes the password at the next start (see below) |
| `CARDFORGE_SAFE_MODE=1` | Loads no added plugin (see [Plugins](PLUGINS.md)) |
| `VAPID_SUBJECT` | Contact line for notifications when the phone's page address is not https |

The Dockerfile also sets `CARDFORGE_IN_DOCKER=1`, which lets Settings → Plugins → *Restart CardForge* end the process so the
container's restart policy starts it again.

## Password

There is no login unless you set a password in **Settings → Access**. A login lasts 30 days, and wrong passwords are slowed
down and limited. An optional switch, *No password on my home network*, is off by default and works only with a password set.

Forgot the password? Start the container once with `RESET_PASSWORD=1`; the password is removed. Set a new one, then take the
variable out again.

Adding or switching on a plugin needs a real login, so set a password before using plugins.

## Where CardForge keeps things

Inside the data folder: `shows/` (per-show settings), `recipes/` (card templates), `assets/` and `fonts/`, `stills/` (kept
episode images), `imgcache/` (disposable previews), `backups/`, `auto/` (automatic cards), `logs/`, `plugins/` (plugins you
add) and `push/` (the notification key and webhook secret; never share it). Nothing in the repository holds your keys.
