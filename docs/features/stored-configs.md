---
icon: lucide/file-text
---

# Stored device configs

A device's **Config** tab can hold the device's configuration as text you
store yourself: pasted into the editor or uploaded as a file. It is for
teams that neither render config with Danbyte
([export templates](export-templates.md)) nor back it up with
[Oxidized](oxidized.md), but want the running config in the source of truth
next to everything else about the device.

Every save is a new **version**. Nothing edits or deletes a version by hand;
old ones go only through [retention](#retention).

## On the device

**Device → Config → Stored config** shows:

- **Current** - the newest version in the file viewer: search, wrap, copy,
  download, an outline of `interface …`/`router …` blocks for IOS-style
  configs, and the [language menu](#syntax-highlighting).
- **History** - every version, newest first: when, by whom, the source
  (*Upload* or *Manual*), the note (or the file name) and the size. **View**
  opens a version, **Diff to latest** compares it with the newest.
- **Diff** - a unified diff between any two versions (the previous version
  against the newest by default). Very large configs (over 50,000 lines)
  are not compared in the browser; download both instead.

**Add config** opens a dialog with two ways in:

- **Paste** - the code editor, coloured as you type, with a language menu.
- **Upload** - a text file: `.cfg`, `.conf`, `.lcf`, `.lcs`, `.rsc`, `.txt`
  and similar are offered first, any UTF-8 text file is accepted.

**Edit**, in the viewer's toolbar next to Copy and Download, opens the
version shown in the same editor; saving stores the edited text as the next
version, so the history keeps both. Editing an older version from
**History** is how to bring it back.

An optional **note** (up to 255 characters) says why the version was stored.

### What is accepted

- UTF-8 text, at most **2 MB**. A leading byte-order mark is dropped.
- A file with a NUL byte is refused as binary, a file that is not UTF-8 is
  refused with a message saying so, and an empty config is refused.

Storing the same text as the newest version adds no version: Danbyte says
the config is unchanged.

## Who can see and store configs

Running configs carry passwords, keys and community strings, so stored
configs follow the same rule as [Oxidized backups](oxidized.md#who-can-read-a-config):

| To | You need on the device |
| --- | --- |
| See the section, list versions, read one, diff two | **view** and **view config** |
| Add a version | **view**, **view config** and **change** |

Both are checked against the device itself, so a grant narrowed to sites or
by constraints reaches only those devices: a site editor stores configs at
their own sites only. A device you cannot see answers 404; one you can see
without *view config* answers 403. The section is hidden without *view
config*, and **Add config** and **Edit** without *change*.

The [change log](change-log.md) records each version added (who, when, source,
file name, note, size and hash) and each one retention deletes. The config
text itself is written as `•••`, as for other secrets.

The same rule covers the config text elsewhere: the **Drift** panel and the
drift history show the device's actual and intended config and their diff
only with **View config** on the device. Without it they show the drift
status (in sync or drifted) and no text.

## Drift

When a device has a stored config, the newest version stands in as the
device's **actual** config for [config drift](iac-runner.md), exactly as a
runner's report would, with the source `manual`:

- The **intended** config is rendered from the template a runner last named
  for the device, else the device's bound config template (its own, its
  role's, then its platform's). A directory template has no single text to
  compare; without a template, the intended text last reported is reused.
- The **Config drift** panel, the tenant drift board and the drift history
  update on save (`via manual`).
- A device that has never reported drift and renders no intended config gets
  no drift row: there is nothing to compare against.

A later runner report replaces the `manual` state as usual, and the next
stored version replaces the runner's.

## Retention {#retention}

By default every version is kept. A tenant admin can set retention under
**Settings → Devices & maps → Devices → Saved device configs**:

- **Delete after** - delete versions older than this many days (1-36500).
- **Versions per device** - keep this many versions per device, newest first
  (1-10000).

Either, both or neither may be set; empty keeps everything. With both set a
version goes when either rule says so. **A device's newest version is never
deleted**, however old.

Retention runs nightly in the `danbyte-prune` timer
(`manage.py prune_stored_configs`, shown on the [Jobs](jobs.md) page as
*Prune stored configs*). Each deletion is a change-log entry with the cause
*Stored config retention*.

## Syntax highlighting {#syntax-highlighting}

Stored configs, the rendered config, the Oxidized backup viewer and the
drift view colour the text by language. The language comes from the file
name, then a look at the text, and can be changed in the language menu
(**Auto** names what it found):

| Language | Picked by |
| --- | --- |
| Cisco IOS / IOS-XE / NX-OS / Arista EOS | `interface GigabitEthernet…`, `Building configuration`, `boot-start-marker`, … |
| Junos | `set system …`, `interfaces {`, `## Last commit` |
| FortiOS | `config system …`, `#config-version=` |
| RouterOS | `.rsc`, `/ip address`, `by RouterOS` |
| LANCOM | `.lcf`, `.lcs`, `(LANCOM …)`, `set /Setup/…` |
| Network config (FRR, ifupdown) | `frr.conf`, `interfaces`; the fallback for configs |
| JSON, YAML, XML, INI, Log | the file name or the text |
| HTML, JavaScript, TypeScript, CSS, SQL, Markdown, Python, Shell, PowerShell, TOML, nginx, Properties, Dockerfile, Diff | the file name, or the menu |

The network languages colour commands, interface names, IPv4/IPv6 addresses
and prefixes, MAC addresses, comments and negations (`no`, `delete`,
`unset`); the colours follow the light and dark themes. The languages in the
last row load the first time they are used, so pages that never show them
stay as light as before. The Oxidized viewer offers the languages that need
no download, and colours configs up to 5,000 lines.

## API

| Method | Path | |
| --- | --- | --- |
| `GET` | `/api/devices/<id>/stored-configs/` | The versions, newest first, without their text: `{results, count}`. |
| `POST` | `/api/devices/<id>/stored-configs/` | Store a version: JSON `{"config": "...", "note"?, "file_name"?}` (source `manual`), or multipart `file` + `note` (source `upload`). Returns the version with its text, `201`. |
| `GET` | `/api/devices/<id>/stored-configs/<version>/` | One version with its `config` text. |
| `GET` | `/api/devices/<id>/stored-configs/diff/?from=<version>&to=<version>` | `{from, to, diff, too_large, added, removed}`. |

A version carries `id`, `device`, `source`, `file_name`, `note`, `size`
(bytes), `sha256`, `created_by`, `created_by_name` and `created_at`. A
refused config answers `400` with the reason under `config`.
