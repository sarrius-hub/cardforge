# CardForge documentation

CardForge makes title cards and posters for a TV and movie library, from a web page you host yourself. These pages
describe what the program does today. The project's front page is the [README](../README.md).

| Page | What it covers |
|---|---|
| [Getting started](GETTING_STARTED.md) | Installing with Docker Compose, the folders to mount, the first-run setup, updating and rolling back, environment variables |
| [User guide](USER_GUIDE.md) | A tour of every page: Shows, a show, Posters, Design, Settings |
| [Making cards](CARDS.md) | The card workflow: images, the card editor, saving, file names, show settings |
| [Templates and fonts](TEMPLATES.md) | Card templates, importing a Photoshop file or a template zip, fonts, Find font, template copies |
| [Posters](POSTERS.md) | Show, season, movie and collection posters, poster templates, saving |
| [Automatic cards](AUTOMATIC_CARDS.md) | Making cards (and, with a plugin design, posters) for new episodes on their own |
| [Media servers and the *arr apps](MEDIA_SERVERS.md) | Connecting Plex, Jellyfin or Emby, Sonarr and Radarr, and what CardForge asks of each |
| [Webhooks](WEBHOOKS.md) | Telling CardForge about new episodes from Sonarr |
| [Mediux](MEDIUX.md) | The upload-ready copies CardForge keeps for Mediux, and what it never does there |
| [Plugins](PLUGINS.md) | Adding, switching on and removing plugins, and the helper addresses for writing one |
| [Settings reference](SETTINGS.md) | Every Settings section, in the order the page lists them |

## Conventions used in these pages

- A name in *italics* is a button, switch or tab as it is written on the page. A path such as **Settings → Folders** means: open
  Settings, then that section.
- CardForge runs on phones, tablets and desktops, so the pages say "select" for choosing something.
- Where the code or the existing documents don't settle a detail, the page says **Not confirmed** and says what is unknown.
