# Outposts - distributed monitoring engines

Danbyte's monitoring (ICMP/TCP/SNMP checks, prefix sweeps, SNMP discovery) runs
on the **core server's workers** by default. But a remote site with **no direct
path to the core** (a branch office, an isolated colo, a DMZ) can't be reached
from the centre - so it can't be pinged, swept, or polled.

An **Outpost** is a lightweight agent you install *at* that site. It monitors the
local network and reports results back to the core over an **outbound HTTPS**
connection - so it works through NAT and firewalls, and the core never has to
connect *into* the remote network.

## Engines

Every check runs on a **monitoring engine**:

- **Local (built-in)** - the core server's workers. Always present; anything not
  assigned to an Outpost runs here, so nothing changes if you never install one.
- **Outpost** - a remote engine. You create it in Danbyte, install the agent at
  the site, and assign it a scope.
- **A driver** - an external monitoring system that already watches the estate
  and can answer for it. Danbyte does not run the checks; it asks the system
  what it knows and folds the answer through the same path an Outpost reports
  through, so alerts, silences, flapping and every notification channel behave
  identically whichever engine produced the result. **Zabbix** is the first -
  see [Zabbix](zabbix.md). On the engines page a driver engine has no token,
  transport or agent version; it shows the system it answers through and a
  **Configure** link to that system's page.

Manage them in **Monitoring → Engines**. Every member can read the engine list
and the default engine. Adding, editing, enrolling or removing an engine and the
**Default engine** and **Outpost repo** settings need a tenant admin; the
**Outpost versions** package store needs a deployment admin, even to read. The
page shows each control only to those who can use it, and the API refuses the
rest with 403.

!!! note "A driver engine is only chosen when it can answer"
    An engine whose driver is unusable - the tenant switched the integration
    off, the connection is gone, the server is below the supported version -
    is **skipped during resolution** and falls through to the next level, and
    the health sweep ignores it. Turning an integration off is a quiet switch,
    not an outage: the alternative is a site bound to an engine that never
    claims its checks and is then reported unreachable.

## How an engine is chosen for a target

For each monitored IP, Danbyte resolves the engine **most-specific first**, and
each level **inherits** from the next when it has no engine of its own:

1. the IP's **Device**,
2. the IP's device **Location**, then its **parent locations** (a child location
   left on *Inherit* falls through to its parent),
3. the IP's **Prefix**,
4. the IP's **Site**,
5. the tenant **default engine** (set on **Monitoring → Engines**),
6. the built-in **Local** engine.

A level bound to an engine that cannot answer right now is treated as though it
had no binding at all, so resolution continues down the list rather than
stopping on a dead engine.

Assign an engine on the **Device**, **Site** or **Location** edit form (the
*Monitoring engine* dropdown - *Inherit* follows the level above). So
"everything at Site AMS-02" is one setting; a single rack row (a child
location) can override it, one device can override that, and anything left on
*Inherit* rolls up to the site, then the tenant default.

The form's Monitoring section shows *Loading…* until the stored engine and the
engines on offer are both known, and a pick there is written by the form's
**Save** with the rest of its changes. Opening the form never writes; Cancel
drops the pick. The same goes for the SNMP credentials and discovered-IP VRF
selects beside it.

Over the API, `PUT /api/monitoring/engine-binding/<scope>/<id>/` takes
`{"engine_id": "<uuid>"}` to bind and `{"engine_id": null}` to inherit. A body
without `engine_id`, or with `""`, is refused with a 400 rather than read as
*Inherit*. The SNMP profile and VRF binding endpoints follow the same rule for
`profile_id` and `vrf_id`. All three read and write only bindings on an
object the caller may reach: another site's device, site or location is a 404.

An SNMP poll resolves the same way for the polled object: a **device** by its
own binding, its location (and parents), then its site - its own, else its
location's; a **virtual machine** by its site, else its cluster's site. Both
then fall to the tenant default and Local.

A driver-backed engine - a [Zabbix](zabbix.md) one - answers only **its own
check kind**. A device bound to Zabbix keeps its ICMP ping, and Danbyte's own
workers still run it. Binding a target somewhere else changes who answers what
it was asked, not what it was asked.

## The agent repo + staying compatible

The agent lives in its **own repo, `danbyte-outpost`**
(`github.com/danbyte-net/danbyte-outpost`), so sites can install and upgrade it
independently. This monorepo stays the **source of truth for `danbyte_checks/`**
(the shared check engine); the agent repo vendors it and re-syncs
(`scripts/sync-checks.sh`) before a release.

**The rule that keeps remotes working:** an Outpost and the core are on
**separate upgrade schedules** - a branch office may run a months-old agent
against a freshly-upgraded core. So:

- **Add a check kind → the remote must be able to run it.** Because the engine is
  shared, add the checker to `danbyte_checks/` here, then sync + release the
  agent. Until a remote upgrades, that kind returns **`unknown`** there (handled
  in the agent's `run_check`), never a crash - the core can ship the kind before
  every remote supports it.
- **The wire protocol is additive.** New fields on hello/work/results are
  optional; unknown fields are ignored. A breaking change bumps
  `PROTOCOL_VERSION` (the agent sends it in `hello`) and the core must keep
  serving older-protocol Outposts.

Full contract: `docs/COMPATIBILITY.md` in the danbyte-outpost repo. **Whenever you
extend the monitoring engine, check that doc.**

## Sub-minute checks on an Outpost {#fast-lane}

A check with an interval under a minute (see
[the fast lane](checks.md#fast-lane)) bound to an Outpost is
probed *by* that Outpost, from its own in-memory schedule, alongside its
ordinary poll loop. The agent says `fast: true` in its hello; from then on
the core hands sub-minute checks to `GET /api/outpost/fast-work/` (the whole
set, refreshed every 15 s - nothing is claimed, the Outpost owns them) and
the agent reports buffered probes to `POST /api/outpost/fast-results/` on
its poll interval, or at once when a probe's reachability differs from the
last one it reported. The core folds them through the same rise and fall as
its own lane, so the status, the history and the alerts are identical
whichever side did the probing.

Additive, protocol version unchanged: an agent older than 0.8 never says
`fast`, and its sub-minute checks are handed out on the minute beat at their
ordinary interval - it keeps working, just not faster.

## Excluded addresses {#excluded-addresses}

An address [excluded from monitoring](../features/monitoring.md#excluding-an-address)
is not handed to an Outpost at all: its checks are parked, so `/work` never
finds them due (and skips the address even if a racing write re-armed one),
and `/fast-work` leaves the address out of the set (the agent
drops it on its next refresh, within 15 s). Whatever still arrives for it - a
check claimed before the switch reported to `/results`, buffered probes to
`/fast-results` - is discarded, and the check is parked again. No agent change
is needed: the core simply stops asking. Only checks stop; an SNMP poll or a
discovery sweep an Outpost runs for the core carries on.

## Reverse DNS from an Outpost

PTR is the one lookup whose right answer depends on **where you ask from**. A
branch-office Outpost can usually reach that branch's DNS; the core server often
cannot, and on a split-horizon network it may get a confidently wrong answer
rather than none. So an Outpost can resolve PTR itself and report the name back.

Turn on **Resolve reverse DNS here** on the Outpost, and optionally list
**Nameservers** for it to ask. Leave that empty to use the Outpost machine's own
resolver, which is usually already correct for its site. The core then skips its
own lookup for anything the Outpost answered.

This needs no protocol bump - both halves are additive fields:

- `work` and `hello` gain
  `"dns": {"resolve": true, "resolvers": ["10.20.0.5"]}`.
- A result may carry `"ptr"` inside its existing `detail` object.

!!! warning "Report on presence, not value"

    The core decides using **whether the `ptr` key is there**, not what it
    holds. An agent that ran a lookup must *always* send `ptr` - empty string
    when the address has no PTR - and an agent that did not look must *never*
    send it.

    Get this backwards and an agent's silence reads as "this address has no
    name", which would clear DNS names across an estate the moment it upgrades.
    That is also why an older agent, which never sends the key, keeps getting
    central lookups and is unaffected.

The lookup itself is shared code: `danbyte_checks/reverse_dns.py`, so the agent
and the core cannot drift on what a PTR lookup means. Explicit nameservers need
`dnspython`; with no resolvers configured it uses the standard library and adds
no dependency to the agent.

## LAG membership from an Outpost {#lag-membership}

Interface rows in an SNMP result may carry `lag_if_index` - the ifIndex of the
aggregate the port belongs to, `""` when it is not a member - and an aggregate
row reports `type_name: "lag"`. Like `ptr`, the core decides on **whether the
key is there**: an agent that looked must send `lag_if_index` on every row
(blank included); one that never looked sends no such key, and its devices
simply show no membership drift. Additive - no protocol bump; re-sync
`danbyte_checks` into the agent to pick it up.

## Neighbours from an Outpost {#neighbours}

A current agent also sends what a [neighbour](../features/neighbours.md) says
about itself (`chassis_id`, `remote_mac`, `mgmt_addresses`, `remote_descr`,
`remote_port_id`, `platform`, `serial`, `protocols`), reads CDP, and says in
`neighbors_meta` whether the read was complete. An older agent sends the LLDP
name and port only and keeps working: neighbours are matched by name, and one
counts as gone after a day without it.

## MAC tables from an Outpost {#mac-tables}

An SNMP result may carry the [MAC table](../features/snmp-discovery.md#mac-tables)
with its VLANs and an `fdb_meta` object saying how the read went, an
`arp_meta` object saying whether the ARP read finished, ARP rows with their
`type`, and LLDP neighbours with a `local_if_index` and the neighbour's
`remote_caps`. As with `ptr` and `lag_if_index`, the core decides
on **whether `fdb_meta` is there**: a result without it comes from an agent
that predates MAC tracking and is read the old way - no VLANs, the core
filters out the switch's own and group addresses, and the read counts as
complete only when it returned rows, so an empty table from an old agent never
closes anything. The same goes for ARP without `arp_meta`. Additive - no protocol bump.
**Outpost 0.9.0** is the first agent that sends all of this, VLANs and
per-VLAN tables included; upload it under Monitoring → Engines →
Outpost versions and roll it out to the sites whose switches it polls.

The core accepts SNMP results only for the devices that Outpost polls - the
ones its work list hands out (`devices_for_engine`). A result for any other
device, even one in the same tenant, is ignored rather than written.
**Refresh MACs** on a device an Outpost polls is queued for that Outpost,
like Poll now; the agent reads the whole table on its next cycle.

## Discovery on an Outpost {#discovery-on-an-outpost}

A [package inventory or service scan](../features/discovery.md) profile can run
on an Outpost, for hosts the server cannot reach. What that does, what a
host row says when its Outpost cannot take the work, how credentials reach
the agent and why nothing falls back to the server is on [Discovery on an
Outpost](../features/discovery-outposts.md). This section is the agent side.

**Version.** **Outpost 0.10.0** is the first agent that runs discovery; upload
it under Monitoring → Engines → Outpost versions and roll it out to
the sites that need it. Checks, SNMP and sweeps keep working on older agents.

**Capabilities.** This is the first work the core and the agent negotiate. The
agent's hello carries `capabilities`:
`{"discovery": {"kinds": ["inventory", "service_scan"], "protocol": 1, "nmap":
{"version": "7.95"} | null, "nmap_reason": "…"}}`, stored on the engine
(`agent_capabilities`, read-only in the engine API). The core hands an Outpost
only the kinds its last hello named, and nmap work only when it named an nmap.
An older agent sends nothing and gets no discovery work. A newer agent against
an older core sees no `discovery` in the hello answer and never asks for work.
From 0.10 the hello (and an SSH `once` answer) also carries `runtime: {"root":
bool}`, stored beside it; it only drives the **root** badge
([The service account](#service-account)).

**Channel.** Two endpoints beside the others, with the same Bearer token:

| Endpoint | |
|---|---|
| `GET /api/outpost/work/` | adds `discovery_pending` when discovery work waits |
| `GET /api/outpost/discovery-work/` | claims the next batch (one run's hosts): `{jobs: [...]}`, credentials included, `Cache-Control: no-store` |
| `POST /api/outpost/discovery-results/` | `{results: [{item_id, result, …}]}` → `{accepted, refused}`; at most 200 per post |

**The agent** runs the shared collectors (`danbyte_checks.inventory`,
`service_scan`, `nmap`; the Recog data travels in `danbyte_checks/data`),
applies its own target policy, keeps credentials in memory for the
connection only, and runs discovery beside its check loop so a long scan
never delays checks. nmap is optional and never installed by the agent: set
`OUTPOST_NMAP_BINARY` (or `--nmap`). The agent refuses nmap as root, so an
Outpost installed before 0.10.0 offers the built-in scan only until it is
moved to the service account ([below](#service-account)).

SSH-transport Outposts (Danbyte dials in) do not run discovery: their hosts
say so.

## Transports - which way traffic flows

Sites differ in what their firewall allows, so an Outpost's **transport** is set
per engine. The agent and the check code are identical; only the channel changes.

- **HTTPS (Outpost dials out, 443)** - the Outpost opens an outbound connection
  to Danbyte, pulls its work, and pushes results. For NAT'd branch offices that
  can reach out but can't be reached in. Authenticated by the install **token**.
  *(Shipped.)*
- **SSH (Danbyte dials in, 22)** - for locked-down / airgapped sites where the
  *only* permitted flow is `Danbyte → host` on SSH. Danbyte connects out to the
  Outpost over SSH each cycle and runs `danbyte-outpost once` (work in on stdin,
  results out on stdout) - the site never opens a connection to Danbyte. Set the
  host / user / SSH key on the engine's detail dialog; Danbyte drives it on a
  timer (`drive_outposts`). Pin the host's public key (`ssh_host_key`, from
  `ssh-keyscan -t ed25519 <host>`) to verify the server - blank falls back to
  trust-on-first-use with a logged warning. *(Shipped.)*

Both channels are encrypted (TLS for HTTPS, SSH for SSH). A third option -
**HTTPS dial-in** (Danbyte → Outpost:443, the Outpost running a small listener) -
is possible where 443-inbound is allowed but SSH isn't; SSH is the airgapped
default, so HTTPS-in is a later add if a site needs it. You pick the transport
when you add the Outpost.

## Getting the agent - the Danbyte package store

The Danbyte instance is a **version store** for the Outpost, so remote hosts only
ever pull from Danbyte (never GitHub/PyPI) - which is what makes airgapped
installs work. On **Monitoring → Engines** (`/monitoring-engines`) an admin adds Outpost builds
four ways:

- **From your repo (dropdown)** - set the agent repo once (**Outpost repo** field,
  with an optional token for a private repo); the package store then lists the
  repo's releases in a dropdown. Pick one → Danbyte fetches that release's
  CI-built binary and serves it. The easiest path.
- **Fetch built binary** - paste a repo URL + tag (a `…/tree/v1.2.0` URL
  auto-fills the ref); Danbyte downloads that release's binary asset.
- **Upload a file** - a built single-binary or wheel/tarball.
- **Source install (git)** - a git URL + ref; the host does
  `pip install git+url@ref` (needs Python + git access on the host, so not for
  airgapped or private repos).

A bare binary installs with no Python on the host (download + `chmod +x`); a
wheel/git release installs into a venv.

Each becomes a named **version** (e.g. `1.4.0`), one of which is the default.
Enrolling an Outpost shows a version-pinned install one-liner pointed at Danbyte
*itself* serving that exact build:

```bash
curl -fsSL https://<danbyte>/api/outpost/install.sh | sudo sh -s -- --token=<TOKEN>
```

The generated script writes a systemd unit wired to this instance + the token and
starts it. It adapts to the release kind:

- a **single binary** (built by the agent repo's release CI) → downloaded and
  `chmod +x`ed, **no Python needed on the host**;
- a **wheel/sdist** → installed into a venv under `/opt` with `pip`;
- a **git** release → a source install (`pip install git+url@ref`).

File/binary artifacts are served from Danbyte (`/api/outpost/download/<version>/`,
token or admin auth), so you can pin a version per site, roll out upgrades
centrally, and stay fully airgapped. Manage versions under **Monitoring →
Engines → Outpost versions**. *(Shipped.)*

## The service account {#service-account}

From agent **0.10.0** the generated installer runs the agent as the system
account `danbyte-outpost` (no login shell, no home) with no capabilities. It
needs none: ICMP uses unprivileged datagram sockets, the agent binds no port,
and nmap runs with `--unprivileged`.

| | Fresh install (0.10+) | Installed before 0.10 |
|---|---|---|
| Unit | `User=danbyte-outpost`, empty capability set, `NoNewPrivileges`, `ProtectSystem=strict` and the rest of the hardening | runs as root |
| `/opt/danbyte-outpost` | belongs to the account (self-update writes there) | root's |
| `/etc/danbyte-outpost/env` | root, `0600` - systemd reads it before it drops to the account | the same |
| nmap | offered when installed | refused |
| Badge | none | **root** on the Outposts list and the engine dialog |

A self-update swaps only the binary, so an older Outpost keeps its root unit
when it updates to 0.10 and keeps working. Move it once, on the Outpost host:

```bash
sudo /opt/danbyte-outpost/danbyte-outpost migrate-service-user --dry-run
sudo /opt/danbyte-outpost/danbyte-outpost migrate-service-user
```

or re-run the install one-liner (without `--token` it keeps the token it has).
Both check first and change nothing when a check fails, create the account,
save the old unit as `/etc/danbyte-outpost/danbyte-outpost.service.root-backup`,
restart the service and watch it; if it does not stay up as the account, the
old unit and ownership come back. A second run does nothing. The command
refuses to run from a file anyone but root could change, and keeps the
unit's other lines; the installer writes the whole unit.

After the move the binary's directory belongs to the account, so do not run
that binary with sudo again; re-run the installer instead. The agent itself
never changes its unit or asks for privilege.

ICMP needs `net.ipv4.ping_group_range` to cover the account's group. systemd
sets `0 2147483647` on most distributions; when it does not, the installer
and the agent say so and ICMP checks report unknown until it is widened.

An SSH-transport Outpost runs `danbyte-outpost once` as the engine's SSH user:
use an ordinary account, nothing in it needs root.

## Installing an Outpost - step by step

1. **Upload a build** (once): Monitoring → Engines → *Outpost
   versions* → upload a wheel/sdist, or add a git repo + ref. Mark one default.
2. **Add the Outpost** and pick its transport (HTTPS-pull or SSH).
3. **Enroll** it (you [prove it's you](../access/prove-its-you.md) when Danbyte keeps
   logins, since an Outpost is handed those of what it checks. If it keeps none yet,
   Danbyte says so when the first one is saved) → copy the one-liner (the token is shown **once**).
4. On a host *at the site*, run the one-liner as root. It installs the agent,
   starts it as the `danbyte-outpost` account and waits until it stays up; the
   agent dials out and begins pulling work.
5. **Assign** it to a device, site or location (on their forms) → everything in that
   scope is now monitored by the Outpost. Watch it go healthy on the engine's
   detail dialog.

   *SSH transport:* skip steps 3–4's one-liner - instead set the host/user/key on
   the engine's detail dialog; Danbyte installs & drives it over SSH.

## Installing

The Outpost's only hard dependency is the Danbyte instance it talks to - so the
**Danbyte instance serves the installer and the binary**, and airgapped hosts
never need GitHub or PyPI. Three ways to get it on a host:

1. **Danbyte-served (default).** The enroll dialog gives a copy-paste one-liner
   pointed at *this* instance:

   ```bash
   danbyte-outpost run --url=https://danbyte.example.com --token=<TOKEN>
   ```

   The install script + binary are fetched from `https://<danbyte>/outpost/…`, so
   443-only hosts install fine.
2. **Danbyte-pushed over SSH (airgapped).** For an SSH-transport engine, Danbyte
   pushes the binary and installs it over the allowed `Danbyte → host:22` channel
   - nothing to run at the site.
3. **Offline tarball.** A downloadable archive for a fully-isolated host (carry it
   in), or for building from the public repo.

## Installing an Outpost

1. **Monitoring → Engines → Add Outpost**, give it a name.
2. It's **enrolled** automatically - copy the one-time `OUTPOST_URL` +
   `OUTPOST_TOKEN` (shown once; **Rotate** issues a new token and revokes the
   old one).
3. Install the agent on a host at the site (from the **danbyte-outpost** repo, or
   the package-store one-liner above) with those two values. It connects
   outbound, appears **healthy** on the engines page, and starts running its
   assigned checks.

The token only **identifies** the Outpost - it doesn't encode the worklist. What
to monitor is the sites/locations you assign to it, resolved live, so adding a
device is picked up on the next poll with no re-enrollment.

> **One tenant per engine.** An Outpost only ever sees its own tenant's targets
> and credentials. A colo serving two tenants runs two Outposts.

An Outpost of a **deactivated tenant** is refused: its token gets `401` on every
`/api/outpost/` endpoint and on the build download, and Danbyte stops driving
the tenant's SSH Outposts. Reactivating the tenant lets the same token back in.

## Status

- **Phase 0 (shipped)** - the control plane: engines, the built-in local engine,
  site/location/tenant assignment, the settings UI.
- **Phase 1 (shipped, HTTPS pull)** - the agent protocol: `/api/outpost/{hello,
  work,results}` (Bearer-token auth), the `dispatch()` split (local → RQ, remote
  left for the Outpost to pull, claimed so nothing double-runs), and results
  ingested through the *same* path as the core (`worker.ingest_results`).
- **Shared engine (shipped)** - the checkers are a standalone `danbyte_checks`
  package the core *and* the Outpost import, so **every kind (ICMP/TCP/UDP/HTTP/
  SNMP/SSH/Telnet) runs identically on both** - no drift. Verified end-to-end.
- **SSH transport (shipped)** - Danbyte drives airgapped Outposts over SSH
  (`danbyte-outpost once`, driven by `drive_outposts` on a timer); the SSH
  host/user/key are set on the engine.
- **Package store (shipped)** - admins upload an Outpost build (file or git ref)
  as a named version; Danbyte serves it and generates the version-pinned
  installer, so airgapped hosts pull only from Danbyte.
- **Agent auto-update (shipped)** - mark a version the **golden image** (the
  default release) and toggle **Auto-update** on an Outpost. On its heartbeat the
  core tells an auto-updating agent to move to the golden version if it differs;
  the (binary) agent downloads it, atomically swaps its own executable, and exits
  so systemd restarts on the new binary. Roll out an upgrade fleet-wide by making
  a new version golden.
- **Site/location SNMP credentials (shipped)** - `SnmpProfileBinding` now scopes
  to a site or location, so a site's Outpost polls its devices with site-scoped
  credentials (resolver: device → role → type → location → site → tenant default).
- **SNMP discovery over the Outpost (shipped)** - the agent pulls
  `GET /api/outpost/snmp-work` (its devices and VMs + scoped creds), runs the *same*
  `danbyte_checks.snmp_facts.fetch_snmp` the core runs, and posts back to
  `POST /api/outpost/snmp` → persisted through `persist_snmp_result`, the same
  path as a local poll. Runs on a slower cadence (default 900 s) than checks.
- **Find new addresses over the Outpost (shipped)** - the agent pulls
  `GET /api/outpost/sweep-work` (its site's due prefixes, and any where a user
  pressed *Discover now*),
  ICMP-sweeps each locally with the shared `danbyte_checks.sweep.sweep_cidr`, and
  posts live IPs to `POST /api/outpost/discovered` → `_create_for_alive`, the same
  path a local sweep uses (default 600 s). The core's `run_discovery` leaves
  remote-engine prefixes for their Outpost. So an Outpost now does **everything
  the core does** - checks, SNMP discovery, and subnet sweeps - for its scope.
  **Discover now** on a prefix served by an Outpost routes to *that* Outpost
  (the core can't reach the remote subnet): it flags the prefix + pokes the
  engine (`sweep_requested_at`), the agent sees `sweep_pending` on its next
  `/work` poll (~15 s) and sweeps immediately, and the button clears when
  its result is in. **Poll now** and **Refresh MACs**
  on a device follow the same route (#128): a device whose engine - its own
  binding, its location's (or a parent's), its site's, or the tenant default -
  is an Outpost queues there (`snmp_requested_at` → `snmp_pending`) and answers
  *Queued on Outpost …* - the agent runs its SNMP cycle on the next poll and
  the results land through the normal ingest. The Outpost's work list carries
  every device that resolves to it by those same levels, a device placed in a
  room of a bound site included, and every [SNMP-target
  VM](../features/snmp-discovery.md#virtual-machines) whose site, or cluster's
  site, resolves to it. A VM rides in the same `devices` list under
  `device_id`, with `"kind": "vm"` beside it (`"device"` on a device); an
  agent echoes the id back and may echo the kind, so agents that predate VM
  targets poll them unchanged. Central polling would report outpost-only
  networks as SNMP unavailable, so the scheduled polls (`dispatch_snmp_polls`)
  and the `poll_snmp` command skip an Outpost's devices and VMs. Only an
  Outpost runs SNMP for the core: a target bound to a driver engine such as
  Zabbix polls from the core.
- **SSH host-key pinning (shipped)** - pin `ssh_host_key` on the engine and
  Danbyte verifies the server on every SSH connection.
- **Single-binary packaging (shipped)** - the agent repo's release CI builds a
  single-file binary on a tag; upload it to the package store and Danbyte's
  installer drops it with no Python on the host.
- **Engine health / dead-Outpost detection (shipped)** - the dispatcher's
  every-minute sweep flags a remote engine with assigned checks that hasn't
  polled within ~3× its interval (min 3 min): a red **"engine unreachable - N
  checks stalled"** banner appears on the Monitoring pages, and the tenant's
  notification channels get an *engine unreachable* event (and a *recovered*
  event when it comes back). Engines with no assigned checks never alert.
  The window is configurable per tenant (#129): **Outpost offline after** under
  [**Settings → Monitoring → Checks → Schedule**](../reference/app-settings.md#monitoring-schedule), 0 = the automatic 3× rule.

    A **driver engine** - Zabbix - has no agent phoning home. It is *seen*
    each time it reaches the system it answers through, and the automatic
    window is 3× the shortest interval among **its checks**, not the poll
    interval, which is an Outpost's setting and meant nothing for it. A
    failed call is deliberately not a sighting, so a Zabbix that is actually
    down still raises the alarm.

    Checks behind an Outpost that is away keep the status of their last answer.
    They don't go down or stale, as those come from answers that failed. The time
    is written down and counts as [not measured](../features/monitoring.md#not-measured),
    from the last contact until the Outpost is back.
- **Attribution (shipped)** - results and status changes an Outpost phones in
  are stamped with that Outpost, so the Checks list, an address's history and
  the recent-changes list can say which agent saw a host go down. A row with
  no engine is the core's own workers - or predates the stamp, and reads the
  same way.


