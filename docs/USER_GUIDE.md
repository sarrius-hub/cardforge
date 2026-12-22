# User guide

A tour of every page, with a link to the page that goes deeper. CardForge's top menu has **Shows**, **Posters**, **Design** and
**Settings**. A guided tour of the main pages is offered after setup and can be run again from Settings → Guided tour.

## Shows

The Shows page lists your shows with a bar of cards made. Filters: *All*, *In progress*, *Not started*, *Complete*. A search box
matches titles. A show's context menu (a long press on a touch screen) includes marking it Complete or Incomplete. **Ready for cards**, above the list, lists episodes that need a card; select one to open its season. See
[Making cards](CARDS.md).

## A show

Two tabs:

- **Cards**: the seasons (each with its count of cards; Specials last), *Download images*, *Save cards*, and the episodes. Select an
  episode to change its image, fix its title, reframe it or save just that card. A status on each card says whether it is new,
  changed, saved or has no image.
- **Settings**: the template, library folders, TMDB id, what seasons are called, streaming pages, default image source, card text
  options, the **Auto Create** switch, *Mark as Complete* and *Reset show…*.

## Posters

The Posters page has TV shows, Movies and Collections, each with its own lists and filters. Select one to open the poster editor
(*Art*, *Title*, *Gradient & label*, *Template*, *Layers*), then *Save poster*. See [Posters](POSTERS.md).

## Design

Three tabs:

- **Card**: card templates. *Import*, *Adjust* (the card editor), rename, duplicate, delete, *Download template*, and a picture of each.
- **Poster**: poster templates. *Import*, and the same poster editor, on a sample poster (*Design*, *Layers*, *JSON*).
- **Fonts**: upload, rename, delete, *Find missing fonts*, and a preview of each font.

A plugin can add another tab here. See [Templates and fonts](TEMPLATES.md).

## Settings

Connections, Library, Folders, Automation, File names, Mediux, Access, Notifications, Optional tools, Image cache, Backup and
restore, Logs, Plugins, API, Guided tour and Credits. See the [Settings reference](SETTINGS.md).

## The first-run setup and login

On a new install the page opens the [setup wizard](GETTING_STARTED.md#first-run-setup). With a password set, every page asks you to
log in first.

## How-to guides

### Make your first card
1. Finish setup and run **Settings → Library → Scan Sonarr now**.
2. Open a show from **Shows**. On *Settings*, pick the template.
3. On *Cards*, pick a season and select *Download images*.
4. Select a card to adjust its picture or title.
5. Select *Save cards*, look at the preview, and confirm.

### Give a show a look of your own
Import a Photoshop template (**Design → Card → Import**), add its fonts (**Design → Fonts**), then pick it on the show's Settings tab.
Saving offers to re-save the show's saved cards with it.

### Get cards for new episodes automatically
Add Sonarr's [webhook](WEBHOOKS.md), then choose a scope in **Settings → Automation**. See [Automatic cards](AUTOMATIC_CARDS.md).

### Get a poster into your media server
Open the poster in **Posters**, choose art and a title, then *Save poster*. It is saved and sent to your media server.
See [Posters](POSTERS.md).

### Upload to Mediux
Set a Mediux Upload folder in Settings → Folders; each save puts a copy there. Download a show's zip from **Settings → Mediux** and
upload it on the Mediux site. See [Mediux](MEDIUX.md).

### Move CardForge's settings to a new install
**Settings → Backup and restore → Export** (full), then *Import* on the new install. Templates, fonts and cards are not in that
file: copy the data folder for those. See [Settings reference](SETTINGS.md).

### Update or roll back
See [Getting started](GETTING_STARTED.md#updates-and-rolling-back).
