# Webhooks

A webhook lets another program tell CardForge something has happened, so CardForge doesn't have to wait for its nightly scan.
CardForge has one: **Sonarr**.

## Sonarr

When Sonarr reports a new episode file, CardForge:

1. forgets what it cached about that show, so Ready for cards is right at once,
2. brings that show's counts up to date, or, if the show has [automatic cards](AUTOMATIC_CARDS.md), runs it, and
3. makes any missing season posters for a template set to make them automatically (see [Posters](POSTERS.md)).

It answers Sonarr straight away and does the rest in the background. Each hook is recorded in Settings → Logs (switch on *Verbose
logging* to see the event, the show's id in Sonarr, the episode codes and the file name).

### Setting it up

1. In CardForge, open **Settings → Connections → Sonarr** and copy the **Webhook URL**. It has this form, with your server's own
   address in front: `http://<your-server>:8765/api/hooks/sonarr?key=…`
2. In Sonarr: **Settings → Connect → +  → Webhook**.
3. Paste the URL. Tick **On File Import**, **On File Upgrade** and **On Rename**, as the Connections page says.
4. Select **Test**. Sonarr sends a test event; CardForge sends a test notification to your enabled devices ("Sonarr is
   connected…") and answers `ok`.

The key in the address is what lets Sonarr in. Keep the address private. A wrong key is refused (403). The webhook stays
reachable even when a password is set, because Sonarr can't log in; `GET /api/health` does too.

A fresh install makes a new key (it is kept in the data folder's `push/`, which Backup and restore doesn't include), so paste the
new URL into Sonarr again after moving to a new data folder.

### What counts as an event

CardForge acts on any event that names a show (a series with an id); a test event gets a notification; anything else is
ignored and the answer says so.

Notifications to your phone or browser are a different thing; see [Settings reference](SETTINGS.md).
