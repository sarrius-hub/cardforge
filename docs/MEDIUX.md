# Mediux

[Mediux](https://mediux.io/) is a site where title cards and posters are shared. Mediux's own API documentation says apps can't
publish or change artwork there: uploads happen on the Mediux site. **CardForge never uploads to Mediux.** It keeps
upload-ready copies in a folder for you to upload by hand.

## The Mediux Upload folder

Set it in **Settings → Folders** (it is optional; with none set, no Mediux copies are made). Each time a card or a poster is
saved, a copy goes there as well:

- **Cards:** `<show>/Season xx/` with the card's file name.
- **Posters:** a show's poster and each season's straight in the show's folder; movies and collections in `Movies/`, named
  `Title (Year).jpg` and `Collection name.jpg`.

Mediux's upload page says its uploader suggests a position from a file's name (for example `show-poster.png`, `S01-backdrop.png`
and `S01E02.png`). **Settings → File names** can rename the Mediux copies and the show and season folders there; see the
[Settings reference](SETTINGS.md). Not confirmed: which of those names Mediux's uploader recognises for the names CardForge
makes. Check Mediux's own guide before relying on a custom name.

## Settings → Mediux

The *Awaiting upload* list shows the cards and posters waiting in the folder, by show. Each show has a button to download its
files as a **zip**, which is how you get them to a computer that uploads them. The *Clear* button removes the waiting copies
(`.jpg` files in the Mediux Upload folder and the folders it empties, never the folder itself); the cards and posters in your
backup folders and beside the videos are not touched. It asks first.

## Reading from Mediux

The code has a small reader for Mediux's public API (`app/mediuxread.py`: a show's sets, a set's title cards and posters; GET
only, no sign-in). It names itself `CardForge/<version>` in the User-Agent. **No page uses it yet.** Not confirmed: when it will be
used.
