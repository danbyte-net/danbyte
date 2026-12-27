---
icon: lucide/notebook-text
---

# Notes for some releases

What to do or know when you upgrade past one of these releases. Everything new is in the [release notes](https://github.com/danbyte-net/danbyte/releases).

## To 0.23

**Webhook runners that report back.** A result is now signed together with the id of its run. Your targets from before the upgrade still accept the old signature, so nothing stops. Change each runner, then turn off **Accept the old signature** on its target: [how to](../features/automation-targets.md#new-signature). **After an upgrade** lists the targets.
{ #old-signature-023 }

## To 0.22

**Keys in planned changes.** A planned change could hold a key that somebody typed, such as a Wi-Fi key. The upgrade removes them from planned changes, change sets, the change log and the journal. It can't reach backups, exports, or systems
that got the plan by a [webhook](../features/webhooks.md). Decide whether to change those keys. An open plan asks for the key again, and applying it leaves the stored one alone.
{ #keys-in-planned-changes-022 }

**Time zones.** Everybody now sees times in the zone of their own computer, unless a zone was saved before. Reports and mails to several people stay in UTC. Check it under [**Settings → General → Date & time**](../reference/app-settings.md#general-datetime).
{ #time-zones-022 }

**The change log** now has changes to users, groups, permissions and tokens, kept for five years. It no longer has an entry for each sync. Both can be changed under [**Settings → Backups & retention → Retention → Change log**](../reference/app-settings.md#backups-change-log). To
remove the old entries of syncs, see [Change log](../features/change-log.md#syncs-and-polls).

**Stored logins need an accepted host key.** Before 0.22 a key that Danbyte had only seen was enough. Keys that were accepted before count only for the address the host had at the upgrade. Accept the ones you know in [Discovery](../features/discovery-credentials.md#reviewing-host-keys) or on the **Certificates** tab of a device. Checks go on where Danbyte knew the key, and **After an upgrade** lists the others. Upgrade your Outposts too: an older one gets no password for an address that nobody accepted.
{ #host-keys-022 }

**API tokens and passwords.** Every token could read what its owner may see. Now a token has to be [allowed to](../access/prove-its-you.md#api-tokens). The upgrade allows those that may have done so in the last 90 days, which can be too many. **After an upgrade** names them: turn it off where it isn't needed. A program that is refused gets a 403 with `token_no_secrets`.
{ #api-tokens-022 }

**Availability is lower for some hosts**, also for the past. It was too high before.
{ #availability-022 }

- A host that was down for long, which is *stale*, was left out as not measured on some pages. Now it counts as down everywhere. One that was down for 10 of the last 30 days goes from 99.9 % to 66.7 %.
- **SLAs** change with their next period. Closed periods stay. **After an upgrade** lists the SLAs that get another figure. See [Counting rules](../features/sla/rules.md).
- Time when [nobody could look](../features/monitoring.md#not-measured), such as when an Outpost was away, isn't counted any more. That begins with the upgrade.
- A check every five minutes really ran every six. Now it runs every five, so there are up to 20 % more results.

**Mapped systems are compared by version ranges.** Until 0.22, Windows, FortiOS and other systems without a version scheme of their own only matched versions a CVE names one by one, so a mapped platform could look clean. After the upgrade everything is compared again once, and such platforms can show many vulnerabilities.
{ #version-ranges-022 }

**.NET on Windows** is listed by its own version after the next read of a host. Before, a rule compared the number of the installer, such as 44.11 for .NET SDK 11. Look at rules on the version of a .NET program again.
{ #dotnet-022 }

**Config drift on a schedule** started every enabled automation target for all devices, also one whose job writes config. Now it starts only targets with **Use for scheduled drift checks**. Where the schedule is on, the upgrade turned that on for all of them, and **After an upgrade** lists them. Look at what each job does, and turn it off for those that write. See [Config drift](../features/iac-runner.md#scheduled-drift-checks).
{ #drift-targets-022 }

**Vulnerabilities of Debian, Ubuntu and Alpine** move to their CVE, with their matches and exceptions. This runs in the background after the upgrade, and nobody gets a message about it twice. **Jobs → Scheduled → Vulnerability records by CVE** says how many are left. Afterwards some matches turn out to be only [possible](../features/vulnerabilities/mappings.md#version-only), and leave the counts.
{ #records-by-cve }

**Permissions that are turned off** still opened their tenants, if somebody else had one there that was on. That has stopped. **After an upgrade** names the people it concerns. Danbyte removes no tenant from anybody, since it can't tell which were added by hand. Look at each person.
{ #switched-off-permissions-022 }

**Periodic jobs** are run by one service, `danbyte-scheduler`, instead of a timer each. A timer that you had turned off stays off.
{ #from-timers-to-the-scheduler }

## To 0.20

**Lists refuse parameters they don't know.** A script with a misspelt filter now gets a 400 instead of the whole list. Fix the script, or send `strict=0`. To turn it off for all while you fix them, set `API_STRICT_QUERY_PARAMS=0`.
See [REST API](../reference/api.md#unknown-query-parameters).
{ #unknown-list-parameters-are-refused-020 }

**Errors in a list inside a call**, such as `steps` of a pipeline, are now `{"steps": {"1": {…}}}`, by position.

**Secrets of deleted logins.** Before 0.20 the password stayed in the secret store when a login was deleted. List and remove them:
{ #secrets-left-by-deleted-credentials-020 }

```bash
.venv/bin/python manage.py cleanup_secret_store
.venv/bin/python manage.py cleanup_secret_store --delete
.venv/bin/python manage.py cleanup_secret_store --delete --remote   # Vault and Key Vault too
```

**A page stops working** after the upgrade and the browser's console names the *Content Security Policy*: set `DANBYTE_CSP_MODE=report` in `.env`, restart `danbyte-frontend-prod`, and tell us what the console says.

**Old clients** that only speak TLS 1.0 or 1.1 can't connect once the nginx step is done.

## From 0.18 to 0.19.0 or 0.19.1 {#prefixes-the-019-upgrade-deleted}

These two releases **deleted** prefixes whose address wasn't valid, with their IP addresses and what belonged to those (#501). Upgrading straight to 0.19.2 or later deletes nothing. Most installations had no such prefix.

It could happen with Docker, and when `migrate` was run by hand.

1. **Protect** the backup taken before that upgrade, under [**Settings → Backups & retention**](../reference/app-settings.md#backups). Otherwise it is deleted with time.
2. See what is missing. This changes nothing:

    ```bash
    .venv/bin/python manage.py prefix_loss_report --backup <backup id>
    # with your own dump:
    .venv/bin/python manage.py prefix_loss_report --dump danbyte.dump
    ```

    With Docker, copy the dump in first: `docker compose -f docker-compose.prod.yml cp danbyte.dump backend:/tmp/danbyte.dump`.

3. Make them again by hand or by import, or restore that backup. A restore loses everything changed since.

Restoring hasn't been tried on a real 0.19. Try it on a copy first.

## From 0.16 or 0.17.0-dev1 {#upgrading-from-016-or-0170-dev1}

Upgrade with the bundle and `sudo ./install.sh`. The button works too, but uses the old release's upgrade, which can't put everything back and is down for longer.

On a git checkout:

```bash
sudo -u danbyte XDG_RUNTIME_DIR=/run/user/$(id -u danbyte) systemd-run --user \
  --unit danbyte-upgrade sh -c \
  'git -C ~/danbyte fetch --tags --force && git -C ~/danbyte show vX.Y.Z:scripts/danbyte-upgrade.sh | sh -s -- vX.Y.Z'
```

**Docker, to 0.17.0:** go to 0.17.1 or later. 0.17.0 answers every request with an error, because of where the backups were stored.

## Rights that upgrades changed {#rights}

What an upgrade did to the permissions you already had. A role that somebody had edited stays as it is. Coming from 0.16, all of them hold for you.

| To | What changed |
|---|---|
| 0.17 | **All object types** no longer includes users, groups and permissions. Permissions of administrators got the three by name. Others lost them |
| 0.17 | If nobody could manage users after that, those who could got *Kept user management (0.17 upgrade)*. Put them in the group Administrator, then delete it |
| 0.18 | Administrator sees service credits and contract costs |
| 0.18 | Site roles can see their site, and services, NAT rules, VLAN groups, IP ranges, stacks and support coverage. Those that see only their site can also see the catalogs |
| 0.19 | Site roles: installed software, application flows, application groups, device profiles, PRTG links and sensors, rooms, floor plan parts, cooling, routing, building outlines, sensitivity labels |
| 0.20 | Site roles: exceptions for vulnerabilities, dependencies of devices |
| 0.21 | Site roles: ways for cables in racks, accessories, ports and power ports of modules |
| 0.22 | Administrator can deploy blueprints, and approve change sets. Whoever could change change sets can merge them |
| 0.22 | Site roles: deliveries, planned changes, blueprints to look at, stations, I/O systems, prefix roles, cables with both ends at the site |

A site role from before 0.22 can't change **local** device roles, platforms, profiles and label templates, nor one from before 0.21 local module types. Make the role again while [site separation](../access/site-separation.md) is on.

## Installations from before the log files {#turn-on-vardanbyte-logging}

```bash
sudo install -d -o danbyte -g danbyte -m 755 /var/log/danbyte
echo 'DANBYTE_LOG_DIR=/var/log/danbyte' | sudo -u danbyte tee -a /opt/danbyte/danbyte/.env
```

Then restart the services.

## When the database refuses an extension {#database-extensions}

Search needs `pg_trgm` and `unaccent`. PostgreSQL 13 and later let Danbyte add them. If yours doesn't, run this once as a superuser, in Danbyte's database:

```sql
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS unaccent;
```
