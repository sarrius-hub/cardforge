# Posters

**Posters** (the top menu, or *Posters* on a show's page) makes show, season, movie and collection posters at 1000 × 1500, in
the style of Poster Lab. The page has TV shows, **Movies** and **Collections**. TV shows are the ones Sonarr knows; movies and
collections come from Radarr, and anything Radarr doesn't have can be searched on TMDB. The Movies list has a *No poster yet*
filter, worked out from what is in the Movies backup or Collections backup folder, or beside the movie.

Poster sets can be marked **Poster set complete** by hand in the poster editor. The TV shows list filters *All*, *Incomplete*
and *Complete*.

## The poster editor

Only TMDB's posters are offered (no backgrounds), textless ones first (a season's own posters, then the show's or movie's), and a
new poster starts from the first of them, with the title logo.

| Tab | What it does |
|---|---|
| **Art** | Pick a TMDB poster (for a TV show, the show's and every season's, labelled Show, Season N or Specials), upload one, or paste an address. *Fill* (drag to move, zoom), *Fit* (the whole picture, with a background colour around it) or *Stretch* |
| **Title** | The TMDB logo (PNG; its own colours or one colour), a fanart.tv clear logo (PNG) as a second logo source for shows and seasons, an uploaded logo, or text in any of your fonts (`|` for two lines). Width, position (or drag it), drop shadow (colour, opacity, blur, distance, angle) and glow |
| **Gradient & label** | A gradient from the bottom or top (colour, opacity, height), and a label such as "SEASON 2" (font, size, letter spacing, colour, height, shadow) |
| **Template** | Apply a poster template (below) |
| **Layers** | The poster's pieces |

A fanart.tv lookup needs your personal key in Settings → Connections.

## Poster templates

**Design → Poster templates → *Import*** turns a Photoshop poster file (or a poster template zip) into a style any poster can
use. It is applied in the poster editor's *Template* tab, and a template is edited in the same editor on a sample poster.

- Its visible pictures (a gradient, a colour band) are laid over the art.
- A group of hidden pictures (network logos) gives a network logo in the corner: the one matching the show's network in Sonarr.
  Another can be chosen, and a switch hides it. It can't be moved.
- Its biggest text sets the title's style and the other the label's (a season label reads SEASON TEN).
- A solid colour across the page is the background. With artboards, the first artboard is the page.
- Fonts it uses must be added under Design → Fonts.

A poster keeps its own copy of the look, so a changed template reaches existing posters only when you select **Update posters
using this template**.

A poster template can instead be a complete design drawn by a plugin (its `"kind"`). Such a design needs no picture on each
poster. For these, the template's menu also has **Create missing posters** (makes the posters a show is missing: the show's
poster and one per season Sonarr lists, never touching a poster that already has a design) and **Make season posters
automatically**: when on, CardForge makes a new season's poster as soon as Sonarr's webhook reports something for that show.
It only makes a design (it appears on the Posters page, ready for *Save poster*). Nothing is written to your folders or sent to
the media server by it.

## Saving a poster

**Save poster** is the only save button: it saves the file and sends it to your media server. It writes a JPEG, asks before
replacing one, and names files the way Plex reads local artwork.

| Poster | Saved to |
|---|---|
| Show | TV Shows backup: `<show>/Posters/poster.jpg`. A copy in TV Shows: `<show>/poster.jpg` |
| Season | TV Shows backup: `<show>/Posters/Season01.jpg`, … `season-specials-poster.jpg`. A copy beside it in TV Shows (`<show>/Season01.jpg`, `season-specials-poster.jpg`) |
| Movie | Movies backup: `<letter>/<Title (Year)>/poster.jpg` ("The", "A" and "An" are skipped for the letter; numbers go under `0-9`). A copy as `poster.jpg` in the movie's own folder, when that folder is there |
| Collection | Collections backup: `<letter>/<Collection name>/poster.jpg` |
| Mediux copy | A show's poster and each season's go straight in the show's folder in Mediux Upload; movies and collections go in `Mediux Upload/Movies/` as `Title (Year).jpg` and `Collection name.jpg`. A copy there is replaced |

A movie's folder that already exists in Movies backup is used as it is. A new one takes Radarr's folder name, which is shown (and
can be changed) before saving. **Settings → File names** can change the poster names.

Then the poster goes to the media server: the show, the season, the movie (matched by its TMDB id) or the collection (by name).
A poster of a plugin design that is off or can't draw is never written or sent: you get a plain message instead of a grey
stand-in.

## Thumbnails

Small copies of posters are kept so lists load quickly. They are made as lists open, or all at once with **Settings → Library →
Build thumbnails**.
