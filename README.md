<a id="readme-top"></a>

<br />
<div align="center">
  <a href="https://github.com/sarrius-hub/cardforge">
    <img src="app/static/logo.svg" alt="CardForge logo" width="80" height="80">
  </a>

  <h3 align="center">CardForge</h3>

  <p align="center">
    Title cards and posters for your Plex library, from a web page you host yourself (desktop, tablet and phone).
    <br />
    <a href="#getting-started"><strong>Get started »</strong></a>
    <br />
    <br />
    <a href="#usage">Usage</a>
  </p>
</div>



<!-- TABLE OF CONTENTS -->
<details>
  <summary>Table of Contents</summary>
  <ol>
    <li>
      <a href="#about-the-project">About The Project</a>
      <ul>
        <li><a href="#built-with">Built With</a></li>
      </ul>
    </li>
    <li>
      <a href="#getting-started">Getting Started</a>
      <ul>
        <li><a href="#prerequisites">Prerequisites</a></li>
        <li><a href="#installation">Installation</a></li>
        <li><a href="#first-time-setup">First-time setup</a></li>
        <li><a href="#updates-and-rolling-back">Updates and rolling back</a></li>
      </ul>
    </li>
    <li>
      <a href="#usage">Usage</a>
      <ul>
        <li><a href="#making-cards">Making cards</a></li>
        <li><a href="#posters">Posters</a></li>
        <li><a href="#automatic-cards">Automatic cards</a></li>
        <li><a href="#notifications">Notifications</a></li>
        <li><a href="#design">Design</a></li>
        <li><a href="#notes">Notes</a></li>
      </ul>
    </li>
    <li><a href="#license">License</a></li>
    <li><a href="#acknowledgments">Acknowledgments</a></li>
  </ol>
</details>



<!-- ABOUT THE PROJECT -->
## About The Project

![CardForge: Severance's season 2 title cards on a laptop, an iPad and a phone](docs/screenshot.jpg)

<p align="center"><small>Severance season 2, drawn by CardForge with the built-in Default template. Episode images and poster from TMDB. The screens are CardForge itself at desktop, iPad Pro 11" (landscape) and iPhone sizes.</small></p>

<p align="center">
  <a href="https://youtu.be/L9BptXmfn4A">
    <img src="docs/video-thumbnail.jpg" alt="Watch the CardForge tour on YouTube (opens YouTube, two minutes)" width="640">
  </a>
  <br>
  <a href="https://youtu.be/L9BptXmfn4A"><strong>&#9654; Watch the two-minute tour on YouTube</strong></a> (opens YouTube)
</p>

<p align="center"><small>The video is unlisted on YouTube. It shows shows, the card editor, episode images, saving, posters, design, plugins and automatic cards, on desktop, iPad and iPhone. The show names, artwork and episode titles in it come from TMDB, and the card counts are sample numbers.</small></p>

CardForge reads your shows from Sonarr, finds an image for every episode, draws a title card from a template, and
saves it where Plex reads local artwork. It also makes show, season, movie and collection posters.

* **Shows** lists your shows with how many cards are done, and *Ready for cards* lists the episodes that still need one.
* Templates come from your own Photoshop files (*Import*, which also takes a template zip from Download template) or the built-in Default template, and can be adjusted in the page.
* Episode images come from your saved stills, the show's official site where supported, TMDB, or a frame from the video.
* Cards are saved as JPEGs at quality 95, named the way Plex reads episode artwork, with optional copies for backup and for Mediux.
* Automatic cards can make a card for you when Sonarr imports a new episode.

<p align="right">(<a href="#readme-top">back to top</a>)</p>



### Built With

* [Python 3.12](https://www.python.org/), [FastAPI](https://fastapi.tiangolo.com/) and [Uvicorn](https://www.uvicorn.org/)
* [Pillow](https://python-pillow.org/) (drawing cards), [psd-tools](https://github.com/psd-tools/psd-tools) (importing Photoshop templates) and [fontTools](https://github.com/fonttools/fonttools)
* [plexapi](https://github.com/pkkid/python-plexapi) (Plex) and [httpx](https://www.python-httpx.org/) (the other connections and image sources)
* [ONNX Runtime](https://onnxruntime.ai/) (the optional Remove background and Remove logo tools)
* A plain JavaScript front end with no build step
* [Docker](https://www.docker.com/) and GitHub Actions

<p align="right">(<a href="#readme-top">back to top</a>)</p>



<!-- GETTING STARTED -->
## Getting Started

### Prerequisites

* Docker with Docker Compose, on a machine that can see your TV library
* [Sonarr](https://sonarr.tv/) and a [TMDB](https://www.themoviedb.org/settings/api) API key
* Optional: a media server (Plex, Jellyfin or Emby; Plex is the default), [Radarr](https://radarr.video/) for movie posters, a
  WhatFontIs API key for *Find font*, a fanart.tv key for clear logos

### Installation

Every push to `main` builds the image `ghcr.io/sarrius-hub/cardforge:latest` with GitHub Actions. Settings, templates and
fonts live in the `./data` folder beside the compose file, so updates never touch them.

1. Write a `docker-compose.yml` in a folder of its own (the repository has none: an example is in
   [docs/GETTING_STARTED.md](docs/GETTING_STARTED.md#install)), together with a `.env` made from `.env.example` (your Sonarr, Radarr,
   TMDB and Plex details) and an empty `data` folder.
2. Edit the `volumes:` lines of the compose file so each folder CardForge uses is mounted. Settings → Folders shows them as
   the container sees them:

   | Folder | Mounted at | Needed? |
   |---|---|---|
   | TV Shows | `/tv` | required while Sonarr is connected: your TV episodes |
   | TV Shows backup | `/covers` | optional: a folder per show with Template, Fonts, Posters, Cards, Stills and Art |
   | Mediux Upload | `/mediux` | optional: upload-ready copies; always shown |
   | Movies | `/movies` | required while Radarr is connected: your movie folders |
   | Movies backup and Collections backup | `/film` | optional: a letter folder, then a folder per title; they may be the same folder, as they start out |

   A folder shows in Settings → Folders only when what it serves is connected. Your compose file gives the starting values;
   *Choose…* lists what is mounted, and an existing Film posters setting carries over to Movies backup and Collections backup.
   An optional shared fonts folder can be mounted read-only at `/mediacovers` (nothing happens when it isn't mounted).
3. Start it with `docker compose up -d` (or, in Synology's Container Manager, Project → Create → that folder → existing compose).
4. Open `http://<your-server>:8765`.

To use another optional folder, add a line for it under `volumes:` and run `docker compose up -d` again. For example, to keep a
backup in `/path/to/backup`:
```yaml
      - /path/to/backup:/covers
```
The folder must already exist on the host. In the first-run setup, until a folder is mounted the page says "CardForge can't
see it": leave the box empty (press **Clear**) to skip it, and add it later in **Settings → Folders**.

If Sonarr or Radarr see your files at a different path (for example a Windows drive), set the matching path in the compose file
as `SONARR_PATH_MAP` / `RADARR_PATH_MAP`, written `their path=/container path`.

### First-time setup

A brand-new install (nothing saved yet) shows a setup wizard: it asks for the **setup code** that CardForge prints in its log
when it starts (or the `SETUP_CODE` you set), then walks through the connections and folders one page at a time. An install
that already has settings, shows or templates is never asked again: an update never sends anyone back through setup, and
CardForge never deletes or rewrites your data when it starts. Everything can be changed later in **Settings**.
When setup finishes it offers a short guided tour of the main pages; **Settings → Guided tour** runs it again.

- **Settings → Connections**: Sonarr address and API key, Radarr address and API key (for movie posters), TMDB key, and your media
  server's address and token (or set them in the compose file).
  - **Plex token**: sign in to Plex in a web browser and open any movie or episode. Click **…**, then **Get Info**, then
    **View XML**. In the address bar of the page that opens, copy the text after `X-Plex-Token=`. Keep it private: anyone who has
    it can use your Plex server. Plex describes this on its support page, "Finding an authentication token / X-Plex-Token".
  - **Jellyfin and Emby**: choose the server in Settings → Connections, enter its network address (inside Docker, `localhost`
    is CardForge itself) and an API key (Dashboard → API Keys; sending posters needs an administrator's key), then press
    **Test connection**. After cards are saved CardForge asks that server to refresh the season, and it can send posters to it.
- **Design → Fonts**: upload the fonts your templates use (a .ttf, .otf, or the .zip it came in). A show page warns about any
  that are missing. **Find missing fonts** looks for the fonts your templates need in each show's `Fonts` and `Template`
  folders, then in any `00 Template…` folder at the top of the optional shared fonts folder, and copies them in.
- **Find font** (beside the font in the template editor): starts with the clear logo of the show that uses the template
  (TMDB, else fanart.tv with a key in Settings → Connections), or a picture you choose; draw a box around the title
  and WhatFontIs suggests the closest fonts, with links to DaFont, 1001 Fonts and Fonts In Use; download one and
  *Upload fonts*. Needs a WhatFontIs API key in **Settings → Connections** (200 searches a day).
- **Settings → Library → Scan Sonarr now** (after that it runs every night by itself).
- **Sonarr → Settings → Connect → + → Webhook**: paste the *Webhook URL* from CardForge's Settings → *Connections*
  (your server's own address, for example `http://<your-server>:8765/api/hooks/sonarr?key=…`), tick *On Import*, then *Test*.
  Keep the address private: its key is what lets Sonarr in.
- **Radarr → Settings → Connect → + → Webhook**: the same, with the *Radarr* Webhook URL from Settings → *Connections*
  (`/api/hooks/radarr?key=…`, the same key), ticking *On Import* and *On Upgrade*, then *Test*. New movies then show in Posters straight away. It makes no poster.
- **Video frames** (optional download): picking an episode image from the video file needs ffmpeg, which is not in the image.
  Until it is available the **Video frames** button is switched off. Open **Settings → Optional tools** and press **Download**
  on "Video frames (ffmpeg)" (about 30 MB, kept in the data folder, checked against its checksum). If ffmpeg is already
  installed on the system it is used and there is nothing to download.
- **Password** (optional): there is no login unless you set a password in **Settings → Access**. Forgotten it? Start the
  container once with `RESET_PASSWORD=1` and it is removed.

### Updates and rolling back

If your compose file gives the container the `com.centurylinklabs.watchtower.enable=true` label and you run Watchtower, it checks
every 5 minutes and replaces the `cardforge` container with the newest image.

To deploy by hand instead of waiting, run `sudo sh deploy.sh` on the server.

Every push is checked first (the code compiles, the unit tests pass, the image starts, the Default template draws a card).
If a check fails, nothing is published and the server keeps the version it has.

**Roll back** to an earlier build: GitHub → Actions → *Roll back* → *Run workflow*, and enter the build code to go back to (the
one running now is shown at the bottom of Settings; earlier ones are under the repo's Packages → cardforge). Watchtower deploys
it within 5 minutes, or run `deploy.sh` to do it now. The next push to `main` publishes a new version as usual.

<p align="right">(<a href="#readme-top">back to top</a>)</p>



<!-- USAGE -->
## Usage

### Making cards

1. **Shows** lists your shows with how many cards are done. CardForge scans Sonarr every night at 3:00 (Settings →
   *Library* → *Scan Sonarr now* scans straight away).
   *Ready for cards* above them lists episodes downloaded since a show's newest card that don't have one yet
   (shows you've started, that Sonarr marks Continuing and that had an episode air in the last 30 days;
   older gaps aren't listed), plus episodes Sonarr's calendar says aired
   in the last 2 days but aren't downloaded yet. Click one to open its season.
2. Pick a show. Its network and official site (from TMDB) are shown as links.
3. **Template**: choose one, or *Import* (a PSD or a template zip) to add a template for this show.
4. Pick a season → **Download** → *Download season* (or *Download all seasons*) finds a still for every
   episode without a card (your saved stills first, then CBS when the show's official site is on cbs.com,
   then TMDB, then a frame from the video). The cards are created automatically from the template.
   When every episode already has a card or an image, it offers to download them all again.
   If some of those episodes already have a still in Stills, it asks whether to use them
   (and download the rest) or download every image online.
5. Click any card to change its image (find, video frames, upload, paste an address), fix the title
   (`|` splits it onto two lines) or reframe it (drag, zoom).
   For a template whose text sits to one side, *Text side* puts it on the other side for that card
   (pictures such as a darkening gradient flip with it).
6. **Save** → *Save season* (or *Save all seasons*) saves new cards, and saved cards marked *Changed*
   (template, template edits, image, framing, text or show options changed since they were saved). Each card goes to
   the places set in **Settings → Folders**: beside the video named exactly like it (`<episode>.jpg`), as
   Plex's *Local Media Assets – TV Shows* names episode artwork (*TV Shows*, required); TV Shows backup (`Cards`, named
   the same, optional); and Mediux Upload (optional). Cards saved earlier as `<episode>-thumb.jpg` (beside the video or in
   TV Shows backup) are still recognised, and aren't renamed or removed.
   **Save cards** first shows a preview of what will happen to each card and place (new, replaced, left alone because
   you changed the file yourself, or skipped and why), and if a file changes while you look, that place is skipped
   rather than overwritten.
   **Settings → File names** can change these names (and the show and season folders in TV Shows backup and Mediux Upload) with
   Aura-style parts such as `{{Title}} ({{Year}})`; empty keeps the names above. Plex only reads a card beside a video
   when it's named like the video, so a different Title card name is for TV Shows backup and Mediux Upload.
   When nothing is new or changed, it offers to save every card again. Picking a new template for the show
   offers to re-save its saved cards with it, and saving a template edit (or importing its PSD again) offers to
   re-save every saved card that uses it, in every show. It saves the cards and their stills: card to TV Shows backup `Cards`, original
   still to TV Shows backup `Stills` (never over an existing one), card next to the video in TV Shows, a copy for Mediux
   (in Mediux Upload's `<show>/Season xx`), then a media server refresh. Only the places
   that are set get a copy.

### Posters

**Posters** (top menu, or *Posters* on a show's page): show, season, movie and collection posters, 1000 × 1500,
in the style of Poster Lab. TV shows are the ones Sonarr knows; movies and collections are Radarr's (with a
*No poster yet* filter, from what's in the Movies backup or Collections backup folder, or beside the movie), and anything Radarr doesn't have can be searched on TMDB.
Only TMDB's posters are offered (no backgrounds), textless ones first (a season's own posters, then the show's or
movie's posters), and a new poster starts from the first of them, with the title logo.
- **Art**: pick a TMDB poster (for a TV show, the show's and every season's, each labelled Show, Season N or Specials), upload one, or paste an address. *Fill* (drag to move, zoom),
  *Fit* (whole picture, background colour around it) or *Stretch*.
- **Title**: the TMDB logo (PNG; its own colours or one colour), an uploaded logo, or text in any of your fonts
  (`|` for two lines). Width, position (or drag it), drop shadow (colour, opacity, blur, distance, angle) and glow.
- **Gradient & label**: a gradient from the bottom or top (colour, opacity, height), and a label such as "SEASON 2"
  (font, size, letter spacing, colour, height, shadow).
- **Poster templates** (Design → Poster templates → *Import*; applied in the poster editor's *Template* tab): a
  Photoshop poster template becomes a style any poster can use. Its visible pictures (a gradient, a colour band) are
  laid over the art; a group of hidden pictures (network logos) gives a network logo in its corner, the one matching the
  show's network in Sonarr (another can be chosen, and a switch hides it; it can't be moved); its biggest text sets the
  title's style and the other the label's (a season label reads SEASON TEN); a solid colour across the page is the
  background. With artboards, the first artboard is the page. Fonts it uses must be added under Design → Fonts.
  A plugin can add a complete poster design of its own (Settings → Plugins).
- **Save poster** (the only button: it saves and sends to your media server) writes it as a JPEG at quality 95, named the way Plex reads local artwork, and asks before replacing one:
  in the TV Shows backup folder, `<show>/Posters/poster.jpg`, `Season01.jpg` …, `season-specials-poster.jpg`,
  and a copy in the TV Shows folders where Plex reads them: `<show>/poster.jpg`, and each season's
  beside it in the show's main folder (`<show>/Season01.jpg`, `season-specials-poster.jpg`);
  movies, in the Movies backup folder, `<letter>/<Title (Year)>/poster.jpg` (letter: "The", "A" and "An" skipped, numbers under `0-9`),
  collections, in the Collections backup folder, `<letter>/<Collection name>/poster.jpg`. A movie's folder that's already there is used
  as it is; a new one takes Radarr's folder name (shown, and can be changed, before saving). A movie poster is also
  saved as `poster.jpg` beside the movie, in its Radarr folder (for example `Dune (2021)/poster.jpg`), when that
  folder is there. It also saves a copy for Mediux, replacing one already there: a show's poster and each season's
  straight in the show's folder in Mediux Upload (the folder its cards go in), named as
  above; movies and collections all in `Mediux Upload/Movies/`, as `Title (Year).jpg` / `Collection name.jpg`.
  Then it sends the poster to the media server: to the show, season, movie (matched by its TMDB id) or collection (by name).

### Automatic cards

**Automatic cards** (Show settings → *Auto Create*, per show): when Sonarr imports an episode that
belongs in *Ready for cards*, CardForge waits for its real title (not "TBA"), finds its image the way
*Download images* does (never a video frame), and makes the card. Settings → *Automation* sets what happens
next: *Wait for my OK* (the default: a notification opens the card, and *Save card* saves it everywhere) or
*Save it everywhere*. If no title or image turns up within 2 days, or a font or picture is missing, it stops and
notifies you; *Try again* restarts it. It also runs every hour, and can be paused for every show.
It never overwrites or deletes a card.

### Notifications

**Notifications** (Settings → *Notifications*): open CardForge from its Home Screen icon (added from your CardForge address,
iOS 16.4 or later) and tap *Enable notifications*. Tapping a notification
opens that episode's card. A notification also says when the image cache passes the limit set in Settings → *Image cache* (1 GB unless
changed; checked hourly, sent once until the cache is back under it).

### Design

**Design → Card templates**: import, rename, delete, and *Adjust* (drag text to move it, snap to grid, change
font / size / letter spacing / word spacing / width / colour, and a texture image inside the letters).
*Add picture* puts an overlay, gradient or texture on the card (size, blend, opacity, *Fill card*).
A picture clipped to a title layer in the PSD, or a Pattern Overlay on it, is imported as that texture.
Photoshop's Horizontal and Vertical Scale, and text stretched with Free Transform, are imported too.
**Settings** holds the connections, automation, notifications and the Sonarr webhook, fonts (upload / delete) and the Mediux upload list.

### Notes

- Each show's folder in TV Shows backup has `Template` (PSDs), `Fonts`, `Posters`, `Cards` and `Stills` (each
  with `Season xx` folders where they apply) and `Art` (fanart.jpg, clearlogo.png, theme.mp3). Fonts are looked for
  in `Fonts` and `Template`. The earlier names (`00 Template`, `01 Posters`, `02 Title Cards`, `03 Thumbnails`,
  `03 Episode Thumbs` and the like) are still read.
- **Template copies in TV Shows backup.** When the TV Shows backup folder is there, CardForge keeps a copy of each template in every show
  that uses it. A template no show uses has no copy. Nothing is ever deleted there; files are only replaced, and a deleted or
  renamed template leaves its old folder behind. Only a show that already has a backup folder gets one (none is made).
  ```
  <TV Shows backup>/
  └── <show>/
      ├── Fonts/
      │   └── <font files the template needs>.ttf   (added only if no file of that name is there; built-in fonts aren't copied)
      └── Template/
          ├── <template name>.psd                    (the show's own card template: its files go straight in here,
          ├── <template name>.json                    with no folder named after it; a PSD already there is never replaced)
          ├── assets/                                (its pictures)
          ├── fonts.txt                              (each font and where its file is)
          ├── <other template name>/                 (any other template the show offers: a folder of its own,
          │   └── <same four files>                   so its assets/ and fonts.txt don't replace the first ones)
          └── <poster template name> (poster template)/
              ├── <poster template name>.psd
              ├── <poster template name>.json
              ├── <poster template name>/            (its pictures)
              └── fonts.txt
  ```
  The copy is rewritten a couple of seconds after a template is imported, saved, duplicated, renamed or given to a show.
  CardForge's own working copy stays in its data folder (`recipes/`, `assets/`, `fonts/`, `psd/`).
- Apple TV and Disney+ images can't be pulled automatically: open the official-site link, copy the
  image address, and paste it on the card.
- Saving a card replaces the card of the same name in TV Shows and TV Shows backup.

<p align="right">(<a href="#readme-top">back to top</a>)</p>



<!-- LICENSE -->
## License

CardForge is released under the [MIT License](LICENSE). Third-party fonts and libraries keep their own licences (see Settings → Credits).

<p align="right">(<a href="#readme-top">back to top</a>)</p>



<!-- ACKNOWLEDGMENTS -->
## Acknowledgments

* [TMDB](https://www.themoviedb.org/) for show data, posters, episode images and logos, and [TVmaze](https://www.tvmaze.com/) as another episode image source
* [fanart.tv](https://fanart.tv/) for clear logos and [WhatFontIs](https://www.whatfontis.com/) for *Find font*
* [Sonarr](https://sonarr.tv/), [Radarr](https://radarr.video/) and [Plex](https://www.plex.tv/) (also Jellyfin and Emby)
* [Mediux](https://mediux.io/), where the upload-ready copies are published by hand
* Aura, whose Images → File Names settings the file name templates follow, and whose setup code the first-run setup follows
* Poster Lab, whose poster style the poster editor follows
* [Montserrat](https://github.com/JulietaUla/Montserrat) and [Barlow Condensed](https://github.com/jpt/barlow), the Default template's fonts (SIL Open Font License; licence files in `app/builtin/fonts` and listed in Settings → Credits)
* [u/UniversalPolymath](https://old.reddit.com/u/UniversalPolymath) on Reddit, whose design the Default title card is based on
* Apple product bezels, for the devices in the screenshot
* [Best-README-Template](https://github.com/othneildrew/Best-README-Template), the layout of this file

<p align="right">(<a href="#readme-top">back to top</a>)</p>
