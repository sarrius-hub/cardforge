# Making cards

A title card is one episode's picture with its title (and season and episode line) drawn on it from a template. This page
follows a show from the list to saved cards. Templates are covered in [Templates and fonts](TEMPLATES.md).

## The show list

**Shows** lists the shows Sonarr knows, with how many cards each has. The filters are *All*, *In progress*, *Not started* and
*Complete*, and the search box matches titles. CardForge scans Sonarr every night at 3:00, after each import Sonarr reports, and
when you select **Settings → Library → Scan Sonarr now**.

**Ready for cards**, above the list, shows the episodes that need a card:

- episodes downloaded since a show's newest card that don't have a card yet, for shows you have started, that Sonarr marks
  Continuing and that had an episode air in the last 30 days (older gaps aren't listed), and
- episodes Sonarr's calendar says aired in the last 2 days but aren't downloaded yet.

Select one to open its season.

## A show's page

A show's page has two tabs: **Cards** (the seasons, *Download images*, *Save cards* and the episodes) and **Settings** (the
template and the show's own options). The header shows the show's network and official site (from TMDB) and a bar of cards made.
Seasons are listed with their counts; Specials come last.

### Choosing a template

Under Settings, pick a template for the show, or use *Import* (a PSD or a template zip) to add one for this show. Picking a new
template offers to re-save the show's saved cards with it.

### Getting an image for each episode

**Download images** (season or all seasons) finds a picture for every episode that has none. It tries, in order:

1. the show's own **Stills** (pictures already kept for it); if some episodes already have one, it asks whether to use them or
   download every image online, then
2. the online sources in the order the show's network gives: TMDB, TVmaze and any image-source plugin the show uses.

It never reads the episode's video for a frame on its own: *Video frames* is a choice you make on a card. When every episode
already has an image, it offers to download them all again. A card is made from the template as soon as an episode has a
picture.

Select a card to change its picture. The picture list offers:

- pictures from every source the show can use, each tagged with its source (a plugin's pictures say "Plugin: name"),
- **Video frames**, cut from the episode's file. This needs ffmpeg: if it isn't on the system, download it in **Settings →
  Optional tools** (about 30 MB; it is checked against its checksum),
- **Upload** a picture of your own, and
- **paste an address** to an image.

Reframe the picture by dragging and zooming. Pictures never stretch.

**Show settings → Streaming pages:** a show's page on a site that an image-source plugin reads can be pasted here (select
*Add*, then *Save settings*). The note above the box names the network the show airs on and which sites CardForge can read.
**Default Image Source** sets which source Download images and automatic cards try first; *Automatic* uses the network's
usual order, and if the default has no picture the others are tried. If a show airs on several networks, **Preferred network**
picks which one chooses the sources (*None* turns the network's sources off).

### Editing a card

On a card you can fix the title (type `|` to split it onto two lines), reframe the picture, and, for a template whose text
sits to one side, use *Text side* to put it on the other side for that card (pictures such as a darkening gradient flip with it).

Titles are one or two lines. A third line is allowed only for a show with **Allow 3 lines of title** on, and only when two lines
wouldn't fit at the smallest size.

**Show settings → Card text** has:

| Setting | What it does |
|---|---|
| No titles | Cards are the image only |
| Allow 3 lines of title | A title too long for 2 lines, even at the smallest size, is split into 3 |
| Name series with letters | Series 1 reads Series A, 24 reads Series X (cards only) |
| Seasons are called | Automatic, Season, Series or Miniseries |

**Show settings → Library** sets the show's TV Shows folder and backup folder (if CardForge's automatic match is wrong), and its
TMDB id.

Two optional tools (Settings → Optional tools) work on pictures: *Remove background* and *Remove logo* (drag a box over a network logo
and CardForge fills it in). Each downloads a model file only when you ask. The filled picture is a
new image; the original download is kept.

## Saving

**Save cards** (season or all seasons) saves new cards and cards marked *Changed* (the template, the image, the framing, the
text or the show's options changed since the card was saved). First it shows a preview of what will happen to each card and
each place:

- new,
- replaced,
- left alone because you changed the file yourself (offered as *Replace*, unticked), or
- skipped, with the reason.

If a file changes while you look at the preview, that place is skipped rather than overwritten.

Each card is written to the places set in Settings → Folders, as a JPEG:

| Place | Where | Name |
|---|---|---|
| TV Shows (required) | beside the episode's video | the video's name with `.jpg`, which is how Plex reads local episode artwork |
| TV Shows backup (optional) | the show's `Cards` folder | the same |
| Mediux Upload (optional) | `<show>/Season xx` | the same |

Cards saved earlier as `<episode>-thumb.jpg` are still recognised and are neither renamed nor removed. The episode's original
picture is also copied to TV Shows backup `Stills` (never over one already there). After saving, CardForge asks the media
server to refresh the season (once per season).

The quality is set in **Settings → Folders** (*Saved picture quality*; 95 is the standard, and the picture size never changes).

Saving a card replaces the card of the same name in TV Shows and TV Shows backup. Saving a template edit, or importing its PSD
again, offers to re-save every saved card that uses it, in every show.

**Settings → File names** changes the names (see [Settings reference](SETTINGS.md)). Plex only reads a card beside a video when it is
named like the video, so a different *Title card* name is for TV Shows backup and Mediux Upload.

## Long jobs

*Download images* and *Save cards* run as a job on the server, one at a time. They keep going if you open another page or your
phone's browser goes to the background. The page polls for progress, and a show page opened mid-job picks it up. *Stop* ends the
job after the episode it is on.

## Resetting a show

**Reset show** (Show settings → This show) offers two choices, each behind a confirmation, and both keep the show's settings
and the downloaded images in Stills:

- forget each episode's text changes and saved mark (and its image, unless you keep it): the card files stay but count as not made;
- the same, and also delete the card files (`Cards`, the card beside each video, and Mediux).

This is the only part of CardForge that deletes card files. **Mark as Complete** (same group) says every card for the show is
done; it is the *Complete* filter on the Shows page.
