---
icon: lucide/fingerprint
---

# Prove it's you

Before Danbyte shows a stored secret it asks who is there. A signed-in browser
is not enough: somebody else may be sitting at it.

It is asked for every stored secret:

- the password or key of a [device credential or shared credential](../features/device-access.md),
- the pre-shared key of an SSID, the pre-shared key and PPK of an IPsec
  profile, the key of an FHRP group, a routing keychain and an RPKI cache,
- the private key kept with a certificate request.

And for turning a credential Danbyte keeps into an external one, which removes
the kept secret.

## How

| Your account | You prove it with |
|---|---|
| Signed in with an authenticator | A new code from it |
| A Danbyte password, or a directory (LDAP) account | Your password |
| An identity provider (SSO) | Signing in there again, in a new window |

It counts for **five minutes**, in that browser session only: not in another
browser, and not after signing out. Using it does not make it last longer.

Wrong passwords and codes count as failed sign-ins, with the same limits.

An authenticator you add while signed in proves nothing until you have signed in
with it. Until then your password is asked.

Every time a secret is shown, the change log records who saw which one.

## API tokens

A token can't prove it. A push tool that has to place a key still needs one, so a
token can be **allowed to read stored secrets**: a switch on the token under
**Preferences → API tokens**, off when it is made.

- You can switch it on where you may *reveal* secrets yourself, after proving
  it's you. Switching it off asks nothing.
- It counts only for a token that writes live. A read-only or propose-only
  token, or a script's own, never reads one.
- It reads what you may reveal: device and shared credentials, and pre-shared
  keys, PPKs and keychains. Never a personal login or a certificate request's
  private key.
- Each read is in the change log, with the token's name.
- **Settings → Security → API tokens and secrets** forbids it for the whole
  install.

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

If the provider doesn't say, nothing is shown, and the window says why.

## API

`GET /api/auth/prove/` answers `method` (`password`, `totp`, `sso` or empty),
`provider` and `seconds_left`. `POST` it a `password` or a `code`. Only a browser
session can call it. An endpoint that needs the proof answers `403` with the
code `proof_required`.
