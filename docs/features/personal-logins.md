---
icon: lucide/user-key
---

# My logins

Save the account you use yourself, such as your LDAP account or SSH key. Only you can use it, in the
[terminal](device-access.md#the-in-browser-ssh-terminal) on any device or VM you may connect to.

## Save a login {#saving-one}

1. Open **Preferences → Sign-in & keys → My logins** and press **Add login**.
2. Enter a name, your username, and the password or private key.
3. Under **Use first on**, choose where Danbyte should offer it first. You can leave this empty.
4. Save.

It belongs to the tenant you are in. A private key with a passphrase is tested at once.

To change the password, open the login and enter the new one. Changing the username, the port or **Use first on** asks
you to [prove it's you](../access/prove-its-you.md).

## Which login is offered first {#on-one-machine}

On a host's **Logins** tab, the part **Yours** has your own logins. Nobody else sees it. **Use here** picks one for this
host, and **Stop using here** takes that away.

If you picked none, Danbyte offers the one you used there last. Then come tag, device type, role and site from
**Use first on**, and then the only one there is.

You are still asked the first time a login goes to a host, a new address or a new host key.

## Who can use it {#who-can-use-it}

Only you, signed in in a browser. Administrators, superusers, Discovery, scripts, API tokens and the assistant can't use
or read it. An administrator sees on your page that you have a login, with its name and when it was last used, and can
delete it.

### Locked logins {#locked}

Danbyte locks your logins when someone else changes how you sign in, because they could then sign in as you. That is a
new password from an administrator or a reset link, another username, or another LDAP server or identity provider. Enter
the password or key again to unlock it.

An administrator who points LDAP or the identity provider at another server locks the logins of everyone who signs in
with it. So does turning off its StartTLS or certificate check. The page says how many users before it is saved. Changing your own
password locks nothing.

When your account is deactivated, your logins stop working at once. When it is deleted, they are deleted.

!!! danger "Whoever controls the server can read them"
    Danbyte must be able to open a login to use it. So whoever controls the server, or its database together with its
    key and secret store, can read every login in it. Whoever controls your LDAP server or identity provider can sign in
    as you. Protect these as you would protect the passwords.

## Rules for everyone {#rules-for-the-install}

An administrator of all tenants sets these under **Settings → Security → Personal logins**. The card shows when the SSH
terminal is on, and saving a login needs a [secret store](../access/secret-store.md).

| Setting | Default | |
|---|---|---|
| **Users can save** | Passwords and SSH keys | Or only SSH keys, or nothing |
| **Enter the login again after (days)** | Empty | Empty means never |
| **Users can see their own saved passwords** | Off | Off: a password can only be replaced. On: Danbyte asks the user to prove who they are first |

## When a password is replaced or deleted {#how-it-is-kept}

| Secret store | What is left |
|---|---|
| Local | Nothing, except in backups you made before. It is encrypted there |
| Vault | Nothing. All versions are deleted |
| Azure Key Vault | Nothing. With *purge protection*, Azure keeps it for its own time, but it can't be opened any more |

If the store can't be reached at that moment, the old value stays there, unreadable, until an administrator runs
[`cleanup_secret_store`](../access/secret-store.md#removing-orphaned-secrets).

Each use is in the change log of the device, with your name and the login's. The password never is.
