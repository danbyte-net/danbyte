---
icon: lucide/key-round
---

# Logins and terminal: how it works

How [logins](../features/device-access.md) are kept, chosen and sent, and why. For developers of Danbyte. The modules
are in `monitoring/`, unless another is named.

| Module | What it does |
|---|---|
| `credentials.py` | Which logins a host is tried with |
| `host_key_trust.py`, `ssh_host_keys.py` | Where an accepted host key counts, and drift |
| `connect_addresses.py` | At which addresses a host can be reached, and by whom |
| `terminal_login.py` | Which login a terminal uses, and what must be true before a password is read |
| `ssh_terminal_consumer.py`, `ssh_sessions.py`, `ssh_line.py`, `terminal_list.py` | The WebSocket, the life of a session, its share of the process, and the list |
| `personal_logins.py`, `my_logins_api.py` | A user's own logins |
| `core/secret_routes.py` | Every way a kept secret can leave, and who is asked |
| `auth_api/prove.py` | *Prove it's you* |

The names in the code are older than those on the screen: a login is a `credential` there.

## Where a secret can go {#secret-routes}

Some secrets belong to the server they were typed for, such as a webhook's. A changed address then needs the secret
again. Others are kept for hosts and handed on. For those, whoever names the host could read them without *reveal*, by
naming a computer of their own.

`SENDERS` in `core/secret_routes.py` names every function that takes such a secret, and the way it goes.
`core.tests_secret_routes` reads the code and fails for one that isn't listed. `decides` is the one question asked
before such a change is saved.

SNMP can't be protected this way. It has no key by which to know a device.

## Host keys {#accepted-for-an-address}

A host in Danbyte is a record that users edit. If a key was accepted for the record, whoever may change the address and
accept a key could have the password sent to a computer of their own.

So `HostKeyAcceptance` holds the place: address and port. Everything that sends a kept password asks `accepted_at` for
the place it is about to call. Nothing has to notice that an address has changed. It just isn't the accepted one any
more.

`SSHHostKey.uploaded` still means *declared as this host's key*. Drift is measured against it, and on the key alone.

## One terminal, step by step {#terminal-steps}

1. `resolve` finds the login among those this user may use on this host. An id that isn't one gives the same answer,
    whatever it belongs to.
2. The connection goes to an address on record: the primary IP, else a device's OOB IP, or
    [another one the user chose](#other-addresses). An address from the browser is never used. That rule stands in for the
    outbound guard, because management addresses are private.
3. The host shows its key. If it isn't trusted for this login, it ends here, and **no password has been read yet**.
4. When the host asks for it, the secret is read, used once and forgotten. Once, so that a wrong one can't lock the
    account.

Someone's own login asks its owner for each host, address and key, also when the key is accepted. Whoever edits the host
or accepts its keys decides nothing about another user's password. A typed login remembers the last answer in the same
way.

## Another address of the host {#other-addresses}

A cloud VM is reached from outside at a public address that isn't its own. Danbyte has it as the outside of a static 1:1
NAT rule. The browser sends the **id** of an IP address, and `connect_addresses.choose` works out the set again for this
user and host: the primary IP, the OOB IP, and the outside of each such rule in force. An id that isn't in the set connects to
nothing.

A NAT rule is weaker ground than the primary IP:

| To change | You need |
|---|---|
| The primary IP | *change* on the device or VM |
| Where a NAT rule leads | *add* or *change* on NAT rules, at the site of the **firewall**. Nothing on the host inside |

So someone who can't touch a host could give it an address outside that is a computer of their own. What keeps the logins safe:

- **It is never used by itself.** Someone must choose it: a person in Connect, or a discovery profile with
  [**Use the public address**](discovery.md#public-address). `address_of`, which everything else asks, is still the
  primary IP.
- **Only who sees all of it can choose it**: the host, the rule and both its addresses. A rule at a site that the user
  can't see isn't there.
- **The host key counts for one address.** One accepted for the primary IP says nothing here. A login of the host, or a
  shared one, goes nowhere until someone with *change* on SSH host keys has accepted the key for this address, with a proof.
  The writer of the rule doesn't get that right with it.
- **A user's own login asks its owner** for each address, with a proof, and names the address. `TrustedHost` has one row per
  address, so changing between two doesn't ask again and again. Another key at an address asks again.
- **Another key than the accepted one is refused** for everyone, as anywhere.
- **It is looked up twice**: before connecting, and again just before the password is read. A rule that was changed,
  disabled or hidden in between ends it.
- **Loopback, link-local, multicast and unspecified addresses are left out**, also inside an IPv6 address. Otherwise a rule
  could point the server at itself or at the metadata address of its cloud. The primary IP has no such check, as before.

What remains is that the server opens a connection to the address, and reads its host key. Whoever may change a primary IP
can have that too. The change log and the list of terminals have the address that was used.

An open session doesn't end when its rule goes, as it doesn't when the primary IP changes. The rights on the host and the
login are asked again as always.

## The life of a session {#sessions}

A session belongs to the server, not to the socket. When the page is reloaded, the same signed-in browser session finds
it again, with a secret that only the opening tab was told. The server has only its hash.

| | Value |
|---|---:|
| Rights are asked again (`RECHECK_SECONDS`) | 10 s |
| Tries without an answer before it ends (`MAX_UNSURE`) | 3 |
| Output kept to show again, in memory only | 256,000 characters |
| Warning before the time without input ends | 60 s |
| Warning before the longest time ends | 5 min |

Sessions are in the memory of the process, so there must be exactly one `daphne`. A restart ends them, and the page says
so.

### Turned off {#off}

`DeploymentSettings.terminal_on` is asked, never the field `ssh_terminal_enabled` itself: `DANBYTE_TERMINAL_ALLOWED` in
`.env` goes before the setting. A value that is neither yes nor no forbids too, since a typing mistake must not open a
terminal. It is logged when the services start.

### One host can't stop the others {#one-host}

All terminals share one event loop, and asyncssh does what a host asks as fast as it asks. `ssh_line.py` stands between:

- a connection gets at most 20 % of the time, or 80 % when nobody else has anything to read;
- with 128 KB of answers unread, nothing more is read from it, and after 20 seconds it ends;
- a few channels and questions a minute are normal, more end it;
- compression is off, since 100 KB could become 100 MB.

It uses private names of asyncssh. If those go, the connection is refused, rather than left without a guard.

## Which login is tried {#which-login}

The host's own first, then one that a discovery profile was given, then the shared ones by weight. With the same weight,
the one with more lists filled in goes first. Within each group a key goes before a password.

At most three are tried (`MAX_TRIES`), and only one unless the shared login says to go on. Trying passwords one after
another is how accounts get locked. A rule that is empty matches nothing, so that a half-filled form can't cover
everything.

## A user's own login {#personal-logins}

- Only its owner can open it. There is no permission that does.
- The value is encrypted with a key of its own before it goes to the store, bound to the tenant, owner, row, place and
  kind. A row that is copied to another user doesn't open.
- That key is on the row and the value in the store. One without the other is useless.
- A new value has a new place and a new key. What a store keeps of the old one, such as Azure's deleted secrets, can't
  be opened any more.
- Another way of signing in, changed by someone else, locks it. Whoever sets a user's password could sign in as them. A
  stricter setting locks nothing.

Whoever runs the server has all the keys. That can't be prevented, so the user's page says it.

## Paths into the secret store {#external}

An external path is read with the one token that all tenants share. So only an administrator of all tenants may set it.
It must be relative, without `..`, empty parts, backslashes, `?` or `#`, and is compared after percent-decoding.

It may not point into the folders of Danbyte itself, for any tenant and in any form of KV v2 (`data`, `metadata`,
`subkeys`). A login from before this check is refused when it is used.
