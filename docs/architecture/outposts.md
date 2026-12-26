---
icon: lucide/radio
---

# Outposts: how it works

How [Outposts](../monitoring/outposts.md) work with the core, and what must stay compatible. For developers of Danbyte.

The program is in its own repository, `danbyte-outpost`, so that sites can update on their own. The checks are in
`danbyte_checks/` **here**, and the other repository copies them with `scripts/sync-checks.sh` before a release. Every
kind of check then runs the same on both sides.

## Staying compatible {#the-agent-repo-staying-compatible}

An Outpost can be months older than the core. So:

- A new kind of check goes in `danbyte_checks/` first, then in a release of the Outpost. An Outpost that doesn't know it
  answers `unknown`, never with an error.
- The protocol only grows. New fields are optional and unknown ones are ignored. A change that breaks this raises
  `PROTOCOL_VERSION`, and the core must still serve the old one.

The contract is `docs/COMPATIBILITY.md` in the other repository. Read it before you extend the engine.

### Decide on whether a key is there {#presence}

For some fields the core asks *is the key there*, not *what is in it*:

| Key | Not there means |
|---|---|
| `ptr` in a result | The Outpost didn't look. Empty means that there is no name |
| `lag_if_index` on an interface | It didn't look. Empty means that the port isn't in a LAG |
| `fdb_meta`, `arp_meta`, `neighbors_meta` | It can't say if the reading was complete |

If these were mixed up, updating one Outpost would delete the DNS names or MAC addresses of a whole site.

## The protocol {#protocol}

All calls start with the Outpost and carry its token as a Bearer header.

| Call | What for |
|---|---|
| `POST /api/outpost/hello/` | Version and what it can do |
| `GET` or `POST /api/outpost/work/`, `POST /api/outpost/results/` | Checks |
| `GET /api/outpost/fast-work/`, `POST /api/outpost/fast-results/` | Checks under a minute |
| `GET /api/outpost/snmp-work/`, `POST /api/outpost/snmp/` | SNMP, every 900 seconds |
| `GET /api/outpost/sweep-work/`, `POST /api/outpost/discovered/` | New addresses, every 600 seconds |
| `GET /api/outpost/discovery-work/`, `POST /api/outpost/discovery-results/` | Discovery, at most 200 results in a post |

- The token only says who it is. What to check is worked out on each call, so a new device needs no new token.
- Results go through the same functions as local ones (`ingest_results`, `persist_snmp_result`, `_create_for_alive`).
- Work is claimed, so that nothing runs twice. Checks under a minute aren't: the Outpost has the whole set, and asks for
  it again every 15 seconds.
- SNMP results are accepted only for devices that this Outpost polls. Others are ignored, also in the same tenant.
- **Poll now** and **Discover now** set a mark that the Outpost sees on its next call, within about 15 seconds.
- A VM is sent in `devices` with `"kind": "vm"`. Older programs send the id back and never notice.

Work for Discovery is the first that is negotiated. The Outpost names the kinds it can do in `capabilities`, and gets no
others.

An [excluded address](../features/monitoring.md#excluding-an-address) is never handed out. What still arrives for it is
thrown away.

## Danbyte dials in {#ssh}

For a site where only Danbyte may connect. `drive_outposts` runs `danbyte-outpost once` over SSH: work goes in on stdin,
results come back on stdout.

The machine can be [hardened](hardening.md#outpost) for both ways.

## Without root {#service-account}

ICMP uses unprivileged datagram sockets, it opens no port, and nmap runs with `--unprivileged`. So it needs no
capability. The unit has an empty set of them, `NoNewPrivileges` and `ProtectSystem=strict`.

| | Owner |
|---|---|
| `/opt/danbyte-outpost` | `danbyte-outpost`, because it updates itself there |
| `/etc/danbyte-outpost/env` | root, 0600. systemd reads it before it changes user |

Moving an older one keeps the old unit as `danbyte-outpost.service.root-backup`. The command refuses to run from a file
that others than root could change, because it runs as root.

## Is it alive? {#health}

Each minute a sweep looks for engines with checks that were silent for three times their interval, at least three
minutes. For Zabbix and PRTG that is three times the shortest interval of their checks, since nobody calls in. A failed
call to them isn't a sign of life.

Checks behind a silent Outpost keep their status. No result is no change.

## Choosing the engine

An engine that can't answer now, such as Zabbix when it is turned off, counts as not set. The next level then decides.
Turning an integration off must not look like an outage.

`PUT /api/monitoring/engine-binding/<scope>/<id>/` takes `engine_id`, or `null` to inherit. Leaving it out is a 400, so
that a mistake isn't read as *inherit*.
