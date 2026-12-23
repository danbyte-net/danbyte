# SSH host keys

Danbyte records a device's expected SSH **host key** and compares it to the key
actually presented on port 22. A device serving a key you didn't record is
drift - key rotation, a reinstall, or a man-in-the-middle. This is the same
observe → source-of-truth → drift model as the [certificate inventory](certificates.md),
scoped to a device.

!!! danger "Public keys only"
    A private key is never stored, requested, or accepted. There is no field for
    one, and the model refuses to persist anything that looks like key material.
    Upload only the **public** host key.

## Virtual machines and discovery

A VM keeps host keys too (`"virtual_machine": "<vm-id>"` in place of
`device`, `?virtual_machine=` on the list; the panel is on the VM's
**Certificates** tab). Drift alerts attach to a device's address, so a VM's
keys raise none. They pin the VM's [in-browser SSH
terminal](../features/device-access.md#the-in-browser-ssh-terminal) the same
way a device's keys pin its own: only an **accepted** key is trusted
([which machine a login goes to](../features/device-access.md#which-machine-a-login-goes-to)).

<span id="accepting-many-at-once-and-on-first-use"></span>
[Discovery](../features/discovery-credentials.md#host-keys) logs in only to
a host that presents an **accepted** key - uploaded, or observed and then
accepted - and records the key a refused host presents as observed. Its
bulk review (**Accept N keys** on a profile's or run's **Host keys** tab)
and the not-advised **Accept new host keys** on **Run now** are described
there: [reviewing host keys](../features/discovery-credentials.md#reviewing-host-keys),
[accept on first use](../features/discovery-credentials.md#accept-new-host-keys-on-first-use).

## Accepted for an address {#accepted-for-an-address}

An accepted key counts at the **address and port** it was accepted for: the
machine's primary address (else a device's out-of-band one), on port 22 and the
ports its SSH logins use, and where an SSH check signs in to it. A kept login goes
nowhere else: not from the terminal, not from Discovery, not from a check. When
the machine gets another address, the key is listed as **Not where it is now**
until somebody accepts it again. Drift is still measured by the key alone.

| To | Needs |
|---|---|
| Add the first key of a machine nothing signs in to | *add* on SSH host keys |
| Add any other key, accept an observed one, or accept a key again for another address | *change* on SSH host keys |

Something could sign in to a machine when it has an SSH login of its own, or when the
tenant shares any SSH login or has any SSH check with a login. A person is then asked
to [prove it's them](../access/prove-its-you.md), once per half hour of accepting
keys. A key that is accepted already asks nothing. An API token
always has to be allowed to read stored secrets, also to delete a key.

!!! warning "As strong as reading the logins"
    Whoever may change both addresses and host keys, and proves who they are, can
    have the logins kept for a machine sent to a machine of their own. Give *change*
    on SSH host keys only to people who may know those logins. Each acceptance is in
    the change log.

An address that belongs to no device or virtual machine can hold a key too, for the
SSH checks on it: it is on the address's **Certificates** tab, and in the API
`"ip_address": "<ip-id>"`. The same rules apply. The key of a machine goes on the
machine.

The API answers `accepted_here` and `accepted_for`, the places.

## Recording an expected key

`POST /api/monitoring/ssh-host-keys/` with a device and a pasted OpenSSH
public-key line:

```json
{"device": "<device-id>", "public_key_line": "ssh-ed25519 AAAAC3Nza… host"}
```

The type, blob, comment and `SHA256:…` fingerprint are parsed from the line -
never trusted from the payload. Returns **201** for a new key, or **200** if the
fingerprint already exists (e.g. it was already observed): the same key seen on
the wire and declared by hand is one row, marked both `observed` and `uploaded`.

A private key, a PEM certificate, or anything that isn't a public SSH key is a
clean **400** (a pasted certificate is pointed at the [certificate](certificates.md)
page instead).

The device must be in the active tenant - any other id is a **400** on
`device` (`Not found in this tenant.`) - and, for a site-scoped user, in one of
their sites (otherwise **403**).

A key belongs to the device it was recorded on, so there is no edit: `PUT` and
`PATCH` answer **405**. To move a key, delete it and upload it on the other
device.

## Observation and drift

An SSH check with a password or key signs in only where the key is accepted.
Elsewhere it sends nothing, is **degraded**, and says why; the key it saw is
listed here to be accepted. A check without credentials needs no accepted key.
The upgrade to 0.22 keeps checks signing in wherever Danbyte had noted the key.
The **After an upgrade** card counts the others and lists them
(`GET /api/monitoring/checks/?sign_in=waiting`).
An Outpost has to run 0.22 to compare the key itself; an older one gets no
password for an address nobody accepted, but signs in to whatever answers at an
accepted one.

The SSH check captures the host key the device presents and records it as an
`observed` key. When a device presents a key that no **uploaded** (expected) key
of the same type matches, `ssh_host_key_mismatch` fires through the normal alert
engine - ack, silence, renotify and every channel apply. It resolves when the
presented key matches an expected one, or once you **accept** the served key
(`POST /api/monitoring/ssh-host-keys/{id}/accept-observed/`), which declares that
observed key as expected. Observation never changes intent on its own.

Filters on the list: `?device=<id>`, `?origin=observed|uploaded|both`,
`?key_type=ssh-ed25519`.

## In the UI

A device's **Certificates & keys** tab has an **SSH host keys** section: the
expected and observed keys with their type, fingerprint and origin, a drift
banner when they disagree, the addresses each was accepted for, an **Add host
key** paste dialog, and an **Accept** action on an observed key, or on one that
isn't accepted where the machine is now.
