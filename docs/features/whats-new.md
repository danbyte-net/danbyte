---
icon: lucide/sparkles
---

# What's new

After an update, everyone gets one dialog with the highlights of the
releases they missed - a few cards with a picture, a title, two lines and a
**Show me** link to the page. Nobody has to read release notes to find out
what changed, and installs on automatic updates hear about it too.

The highlights ship inside the release, so the dialog works offline.

## What you see

The dialog opens by itself once, after the app has loaded - never on the
sign-in or two-factor page, never on top of another dialog and never while
first-time setup is open or due. It shows:

- the version and the release date at the top,
- a card per highlight: an optional picture, the title, at most two lines,
  **Show me** (goes to the page and closes the dialog) and **Docs**,
- several missed releases one under the other, each under its version, the
  newest first,
- for deployment admins with [post-upgrade steps](../getting-started/upgrading.md#after-an-upgrade)
  still to do, one line with their count linking to **Settings → Updates**,
- **Full release notes**, the release's page on the configured release repo
  (hidden while the install is airgapped),
- **Don't show after updates** and **Close**.

However it is closed - Close, Escape, a click outside, Show me - the
releases it showed count as seen, and it does not open by itself for them
again.

**User menu → What's new** opens it at any time: with what is new to you,
or with the latest release when nothing is. **Settings → Updates → Past
highlights** lists every release's highlights.

## Who sees which releases

- Each user keeps the last release they saw. The dialog shows every release
  newer than that, up to the one running.
- A user who joined after the running release was installed never sees
  older highlights: their release is set silently. On a fresh install that
  is everyone, so a new install shows nothing; an install upgraded to 0.21
  shows the 0.21 highlights to the people who were there before.
- A release without highlights opens nothing; it still counts as seen.
- A downgrade shows nothing, and the release you had seen stays.
- Items marked for admins are shown only to users who may open Settings.
- SSO and LDAP accounts made on first sign-in count as joining then.

Development and pre-release builds count as the release they lead to:
`0.21.0-dev3` and `0.21.0-rc1` show the 0.21.0 highlights, and someone who
saw them there is not shown them again on 0.21.0. A patch release has its
own highlights only when it ships a file for them.

The install records when each release first ran
(`DeploymentSettings.version_first_seen`), once per release, after every
`migrate` - in-app, bundle, automatic, Docker and manual upgrades all run
it. A release that somehow skipped migrate is recorded on the first visit
instead.

## Switches

| Where | Switch | Effect |
|---|---|---|
| Settings → Your preferences → What's new | **Show what's new after updates** | Off, the dialog never opens by itself for you. The user menu still opens it. **Don't show after updates** in the dialog is the same switch. |
| Settings → Updates → What's new | **Show what's new after updates** | Deployment-wide, on by default. Off, it opens by itself for nobody; the user menu still works. Needs the right to change update settings. |

## Writing a release's highlights

One file per release in `core/whats_new/`, named after the release:
`core/whats_new/0.21.0.json`. Pictures go in
`frontend/public/whats-new/<version>/`, WebP, at most six a release, drawn
16:9.

```json
{
  "version": "0.21.0",
  "date": "2026-12-18",
  "title": "3D models and the device library",
  "items": [
    {
      "title": "3D device models",
      "body": "Devices in racks and DIN cabinets are drawn from real 3D models, with working ports and LEDs.",
      "to": "/floorplans",
      "docs": "features/floor-plans/#the-3d-room-view",
      "image": "3d-models.webp",
      "audience": "all"
    }
  ]
}
```

| Key | | |
|---|---|---|
| `version` | required | The release, `X.Y.Z`, no pre-release suffix; the file name repeats it. |
| `date` | required | `YYYY-MM-DD`. |
| `title` | | A few words for the release, shown beside its version when several stack. |
| `items` | required | The highlights, in order. |
| `items[].title` | required | A few words. |
| `items[].body` | required | One sentence; the card shows two lines. |
| `items[].to` | | An app path for **Show me** (`/floorplans`). |
| `items[].docs` | | A docs path for **Docs** (`dcim/model-packs/#browse-the-library`). |
| `items[].image` | | A `.webp` file name in the release's picture folder. A card without one is text only. |
| `items[].audience` | | `all` (default) or `admin`. |

`core/tests_whats_new.py` checks every shipped file: it parses, the version
is unique, every `to` is a route of the app, every `docs` page exists and
every picture is there.

## API

Signed-in users only; the content is the same for everyone apart from admin
items, and none of it is tenant data.

| Endpoint | |
|---|---|
| `GET /api/whats-new/` | `{current, seen, pending, history, muted, enabled}`, plus `pending_upgrade_notes` (a count) for deployment admins. `pending` and `history` are releases, newest first: `{version, date, title, release_url, items: [{title, body, to, docs, image, audience}]}`. `release_url` is null while airgapped; `image` is the served path. |
| `POST /api/whats-new/seen/` | Marks the running release seen; `seen` only moves forward and a repeat changes nothing. `{"muted": true}` also stores the per-user switch, `"advance": false` stores the switch alone. Answers the same payload. |

The frontend opens the dialog from anywhere with `openWhatsNew()`
(`frontend/src/lib/whats-new.ts`).
