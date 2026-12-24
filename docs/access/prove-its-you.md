---
icon: lucide/fingerprint
---

# Confirm it's you {#prove-its-you}

Danbyte asks for your password, a code or a new sign-in before it shows a stored password or key, or sends one to a new place. Somebody else may be using a browser that you left signed in.

After you have confirmed, what you were doing goes on by itself. It isn't asked again for five minutes in that browser.

| You sign in with | You confirm with |
|---|---|
| An authenticator app | A new code |
| A password in Danbyte, or LDAP | Your password |
| Single sign-on | Signing in there again, in a new window |

## When it asks

- Before it **shows** a password or key: of a device login, a wireless network, an IPsec profile, a routing keychain, a certificate.
- Before it **sends** one to a new place: a host for the first time, a new host key, a login moved to another host, PRTG or Zabbix, another Outpost, another secret store.
- When you add, change or remove your **authenticator**.
- About every 12 hours when you use a [login of your own](../features/personal-logins.md).

An import asks once, before the first row is saved. When you accept host keys, the answer counts for 30 minutes for more of them.

Each time a password is shown, the change log says who saw it.

## Ask less often {#how-often}

A superuser can change it under [**Settings → Security → Confirm it's you**](../reference/app-settings.md#security-confirm), for the whole installation.

| Choice | |
|---|---|
| **Always** | As above. The default |
| **Only before showing or sending a password or key** | Not for your own logins on hosts you have used before |
| **Never** | Only for your authenticator and for this setting |

**Ask again after (minutes)** is 1 to 60, and 5 unless you change it.

!!! danger "What less means"
    Somebody who uses a browser you left signed in can then see and use every password you may see, without knowing yours.

Permissions, accepted host keys and the change log work the same whatever you choose. After you [restore a backup](../getting-started/backup-restore.md#restore), look at this setting: it is from the day of the backup.

## API tokens {#api-tokens}

A token can't confirm anything. To let a program read stored passwords, turn on **read saved passwords and keys** for its token under [**Preferences → Sign-in & keys → API tokens**](../reference/app-settings.md#prefs-api-tokens). You can only do so for what you may see yourself.

- It works only with tokens that can write. It never reads personal logins.
- Without it, the token can't have a stored password *sent* anywhere either.
- Each reading is in the change log with the token's name.
- **API tokens and saved passwords**, under **Settings → Security**, forbids it for all.

!!! warning "SNMP has no host key"
    A community or SNMPv3 login is sent to the address that is on record. Whoever can change addresses, also with a token, decides where it goes.

## Single sign-on {#identity-providers}

The provider must say when somebody signed in. If it doesn't, nothing is shown.

- **OIDC:** add the claim `auth_time`. In Entra ID: **App registrations → Token configuration → Add optional claim → ID → auth_time**.
- **SAML:** all providers send it. The provider must obey `ForceAuthn`.

## If you can't confirm

- **The phone with the authenticator is lost:** `danbyte users clear-mfa <user>` on the server.
- **No superuser can confirm**, because the provider doesn't say when: change the setting on the server:

    ```bash
    python manage.py prove_its_you
    python manage.py prove_its_you --ask secrets --minutes 10
    ```

Wrong answers count as failed sign-ins.
