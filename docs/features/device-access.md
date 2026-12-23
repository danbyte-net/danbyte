---
icon: lucide/plug
---

# Device access - Connect & the SSH terminal

Danbyte can take you from a device or virtual machine record to a live session
on it. Two independent pieces do this:

- **Connect protocols** - user-defined launch buttons (`ssh://`, `telnet://`,
  `rdp://`, a web UI, or any custom scheme) that hand off to an app on your
  host.
- **The in-browser SSH terminal** - an opt-in shell to the device or VM,
  brokered by Danbyte, that runs in the browser.

Both live on a device's or VM's action bar under the **Connect** button, and
both are gated on the **connect** permission for that type - *Devices* or
*Virtual machines* (see [Permissions](permissions.md)). One does not imply the
other.

## Device logins {#device-credentials}

The API calls a login a *credential*: `/api/monitoring/device-credentials/` and
`/api/monitoring/shared-credentials/`.

A **device login** links a device - or a virtual machine - to a login
secret. Add and manage them under **This device** on the
**Logins** tab of a device or a VM (SSH password, SSH key, HTTPS
login, Windows login, Proxmox API token, VMware login or WinRM certificate).
[Discovery](discovery-credentials.md) logs in with the SSH ones and the
*WinRM certificate*, a client certificate and its private key (PEM) for
[WinRM over HTTPS](discovery-windows.md#over-winrm). Windows login, Proxmox
API token and VMware login are what PRTG's sensors get when a sensor profile
sets logins **on the device** with none picked (see
[PRTG](prtg.md#where-credentials-go)): Windows takes `DOMAIN\user` as the
username, Proxmox `user@realm!tokenid` with the token secret as the password.

An SSH password or SSH key needs a **Username**: nothing logs in as a
guessed `root`. Other kinds may leave it blank.

Each login sources its secret one of two ways:

- **Managed** (the default): you type the secret once and Danbyte stores it in
  the configured [secret store](../monitoring/certificates.md) - the local
  encrypted store **or** Vault (Vault KV holds the `{username, password}` /
  `{private_key}` JSON). Danbyte keeps only its own reference, always
  `device-credentials/<credential id>` inside the tenant's own folder; a
  `secret_path` sent with a managed login is ignored. Deleting the
  login - on its own, in bulk, or with its device or VM - deletes the
  secret too, as does turning it external.
- **External**: you point at an existing path you manage yourself (e.g. a Vault
  path your team already populates). Danbyte reads it at use-time and stores
  nothing; deleting the login leaves your secret where it is. Only an **administrator** can create an external
  login, turn a managed one external, or change an external path: the path
  is read with the deployment's one store token, which every tenant shares, so
  naming one is a decision for the whole installation. Anyone with *change* on the login
  can still edit its name, username and port.

An external path must be relative and slash-separated, with no `..`, empty or
`.` segments, backslashes, `?`, `#` or control characters, and it may not lie
inside Danbyte's own managed namespace of **any** tenant - on Vault that is
`<mount>/data/<tenant id>/…` in every KV v2 form (`data`, `metadata`,
`subkeys`, …), on Azure Key Vault a `danbyte-<tenant id>-…` name, and on the
local store a `device-credentials/`, `wireless-lans/`, `ipsec-profiles/`,
`ipsec-ppks/`, `routing-keychains/`, `routing-rpki-caches/`, `fhrp-groups/`,
`shared-credentials/`, `personal-logins/`, `csr/` or `issuer/` ref. Paths are compared after
percent-decoding. A login saved before these rules whose path breaks them
is refused at reveal and connect time with the reason; one that follows them
keeps working.

Either way the value is never returned in the API.

- The value is returned only by the **reveal** action, which is gated on its own
  **reveal** permission (independent of *change* - being able to edit a
  login does not let you read its secret) and is written to the change log
  of the login and of its device or VM. The dialog says so, and links to
  the log, before anything is shown, and you
  [prove it's you](../access/prove-its-you.md) first.
- SSH logins (password or key) are what the in-browser terminal
  authenticates with; the secret is fetched at connect time and never sent to
  the browser.

## Shared logins {#shared-credentials}

A **shared login** is one login for many hosts: "the ops account on
every Linux VM at HQ". Manage them under **Settings → Devices & polling →
Logins**. Each has a kind, username (required for the SSH kinds)
and port like a device login, and its secret is held exactly the same way - managed or
external, write-only, in the secret store under
`shared-credentials/<credential id>`, readable only through **reveal** with
the *reveal* permission, change-logged without the value.

In its dialog, two parts say which hosts it is used on:

- **Hosts**: the **Devices** and **Virtual machines** you pick one by one.
- **And all hosts that match**: **Roles**, **Device types**, **Platforms**,
  **Sites** and **Tags**. A host matches when it has one of the picked values in
  *every* list you filled in; an empty list then says **Any**. **Kind of host**
  narrows it to devices or virtual machines. A VM has no device type, so a list
  of device types never matches a VM.

With nothing chosen the fields say **None** and the login is used nowhere. **All
hosts** uses it everywhere. A shared login never does that by accident.

The dialog says on how many hosts it is used as you edit it. Press the number for
their names (`POST /api/monitoring/shared-credentials/preview/`; a saved one answers
`GET …/<id>/matches/`). Hosts you may not see are not in the number. A login that is
used nowhere says **No hosts** in the list, with **Add hosts**.

### The page of a shared login {#shared-login-page}

In the list, **Hosts** starts with the number of hosts the login is used on, then
the roles, sites, tags, platforms and device types of its rule and how many were set
by hand. Press the number for the hosts, or the name for the page of the login:

- **Overview**: the login, its rule in words, when it was last used and how often.
  Signing in with the SSH terminal and reading a host with Discovery count, from the
  release that has this page on.
- **Hosts**: every host it is used on, with **Why**, the address, whether the
  [SSH host key](#which-machine-a-login-goes-to) is accepted for the port of the
  login, and when it was last used there. Search and filter by kind, site, role and
  reason, or download the list. A name opens the **Logins** tab of the host.
  **Add hosts** and **Stop using here** change it.
- **Who can use it**, for administrators: the groups and users with *use* or
  *reveal* on the login, and the sites that limit them.
- **Change log**.

You see only hosts you may view. When there are others, the page says how many. The
page never shows the password or key; **Show the password or key** asks for it as in
the list.

In the API: `hosts`, `last_used_at` and `times_used` on each login,
`GET …/shared-credentials/<id>/used-on/` (with `search`, `kind`, `site`, `role`,
`by=hand` or `by=rule`, `page` and `page_size`) and `GET …/<id>/who/`.

### Which login a host gets

One rule, in `monitoring/credentials.py`, picks the logins for a host: its
own device logins, then a shared login a consumer pinned, then the
enabled shared logins whose scope matches, lowest **Weight** first. At
most three are tried, and a refused password is followed by another only when
its shared login has **Try the next login if this one is refused** on. Today [Discovery](discovery-credentials.md#which-login-a-host-gets)
uses this rule, and documents it in full. In the SSH terminal a person picks one
instead, among those that cover the host.

### Use one on a host {#machines-given-one-by-one}

There are three ways to use a shared login on a host that no rule covers:

- **Use a shared login** on the **Logins** tab of the device or virtual machine.
- **Devices** and **Virtual machines** in the dialog of the login.
- **Set login** in the device or virtual machine list, for the ones you selected.

Each takes *change* on the login and on every host you add or remove, and
[confirms it's you](../access/prove-its-you.md) before a host is added. The change log
of the host and of the login says it.

The **Logins** tab says under each shared login why it is there: **Set on this
device**, or **By** the role, site, platform, tag or device type of its rule. **Stop
using here** takes away one that was set by hand. When a rule covers the host too,
the login stays, and Danbyte says so.

In the API: `POST …/shared-credentials/<id>/hosts/` with `device_ids`,
`virtual_machine_ids` and `remove`, or `device_ids` and `virtual_machine_ids` on the
login itself. There the list is the whole list, and hosts you can't see stay in it.
`GET …/shared-credentials/?device=<id>` has the reasons in `why`.

### Permissions

Shared logins are their own permission type (**Shared logins**),
with the **reveal** verb like device logins, and **use**: sign in with it in
the SSH terminal, on the hosts it covers, without reading it. A *use* grant
limited to sites counts on hosts at those sites. No built-in role has either. A person whose grant is
limited to sites sees and changes only shared logins scoped to those
sites, must name at least one of them, and cannot set **All hosts**.

## Connect protocols

A **connect protocol** is a launch-URL template. Manage the catalog under
**DCIM → Device access → Connect protocols**. Each has:

- a **name** and **icon**,
- a **URL template** with `{placeholders}` - `{host}`, `{username}`, `{port}`,
  `{name}`,
- an optional **default port** and a **weight** (lower sorts first),
- **enabled** on/off,
- optional **targeting** (see below).

A fresh tenant starts with an editable **SSH / Telnet / RDP / HTTP / HTTPS**
catalog; rename, edit, disable, or delete them and add your own freely.

When you open **Connect** on a device, Danbyte fills the placeholders from the
device (primary IP → OOB IP → name for `{host}`; a chosen login's username
for `{username}`). On a VM `{host}` is its primary IP, else its name, and the
usernames come from the VM's own logins. Danbyte then hands the result
to your operating system's protocol handler - so `ssh://…` opens your SSH
client, `rdp://…` your remote-desktop client, and a web URL opens in a new
tab. Each entry also offers **Copy URL**
and, for SSH, **Copy SSH command** (handy for pasting into an external label or
terminal program).

Custom schemes work as long as your OS has a handler registered for them (for
example a `myproto://` handler in the Windows registry).

### Targeting by device type or role

By default a protocol shows on every device and VM. Under **Applies to** you can
restrict it to specific **device types** and/or **roles**. A device then sees a
protocol when it is untargeted, **or** its device type is in the list, **or**
its role is - so you can offer, say, an `rdp://` button only on Windows-server
roles and a serial-console URL only on a console-server type.

A VM sees untargeted protocols and those whose roles include its role. A VM
has no device type, so the device-type half never matches it
(`GET /api/monitoring/connect-protocols/?enabled=1&virtual_machine=<id>`).

## The in-browser SSH terminal

The terminal opens a real SSH session to the device or VM and renders it in
the browser. It is **off by default** - an administrator enables it under
**Settings → Security → SSH terminal**, because bridging a browser to
a device shell is a high-trust capability.

When enabled, an **Open web terminal** entry appears in the **Connect** menu for
users who hold the *connect* permission on that type. **Connect as** lists the
logins you may use there:

- **Yours** - a [login of your own](personal-logins.md), saved once under your
  preferences. Only you can use it.
- **This device** or **This virtual machine** - one of the SSH logins on
  the host's **Logins** tab, for everybody who may connect to it.
- **Shared** - a [shared login](#shared-credentials) that covers the
  host, for who holds *use* on it.
- **Type a login** - a username and password for this session only. They are
  sent once over the WebSocket and never stored.

Danbyte remembers what you used on each host. When one login is the obvious
one, **Connect** offers it as **Terminal as …** and one press is enough. The
obvious one is the login of your own you
[picked for the host](personal-logins.md#on-one-machine), else what you used
there last, else one of your own offered first there by tag, device type,
role or site, else the only one there is. **Use this login here from now on** picks one of your own.

The **Logins** tab lists the same three kinds, each with **Connect**: **This
device** or **This virtual machine**, **Shared**, and **Yours**, which only you
see. **First** marks the one Connect offers.

Security properties, enforced server-side on every session:

- **Authorized at connect time** - the session re-checks your login, active
  tenant, the *connect* permission and view access on that specific device or
  VM (a grant limited to sites must cover its site).
- **The password stays on the server** - it is read from the secret store only
  after the host showed a host key that is trusted for this login, used to
  sign in, and forgotten. It never reaches the browser, and it is tried once, so
  a wrong one doesn't lock the account.
- **Connects only to the host's own recorded address** - a device's primary IP,
  else its OOB IP; a VM's primary IP. Never a caller-supplied host, so the
  terminal can't be turned into a way to reach arbitrary hosts. Management
  addresses are usually private, so the outbound address policy that guards
  webhooks and integrations is not applied here; the recorded-address rule is
  the guard, the same for devices and VMs.
- **Host key verified** - see [which host a login goes to](#which-machine-a-login-goes-to).
- **Audited** - opening and ending a session are recorded in the change log of
  the device or VM: who, to which address, with which login, how long, and why
  it ended. What was typed or shown is never recorded.
- **Checked while it is open** - see [below](#terminal-limits).

### Several at once {#terminal-sessions}

A terminal stays open while you work on. **Minimise** puts it in the top bar as
a button with the number of open terminals; it shows only while there are any.
Its list has each host, the login, the tenant and site it belongs to, and since
when. **New output** marks one that printed something while it was away. Choose
one to bring it back, end it with the cross, or **End all**. One terminal is on
the screen at a time.

Clicking beside a terminal minimises it; only **End session** ends it. Escape
goes to the program in the terminal.

- Terminals belong to the browser tab. Another tab has its own list.
- Switching tenant or site changes nothing about them: each keeps the tenant it
  was opened in, and the list says which.
- The browser asks before it closes a tab with open sessions.
- **After a reload**, or a connection that broke, the page picks its sessions up
  again with what they last showed. A session waits for that for two minutes,
  then ends; a tab that was closed leaves its sessions running for as long.
- A restart or upgrade of Danbyte ends every session. The terminal says so.

### Limits {#terminal-limits}

Set beside the switch, under **Settings → Security → SSH terminal**.
A change also applies to open sessions, except the number of sessions, which
counts when one is opened.

| Setting | Default | |
| --- | --- | --- |
| Open sessions per person | 5 | |
| Open sessions in all | 50 | |
| End without input after (minutes) | 30 | Warned of a minute before; **Stay connected** starts it again. Output is not input |
| Longest session (minutes) | 480 | Warned of five minutes before |
| Keep after a reload (minutes) | 2 | At most 10. 0 ends a session with its page |

Every ten seconds an open session is checked again, and ended when you signed
out or changed your password, your account was deactivated, you may no longer
connect to or view the host, its login was removed, or the terminal was switched
off.

### Open terminals, for administrators {#open-terminals}

**Settings → Security → SSH terminal** lists the terminals that are
open now: the person, the host, the login, since when, and the last input. A
person's own open terminals are on the **Access** tab of
[their page](people-pages.md).

**End** closes one at once. A **Reason** is optional; the person sees it in the
terminal. The host's change log has the end, the reason and who did it.

- Who manages this Danbyte sees every tenant's. A tenant administrator sees and
  ends only those of their own tenant, on the Access tab.
- Somebody's own login is listed as **Personal login**, one typed on the spot as
  **Typed login**, without the name in it.
- A host you may not view is listed without its name, and a login you may not
  view without its name and account.

`GET /api/terminal-sessions/` (`?user=<id>`) returns the list;
`POST /api/terminal-sessions/<ref>/end/` with an optional `reason` ends one. Both
answer 503 when the WebSocket process or Redis can't be reached. The list comes
back by itself, and open terminals are not affected.

A program that prints without end is slowed down to what the browser can show.

### Which host a login goes to {#which-machine-a-login-goes-to}

A host that isn't what it says it is could collect the password sent to it.
Danbyte looks at the [SSH host key](../monitoring/ssh-host-keys.md) first, and
sends nothing until that is settled:

| Login | The key is accepted for this address and port | Nobody accepted a key here | Another key than the accepted one |
|---|---|---|---|
| On the host, or shared | Connects | Somebody who may change SSH host keys can accept it on the spot, for everybody. Others are refused, and told who can | Refused |
| Your own | Asks you once | Asks you once | Refused |
| Typed | Connects | Asks you once | Refused |

**A key is accepted for an address and a port**, not for the host whatever
becomes of it. Give the host another address, or its login another port, and
the key has to be accepted there again.

The question shows the address, the key type and the fingerprint. Your answer is
yours alone and holds for that login, that address and that key: when the
host's address or key is another one, you are asked again, for a typed login
too. So nobody who may edit the host decides where your password goes.

Saying yes with a kept login, your own or one for everybody, asks you to
[prove it's you](../access/prove-its-you.md) and then connects. So does using a
login of your own, about [once in twelve hours](../access/prove-its-you.md#how-often).
If you have nothing to prove it with, type the login instead.

A refused host that really was reinstalled gets its new key accepted on its
**Certificates** tab, where the key it showed is listed as observed.

!!! warning "Upgrading to 0.22"
    Until 0.21 a key that was only *observed* was good enough, and anybody who
    could connect could accept a new one. A stored login now needs an
    **accepted** key. Keys accepted before are kept for the address each host
    has at the moment of the upgrade. Accept the keys you know in one go from
    [Discovery](discovery-credentials.md#reviewing-host-keys), or on each
    host's **Certificates** tab.

Sessions run from the Danbyte server. The terminal is not relayed through an
[Outpost](../monitoring/outposts.md), for devices or VMs, so the server needs
SSH reach to the host.

A host that floods its session, asks for one thing after another, or stops
taking what is sent to it, ends its own session only. Compression is off.

The WebSocket is `/ws/ssh/<device id>/` for a device and
`/ws/ssh/vm/<vm id>/` for a VM, with `login=` one of `personal:<id>`,
`device:<id>`, `shared:<id>` or `typed`, and `accept=` the fingerprint you
agreed to. `GET /api/monitoring/terminal-logins/?device=<id>` (or
`virtual_machine=`) lists the logins you may use there, without secrets, for a
signed-in browser only. User names are left out for who may not view that kind of
login.
`/ws/ssh/resume/` picks a session up again. Sessions live in the memory of the
`daphne` process, so run one of it, as the standard install does.

!!! note "WebSockets must be reachable"
    The terminal uses a WebSocket to the `daphne` ASGI process. In a standard
    install nginx already proxies `/ws/` to it; if the terminal can't connect,
    confirm that route is in place.
