---
icon: lucide/fingerprint
---

# Confirm it's you {#prove-its-you}

Danbyte asks for your password, a code or a new sign-in before it shows a saved
password or key, or sends it to a new host. A signed-in browser is not enough:
someone else may be using it.

It asks before it shows:

- the password or key of a [login of a device or a shared login](../features/device-access.md),
- the pre-shared key of an SSID, the pre-shared key and PPK of an IPsec
  profile, the key of an FHRP group, a routing keychain and an RPKI cache,
- the private key kept with a certificate request.

And before anything that sends a saved password or key to a new place:

- connecting to a host for the first time, or accepting its
  [SSH host key](../monitoring/ssh-host-keys.md#accepted-for-an-address),
- moving a login to another host, kind or port, changing which hosts a
  shared login covers, and **Set login**. Not when you enter the password or key again,
- choosing a shared login for a [discovery profile](../features/discovery-credentials.md),
  or changing the profile's hosts while it has one,
- **Run now** with **Accept new host keys**,
- sending logins to [PRTG](../features/prtg.md) or [Zabbix](../monitoring/zabbix.md):
  turning it on, or another address or key while it is on. This needs *reveal* on
  those logins as well,
- enrolling an [Outpost](../monitoring/outposts.md), adding an Outpost build, and
  putting a site, a location, a prefix, a device, a discovery profile or the whole
  tenant behind another Outpost,
- another secret store,
- pointing a login at an external path,
- turning a login that Danbyte saves into an external login. For an external
  login, entering a password changes nothing, so moving it always asks.

And for adding, replacing or removing your authenticator, and about once in
twelve hours for using a [personal login](../features/personal-logins.md).

A superuser can have it [ask less](#how-often), or not at all.

After that, what you were doing continues by itself.

## How

| Your account | You confirm with |
|---|---|
| Signed in with an authenticator | A new code from it |
| A Danbyte password, or an LDAP account | Your password |
| An identity provider (SSO) | Signing in there again, in a new window |

It counts for **five minutes**, unless the setting below says otherwise, in that browser session only: not in another
browser, and not after signing out. Using it does not make it last longer. The
question names what it is for.

An **import** asks once, before the first row is saved, when a row would do one of
the things above; its preview asks as well. An import in the background asks when you
start it, and goes on by itself however long it waits; **Continue** on one that was
cancelled asks again. It covers logins, PRTG and Zabbix
connections, PRTG policies and profiles, and discovery profiles.
None of this can be a planned change or wait in a change set, so applying or merging
one never comes to the question.

One exception, for adding machines: a proof you accepted a host key with counts
**30 minutes** for accepting further host keys, and for nothing else.

Keys accepted while Danbyte kept no SSH login asked nobody. The first login that is
saved says how many there are, with a link to them in the change log.

Wrong passwords and codes count as failed sign-ins, with the same limits.

Your authenticator is asked in a session that signed in with it, or in which you
added it. Lost it? An administrator clears it with
`danbyte-admin users clear-mfa <name>`.

Every time a password or key is shown, the change log saves who saw it.

## How often it asks {#how-often}

**Settings → Security → Confirm it's you**, for the whole installation:

| When | |
|---|---|
| **Always** | The default: all of the above |
| **Only before showing or sending a password or key** | The same, except for using a personal login on a host you used before. The first time on a host, at an address or with a host key still asks |
| **Never** | Never, except for changing your authenticator and for this setting |

**Ask again after (minutes)** is 5, or 1 to 60. For your authenticator and
for this setting it is never more than five.

The setting changes only how often users are asked. Also with **Never**:

- it takes the permission to reveal, use, connect or change,
- an API token needs [to be allowed](#api-tokens),
- a saved login goes only to a host whose
  [host key was accepted](../monitoring/ssh-host-keys.md#accepted-for-an-address) for
  its address,
- a personal login can be used only by its owner, and locks when someone else
  changes how the owner signs in,
- PRTG and Zabbix get no logins after someone without *reveal* changed the server,
- every reveal and every connection is in the change log.

!!! danger "What less means"
    Someone who uses a browser you left signed in, or has a copy of its cookie, can
    then see and use every saved password you may, without knowing your password.

Only a superuser changes it, in the browser: not a token, a script, the assistant
or a change set. Asking less, or a longer time, asks for a proof one last time. The
other superusers get a notification, and it is in the access log. An installation that had the question for personal logins turned off starts at *Only before showing or sending a password or key*.

**Restoring a backup** brings back the setting of the day the backup was made, with
everything else in it. Look at it after a restore.

If no superuser can confirm any more, because the identity provider doesn't say
[when someone signed in](#identity-providers), set it on the server:

```bash
python manage.py prove_its_you                      # what it is now
python manage.py prove_its_you --ask secrets --minutes 10
```

## API tokens

A token can't confirm who uses it. A tool that has to place a key still needs the
key, so a token can be allowed to **read saved passwords and keys**: a switch on the token under
**Preferences → Sign-in & keys → API tokens**, off when it is made.

- You can turn it on where you may *reveal* passwords yourself, after you confirm
  it's you. Turning it off asks nothing.
- It counts only for a token that writes live. A read-only or propose-only
  token, or a script's own, never reads one.
- It reads what you may reveal: logins of devices and shared logins, pre-shared
  keys, PPKs and keychains, and the private key of a certificate request you may
  change. Never a personal login.
- Without the switch a token can't have a kept secret **sent** either: it can't
  do any of what [asks for a proof](#prove-its-you) above. It can
  still change a machine's address. That makes the accepted key count no longer,
  so no SSH login is sent there until a person accepts it. **SNMP has no such key:
  a community or SNMPv3 login goes to whatever address is on record**, so whoever
  may change addresses, a token included, decides where it goes.
- Each read is in the change log, with the token's name.
- **Settings → Security → API tokens and saved passwords** forbids it for the whole
  installation.

An administrator sees on a person's **Access** tab which of their tokens can.
The assistant, agents and scripts can't read a stored secret in any way.

!!! warning "Upgrading to 0.22"
    Until 0.21 every token could read what its person may reveal. The upgrade
    allows the tokens that may have done so in the last 90 days: the change log
    names the person and not the token, so with several in use, all of theirs in
    that tenant. The **After an upgrade** card names them. Switch off what
    doesn't need it.

    A token refused for this gets `403` with the code `token_no_secrets`.

## Identity providers

Danbyte asks the provider for a new sign-in and checks that it happened just
now, as the same person. The provider has to say when somebody signed in:

- **OIDC**: the `auth_time` claim in the ID token. Entra ID leaves it out until
  you add it: **App registrations → Token configuration → Add optional claim →
  ID → auth_time**.
- **SAML**: `AuthnInstant`, which every provider sends. It has to honour
  `ForceAuthn`.

If the provider doesn't say, nothing is shown, and Danbyte says what is missing
and that an administrator has to add it. In the terminal you can type a login
instead.

The answer counts only in the browser window's own browser and session: the
one that asked for it.

## API

`GET /api/auth/prove/` answers `method` (`password`, `totp`, `sso` or empty),
`provider`, `seconds_left` and `said`, why the last sign-in at the provider
confirmed nothing. `POST` it a `password` or a `code`. Only a browser
session can call it. An endpoint that needs the proof answers `403` with the
code `proof_required`; `to` says what for, `counts` how long.
`GET` and `PUT /api/deployment/prove/` read and set how often it asks: `ask` (`always`,
`secrets`, `off`) and `minutes`.
