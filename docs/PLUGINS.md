# Plugins

A plugin adds something to CardForge without changing it: an **image source** (a place episode pictures come from), a **card
layout**, or a complete **poster design**. A plugin is Python code that runs with CardForge's own access to your keys and folders,
so add only plugins you made or trust. **Settings → Plugins** manages them.

## Plugins that ship with CardForge

None. No image-source plugin is in the Docker image. These ten are separate plugins, kept in the repository's `external-plugins/`
folder (not in the image) and added by zip in Settings → Plugins like any other plugin, so each one arrives off and needs
Review and trust, switching on and a restart. `scripts/build_external_plugins.py` builds one `<id>-<version>.zip` for each. All of
them are image sources and declare the permission `network`; the ones marked * also keep a lookup cache in the data folder.

| Plugin | What it reads |
|---|---|
| Apple TV | A show page you paste on Show settings → Streaming pages |
| HBO Max* | Likewise |
| Paramount+* | Likewise (also Comedy Central shows, looked up by title) |
| Stan* | Likewise |
| Channel 4* | Likewise |
| BBC* | Likewise |
| Disney+* | Several pasted season pages |
| CBS | CBS's pages, when the show's official site is on cbs.com |
| Wikisimpsons | Only for a show with "simpsons" in its title |
| Title card frames* | Not a site: video frames (a still picture, or a typed episode title) |

A show's saved page links (Apple TV, HBO Max, and so on) stay in its settings while the plugin is not installed or is off.

TMDB, TVmaze, your own Stills, video frames, uploads and pasted image addresses stay in CardForge itself.

The Title card frames plugin proposes frames from an episode's own video in the show page's picture list (the best one is marked).
In Settings → Title card frames you choose, show by show, how it looks: **Still picture** (a picture that stands still for a moment in
the first 5 minutes, such as a full-screen title card) or **Typed title** (the intro that types the episode title along the bottom,
as in Taskmaster; a show with "taskmaster" in its title starts on this). It needs ffmpeg and the episode's file, and it is never used by
*Download images* or automatic cards.
Not confirmed: how well Still picture finds title cards in real shows, and how well Typed title works on every Taskmaster series.

## Using a plugin

- **Add plugin** takes a `.zip` of at most 20 MB. The folder inside is named by the plugin's own `plugin.json`. It is refused,
  with nothing left on disk, when the zip holds a password, a link, an unsafe path, more than 500 entries, more than 60 MB
  unpacked, no `plugin.json`, a manifest CardForge can't read, or an id already used. It installs *off*, and is listed as
  "Installed, waiting for a restart".
- **Switching on** an added plugin asks first, showing a fingerprint of its files, the permissions it declares and code hints.
  It takes effect after a restart (**Restart CardForge**, in Settings → Plugins, when CardForge runs in Docker with a restart
  policy). Switching off hides its routes, files and hooks at once.
- **Review and trust** is needed when an added plugin's files differ from what was reviewed, or were copied in by hand.
- **Replace** puts a newer zip of the same plugin in its place. The old copy is kept under `data/backups/`, and the plugin
  comes back off, waiting for a restart. CardForge compares versions (a newer one needs no extra confirmation).
- **Remove** deletes that one plugin's own folder under `data/plugins/<id>/` after a confirmation. A built-in plugin (none at present) can't be removed.
- **Don't load added plugins** (safe mode), or the environment variable `CARDFORGE_SAFE_MODE=1`, loads none of them.
- **Mark templates this plugin draws** (for a plugin with a card layout) lists the plain-looking templates it would claim, asks,
  and marks only those, after copying each to `data/backups/marked-<id>-<date time>/`.

Adding, switching on, reviewing, replacing and marking need a real login (a password set and you logged in), because they can bring
plugin code to life. Switching one off, Remove and safe mode don't.

The permissions a plugin lists (`network`, `data-files`, `media-files`, `commands`, `app-settings`, `page`) are what the plugin says
about itself. CardForge shows them, but does not enforce them, and its code hints "can't find everything".

## Writing a plugin

A plugin is a folder with a `plugin.json` (`id` in kebab-case and equal to the folder name, `name`, `version`, `api`, an optional
`python` file, `scripts` and `styles`, `provides` in plain English, `changes`, `permissions`) and a Python file with `register(api)`. CardForge's
plugin API version is 1. **Raise `version` whenever a plugin changes**, so CardForge knows it is an update, and add a `changes` entry for it
(`{"version": "1.1", "items": ["a short line"]}`, newest first). Settings → Plugins shows the name with a capital on every word, the version as
"Version 1.1", the `provides` lines under "Adds" (write them as a sentence, e.g. "Finds episode pictures on Apple TV.") and the `changes`; the
Replace dialog lists every `changes` entry newer than the installed version.

**Settings → API** lists helper addresses, with copy buttons and a brief to give an AI. They are read-only:

| Address | Gives |
|---|---|
| `GET /api/plugin-dev` | The index and limits |
| `GET /api/plugin-dev/guide` | A Markdown guide built from the code |
| `GET /api/plugin-dev/schema` | JSON Schema for `plugin.json` |
| `GET /api/plugin-dev/examples`, `/examples/{id}` | The plugins that ship with CardForge (none at present) |
| `POST /api/plugin-dev/validate` | Checks a zip the way Add plugin does, plus hints |
| `POST /api/plugin-dev/validate-files` | The same for `{"files": {path: text}}` |

The validator never imports or runs the plugin, installs it, or writes to the plugins folder.

The same kit is published as a separate repository, `sarrius-hub/cardforge-plugin-kit`, written by `scripts/export_plugin_kit.py`.
Not confirmed: whether that repository is public.

A plugin's routes live at `/api/plugins/<id>/`, and its front-end files are listed in its own `plugin.json`, not in the page.
A template that needs a plugin that is off, not loaded or missing is blocked, with one plain sentence: "This template needs the
<name> plugin. Add it in Settings → Plugins, switch it on and restart CardForge."
