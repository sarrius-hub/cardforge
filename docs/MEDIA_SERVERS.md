# Media servers, Sonarr and Radarr

CardForge talks to a few other programs. Their addresses and keys are in **Settings → Connections**, or can be set with
environment variables (see [Getting started](GETTING_STARTED.md)). A saved key shows only its last four characters; leave one
unchanged to keep it.

## Sonarr (required)

CardForge reads your shows, seasons and episodes from Sonarr, and where their files are. Enter Sonarr's address and API key.
If Sonarr sees the files at a different path than CardForge does, set a path map (Settings → Folders, or `SONARR_PATH_MAP`).
Sonarr's answers are cached for 60 seconds.

To hear about new episodes straight away, add CardForge's webhook to Sonarr: see [Webhooks](WEBHOOKS.md). Without it, CardForge
finds them on its nightly scan.

## Radarr (optional)

Radarr supplies the Movies and Collections lists in [Posters](POSTERS.md), and the folder names new movie posters use. The
Posters page reads Radarr whenever it opens; **Settings → Library → Scan Radarr now** refreshes it and shows how many movies
and collections still need a poster. Radarr's path map is `RADARR_PATH_MAP`.

## The media server (optional): Plex, Jellyfin or Emby

One media server is active at a time, chosen under **Settings → Connections → Media server**. Plex is the default, so an install
that only has Plex settings is unchanged. Each server has its own address and key boxes, and *Test connection* asks the server
(nothing is saved by testing) and lists its TV and movie libraries.

| Server | What you enter |
|---|---|
| Plex | Address and token |
| Jellyfin | Address and an API key (Dashboard → Advanced → API Keys) |
| Emby | Address and an API key (Emby Server → Advanced → Api Keys) |

Jellyfin and Emby: inside Docker, `localhost` is CardForge itself, so use the server's network address. Sending posters needs an
administrator's key.

**Plex token:** sign in to Plex in a web browser and open any movie or episode. Select **…**, then **Get Info**, then
**View XML**. In the address bar of the page that opens, copy the text after `X-Plex-Token=`. Keep it private: anyone with it
can use your Plex server. Plex describes this on its support page, "Finding an authentication token / X-Plex-Token".

What CardForge asks of the server:

- after cards are saved, to refresh the season (once per season at the end of a save job),
- for posters: to set the show's, season's, movie's or collection's poster from the saved file. A show is found by its TMDB or
  TVDB id, falling back to its title; a movie by its TMDB id; a collection by name.

Failures are recorded in Settings → Logs.

## TMDB (required)

Identifies shows and supplies show data, posters, episode images and logos. Use an API key or a read access token.

## fanart.tv and WhatFontIs (optional)

- **fanart.tv:** a personal API key. Supplies clear logos (PNG) for [Find font](TEMPLATES.md) when TMDB has none, and a second
  title-logo source in the poster editor.
- **WhatFontIs:** an API key for *Find font* (200 searches a day).

## Other places images come from

- TVmaze, a free episode-image source used without a key.
- Image-source plugins (Apple TV, HBO Max, Paramount+, Stan, Channel 4, BBC, Disney+, CBS, Wikisimpsons and Title card frames ship with
  CardForge). See [Plugins](PLUGINS.md).
