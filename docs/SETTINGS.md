# Settings reference

The Settings list is in groups. On a phone it shows the list first and each section opens on its own page; on a wide screen the
list stays beside the open section. The build number is at the bottom of the list.

## Connect

### Connections
Sonarr (address, API key, and the **Webhook URL** to give Sonarr), Radarr, the media server (Plex, Jellyfin or Emby, with *Test
connection*), TMDB, fanart.tv and WhatFontIs. See [Media servers and the *arr apps](MEDIA_SERVERS.md) and
[Webhooks](WEBHOOKS.md).

### Library
- **Scan Sonarr now.** CardForge scans Sonarr nightly at 3:00 and after each import. The page shows the last scan. "Complete" shows
  also count cards already beside their videos.
- **Scan Radarr now.** Shows how many movies and collections are without a poster.
- **Build thumbnails.** Small poster copies for fast lists.

### Folders
TV Shows, TV Shows backup, Mediux Upload, Movies, Movies backup and Collections backup (see [Getting started](GETTING_STARTED.md)),
and the Sonarr and Radarr path maps. Each folder shows whether CardForge can see it.

**Saved picture quality** sets the JPEG quality of saved cards and posters, 60 to 100; 95 is the standard, and full colour detail
is always kept. The picture size never changes, and pictures already saved stay as they are until saved again.

## Make

### Automation
Which shows get automatic cards, and whether the card waits for your OK or is saved everywhere. See
[Automatic cards](AUTOMATIC_CARDS.md).

### File names
Templates for the names CardForge writes, after Aura's Images → File Names settings. A template is plain text with parts in double
braces. Empty keeps the standard name.

| Name | Standard | Parts it can use |
|---|---|---|
| Poster | `poster` | `{{Title}}`, `{{Year}}`, `{{TMDBID}}` |
| Season poster | `Season{{SeasonNumber}}` | the above and `{{SeasonNumber}}` |
| Specials season poster | `season-specials-poster` | `{{Title}}`, `{{Year}}`, `{{TMDBID}}` |
| Title card | `{{EpisodeFileName}}` | all six: also `{{EpisodeNumber}}` and `{{EpisodeFileName}}` |
| Show folder in Backup | `{{Title}}` | `{{Title}}`, `{{Year}}`, `{{TMDBID}}` |
| Show folder in Mediux Upload | `{{Title}}` | the same |
| Season folder | `Season {{SeasonNumber}}` | the above and `{{SeasonNumber}}` |

Rules: `/ \ : * ? " < > |` are removed from values; a `/` in a template makes sub-folders, and a leading `/` means "from the top of
that place's folder" (TV Shows backup and Mediux Upload only); `..` never escapes; an unknown part, a `..` or an empty result uses the
standard name; a missing value (such as no year) leaves nothing behind, and the empty `()` or double space is tidied away. Plex
only reads a card beside a video when it is named like the video.

### Mediux
Cards and posters waiting for upload, and a zip download for each show. See [Mediux](MEDIUX.md).

## Care

### Access
The password, and the optional *No password on my home network* switch (only with a password set; a request counts as home only if
it comes from a private address and carries none of the headers a proxy or tunnel adds). Logging in lasts 30 days.

### Notifications
Alerts when a card is built or an episode needs attention. They are Web Push, so the page must be opened over HTTPS. On an iPhone
or iPad, notifications need CardForge's Home Screen app: open CardForge's HTTPS address in Safari, choose Share → Add to Home
Screen, then open it from the new icon. On a computer they arrive while the browser is open, even with no CardForge tab; with the
browser closed it depends on the browser and computer. Each device that has turned them on is listed, and can be sent a test notification.

### Optional tools
Features that need a file downloaded first, kept in the data folder and run on the same computer, so no picture leaves it.
Nothing downloads until you press *Download*. They are **Remove logo** (a model, `LaMa`), **Remove background** (ISNet) and
**Video frames (ffmpeg)**. Each model download shows progress, can be stopped, and is checked against a checksum.

### Image cache
The size of what can be cleared safely: previews, artwork and episode lists rebuild as needed. Saved episode images are removed
only when Backup holds an identical copy, and Clear asks before it removes them. *Clear image cache* renames the cache folder and
deletes it in the background. Not counted and not cleared: saved episode images without an identical Backup copy, poster
thumbnails, the cards and posters you saved, and CardForge's backups. **Clearable images limit in MB** notifies you when the
total passes that size (1 GB unless changed; checked hourly, sent once until it is back under).

### Backup and restore
*Export* saves the settings (connections, folders, file names, automatic cards) to a JSON file; a *full* file has your keys and
tokens, so keep it private, and a *redacted* file is safe to share but can't be imported. *Import* replaces the current settings
(keys the file leaves out stay as they are). Not included: shows, templates, fonts and cards, notification subscriptions and the
Sonarr webhook URL.

### Logs
A short history of what CardForge did (activity, such as cards and posters saved and what Sonarr sent; errors; and media server
refresh results), plus the history of automatic cards. Keys, tokens and passwords are blanked out before anything is written. The
log is trimmed to the newest events. **Verbose logging** keeps more detail with each new entry, such as the files a save wrote;
turn it off when done, because it makes the log longer. Each tab can be exported or cleared (only the history is removed).

## Add-ons

### Plugins and API
See [Plugins](PLUGINS.md). A plugin can also add its own Settings section, marked with the plugin's name.

## About

### Guided tour
A short look at the main pages: Your shows, Ready for cards, Download and save, The cards, Template, Posters, Design and Settings.
It opens pages and switches a show's tabs, and does nothing else. It is offered after setup and can be run again here.

### Credits
Who made CardForge, its data sources, fonts and interface parts, with each one's licence. Includes TMDB, TVmaze, fanart.tv,
WhatFontIs, Sonarr, Radarr, Plex, Jellyfin, Emby, Mediux, the design the Default card is based on (UniversalPolymath on Reddit) and the interface libraries Bloom and DialKit.
