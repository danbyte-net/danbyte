---
icon: lucide/user-key
---

# My logins

Many users sign in to their hosts with their own account: an LDAP account or an
SSH key. Save it once under **Settings → Preferences → Sign-in & keys → My logins**
and pick it in [Connect](device-access.md#the-in-browser-ssh-terminal) on any
device or virtual machine you may connect to.

## Saving one

Give it a name, a username, and paste the password or the private key. That is
all it needs. A key with a passphrase takes the passphrase too, and is tried
right away, so a wrong paste shows at once.

- **Port** if the machines don't listen on 22.
- **Use first on** single devices and virtual machines, or machines with these
  tags, of these device types or roles, or at these sites. A device type never
  matches a virtual machine. Connect then picks this login there; you can always
  pick another.

A login belongs to the tenant you were working in when you saved it.

To change the password, open the login and paste the new one. The old one is
removed from the secret store, with its earlier versions. Changing the
username, the port, or the tags, device types, roles and sites it is offered first at asks you to
[confirm it's you](../access/prove-its-you.md), since it decides where a kept
password goes.

## On one machine {#on-one-machine}

The **Logins** tab of a device or virtual machine has a part **Yours** with your
own logins. Nobody else sees it, an administrator looking at the same tab
included. It is there while personal logins and the SSH terminal are on and the
machine has an address.

- **Use here** picks a login for this machine. **Stop using here** takes that away.
- **Add login** saves a new one with this machine already picked.
- **Connect** opens the terminal with it.

The login marked **First** is the one Connect offers there, with the reason
beside it. In Connect itself, **Use this login here from now on** picks the login
you are connecting with, once it got in.

When several logins could go first on a machine, this decides:

1. the one picked for the machine
2. the one you used there last
3. one offered first by tag, then by device type, then by role, then by site
4. the only one there is

A machine has one picked login of yours; picking another replaces it. Picking
sends nothing and grants nothing: the first time a login goes to a machine, an
address or a host key, you are still asked. A machine that is deleted, moved to
another tenant or that you may no longer view drops out of your lists. Picks are
not in the change log.

## Who can use it

Only you, in a signed-in browser. There is no permission that lets somebody else
use or read it, and being an administrator or a superuser changes nothing.
Discovery, scripts, API tokens, scheduled jobs and the assistant can't use it.

An administrator sees on your page, under **Access**, that you have a login: its
name, kind, and when it was last used. They can remove it, not read it.

The first time a login goes to a machine you are
[asked whether that machine is the right one](device-access.md#which-machine-a-login-goes-to).

It is locked when somebody else changes how you sign in: a new password set by
an administrator or through a reset link, another username, another directory or
identity provider. Whoever did that could sign in as you. Pointing the directory
or provider at another server locks the logins of everybody who signs in through
it, and so does turning off StartTLS or the certificate check. Making it stricter
locks nothing. Before such a change is saved, the page says how many people it
locks. Type the password or key again to unlock it. Changing your own password
locks nothing.

When your account is deactivated, your logins stop working at once and an open
terminal closes. When it is deleted, they are deleted too.

## Rules for the installation {#rules-for-the-install}

**Settings → Security → Personal logins**:

| Setting | |
|---|---|
| **Users can save** | Passwords and SSH keys, SSH keys only, or nothing |
| **Enter the login again after (days)** | The user must then enter the password or key again. Empty: no limit |
| **Users can see their own saved passwords** | Off by default: a saved password can only be replaced. On: its owner can see it after confirming who they are |

Whether Danbyte asks the owner to confirm who they are, once every 12 hours, is
set for the installation under [Confirm it's you](../access/prove-its-you.md#how-often).

People can keep logins once a
[secret store](../monitoring/certificates.md#the-secret-store-for-issuance-keys)
is on. The card shows only where the SSH terminal is on.

## How it is kept

The password is encrypted with a key of its own before it goes to the secret
store, local, Vault or Azure Key Vault, as `personal-logins/<id>` in the
tenant's folder. The encryption is bound to you, the tenant and that one row: a
row or a stored value copied elsewhere doesn't open. A login of a device can't point at it either.

| Store | When a password is replaced or removed |
|---|---|
| Local | The row is deleted. A database backup made before still holds it, encrypted |
| Vault | The secret and all its versions are deleted |
| Azure Key Vault | Deleted and purged. With purge protection, Azure keeps it for the retention period; what it keeps no longer opens, since its key is gone |

If the store can't be reached when an old value is replaced, the old value stays
there, unreadable, until `manage.py cleanup_secret_store` removes it.

!!! danger "Whoever runs the server can read it all"
    Danbyte has to be able to open a login to sign in with it. So whoever
    controls the server, or its database together with its key and secret store,
    holds every key to every login in it. The same goes for whoever controls the
    directory or identity provider you sign in with: they can sign in as you.
    Protect those as you would the passwords. With Vault, its own audit log shows
    each time a value is read.

Every step is written down: on the device or virtual machine, who connected with
which login, and on your account, for administrators, that a login was added,
changed, shown or removed. Never the password.

## API

In the API a login of a device or a shared login is called a *credential*:
`/api/monitoring/device-credentials/` and `/api/monitoring/shared-credentials/`.

For a signed-in browser only; an API token gets `403`.

| Endpoint | |
|---|---|
| `GET /api/me/logins/` | Your logins in this tenant, and the rules that apply |
| `POST /api/me/logins/` | Save one: `name`, `kind` (`ssh_password`, `ssh_key`), `username`, and `password` or `private_key` with `passphrase`. Offered first: `default_device_ids`, `default_virtual_machine_ids`, `default_tag_ids`, `default_device_type_ids`, `default_role_ids`, `default_site_ids` |
| `PATCH`, `DELETE /api/me/logins/<id>/` | Change or remove it |
| `GET /api/me/logins/here/?device=<id>` | What Connect offers you on one machine, or `?virtual_machine=<id>`: `best`, `why`, and your own logins |
| `PUT`, `DELETE` on the same | Pick a login for that machine (`{"login": "<id>"}`), or none |
| `POST /api/me/logins/<id>/show/` | Read it, where that is allowed, after proving it's you |
| `GET /api/people/<id>/logins/` | For administrators: name, kind, last use |
| `DELETE /api/people/<id>/logins/<login>/` | For administrators: remove it |
