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

## Tokens, scripts and the assistant

They can't prove it, whoever they act for, so they get no stored secret: the
request is refused with `403` and the code `browser_only`. A script reads the
secret store itself, with a login of its own there.

!!! warning "Upgrading to 0.22"
    An API token could call `reveal`, `reveal-psk`, `reveal-ppk` and
    `private-key` until 0.21. A push tool that fills in `<keychain:NAME>` that
    way has to get the key from the secret store instead.

    With **Vault** or **Azure Key Vault**, give the tool its own read access to
    the tenant's folder. The refs are `routing-keychains/<id>` and
    `fhrp-groups/<id>`. The **local** store has no access from outside: keep
    those keys in the tool, or move Danbyte to an external store.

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
