---
icon: lucide/monitor-dot
---

# PRTG: how it works

How [PRTG](../features/prtg.md) is built, with the numbers and the reasons. For developers of Danbyte. The modules are
in `prtg/`. What it shares with Zabbix is on [External monitors](external-monitors.md).

| Module | What it does |
|---|---|
| `client.py` | The classic HTTP API |
| `client_v2.py` | API v2, which creates and changes objects |
| `reader.py` | The read: links, sensors, status |
| `matching.py`, `objects.py` | Which device a PRTG device is, and which address, interface or service a sensor watches |
| `driver.py`, `checker.py` | Answers `prtg` checks |
| `provision.py`, `layout.py`, `retire.py` | Works out what PRTG should have |
| `writer.py`, `credentials.py`, `manual.py` | Writes it |
| `acks.py`, `maintenance.py`, `hook.py`, `facts.py`, `adopt.py` | One feature each |

## Two APIs

| | Classic | v2 |
|---|---|---|
| Used for | Reads, acknowledge, pause, resume, interval, discovery | Create, change, move and delete |
| Port | The web interface's | 1616 (HTTPS) or 1615 (HTTP) |
| API key | Only as `apitoken` in the URL. A Bearer header gives a 401, *Unsupported authorization scheme* | Only as a Bearer header |

The classic key is in the URL, so it could end up in any error text. A proxy, a WAF or PRTG itself may repeat the URL in
its error page. Every error text is therefore redacted before it reaches **Last error**, the change log, a toast or a
log line. `tests/test_key_redaction.py` covers this. PRTG's web server still logs the URL, as for every classic client.

All calls go through `core.ssrf.safe_request`, and redirects are never followed.

### Reading

- Tables are read in pages of 5,000 rows (`PAGE_SIZE`) with 0.2 seconds between, because the same web server serves
  PRTG's own interface. PRTG allows 50,000.
- Times are fractional days since 1899-12-30 in UTC. Some builds send broken JSON escapes. A row that can't be read is
  skipped and counted.
- Probes are counted with `filter_type=probenode`. Without it, a new PRTG 26.3 answers 188 rows.
- `historicdata` takes its window in PRTG's local time. The offset is learned from `getstatus.htm` and kept on the
  connection.

### What v2 does {#what-v2-does}

Seen on PRTG 26.3.124. Create, delete and scan are under `/experimental`, and Paessler may change them.

| To | Call |
|---|---|
| Create a device | `POST /experimental/groups/{id}/device`, or `/experimental/probes/{id}/device`. The new id is in `Location` |
| Create a sensor | `POST /experimental/devices/{id}/sensor?kindid=` |
| Create a group | `POST /experimental/probes/{id}/group`, or `/experimental/groups/{id}/group` |
| Set host, tags and logins | `PATCH /devices/{id}` |
| Name and tag a sensor | `PATCH /experimental/sensors/{id}` |
| Move | `POST /objects/{id}/move`. The classic API has none |
| Delete | `DELETE /experimental/devices/{id}`, and the same for sensors and groups |
| Scan | `POST` and then `GET /experimental/devices/{id}/metascan`, for at most 60 seconds |
| Read a kind's form | `GET /experimental/schemas/{device}/post?kind=` |

- A new device or group can't be a parent for some seconds. PRTG answers 404, *could not find parent*, and Danbyte
  waits.
- v2 refuses a sensor's interval. It is set through the classic API as `interval` with `intervalgroup_=0`.
  `intervalgroup` without the underscore is accepted and does nothing.
- Writes are 0.25 seconds apart. A 429 or 503 waits for `Retry-After` once. PRTG refuses a body over 15 KB, so each
  object is its own call.
- Creating needs 26.2.120 (`MIN_WRITE_VERSION`). From there every sensor kind is accepted.

Without v2, `writer.py` copies the seed device with `duplicateobject.htm`, deletes the sensors that came along, sets
host and tags and resumes it. A copy of a sensor for one interface keeps that interface. That is why traffic, SNMP
memory and Windows service sensors can't be made this way.

## The read

`extmon_sync` runs every minute and queues a read for each connection that is due. A read is two calls: devices and
sensors.

- The job looks again whether the connection exists, the tenant is active and PRTG is on. The queue may be old.
- A lock of 300 seconds keeps two reads of one connection apart.
- A failed read writes nothing. The attempt is still stamped, so that a broken connection waits for its interval instead
  of being queued every minute.
- All devices of the tenant are matched, not only those with a check. Reading finds what PRTG already has. Only planning
  asks what it should have.

Two candidates are never a match. A wrong link would show another device's status without anybody noticing. The
exception is the name: when several objects share the address, the one named like the PRTG device has it.

VMs are never matched by name alone, because they repeat the names of hosts and services around them.

### Which object a sensor watches

`objects.py` reads it from the sensor's name, since PRTG has no field for it. Traffic sensors start with the ifIndex,
`(001) GigabitEthernet0/1 Traffic`. It is looked up in the last SNMP poll. The index wins over the name. Candidates are
only the linked device's own objects.

## The status

`status.py` maps PRTG's codes 0 to 14. Paused, unmeasured, unlicensed and sensors without a probe are fixed to unknown:
*not measured* is never *down*. Unknown is ranked below up. One unlicensed sensor beside a healthy one, such as the
101st on freeware, then leaves the device up.

The driver answers from the sensor rows of the last read, up to 500 checks at a time. No check calls PRTG. The answers
go in through `ingest_results`, as from an Outpost, so rules, silences and SLAs need nothing for PRTG.

A read older than three intervals, or one that failed, makes the checks unknown. The engine is then not stamped as seen,
so its own alarm still works.

## Acknowledgements and pauses

- The note in PRTG starts with `[Danbyte]`. By that, Danbyte's own acknowledgements aren't read back as PRTG's.
- An acknowledgement from PRTG is stored with the source `prtg`, and the writer isn't called for it. At least one of the
  sensors must have been acknowledged by a user in PRTG.
- After you take back an acknowledgement in Danbyte, the same one in PRTG doesn't set it again. A new one does.
- PRTG accepts an acknowledgement only for *Down* and *Down (Partial)*, so nothing else is sent.

PRTG keeps one pause for each object. Overlapping windows are written as one, from the first start to the last end
(`merged`). A window that hasn't started isn't written. The state on the link is compared with what Danbyte last wrote.
Danbyte resumes only what still has its own message.

A pause made by a retirement rule wins over a window. A device that is already paused is never claimed by a rule.

## Notifications from PRTG

The payload is never trusted. Only the ids are used, and PRTG is asked again with the API key. A forged call can only
make Danbyte read earlier. The token is stored as a SHA-256 hash and compared in constant time. A second one for the
same sensor within 5 seconds is dropped.

## Channels and history

Channels are one call per sensor, so the read never fetches them. They are read when a sensor is opened, and kept for
one interval.

| Range | PRTG's average | Points |
|---|---|---:|
| 1 hour | 1 minute, or the sensor's interval | 60 |
| 24 hours | 15 minutes | 96 |
| 7 days | 1 hour | 168 |

- A sensor that is checked less often than the average leaves empty points. The line breaks only where the gap is over
  1.5 times the usual distance.
- A channel that didn't move says *Steady* instead of drawing a flat line.
- PRTG stores a lookup channel as the share of time in one state. Danbyte turns that back into a bar of states.

## Planning

After each read, `provision.py` works out what PRTG should have, compares it with the links and sensors, and writes the
difference as rows. It never writes to PRTG. A row that is no longer true goes away. When PRTG's groups can't be read,
nothing is proposed and nothing is dropped.

| Tag | On |
|---|---|
| `danbyte`, `danbyte-<uuid>` | A device Danbyte created |
| `danbyte-def-<hash>` | A sensor from a profile. The hash is of the profile's row and the interface |
| `danbyte-man-<key>`, `danbyte-manual` | A sensor added by hand. Planning never proposes to remove it |
| `danbyte-group-<kind>-<uuid>` | A group of the layout |

- The tags make a retry safe. Before creating, the writer looks for the tag and goes on with what is there.
- A sensor already in PRTG counts when it has the tag, or is of the same kind.
- A device with a problem still gets a row, so that the reason can be seen. The sentences are in `TEXT` in
  `provision.py`, each with a code the frontend turns into a link.
- When **PRTG** on a device changes, only that device is planned, from what is stored. The save doesn't wait for PRTG.
- A device that was created on a fallback address (OOB, first address, DNS name) gets **Update host in PRTG** when it
  later has a primary address.
- Rows are written in this order: groups from the top, group logins, devices, moves, hosts, sensors, and removals last
  (`_ORDER`).
- Auto-apply waits 2, 10 and 30 minutes after a failure, and stops after five (`RETRY_BACKOFF`, `RETRY_LIMIT`).

PRTG describes a sensor kind's form only under a device that can have it. Danbyte asks the first linked device and then
up to three others that list the kind (`FORM_TRIES`). When none can, the settings are typed as `section.field`, and PRTG
checks them when the sensor is created.

## Logins

Each kind reads its login from one settings section. They are listed in `SECTIONS` in `credentials.py`.

| Section | Filled from |
|---|---|
| `snmpversiongroup` | An SNMP profile |
| `windowsconnection` | A Windows login. `DOMAIN\user` is split |
| `linuxconnection` | SSH. `linuxloginmode` is 0 for a password and 1 for a key |
| `vmwareconnection`, `paessler-vmware-vmware_credentials_section` | VMware. Both are written, for old and new sensors |
| `paessler-proxmox-credentials_section` | A Proxmox API token |

- They are sent with `_inherited: false`.
- PRTG gives passwords back as `*********`, but an SNMP community in clear text. Danbyte never records what comes back,
  and keeps only a keyed hash of what it wrote. A group is written again only when the hash changes.
- For **Inherit**, the plan reads `_inherited` and `_inheritancesource`, to say if any group above has a login.
- Who may send them, and why a changed connection stops, is in `core/secret_routes.py`. Without that, anybody who may
  edit a connection could read the logins by pointing it at a server of their own.

## Deleting

PRTG is asked before the object is deleted in Danbyte, in the same request. With more than five links (`INLINE_LINKS`),
or when PRTG doesn't answer, the rest goes to a job. The Danbyte delete goes on whatever happens. The outcome is noted
on the tenant, because the object is gone.

## Tests

`prtg/tests/`, against `fake_server.py`, which answers as PRTG 26.3.124 did.

Not confirmed: the numbers of sensor kinds and rows come from one lab server.
