---
icon: lucide/file-clock
---

# Configurations: how it works

How [Oxidized](../features/oxidized.md) and [stored configurations](../features/stored-configs.md) are built, and why.
For developers of Danbyte. The Oxidized modules are in `oxidized/`.

## Who may read one {#reading}

A configuration has communities, password hashes and keys. *View config* is a permission of its own, never part of
another, and no built-in group has it. The same goes for every place that shows its text: the Config tab, config drift
and its history. The change log has `•••`.

## Hiding secrets in a line {#masker}

`core/config_secrets.py` replaces passwords, keys and communities with `•••`. The [rules on
configurations](compliance.md#configurations) show lines only through it.

It knows how each platform writes them, and it looks at the lines above, since `key 7 …` means something else in each
place. When it isn't sure about a line, it hides. So it may hide a word that is no secret. That is the right mistake to
make. A new form goes in `core/tests_config_secrets.py` first.

The Config tab shows the text as it is, to those with *view config*.

## Oxidized keeps the text {#oxidized}

Danbyte's database never holds it. A configuration is kept in Redis for one minute, and one that is named by its commit
for five, because that can't change. Differences are worked out by Danbyte from two texts.

The text is shown as text. HTML in a banner is never run.

Danbyte uses `/nodes.json`, `/node/fetch/<group>/<name>`, `/node/version.json`, `/node/version/view` and
`PUT /node/next/<group>/<name>.json`, through the outbound guard and without redirects.

### Links decide who reads what {#links}

The link says which configuration a device shows. So whoever can move a link can read another device's configuration.

| Case | What happens |
|---|---|
| Two candidates | No link. A wrong one would show one device's configuration under another's name |
| A second device gets the same name or address | The confirmed link stays, with a note |
| A known node fits another device | *Proposed*. Whoever renamed that device may not be allowed to read this |
| A node seen for the first time, or back at its last device | Linked at once |
| Somebody pins or confirms | Refused if it would show them a configuration they couldn't read before |

An unlinked node remembers its last confirmed device. Unlinking first and pinning after gives nothing new.

### The version

The software version is read from the first 200 lines. Oxidized puts `show version` there as comments. A proposed link
is never read, and a device whose version was typed by hand isn't even fetched. IOS states only `17.9` in the
configuration, which never replaces the `17.9.4a` that SNMP gave.

## Stored configurations {#stored}

Versions are never edited, only added, and go only through retention. The newest one always stays.

When a device has one, it is the *actual* side of config drift, as if a runner had reported it (`manual`). What came
last counts.
