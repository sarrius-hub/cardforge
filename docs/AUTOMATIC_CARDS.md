# Automatic cards

Automatic cards (called *Auto Create* on a show's page) make a card for a new episode without being asked. It reuses the manual
steps: it finds an image the way *Download images* does, draws the card, and (depending on the setting below) saves it the way
*Save cards* does and asks the media server to refresh.

## What it acts on

- Only episodes in *Ready for cards* (see [Making cards](CARDS.md)) of shows that have it on.
- Only episodes that aired after Auto Create was switched on for that show (or after the scope was set), never the backlog.
- It never reads a video for a frame. Frames are for you to choose by hand.
- It never overwrites or deletes a card.

## Settings → Automation

*Which shows:*

| Choice | Meaning |
|---|---|
| On for all continuing shows | Every continuing or upcoming show that has its own template |
| On for manually enabled | Only shows with **Auto Create** switched on in the show's Settings tab |
| Off | Nothing is automated |

The page lists the automated shows and says why a show isn't automated when it doesn't qualify.

*What happens next:*

| Choice | Meaning |
|---|---|
| Hold for approval (the default) | The card is made, a notification opens it, and *Save card* saves it |
| Save it to all locations | The card is saved to every place set in Settings → Folders, and the media server is told |

## When it runs

It runs when Sonarr's [webhook](WEBHOOKS.md) reports an import for the show, and every hour. Each episode is one job:

1. Waiting for Sonarr's real title (not "TBA").
2. Waiting for an episode image (retried hourly).
3. Card made, waiting for your OK (*Hold for approval*), or saved (*Save it to all locations*).
4. Stopped and needs you.

An episode stops, and CardForge notifies you, when no title or no image turns up within 2 days, a font or picture is missing, a
title is too long, or the template's plugin is off or missing. In the "save" mode nothing is saved while a plugin that declares
card layouts is not running, because CardForge can't tell which templates it should draw. *Try again* restarts a stopped
episode. More than 3 notifications for one show in one pass become one for the show.

Settings → Automation lists what is awaiting action, and the recent activity (which can be cleared; no card or image is deleted).
The same history appears under Settings → Logs.

## Notifications

Notifications are set up in **Settings → Notifications** (see [Settings reference](SETTINGS.md)). Selecting one opens the
episode's card.

## Automatic season posters

Separate from cards: a poster template that is a plugin's complete design can make season posters on its own. See
[Posters](POSTERS.md).
