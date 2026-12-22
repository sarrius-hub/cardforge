# Templates and fonts

A template (the code calls it a recipe) says how a card is drawn: the size, the picture, the text, gradients and overlays.
**Design** has three tabs: *Card*, *Poster* and *Fonts*. Lists group A–Z when there are more than 10 rows, and the Default
template is pinned first in the card list.

## The Default template

CardForge ships a Default template with two fonts, Montserrat and Barlow Condensed (SIL Open Font License; the licence files
are listed in Settings → Credits).

## Adding a template

Use *Import* on Design → Card (or a show's template *Import*). It takes two kinds of file:

- **A Photoshop file (.psd).** CardForge turns it into a template plus overlay pictures. It follows these conventions:
  a one-line title sits just above the season and episode line, and a second line grows upwards; a picture clipped to a title
  layer, or a Pattern Overlay on it, becomes a texture in the letters; Photoshop's Horizontal and Vertical Scale, and text
  stretched with Free Transform, are imported too.
- **A template zip** (what *Download template*, in a template's menu on Design, makes; it asks first whether the zip should carry the font files too, because they may be licensed). The button is the same *Import*; CardForge tells the two apart by what
  is inside, and the page decides card or poster by which Import button you used.

A zip is treated as untrusted. It is refused, with nothing written, for a password, a link or other non-file entry, an unsafe
path, more than 500 entries, over 100 MB zipped or 300 MB unpacked, more than one template `.json`, a bad `.json`, a picture
that isn't a bare file name or can't be opened, or a font that can't be read. The wrong kind is refused with a plain message
(a poster template given to the card Import, or the reverse). A taken name answers with a prompt for another one: **an import
never replaces a template**. Pictures that already exist under the same name and bytes are reused; the same name with different
bytes is saved as `name (2).png`, and your existing files are never overwritten. A font is added only when none of its names is
already known.

A card template can be at most 8000 × 8000 pixels and 40 megapixels.

## Adjusting a card template

*Adjust* opens the card editor. You can:

- drag text to move it, with snap to grid, and change its font, size, letter spacing, word spacing, width and colour;
- give a text a texture picture inside the letters;
- choose kerning per text: the font's own, *Optical* or *Off*;
- use *Add picture* for an overlay, gradient or texture (size, blend, opacity, *Fill card*);
- reorder layers in *Layers* by dragging.

Templates can be renamed, duplicated and deleted from their menu on Design (the Default template can't be renamed or deleted).

Saving a template edit offers to re-save every saved card that uses it.

## Template copies in TV Shows backup

When the TV Shows backup folder is set, CardForge keeps a copy of each template in every show that uses it (only in a show that
already has a backup folder). A template no show uses has no copy. Files are only replaced; a deleted or renamed template leaves
its old folder behind. The copy is rewritten a couple of seconds after a template is imported, saved, duplicated, renamed or given
to a show.

```
<TV Shows backup>/<show>/
├── Fonts/                 font files the template needs (added only if no file of that name is there)
└── Template/
    ├── <template>.psd, <template>.json, assets/, fonts.txt        the show's own template
    ├── <other template>/                                          any other template the show offers
    └── <poster template> (poster template)/                       a poster template
```

CardForge's own working copy stays in the data folder (`recipes/`, `assets/`, `fonts/`, `psd/`).

## Fonts

**Design → Fonts** lists the fonts your templates can use. Upload a `.ttf`, an `.otf` or the `.zip` it came in. A show page
warns about any a template needs that are missing.

- **Find missing fonts** looks for the fonts your templates need in each show's `Fonts` and `Template` folders, then in any
  `00 Template…` folder at the top of the optional shared fonts folder, and copies them in.
- A font's preview uses the first template known to use it (the Default template doesn't count). A font can be given a title,
  renamed or deleted from the list.
- **Check font** in the card editor looks for characters in the episode titles that the fonts can't draw.

### Find font

Beside the font in the template editor. It starts with the show's clear logo (TMDB, else fanart.tv with a key in Settings →
Connections) or a picture you choose. Draw a box around the title and WhatFontIs suggests the closest fonts (200 searches a
day, key in Settings → Connections). Each suggestion links to DaFont, 1001 Fonts and Fonts In Use; CardForge only links to
those and never fetches them. Download a font, then use *Upload fonts*.

## Templates that need a plugin

A plugin can draw a card layout or a whole poster design. A template says so in its file (`"profile"` for a card, `"kind"` for
a poster). If that plugin is off, not loaded or missing, the template is blocked: the editor's save and *Save cards* refuse,
automatic cards stop and save nothing, and previews draw the normal layout with a warning. See [Plugins](PLUGINS.md).
