---
icon: lucide/key-round
---

# Single sign-on (SSO)

People sign in with your identity provider, such as Entra ID, Okta, Keycloak or Google Workspace. Danbyte speaks OpenID Connect (OIDC) and SAML 2.0. Passwords in Danbyte and [LDAP](sign-in.md#company-directory-ldap-active-directory) go on working beside it.

Which one to choose? OIDC, when the provider has both.

## Add a provider with OIDC {#add-an-oidc-provider-example-microsoft-entra-id}

The names are those of Microsoft Entra ID.

1. In Danbyte, open [**Settings → Sign-in → Single sign-on → Identity providers**](../reference/app-settings.md#sign-in-providers) and press **Add provider**. Write a name and a **slug**, such as `entra`. The slug is part of an address and shouldn't be changed later.
2. In Entra, open **App registrations → New registration**. Choose accounts in your organization only. As redirect address for **Web**, use the one Danbyte shows:

    `https://<danbyte>/api/auth/sso/<slug>/callback/`

3. Under **Certificates & secrets**, make a client secret.
4. Under **Token configuration**, add the claims `auth_time` and, for groups, `groups`.
5. Fill in Danbyte's form and save:

    | Field | Value |
    |---|---|
    | Issuer | `https://login.microsoftonline.com/<tenant id>/v2.0` |
    | Client ID | The application's ID |
    | Client secret | The secret's value. It is never shown again |
    | Scopes | `openid email profile` |

6. Sign in with it in a private window.

`auth_time` is needed to [confirm that it's you](../access/prove-its-you.md) before a stored password is shown.

With **Keycloak**, make a confidential client. The issuer is `https://<keycloak>/realms/<realm>`.

## Add a provider with SAML {#saml-20}

1. Add the provider in Danbyte with the protocol SAML and save it. It then shows its **Reply URL** and **Identifier**.
2. In Entra, open **Enterprise applications → New application → Create your own application**, then **Single sign-on → SAML**. Fill in the two values.
3. Make sure that it sends the mail address, the name and, if you want, groups.
4. Copy **App Federation Metadata Url** into **Metadata URL of the identity provider** in Danbyte, and save.
5. In Entra, choose who may use the application.

Danbyte reads the rest from that address, and again every hour, so a new signing certificate is no problem. Without internet access, fill in the entity ID, address and certificate yourself. Then you must also change the certificate yourself.

!!! note "A provider in your own network"
    An issuer or metadata address in a private network works, and writes a warning to the log. To stop the warning, allow it under [**Settings → Network → Allowed internal addresses**](../reference/app-settings.md#network-allowed).

## Who gets an account {#provisioning}

With **just-in-time provisioning** on, which it is by default, an account is made the first time somebody signs in. With it off, only people you have added can.

People get the provider's tenant and their mapped groups.

### Accounts you already have {#linking-an-existing-account}

An existing account is used when the username matches, or the mail address if the provider says that it is verified. It is **refused** when the account:

- has a password in Danbyte,
- belongs to another provider,
- is a superuser or administrator, or [can make superusers](permissions.md#grant-superuser),
- for a provider of one tenant: also reaches other tenants.

To give an administrator single sign-on, take the administrator rights away, let the person sign in once, and give them back.

When you replace a provider, delete the old one. Its people can then be found again by the new one.

## Groups {#group-mapping}

On a saved provider, add a line for each group: what the provider sends, and the group in Danbyte. Entra sends the group's **object ID**, Keycloak and Okta mostly its name. The groups are set at each sign-in, and only those with a line count.

A line can also make its members **superusers**. It never takes that away again. For one site's own IT, use the site's **Access** tab. See [From AD or SSO](../access/local-it.md#from-ad-or-sso).

When superusers sign in with a provider, or a line makes them, only somebody who [can make superusers](permissions.md#grant-superuser) can change the provider's address, certificate, protocol, tenant or groups claim.

## Hide the password form {#hiding-the-local-sign-in-form}

When everybody uses single sign-on, turn on **Hide username and password on the sign-in page** under [**Settings → Sign-in → Single sign-on → Local sign-in**](../reference/app-settings.md#sign-in).

You can still get in when the provider is down: use the link **Sign in with a local account**, or `/login?local=1`. LDAP uses the same form.

## If it doesn't work

| You see | Look at |
|---|---|
| The provider refuses the redirect address | It must be the same to the letter, with `https` and the slug |
| Signed in, but nothing can be seen | No group is mapped, or the provider sends no groups |
| *Refused* for an existing account | [Accounts you already have](#linking-an-existing-account) |
| *This sign-in was not started in this browser* | Start on Danbyte's own sign-in page, and finish within ten minutes. Open Danbyte with the same address as in the **Reply URL**. The browser must allow cookies |
| It stopped working after a while, with SAML | The certificate was changed. Use the metadata address |

The second factor is the provider's job. Danbyte doesn't ask for its own.

How it works inside: [Users and permissions: how it works](../architecture/access.md#single-sign-on).
