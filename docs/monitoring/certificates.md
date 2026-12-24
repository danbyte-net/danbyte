# Certificate inventory

An expired TLS certificate is one of the most common self-inflicted outages, and
the hardest to see coming from a spreadsheet. Danbyte's certificate inventory
answers it by **observing what your endpoints actually serve**: it connects,
completes the handshake, reads the certificate chain the server presents, and
records it.

!!! danger "Danbyte never stores a private key"
    A certificate inventory holds **public data only**. Subject, issuer, SANs,
    serial, fingerprint, validity window, key size, signature algorithm - every
    one of those is broadcast to every client that opens a connection, so
    recording them adds no secret to your deployment.

    A private key is the one secret in this domain, and Danbyte **never stores,
    requests, or accepts one**. Not behind a flag, not for convenience, not for
    renewal. When you [upload](#authoring-certificates) a certificate, only the
    **public** PEM is stored - and the upload path rejects a PEM carrying any
    `PRIVATE KEY` block with a clear `400` *before* it parses anything, while the
    model itself still refuses to save anything key-shaped in any field, whatever
    wrote it. If someone offers you a workflow that needs Danbyte to hold the
    key, that is a different product.

## What Danbyte records

Everything below comes out of the certificate the endpoint presented:

| Field | What it is |
|---|---|
| **SHA-256 fingerprint** | Hash of the certificate's DER bytes. This is the *identity* - see [Identity and renewal](#identity-and-renewal). |
| **Subject** / **Subject CN** | Who the certificate is for, full RFC 4514 name plus the common name. |
| **Issuer** / **Issuer CN** | Who signed it. |
| **Serial** | The certificate serial number, in hex. |
| **SANs (DNS)** and **SANs (IP)** | The subject alternative names - the names the certificate is actually valid for. |
| **Not before** / **Not after** | The validity window. *Not after* is the expiry date everything else hangs off. |
| **Public key algorithm** and **size** | RSA / ECDSA / Ed25519 / Ed448 / DSA, and the key size in bits. Spots a downgrade to a weak key. |
| **Signature algorithm** | For example `sha256WithRSAEncryption`. Spots a SHA-1 signature that shouldn't still be around. |
| **Self-signed** | Whether the certificate signed itself. |
| **Last seen** | The most recent time this certificate was observed **anywhere** - "is it still in service?". The row's creation time is the first sighting. |

Nothing else is stored. There is no field for a key, a passphrase, or a
credential, because a certificate check needs none.

Everything above is **intrinsic** - a property of the certificate's exact bytes,
which is why it can be written once and never rewritten. Facts that depend on
*where* the certificate was seen live on the [binding](#bindings-what-breaks-when-this-expires)
instead.

## Reading a certificate you don't trust

An expired or self-signed certificate is exactly what an inventory most needs to
record - so the read must not give up when verification fails. But "just turn
verification off" would be worse: an unverified reading would then be
indistinguishable from a verified one.

So Danbyte does two clearly separated passes:

1. A **normal, fully verifying** handshake against the system trust store. If it
   succeeds, the reading is marked **verified**.
2. Only if verification fails, a **second, explicitly unverified** handshake
   whose only job is to read the chain. That reading is marked **unverified**
   and carries the verifier's own reason (for example *self-signed certificate*
   or *certificate has expired*).

The permissive connection is a single-use, local one. No global setting is
weakened, and "unverified" is always recorded as a fact rather than assumed.

!!! note "Trust is reported, not enforced"
    Danbyte tells you a certificate is self-signed, untrusted, or expired. It
    does not become a trust store, and it never decides what your systems should
    accept.

### Internal PKI on private addresses

Certificates from an internal CA live on RFC1918 addresses, which the outbound
guard rightly refuses for user-supplied targets. As with
[BMC (Redfish) endpoints](../features/monitoring.md), reaching them requires an
**explicit, scoped allowance on an operator-configured endpoint** - never a
weakened default, and never something a user-defined check can turn on for
itself. Loopback, link-local (cloud metadata), multicast and the unspecified
address stay refused in every case.

If your internal root CA isn't in the server's system trust store, its
certificates read as **unverified** with the reason recorded. That is an honest
observation, not an error.

## The `tls_cert` check

The collector is also a monitoring check kind, so it schedules, retries, and
records history like every other check.

| Field | Value |
|---|---|
| Kind | TLS certificate |
| Port | `443` by default |
| Server name | Optional SNI / hostname to request. Defaults to the target address. |

It reports:

| Status | When |
|---|---|
| **up** | The chain verified and the certificate is inside its validity window. |
| **degraded** | The endpoint answered, but the certificate is untrusted, self-signed, expired, or not yet valid - reachable, impaired. |
| **down** | No usable TLS at all: connection refused, timed out, or the handshake failed outright. |
| **unknown** | A configuration or policy problem, such as a refused target address. Misconfiguration never masquerades as an outage. |

A certificate changes rarely, so a **daily** interval is usually right; there's
nothing to gain from polling it every five minutes.

!!! warning "A failed read is *unknown*, never *valid*"
    If the chain can't be read, the reading is `unknown` and carries no
    certificate at all - and **nothing is written to the inventory**. An
    unreachable endpoint can't create a certificate record, can't refresh one,
    and can never make an old record look freshly healthy.

The check needs **no community or keys**. Any credential fields on the check template
are ignored by this kind.

## Identity and renewal

A certificate's identity is its **SHA-256 fingerprint**, which is a hash of its
exact bytes.

- **The same certificate served by ten endpoints is one record, not ten.**
  Wildcard and multi-SAN certificates are usually shared across many services;
  the inventory shows one row for the certificate itself.
- **Uniqueness is per tenant.** Two tenants that both observe the same public
  certificate each own their own record. Certificate data never crosses a
  tenant boundary.
- **A renewal creates a new record.** A renewed certificate has a new validity
  window (and normally a new serial and key), so different bytes, so a different
  fingerprint. Danbyte adds the new record; **the old one is never overwritten
  or deleted**. That is what lets you answer "what were we serving last March?"
  after the fact.

Re-observing a certificate that's already on file only refreshes when it was
last seen. The certificate's own facts are properties of those exact bytes, so
they are never rewritten.

## Bindings - what breaks when this expires

A certificate on its own is a floating fact. You can see it expires on Tuesday;
you cannot see *what stops working on Tuesday*. A **binding** is the row that
closes that gap: it records that a specific endpoint served a specific
certificate.

**An endpoint is an IP address, a port, and the server name (SNI) requested.**
That is exactly what the check dialled, so every observation produces one. It is
deliberately not a [Service](../architecture/service-monitoring.md) record - anchoring on
Services would have silently skipped every endpoint nobody happened to author a
Service for, and an inventory with invisible gaps is worse than no inventory.

So a wildcard certificate on twelve hosts is **one certificate row and twelve
bindings** - which is the whole reason the fingerprint, not the hostname, is the
certificate's identity.

Each binding records:

| Field | What it is |
|---|---|
| **Endpoint** | The IP, port and requested server name. One `IP:port` can legitimately serve a different certificate per name, so the name is part of the endpoint's identity. |
| **Chain depth** | Position in the chain *this endpoint* presented - `0` is the end-entity (leaf), `1` its issuer, and so on. Every certificate the server sent is recorded, not just the leaf, so a **missing intermediate is visible**. |
| **Chain verified** | Whether the chain *this endpoint* presented validated against the trust store. Recorded, never enforced. |
| **First seen** / **Last seen** | When this endpoint was first and most recently observed serving this certificate. |

!!! note "Chain facts belong to the endpoint, not the certificate"
    A server that stops sending its intermediate changes what you observe
    without changing a single byte of any certificate. The same intermediate is
    depth `1` where the chain is complete and absent where it isn't, and a
    certificate can verify from one host and fail from another. Recorded on the
    certificate, those would have been whichever endpoint happened to be read
    last - so they live on the binding, where they are true.

### Bindings are history, and history is never deleted

When an endpoint stops serving a certificate, its binding is **not removed**.
The `last_seen` timestamp simply goes stale. That is the record of what an
endpoint *used* to serve, and deleting it would throw away the answer to "what
were we running when that outage happened?" - which is half the reason to keep
an inventory at all.

A binding is **stale** once it hasn't been observed for
`cert_binding_stale_days` (default **7**).

## Expiry alerting

Expiry alerts use the ordinary [alerting engine](../features/monitoring.md) -
the same `Alert` rows routed to the same [notification
channels](../features/monitoring.md) (email, Slack, Teams, Discord, PagerDuty,
webhook). A certificate alert names the **certificate** rather than reading
`tls_cert is down`: the message and webhook/PagerDuty payload carry the subject
CN, a short fingerprint, the expiry date and days remaining, so an on-call
message is actionable on its own. They inherit acknowledgement, silences and
maintenance
windows, renotify, escalation, grouping, and every notification channel you have
configured. There is no separate certificate-notification path to set up.

| State | Severity | When |
|---|---|---|
| **Expiring (warning)** | warning | 30 days before the end. |
| **Expiring (critical)** | critical | 7 days before the end. |
| **Expired** | critical | Past `not_after`. Its own state, not merely "very urgent" - anything validating this certificate is *already* failing, so it is recorded with the `down` check status while an approaching expiry is `degraded`. |
| **Can't be read** | warning | Only for a [watched endpoint](#watched-endpoints): 7 days without a certificate, or three times its interval if that is longer. |

Change the days under **Settings → Monitoring → Alerts →
Certificates**. New days count from the next check of an endpoint, and for all from the
next morning.

Only **leaf** certificates raise alerts. An expiring intermediate or root in a
presented chain is the CA's renewal to do and would double every alert.

### The alert is about the endpoint, not the certificate

This is the part that matters, and the part that is easy to get wrong.

A renewal produces a **new certificate row** - new bytes, new fingerprint, new
record. If an expiry alert were attached to the certificate, then renewing would
leave the old alert firing forever on a record nobody serves, with nothing that
could ever resolve it. One renewal cycle later the alert list is noise and gets
muted.

So the alert is keyed on the **endpoint**, which is exactly what a renewal does
*not* change. Evaluating asks "what is this endpoint serving **now**?" - after a
renewal that is the new certificate, which is healthy, which **resolves the same
alert row** that was firing for the old one. One endpoint, one alert, across any
number of renewals.

### Watched endpoints {#watched-endpoints}

A **watched endpoint** is a host name and a port, without an address in Danbyte. It
alerts like any other certificate, also the one that **Watch <host> for expiry** makes
for Danbyte's own website:

- The alert is on the endpoint, such as `shop.example.com:443`, and resolves when a new
  certificate is read there.
- When a check on an address reads the same certificate at the same port and name, only
  that check alerts.
- A failed read keeps the last certificate, so an expiry is not missed. After the days
  above without one, the endpoint has an alert that it can't be read.
- You see it when you may view *watched endpoints*. It has no site.
- A silence or a channel for one address, device, tag or prefix does not cover it. A
  silence for the check kind *TLS certificate*, or for everything, does. In a webhook
  `ip` is null and `target` names it.

What opens in one pass goes out as one message, for example right after an upgrade.

### Declared certificates alert too, even if never observed

The endpoint path above only sees certificates a scan actually observed on the
wire. A certificate you **uploaded** and **assigned** to a device, VM or IP is
*intent* - Danbyte knows it exists and is expiring - so it warns on expiry as
well, without ever having to be scanned. This is the difference between "email me
before my cert expires" working for everything you told Danbyte about versus only
for what it happened to catch on the wire.

- The source-of-truth pass keys the alert on the **assignment** (namespaced apart
  from the endpoint keys, so the two can never collide) and hangs it on the
  assigned object's IP - a device or VM contributes its **primary IP** (or any
  assigned IP if it has no primary); an IP assignment is its own IP. An uploaded
  certificate with no way to resolve an IP stays list- and dashboard-only rather
  than raising an alert with nowhere to point.
- Only certificates that nothing sees **now** take this path. While an address or a
  watched endpoint serves it, the alert is there, so a certificate never alerts
  twice. When it was not seen for the days above, this path takes over again.
- It resolves the same way: renew (the assignment now points at a healthy cert),
  unassign, or observe it, and the alert clears. It runs both reactively (on
  assign/unassign) and in the same nightly sweep as the endpoint path.

### What does *not* alert

- **Stale bindings.** A certificate nobody serves any more raises nothing, and
  an alert that was firing for it resolves. An endpoint that has gone
  unreachable already raises its *own* check alert, which is the honest place
  for "we cannot reach this"; a certificate inventory that also pages about
  decommissioned endpoints becomes noise and gets ignored.
- **Anything, while *Alert before a certificate expires* is off** - and switching it off
  resolves the alerts it was maintaining, rather than leaving strays nothing can
  clear.

!!! warning "Set the warning window below your renewal lead time"
    If your certificates are valid for 14 days and the warning window is 30, a
    freshly renewed certificate is *immediately* inside the window and the alert
    never clears. Short-lived (ACME-style) certificates want a correspondingly
    short warning window.

### When alerts are evaluated

Two paths, both needed:

- **On every observation.** A `tls_cert` check that lands re-evaluates the
  endpoint it just read, so a renewal resolves its alert in the same pass rather
  than waiting for the night.
- **Daily, on a schedule** (the scheduler's `certificate-expiry` job →
  `manage.py certificate_expiry`). A certificate crosses the 30-day line whether
  or not anything scanned it that day, so time passing has to be enough on its
  own. The same sweep covers watched endpoints and declared (uploaded, assigned) certificates, so an
  uploaded cert that nothing serves still warns on time. It appears in
  **Jobs → Scheduled tasks** like every other timer.

### The monitoring overview at a glance

The **Monitoring → Status** Overview carries a **Certificates & keys** card:
one row per bucket - expired, expiring within the critical window, expiring
within the warning window, healthy, self-signed, SSH host-key drift, and the
tenant's firing-alert total - with its count, coloured only when there is
something in it. The labels track the tenant's own thresholds (the (i) beside
the title gives them). Each row opens the matching list, and the whole card hides on a deployment with no certificates
and no key drift. The counts come from a single tenant-scoped read,
`GET /api/monitoring/certificates/health/`, so the client never re-buckets the
inventory itself.

## The secret store (for issuance keys)

The certificate **inventory** never holds a private key, and never will. But
requesting a certificate (a CSR) and automated issuance (ACME) do need one, so
those features are gated behind an opt-in **secret store** an administrator
enables under **Settings → Security → Secret store**:

- **Disabled** (default) - no keys are stored anywhere, and the key-bearing
  features stay off (fail closed).
- **Local** - keys live in an encrypted table, at rest under
  `MONITORING_SECRET_KEY`, exactly like every other stored credential. Works out
  of the box and airgap-friendly. The card shows how many keys are configured
  (more than one while a
  [rotation](../reference/settings.md#rotating-the-monitoring-key) is under
  way), never the keys.
- **Vault / OpenBao** - keys live in an external HashiCorp Vault / OpenBao and
  Danbyte holds only a reference. Configure the address, KV v2 mount (default
  `danbyte`), TLS verification, and a token in the same settings card; the token
  is stored encrypted and never returned. The Vault address is admin-configured
  and deployment-tier, so it may be an internal/loopback Vault - Danbyte reaches
  it directly (TLS-verified, redirects off), not through the tenant SSRF guard.
  A plain `http://` address is accepted for a Vault on a trusted network; the
  card then warns that the token and the secrets cross the network unencrypted.
  A provider selected but not fully configured counts as disabled (fail closed).

    Danbyte files each tenant's secrets under `<mount>/data/<tenant id>/<ref>`.
    Every tenant shares the one token, so Vault policy cannot keep tenants
    apart; Danbyte does: a ref is refused before it reaches the URL if it could
    leave the tenant's folder (`..`, a leading `/`, empty or encoded segments),
    and an external [device credential](../features/device-access.md#device-credentials)
    may point anywhere **except** a tenant folder on that mount, in any KV v2
    form. Put hand-authored secrets on another mount, or under a non-tenant
    folder of the same one (`danbyte/data/team/ssh`).
- **Azure Key Vault** - keys live in a Key Vault and Danbyte holds only a
  reference. Configure the vault URL, the directory (tenant) and application
  (client) IDs of an app registration, and its client secret; the secret is
  stored encrypted and never returned. Danbyte signs in with the
  client-credentials flow and derives the token audience from the vault's own
  host, so Azure Government and Azure Stack work by URL alone - only the
  **sign-in endpoint** needs setting on a sovereign cloud (blank is
  `login.microsoftonline.com`). No Azure SDK is installed: it is three REST
  calls and a token. Each process keeps the token until five minutes before
  it expires and reuses it for every read and write, so an operation is one
  vault request; changing any of these settings signs in again at once, and a
  token the vault refuses (401) is replaced once. The vault URL and the sign-in endpoint must both be
  `https://`: the client secret is posted to the one and the token and secret
  values go to the other. Saving refuses `http://`, and a value saved before
  that check leaves the store disabled rather than used.

    The app registration needs **Get**, **Set**, **Delete**, **Purge**,
    **Recover** and **List** on secrets - an access policy, or the *Key Vault
    Secrets Officer* role on an RBAC vault. Deleting drops the secret and then
    purges it, so a revoked request's key really is gone; on a vault with
    **purge protection** the purge is refused and the secret stays soft-deleted
    until its retention expires, which is the vault's policy, not an error.

    Key Vault refuses a write to the name of a soft-deleted secret. When a
    value is set again under such a name - a PSK cleared and later set on an
    IPsec profile, wireless LAN or FHRP group - Danbyte recovers the deleted
    secret and writes the new value as its next version, waiting a few
    seconds for the recovery (or a purge still in progress) to finish. The
    old value stays in that secret's version history until the secret is
    deleted again.

    Danbyte names its own secrets `danbyte-<tenant>-<ref>-<digest>`, because Key
    Vault names allow only letters, digits and hyphens. A device credential that
    points at a secret **you** authored uses that secret's name verbatim; if its
    value is not JSON it is read back as `{"value": "…"}`.

- **Other stores** - providers are pluggable: a plugin registers one with
  `monitoring.secret_store.register_secret_store`, and it appears in the same
  card with the fields it declares. A store whose plugin is later removed
  counts as disabled (fail closed), never as local.

It is a **deployment-tier** choice on purpose - where the organisation's private
keys live is not a per-tenant decision. Nothing reads a stored secret over the
API or writes it to the change log. CSR and ACME build on this in later releases.

### What lives in the store

Despite the section title, the store holds every secret Danbyte files itself,
each under `<folder>/<record id>` in the tenant's namespace:

| Record | Folder |
|---|---|
| Device credential (managed) | `device-credentials/` |
| Shared credential (managed) | `shared-credentials/` |
| Wireless LAN PSK | `wireless-lans/` |
| IPsec profile PSK | `ipsec-profiles/` |
| IPsec profile PPK | `ipsec-ppks/` |
| FHRP group auth key | `fhrp-groups/` |
| Routing keychain key | `routing-keychains/` |
| RPKI cache SSH key | `routing-rpki-caches/` |
| CSR private key | `csr/` |
| ACME account key | `issuer/<id>/account` |

Deleting a record deletes its secret - a single delete, a bulk delete, or a
cascade (a device takes its credentials with it, a tenant everything). On the
local store the row goes in the same transaction; on Vault, Key Vault or a
plugin store the delete runs once the transaction commits, so a delete that
fails or is rolled back (a bulk-delete dry run) keeps the secret. An
unreachable store leaves the secret behind and logs the ref, never the value.

### Switching stores

Every record is stamped with the store its secret was written to
(`secret_provider`, `psk_secret_provider`, `key_provider`, `account_provider`),
and a secret is read from that store for as long as it stays configured, with
the active store as the fallback. Switching the provider therefore moves
nothing and breaks nothing: new and rewritten secrets go to the new store
(a rewrite also removes the copy left in the old one), and existing ones keep
being read from the old store. Only a store whose settings are cleared becomes
unreadable, with an error naming it. **Disabled** still turns everything off.
Records written before 0.20 that carry no stamp (CSR and ACME keys) are looked
for in the active store first, then in every other configured one.

The card shows how many secrets each store holds and asks before a switch
that leaves some behind. To retire the old store, move them:

```bash
.venv/bin/python manage.py migrate_secret_store --from local --to azure          # dry run: counts
.venv/bin/python manage.py migrate_secret_store --from local --to azure --apply  # move
```

For each record stamped `--from` (or unstamped and present there) it reads
the secret, writes it to `--to`, reads it back to verify, re-stamps the
record, and only then deletes it from `--from`. A record whose copy does not
match is left as it was and the command exits non-zero. It can be stopped and
run again: moved records are skipped, and an old copy a previous run could not
delete is removed once the new one is confirmed. `--tenant` limits it to one
tenant. External credentials point at your own paths and are left alone.
Values are never printed; each applied run writes one change-log entry per
tenant with the counts. Both stores must be configured while it runs - switch
the provider before or after, either works.

### Removing orphaned secrets

Before 0.20 a deleted device or shared credential left its secret in the store,
and an unreachable store can still leave one behind. `cleanup_secret_store`
finds every secret under one of the folders above whose record no longer
exists in the same tenant:

```bash
.venv/bin/python manage.py cleanup_secret_store                    # list only
.venv/bin/python manage.py cleanup_secret_store --delete           # remove local ones
.venv/bin/python manage.py cleanup_secret_store --delete --remote  # and external ones
```

`--tenant <slug or id>` limits it to one tenant; without it a deleted tenant's
leftovers are found too. `--store <kind>` limits it to one store; by default
every configured store is checked. Output names the store, tenant and ref -
never a value. Removing from Vault, Key Vault or a plugin store needs
`--remote` as well, since it cannot be undone. Each removal writes one
change-log entry per tenant and store, with the refs. Listing needs **List**
on Key Vault secrets and `list` on the Vault mount's `metadata/` paths; a
plugin store that cannot list is skipped and named.

## Requesting a certificate (CSR)

Once a [secret store](#the-secret-store-for-issuance-keys) is enabled, Danbyte
can generate a **certificate signing request**. You give it a subject (common
name, optional organization/OU/country/state/locality) and subject-alternative
names, pick a key type (RSA 2048/3072/4096, ECDSA P-256/P-384, or Ed25519), and
Danbyte:

1. generates the key pair and CSR,
2. stores the **private key** in the secret store (never on the request row) and
   returns it to you **once** in the create response - save it then,
3. keeps the **public CSR** on the request for you to download and hand to a CA.

When the CA returns the signed certificate, **Import issued** attaches it: Danbyte
checks its public key matches the request (so a wrong paste can't attach), stores
it as an ordinary public [Certificate](#viewing-certificates), links it, and marks
the request **issued**. Deleting a request also deletes its stored private key.

`POST /api/monitoring/certificate-requests/` generates one;
`…/{id}/csr/`, `…/{id}/private-key/`, and `…/{id}/import-issued/` are the CSR
download, key re-fetch (change grant, for
[a person who proves it's them](../access/prove-its-you.md) or an API token that
may read stored secrets), and import actions. Without a secret store
the create call is a clean 400 - the feature is fail-closed.

On **Governance → Certificate requests**, tick rows - with the `change` or
`delete` grant on certificate requests - for the bulk bar:

- **Export** downloads the selected requests as CSV, Excel or JSON: the
  subject, SANs, key type, status and the public CSR. The key's location in
  the secret store is never a column, and the key itself never leaves it.
- **Edit** sets the **Notes** on every selected request - the one field a
  request edits.
- **Delete** shows a preview first, then removes each request as its own
  delete does, its stored private key included.

## Issuers (ACME) - automated issuance

An **Issuer** is a connector to an external certificate authority - any ACME
directory, public (Let's Encrypt / ZeroSSL) or internal (step-ca). Configure the
directory URL, an optional contact e-mail, for a private CA its root
certificate (see [Private CAs and trust](#private-cas-and-trust)), and - where
the CA requires it - External Account Binding (a key id plus an HMAC, stored
encrypted). The ACME
account key is generated on first use and kept in the [secret
store](#the-secret-store-for-issuance-keys); it never lands in the database.
`GET/POST /api/monitoring/issuers/` manages them.

The **Certificate authorities** list filters on account, DNS-01 publisher and
enabled. Tick rows - with the `change` or `delete` grant on issuers - for the
bulk bar: **Export** (the settings, never the EAB HMAC, the TSIG secret or the
account key), **Edit** (**Enabled**, **Contact e-mail** and **Verify TLS**
on every selected issuer; the directory, DNS-01 setup and secrets stay per
issuer) and **Delete**, whose preview counts the ACME orders that go with the
issuers.

An **ACME order** fulfils a [certificate request](#requesting-a-certificate-csr)
against an issuer: it carries the DNS-01 / HTTP-01 challenge data to satisfy and
tracks the order to completion, then imports the signed certificate. The order
API (`/api/monitoring/acme-orders/`) is read-only - orders are created and driven
by the ACME engine.

### The issuance flow

The engine (`monitoring/acme_engine.py`, built on the RFC 8555 `acme` library)
drives three steps:

1. **Register the account** - `POST /api/monitoring/issuers/{id}/register-account/`
   generates an ECDSA account key, registers it with the CA (sending the EAB when
   configured), and stores the key in the secret store at `account_ref`. The
   account URI is saved on the issuer; the key never touches the database. It is
   fail-closed without a secret store, and idempotent - re-registering the same
   key returns the existing account.
2. **Open an order** -
   `POST /api/monitoring/certificate-requests/{id}/acme-order/` with
   `{"issuer": "<id>", "challenge_type": "dns-01"|"http-01"}` calls the CA's
   newOrder for the request's CSR and returns the order with the exact records to
   publish: for **DNS-01** the `_acme-challenge.<domain>` TXT name and value, for
   **HTTP-01** the `/.well-known/acme-challenge/<token>` path and content. The
   issuer is looked up scoped to the active tenant - a cross-tenant issuer id is
   rejected.
3. **Finalize** -
   `POST /api/monitoring/certificate-requests/{id}/acme-finalize/` with
   `{"order": "<id>"}` answers the challenges, polls to `valid`, downloads the
   chain, and imports it exactly like [Import issued](#requesting-a-certificate-csr)
   (public-key match, links the [Certificate](#viewing-certificates), marks the
   request **issued**). Because it polls the CA it runs on the worker queue and
   returns `202`; the order moves `processing → valid` (or `invalid` with the
   error recorded on the row).

When an order fails, its error says why, one line per name, from what the
CA reported on that name's challenge:

```text
The CA could not validate 2 names:
db.example.net: http-01 - unauthorized - Invalid response from http://db.example.net/.well-known/acme-challenge/…: 404
www.example.net: http-01 - dns - no valid A records found for www.example.net
```

A poll that runs out of time (90 seconds) says what was still pending
(`Still pending: db.example.net.`) and is left `errored`, so finalizing
again retries; an order the CA refused to issue carries the CA's reason.
Each line is the CA's problem type and detail with control characters
removed and its length capped - it is untrusted remote text and is shown as
plain text, on the request's order panel and on the site-certificate card.

### Private CAs and trust

An internal CA such as step-ca serves its ACME directory on a TLS
certificate signed by its own root, which no public trust store contains.
With **Verify the CA's TLS certificate** on (the default - keep it on),
an issuer's calls trust:

1. the bundle in `REQUESTS_CA_BUNDLE` (or `CURL_CA_BUNDLE`) when the
   service environment sets one - an explicit choice wins;
2. otherwise **the server's own trust store** - what `update-ca-certificates`
   (Debian, Ubuntu) or `update-ca-trust` (RHEL, Fedora) maintain, found
   through OpenSSL's default paths and the usual distribution locations;
3. otherwise the public roots that ship with Python's `certifi`;

**plus** the issuer's **CA certificate**, when one is pasted.

So there are two ways to trust a private root: put it in the server's
store once (every issuer and every renewal sees it, no Danbyte setting
needed), or paste it on the issuer - for step-ca, the `root_ca.crt` it
printed at `step ca init` (`step ca root` prints it again). The issuer's
certificate is added to the server's trust, never a replacement for it:
pasting a root cannot silently drop the public ones, and an issuer later
pointed at a public CA keeps working. (Trusting only the pasted root would
also refuse a public certificate for the CA's name, but no public CA issues
one for an internal name, so pinning would buy nothing here.)

The **CA certificate** field takes PEM text - one certificate or a chain of
up to ten, 64 KB at most. On save each must be a CA certificate
(basicConstraints `CA:TRUE`, or an old v1 self-signed root) and in date; a
server's own certificate is refused (trusting it breaks at the CA's next
renewal), a pasted private key is refused with a field error and never
stored, and anything that is not a `CERTIFICATE` block is refused. What is
stored is the certificates alone, re-encoded; it is public, kept as plain
text and returned by the API (`ca_certificate`, with `ca_certificate_info`
listing each one's subject, expiry, days left and fingerprint). The issuer
form shows those under the field.

The same trust applies to every call for that issuer - registering, orders,
finalize, the background jobs, renewals and the site certificate. Because
`requests` takes a bundle *file*, the combined bundle is written to
`<tmp>/danbyte-acme-trust-<uid>/<sha256>.pem`: a `0700` directory owned by
the service user (a path that is not, or is a link, is never used), a `0600`
file written under a temporary name and renamed into place, named by its
content so workers never race, and removed after a day unused.

**Verify TLS off** skips verification entirely (the CA certificate is then
ignored). Prefer pasting the root: with verification off, anything that can
answer for the CA's address can issue your certificates.

### When the CA cannot be reached or trusted

Every call Danbyte makes to a CA - the directory, the account, the order,
the challenge answers, polling, finalize and the certificate download - turns
a failure into one plain sentence, never a server error. **Register
account** and **Order** answer it straight away; the background jobs
(finalize, automatic issue, renewal, the site certificate) store the same
sentence on the order, where the order's error shows it.

| What went wrong | Answer | Message names |
|---|---|---|
| The CA's TLS certificate is not trusted | `502`, `code: acme_tls_untrusted` | the host, OpenSSL's reason, and the fix: the issuer's CA certificate field or the server's store - or, when a CA certificate is set, that it does not cover this CA |
| The certificate is for a different name | `502`, `acme_tls_hostname` | the host in the directory URL |
| The certificate has expired or is not valid yet | `502`, `acme_tls_expired` | the host; renew it on the CA or check the clocks |
| Another TLS handshake failure | `502`, `acme_tls_handshake` | the host and the TLS reason |
| The name does not resolve | `502`, `acme_dns` | the host |
| Connection refused | `502`, `acme_refused` | host and port |
| No answer within 30 seconds | `502`, `acme_timeout` | the host and which request |
| The CA answered with an ACME error | `502`, `acme_ca_refused` | the CA's problem type and detail |
| The CA answered HTTP 5xx, or something that is not ACME | `502`, `acme_ca_error` / `acme_not_acme` | the host and the HTTP status |
| The directory URL is not an ACME directory | `400`, field error on `directory_url` | the URL and what it answered |
| The stored CA certificate is no longer usable (expired) | `400`, field error on `ca_certificate` | which certificate and why |

A `502` body is `{"detail": "...", "code": "..."}`: the CA's side failed,
and the detail says what to change. A `400` names the issuer field to fix.
Text from the CA (problem details) has control characters removed and is
capped in length; it is shown as plain text.

The directory URL is reached directly, not through the
[outbound-request guard](../reference/settings.md#outbound-requests-ssrf-guard):
an internal CA on a private address is the point of an issuer, and only a
user with the `add` or `change` grant on issuers can set the URL - the
same rule as the Vault secret store and Redfish.

### Publishing the challenge

The order surfaces exactly what to publish, so an operator can satisfy DNS-01 or
HTTP-01 by hand (add the TXT record / serve the token) and then finalize.

Danbyte can also **auto-publish DNS-01** so an order self-validates end to end.
The publisher is pluggable (a `ChallengePublisher`); the first built-in is
**RFC2136 dynamic DNS with a TSIG key** - the one dynamic-update standard that
spans BIND, Samba AD, PowerDNS, Knot, and more, so it fits the widest range of
deployments. Configure it on the issuer:

- `dns_provider: "rfc2136"`,
- `dns_settings`: `server`, `port` (53), `zone`, `key_name`, `key_algorithm`
  (`hmac-sha256`), and `ttl`,
- `tsig_secret`: the TSIG key - write-only, stored encrypted like the EAB HMAC.

With that set, `POST /api/monitoring/certificate-requests/{id}/acme-issue/` with
`{"issuer": "<id>"}` runs the whole flow on the worker: open the order, write the
`_acme-challenge` TXT record, wait for it to be visible on the authoritative
server, answer, finalize, import, and clean the record up. The DNS server is
admin-configured, so it is reached directly (like the ACME directory / Vault),
not via the tenant SSRF guard.

**Supported DNS backends.** Two auto-publishers ship, both behind the same
pluggable interface:

- **`rfc2136`** - RFC2136 dynamic update with a static TSIG key. Works with
  **BIND, Samba AD DNS, PowerDNS, Knot**, and anything else that accepts signed
  dynamic updates. Config: `dns_settings.key_name` / `key_algorithm` +
  `tsig_secret`.
- **`gss-tsig`** - **Windows AD DNS**, which accepts secure updates only over
  GSS-TSIG (Kerberos). Config: `dns_settings.client_principal` (the DNS
  service account, e.g. `svc-dns@DANBYTE.LAN`), `keytab` (path on the Danbyte
  host), and optional `spn` (default `DNS@<server>`). Needs the `gssapi` package
  and a Kerberos realm config on the Danbyte host. *(The negotiation is written
  to dnspython's GSS API but should be validated against your DC with a real
  keytab before relying on it.)*

Where neither fits, the manual flow always works: the order shows the record,
you publish it, then finalize. On Windows AD you can also delegate a small
`_acme-challenge` zone to an RFC2136 server instead of using GSS-TSIG.

The `acme` client and `dnspython` are runtime dependencies (`acme>=4`,
`josepy>=2`, `dnspython>=2`), included in the offline bundle for airgapped
installs.

### Renewal

`danbyte-acme-renew.timer` runs `manage.py acme_renew` every four hours. A
certificate is re-issued once it is **two-thirds through its own lifetime**, so
the same rule covers step-ca's 24-hour certs (renewed in their last ~8 hours) and
a 90-day public cert (renewed in its last 30 days). Renewal reuses the request's
existing CSR and opens a fresh order; the new certificate lands as a new
[Certificate](#viewing-certificates) row, exactly like a first issuance.

Only issuers with a DNS-01 **auto-publisher** renew unattended - a manual issuer
can't self-validate, so its certs are left for the operator (the
[expiry alerting](#expiry-alerting) already warns before they lapse). A renewal
that is already in flight is never stacked with another.

## The site's own certificate

The certificate Danbyte itself is served on is managed from **Settings →
Network → Site certificate** (superusers). The card shows what `:443`
presents right now - subject, names, expiry with a days-left pill, key,
fingerprint - and offers the ways to replace it:

- **Get from Let's Encrypt or ACME** - one click for a public certificate: Let's
  Encrypt is built in (the issuer is created on first use with the account
  email you give), or pick any issuer you added under [Issuers](#issuers-acme-automated-issuance).
  **HTTP-01** is answered by Danbyte itself at
  `/.well-known/acme-challenge/` - the site only has to be reachable from
  the CA on port 80 under its DNS name (the installer's nginx templates
  hand that path through; a hand-managed config needs the location, see
  *After upgrade*). **DNS-01** goes through the issuer's DNS publisher and
  works for a site the CA cannot reach. The order runs in the background;
  when the CA signs it the pair is installed, and from then on the normal
  [renewal](#renewal) beat re-orders it and every renewal is installed the
  same way. A secret store must be on: the site's private key lives there
  between renewals, like every request's.
  See [HTTP-01 and host names](#http-01-and-host-names) for what the
  names need.
- **Self-signed** - one click regenerates a pair for every name the site is
  reached as (what it serves now plus the public host), 825 days like the
  installer's; *Self-signed for other names* takes a list. *Renew
  self-signed automatically* (on by default) regenerates it on the daily
  expiry sweep once it has under thirty days left.
- **Upload certificate** - paste or pick the certificate, key and chain; the
  pair is checked (key matches, in date, chain appended for nginx) before
  anything is written.
- **Watch <host> for expiry** adds the site to the watched endpoints of the
  active tenant, so the existing [expiry alerting](#expiry-alerting) covers
  it too.

The app never touches nginx and never holds root. It writes the pair into
`deploy/nginx/certs/` - a folder it owns - then a stamp file. The root
`danbyte-tls.path` unit the installer sets up (on an upgraded host, once:
`sudo ./install.sh --host-only` from the release's bundle) notices the stamp
and runs a root-owned copy of `scripts/danbyte-tls-apply.sh` in
`/usr/local/libexec/danbyte/`, never the one in the app directory, which
the service account owns. It verifies the pair (key matches, in date),
keeps the live pair aside, installs onto the paths Danbyte's own site names
in the live nginx config with their existing owner and mode, runs
`nginx -t` and reloads - or puts the old pair back if nginx refuses. The
paths come from `/etc/nginx/sites-available/danbyte.conf` as nginx loads it
and from no other site on the same nginx; when nginx does not load that
file, or its pair is a certificate tool's links (certbot's `live/`), nothing
is written and the card says why - renew such a pair with that tool. The
outcome lands in `/var/lib/danbyte-tls/applied.json` and the card shows it:
*waiting for the server*, *applied*, or the failure. Without
the unit the card says so; `danbyte tls install deploy/nginx/certs/` from
the [host console](../reference/danbyte-admin.md#tls) does the same by hand.

Private keys pass through the app in memory and into that one 0600 file;
they are never stored on a row (the inventory refuses key material, above)
and never returned by the API. From a shell, `manage.py site_certificate
status|self-signed|upload|acme` drives the same flow.

### HTTP-01 and host names

The CA validates HTTP-01 by fetching
`http://<name>/.well-known/acme-challenge/<token>` with the certificate's
name as the `Host` header. Danbyte answers that path for **any** host name:
a small middleware, first in the stack, serves it before Django checks the
host against `ALLOWED_HOSTS`. So a name does **not** have to be in
`ALLOWED_HOSTS` for its certificate to be issued - before 0.20 it did, and
the CA got a `400` (the order then failed on that name).

The exemption is exactly that path and nothing else:

- `GET` or `HEAD` only (anything else is `405`);
- a token of 22 to 128 base64url characters (`A-Z a-z 0-9 - _`), the
  shape RFC 8555 gives tokens; any other shape is not exempt and gets the
  normal host check;
- the answer is the key authorization of a **pending** HTTP-01 challenge on
  an open order, as `text/plain`, `no-store` - no session, no CSRF, no
  login. An unknown, finished or malformed token is a `404`; nothing can be
  listed.

Every other path under a host that is not in `ALLOWED_HOSTS` is still
refused with `400`, exactly as before. Danbyte never adds names to
`ALLOWED_HOSTS` itself.

What a name still needs:

- **DNS** pointing at this server, and **port 80** reachable from the CA
  (for Let's Encrypt, from the internet). The installer's nginx site is the
  only site on port 80, so it receives every host name and hands the
  challenge path to Danbyte; a hand-managed nginx needs a
  `location /.well-known/acme-challenge/` that proxies to the app on the
  server block that receives those names (for a name it has no
  `server_name` for, that is the `default_server`).
- **`ALLOWED_HOSTS`**, only so people can *open* the site under that name
  once it has the certificate. The ACME dialog says when a name you typed
  is not in `ALLOWED_HOSTS`; it does not stop the order.

## Certificate authorities and chains

An issuer is more than a string. When a certificate is recorded - uploaded or
observed - Danbyte reads its **basicConstraints** (is it a CA?) and the RFC 5280
**key identifiers** (Subject Key Identifier and Authority Key Identifier). A
leaf's AKI equals its issuer's SKI, and that is how Danbyte links each
certificate to the **CA certificate that signed it** (`issuer_certificate`),
falling back to matching the issuer DN against a CA's subject DN when a cert
omits the identifiers. The links are tenant-scoped and resolve regardless of the
order certs arrive - upload a leaf first and it adopts its CA the moment the CA
is added.

This gives you a real chain, not a flat list:

- `GET /api/monitoring/certificates/{id}/chain/` walks
  leaf → intermediate → root, each hop carrying its own expiry so an expiring
  **intermediate** is as visible as an expiring leaf.
- `GET /api/monitoring/certificates/authorities/` lists the tenant's CA
  certificates with how many certs each has issued.
- The list filters `?is_ca=1|0` (CAs only / leaves only) and
  `?issued_by=<ca id>` (everything one CA signed).

Chain membership stays public-data-only, exactly like the rest of the inventory
- a CA certificate is still just an observed/uploaded row, never a key.

### Importing a bundle

**Upload certificate** stores a single leaf. **Import bundle** (beside it on the
Certificates list) takes a whole **PEM bundle** - leaf + intermediates + root, or
any batch of concatenated certificates - and stores **each block as its own
row**, so the chain links up immediately. It dedups every block by fingerprint
(re-importing is safe), reports how many were added versus already on file, and
skips any unreadable block rather than failing the whole import.
`POST /api/monitoring/certificates/import-bundle/` with `{"pem": "…"}` is the
API. A private-key block anywhere in the input refuses the whole bundle - the
inventory never stores a key.

## Viewing certificates

The inventory has its own UI under **Governance → Certificates** in the
sidebar.

### The list

`/certificates` is the whole inventory for the active tenant, one row per
certificate. It shows the **subject** (links to the detail page), the
**issuer**, the **expiry** (see below), the **origin** (Observed / Uploaded /
Both), the **key** (algorithm plus size, e.g. `RSA 2048`), the number of
**endpoints** serving it (`binding_count` - the blast radius), how many objects
it is **assigned** to (`assignment_count`), whether it is **self-signed**, and
when it was **last seen**.

An **Upload certificate** button in the header opens the [upload
dialog](#authoring-certificates) (shown only to users with the `add` grant on
certificates).

The search box matches subject, issuer, name, or a fingerprint prefix
(server-side, the same `search=` the API takes). The filter rail on the left
refines by:

- **Expiry** - expired, critical (≤7 days), warning (≤30 days), or healthy.
- **Origin** - observed, uploaded, or both.
- **Assigned** - assigned to an object, or unassigned.
- **Trust** - self-signed vs CA-issued.
- **Key algorithm** - RSA, ECDSA, Ed25519, …

The list arrives ordered soonest-to-expire first, so the top of the page is
always what needs attention. The **Expiry** column sorts by urgency (remaining
days ascending, expired first) rather than alphabetically.

Tick rows - with the `change` or `delete` grant on certificates - to reveal the
bulk bar:

- **Export** downloads the selected certificates as CSV, Excel or JSON. A
  certificate holds public data only, so there is no key to leave out.
- **Edit** sets the **Notes** on every selected certificate. The name stays per
  certificate and the facts stay read-only; notes holding private key material
  are refused, as on a single edit.
- **Delete** first shows what would happen - the bindings that go with the
  certificates - then deletes them, each with a change-log entry. An observed
  certificate comes back on its next poll, as after a single delete.

### The expiry column and its colours

Expiry is the headline, so it reads at a glance. Each row shows a coloured tag
with the remaining life, and the colour is derived from the server's
`is_expired` / `days_until_expiry` - never a date compared in the browser, so a
row that hasn't been re-observed can't paint itself healthy. The tiers reuse the
application's existing severity vocabulary (the same tones alerts use); they are
**not** a new palette:

| Tier | When | Treatment |
|---|---|---|
| **Expired** | past `not_after` | the `destructive` / down tone (red) |
| **Critical** | within `cert_expiry_critical_days` (7) | the `warning` tone (amber) |
| **Warning** | within `cert_expiry_warning_days` (30) | the `info` caution tone |
| **Healthy** | further out | quiet muted text, no tag |

The thresholds match the [expiry-alerting](#expiry-alerting) defaults, so the
colour a row shows agrees with when an alert would actually fire.

### The detail page

`/certificates/{id}` opens the certificate with five tabs. The hero carries the
**origin** badge (Observed / Uploaded / Both) beside the expiry tag, and - for
users with the grant - an **Edit** button (the only writable fields, `name` and
`notes`) and **Delete**.

- **Overview** - the certificate's facts in grouped cards: *Identity* (subject,
  issuer, serial, SHA-256 fingerprint, SANs), *Validity* (not-before, not-after,
  the expiry tag, last seen), *Key* (algorithm, size, signature algorithm,
  self-signed), the *Record* card (origin, name, notes, timestamps), and
  *Usage* (how many endpoints serve it and what it is assigned to). For an
  **uploaded** certificate the stored public **PEM** is shown below the cards in
  a scrolling block with **copy** and **download** actions.
- **Bindings** - the endpoints that served this certificate: endpoint, IP, port,
  SNI, chain depth (`leaf` at depth 0), chain verified, and first / last seen.
  This is the tab that answers *what breaks when this expires*. A binding whose
  chain did **not** verify is shown as an *Unverified* tag rather than hidden -
  a self-signed or incomplete chain from that endpoint is a fact worth seeing.
- **Assignments** - the objects declared to present this certificate (the
  source-of-truth intent), each linking to its detail page, with an **Assign
  to…** control (pick an object type - device / VM / IP - then the object) and a
  per-row **Unassign**. Empty until you assign it somewhere.
- **Journal** and **Change log** - the shared operator notes and automatic change record, last.

### Dashboard widget

The dashboard carries an **Expiring certificates** widget listing everything
expired or expiring within 30 days, most urgent first, each row linking to its
detail page. With nothing expiring it shows a clean "No certificates expiring in
the next 30 days" message rather than an empty box. Add or remove it from the
dashboard's **Add widget** menu like any other tile.

## Source of truth: authoring and assignment

Observation answers *what is being served*. To answer *what should be served*,
Danbyte lets you **declare** the certificates you expect - the same
observe → intent → drift model interfaces and hardware use. A served certificate
that isn't the declared one is [drift](#assignment-drift-cert_mismatch), not a
silent overwrite.

### Authoring certificates

Upload a certificate by posting its **public PEM**. Danbyte parses it exactly as
the collector parses an observed one - the same fingerprint, subject, issuer,
SANs, validity window and key facts come straight from the bytes - so an
uploaded certificate and the same certificate observed on the wire are **one
row**, identified by their shared fingerprint. An uploaded row carries two extra
truths:

- a **public PEM** (`pem`), stored only for uploaded certs;
- editable **`name`** and **`notes`**. These are the *only* editable fields. The
  intrinsic facts (subject, issuer, serial, fingerprint, validity, key) are
  read-only forever - they are properties of the exact bytes, so a `PATCH` can
  never rewrite them.

Every row records how it came to exist in its **`origin`**:

| `origin` | Meaning |
|---|---|
| `observed` | Seen being served; the collector wrote it. |
| `uploaded` | Declared by an operator; not (yet) seen on the wire. |
| `both` | Uploaded **and** observed - the certificate you declared is the one being served. This convergence is free: it is the same row, by fingerprint identity. |

!!! danger "The upload path refuses a private key, loudly"
    A PEM containing any `PRIVATE KEY` block is rejected with a `400` and the
    message *"Remove the private key; only the public certificate is stored"* -
    checked before parsing, so you never get an opaque `500`. If the blob holds
    several certificates, the **first** block is taken as the leaf (the
    end-entity certificate you are declaring) and re-serialised on its own; no
    chain member or stray key is ever stored. An unparseable PEM is also a `400`.

In the UI, **Upload certificate** (on the certificate list, or **Upload** inside
an object's [Certificates section](#the-certificates-section-on-an-object)) opens
a dialog: paste the PEM or **load a `.pem`/`.crt` file** into the box, with an
optional name and notes. A `201` reports *"Certificate added"*; a `200` - the
fingerprint already existed (e.g. it was already observed) and is now also marked
uploaded - reports *"Matched an already-seen certificate"*. Both the private-key
and parse `400`s surface as an error toast carrying the field message.

### Assigning a certificate to an object

A **certificate assignment** declares that some object should present a
certificate. It is a generic reference - an `object_type` label plus an
`object_id` - so a certificate can be declared on a device, an IP address, a
virtual machine, or a service without a column per kind (the same shape contact
assignments use). One certificate can be assigned to many objects (a wildcard on
every host it covers); one object can carry several certificates (a device
running several services).

The target must belong to the **active tenant** - a certificate can never be
attached to another tenant's object, validated on both create and update.

### The Certificates section on an object

The payoff of the source-of-truth model is the view *on the object*. Device and
virtual-machine detail pages carry a **Certificates** tab; the IP detail page
carries a compact **Certificates** card inside its Monitoring tab (a full tab
would be heavy for a single address). All three are the same panel, resolved
from the object's `(object_type, object_id)`:

- the certificates **assigned** to the object (subject, origin, expiry, notes)
  with a per-row **Unassign**;
- an **Assign a certificate…** control to attach an existing certificate, and an
  **Upload** button to author a new one and assign it in one step;
- a **drift** banner - amber, with the compare-arrows marker used for SNMP drift
  - for each endpoint serving a certificate that is *not* assigned here
  (`cert_mismatch`), with an **Accept served** action.

With nothing assigned the panel shows a clean *"No certificates assigned"* empty
state and still offers the assign/upload controls; the assign and accept actions
are shown only to users with the `add` grant on certificate assignments, and
unassign only with `delete`.

## Assignment drift (`cert_mismatch`)

Once an object has an assigned certificate, its endpoints are checked against it
on the **same endpoint alert path as expiry** - reactively after every
observation, and on the nightly sweep. There is no second mechanism:
`cert_mismatch` opens and resolves ordinary alerts, so acknowledgement, silences,
renotify and every notification channel apply to it exactly as they do to expiry.

For each endpoint (an `IP + port + SNI`, the newest leaf binding - *what it
serves now*), Danbyte resolves whether the endpoint's object has an assigned
certificate:

- **direct** - an assignment to the endpoint's IP (`object_type=api.ipaddress`);
- **inherited** - an assignment to the Device or VM the IP is assigned to
  (`api.device` / `api.virtualmachine`); a device-level declaration applies to
  every endpoint of that device.

Then:

- the served fingerprint matches one of the assigned certificates → healthy, no
  drift;
- it matches **none** of them → `cert_mismatch` fires (a `warning` - the endpoint
  serves TLS fine, it just isn't serving the certificate you declared);
- the object has **no** assignment → nothing to drift against, so nothing fires.

A renewal is a new fingerprint, so it reads as a mismatch until you point the
assignment at the new certificate - which is the honest signal that intent and
reality have diverged.

!!! note "Detection never writes intent"
    Drift is read-only. **Accepting** a mismatch is the only path that writes an
    assignment: `POST /api/monitoring/certificate-assignments/accept-served/`
    with `{"binding": "<id>"}` creates (or replaces) an IP-level assignment
    pointing at what is actually served, mirroring how SNMP/interface drift is
    accepted, and re-evaluates the endpoint so the alert clears at once. In the
    UI this is the **Accept served** button on the object's Certificates
    section; the button is wired to the drifting endpoint's binding, so one click
    repoints intent at reality and clears the `cert_mismatch` alert.

Expiry drift is unchanged - see [expiry alerting](#expiry-alerting).

## Permissions

Certificates, their bindings, and their assignments are separate RBAC object
types (**Monitoring → Certificates**, **Monitoring → Certificate bindings**,
**Monitoring → Certificate assignments**), so each can be granted or withheld
like any other object. The certificate data itself is public, but *which
endpoints your organisation runs* - and *which certificates you declare on them*
- is not.

Observed facts stay **read-only** whatever the grant: uploading authors a row and
edits only `name` / `notes`, and no request body can reach a fact field. Creating
a certificate requires an `add` grant; editing metadata a `change` grant;
deleting a `delete` grant. Deleting an **observed** certificate is harmless - it
is simply re-created on the next poll, since the fingerprint is its identity - so
delete is allowed for either origin; an uploaded-only row is gone.

## API

`GET /api/monitoring/certificates/` - the active tenant's certificates.

| Query parameter | Effect |
|---|---|
| `expiring_in_days=N` | Only certificates expiring within N days (already-expired included). |
| `expired=1` / `expired=0` | Only expired / only currently-valid certificates. |
| `self_signed=1` / `self_signed=0` | Filter on the self-signed flag. |
| `origin=observed\|uploaded\|both` | Filter on how the row came to exist. |
| `assigned=1` / `assigned=0` | Only certificates that are declared somewhere / declared nowhere. |
| `search=` | Matches subject, issuer, name, or a fingerprint prefix. |

`GET /api/monitoring/certificates/{id}/` returns one record.

`POST /api/monitoring/certificates/` is **upload only** - it accepts
`{"pem": "<public PEM>", "name": "...", "notes": "..."}` (also as a form/file
field), never fact fields. It parses the PEM, computes the fingerprint, and
either creates a new `uploaded` row or converges onto the existing row for that
fingerprint (marking it `uploaded` and attaching the PEM). It returns `201` for a
new row, `200` when it converged onto one already on file. A private-key block is
a `400`; an unparseable PEM is a `400`.

`PATCH /api/monitoring/certificates/{id}/` edits **only** `name` and `notes`;
every other field is read-only and silently ignored. `DELETE` removes the
tenant's row.

The three lists share the bulk endpoints every list has:

| Endpoint | Grant | Body / fields |
|---|---|---|
| `POST /api/monitoring/certificates/bulk-delete/` | `certificate.delete` | `{ids, dry_run}` |
| `POST /api/monitoring/certificates/bulk-update/` | `certificate.change` | `{ids, fields}` with `notes` |
| `POST /api/monitoring/certificate-requests/bulk-delete/` | `certificaterequest.delete` | `{ids, dry_run}`; each request's stored key goes too |
| `POST /api/monitoring/certificate-requests/bulk-update/` | `certificaterequest.change` | `notes` |
| `POST /api/monitoring/issuers/bulk-delete/` | `issuer.delete` | `{ids, dry_run}` |
| `POST /api/monitoring/issuers/bulk-update/` | `issuer.change` | `enabled`, `contact_email`, `verify_tls` |

`GET …/bulk-edit-fields/` on each names the fields its bulk edit offers
(`change` grant). Another tenant's ids fall out of every call.

Each record also exposes derived, always-current values: `is_expired`,
`days_until_expiry` (negative once expired), and `origin`. These are computed at
read time, never stored, so a record that hasn't been re-observed can never
report itself healthy. `binding_count` is the size of the blast radius - how
many endpoints are on record as having served it - and `assignment_count` is how
many objects declare it.

`GET /api/monitoring/certificate-bindings/` - the active tenant's bindings, also
read-only.

| Query parameter | Effect |
|---|---|
| `certificate=<id>` | Every endpoint that has served this certificate - *what breaks when it expires*. |
| `target_ip=<id>` | Everything one address has ever presented. |
| `endpoint_key=` | One exact endpoint (IP + port + SNI), across renewals. |
| `leaf=1` / `leaf=0` | End-entity certificates only / chain members only. |
| `stale=1` / `stale=0` | What an endpoint *used* to serve / what it is still observed serving. |

`GET /api/monitoring/certificate-assignments/` - the active tenant's assignments
(intent). Writable: `POST` to declare, `PATCH` to adjust, `DELETE` to remove.

| Query parameter | Effect |
|---|---|
| `certificate=<id>` | The objects a certificate is declared on. |
| `object_type=` & `object_id=` | The certificates declared on one object. |

`POST /api/monitoring/certificate-assignments/accept-served/` with
`{"binding": "<id>"}` accepts a `cert_mismatch`: it declares the served
certificate on the endpoint's IP (replacing any conflicting IP-level assignment)
and re-evaluates, so the alert clears immediately.

## Changes are journalled

Certificate records **and their assignments** are audited, so creation and any
change appear in the change log alongside the rest of your inventory.

Bindings are **not** audited. Their `last_seen` moves on every observation, so
journalling them would write one change-log entry per endpoint per scan and bury
everything worth reading - the same reason check results and check state aren't
journalled either. The bindings themselves are the history.
