---
icon: lucide/user-key
---

# My logins

Many people reach their machines with an account of their own: a directory
account, an SSH key. Save it once under **Settings → Preferences → My logins**
and pick it in [Connect](device-access.md#the-in-browser-ssh-terminal) on any
device or virtual machine you may connect to.

## Saving one

Give it a name, a user name, and paste the password or the private key. That is
all it needs. A key with a passphrase takes the passphrase too, and is tried
right away, so a wrong paste shows at once.

- **Port** if the machines don't listen on 22.
- **Offer first on machines** at these sites, of these roles or with these tags.
  Connect then picks this login there; you can always pick another.

A login belongs to the tenant you were working in when you saved it.

To change the password, open the login and paste the new one. The old one is
removed from the secret store, with its earlier versions. Changing the user
name, the port or where it is offered first asks you to
[prove it's you](../access/prove-its-you.md), since it decides where a kept
password goes.

## Who can use it

Only you, in a signed-in browser. There is no permission that lets somebody else
use or read it, and being an administrator or a superuser changes nothing.
Discovery, scripts, API tokens, scheduled jobs and the assistant can't use it.

An administrator sees on your page, under **Access**, that you have a login: its
name, kind, and when it was last used. They can remove it, not read it.

The first time a login goes to a machine you are
[asked whether that machine is the right one](device-access.md#which-machine-a-login-goes-to).

It is locked when somebody else changes how you sign in: a new password set by
an administrator or through a reset link, another user name, another directory or
identity provider. Whoever did that could sign in as you. Pointing the directory
or provider at another server locks the logins of everybody who signs in through
it, and so does turning off StartTLS or the certificate check. Making it stricter
locks nothing. Before such a change is saved, the page says how many people it
locks. Type the password or key again to unlock it. Changing your own password
locks nothing.

When your account is deactivated, your logins stop working at once and an open
terminal closes. When it is deleted, they are deleted too.

## Rules for the install

**Settings → Security → Personal logins**:

| Setting | |
|---|---|
| **People may keep** | Passwords and SSH keys, SSH keys only, or off |
| **Longest age in days** | An older one has to be typed again before it is used |
| **Ask who it is before one is used** | On by default: using one asks its owner to [prove it's them](../access/prove-its-you.md), once every 12 hours in a browser session. Agreeing to a new machine always asks |
| **People may show their own** | Off by default: a saved password can only be replaced. On: its owner can read it after proving it's them |

People can keep logins once a
[secret store](../monitoring/certificates.md#the-secret-store-for-issuance-keys)
is on. The card shows only where the SSH terminal is on.

## How it is kept

The password is encrypted with a key of its own before it goes to the secret
store, local, Vault or Azure Key Vault, as `personal-logins/<id>` in the
tenant's folder. The encryption is bound to you, the tenant and that one row: a
row or a stored value copied elsewhere doesn't open. A credential can't point at
one either.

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

For a signed-in browser only; an API token gets `403`.

| Endpoint | |
|---|---|
| `GET /api/me/logins/` | Your logins in this tenant, and the rules that apply |
| `POST /api/me/logins/` | Save one: `name`, `kind` (`ssh_password`, `ssh_key`), `username`, and `password` or `private_key` with `passphrase` |
| `PATCH`, `DELETE /api/me/logins/<id>/` | Change or remove it |
| `POST /api/me/logins/<id>/show/` | Read it, where that is allowed, after proving it's you |
| `GET /api/people/<id>/logins/` | For administrators: name, kind, last use |
| `DELETE /api/people/<id>/logins/<login>/` | For administrators: remove it |
