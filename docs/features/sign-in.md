---
icon: lucide/log-in
---

# Users and sign-in

Adding people, their passwords and the second step when they sign in. What they may do is under [Permissions](permissions.md).

## Add somebody {#users}

1. Open **Admin → Access → Users** and press **Add user**.
2. Fill in the name and mail address.
3. Choose how they get a password:

    - **Email an invite**: they get a link and choose it themselves. This is the best way.
    - **Set a password**: you type one and tell them.

4. Pick groups and tenants, and save.

An invite needs a [mail server](email.md) and the [address of Danbyte](email.md#address-of-danbyte). To send a new link later, open the user and tick the same choice.

A password has at least 8 characters. It can't be a common one, only digits, or like the name or address.

People from a [company directory](#company-directory-ldap-active-directory) or [single sign-on](sso.md) don't need a password here, and are added when they first sign in.

## Two-factor sign-in {#two-factor-sign-in-mfa}

- **Your own:** [**Preferences → Sign-in & keys → Two-factor authentication**](../reference/app-settings.md#prefs-two-factor). Use an app that shows codes, or codes by mail.
- **Somebody else's:** tick **require two-factor sign-in** on the user. They set it up the next time they sign in.

Single sign-on doesn't ask for it: turn it on at the identity provider. API tokens don't use it.

When somebody has lost their phone, run this on the server:

```bash
danbyte users clear-mfa <user>
```

## Change your password {#changing-your-own-password}

[**Preferences → Sign-in & keys → Password**](../reference/app-settings.md#prefs-password). You are signed out everywhere else. API tokens go on working, so delete them too if you think somebody has them.

### Forgotten password {#forgot-password-reset-by-email}

With `PASSWORD_RESET_ENABLED=true` in `.env`, the sign-in page has **Forgot password?**. It sends a link that works once, for an hour. It also needs a mail server and the address of Danbyte. The page never tells whether an account exists.

Without it, an administrator sends a link from the user's page. On the server: `danbyte users passwd <user>`.

After 10 wrong passwords from one address, or 30 in all, an account can't be used for 15 minutes. `danbyte users unlock <user>` opens it.

## Company directory (LDAP / Active Directory) {#company-directory-ldap-active-directory}

People can sign in with their company password.

1. Open [**Settings → Sign-in → LDAP**](../reference/app-settings.md#sign-in) and fill in the server and how to find people.
2. Test it.
3. Add mappings from groups in the directory to groups in Danbyte.

At each sign-in a person's groups are set from the directory. Only mapped groups count.

- The tenants of those groups are added to the person.
- **Make members superusers** on a mapping does so at sign-in. It never takes it away again: do that on the user.
- To map a group to one site's IT, use the site's **Access** tab.

**Superusers and LDAP**

- A superuser can sign in with LDAP only if **Authentication** on the user is **LDAP / directory**. A user who has signed in with LDAP before has that already. Another superuser can set it on the user's form.
- If no superuser can sign in, set a password on the server: `danbyte users passwd <user>`.
- When superusers sign in with LDAP, only somebody who [can make superusers](permissions.md#grant-superuser) can change the server, its encryption, or where Danbyte searches.

## Pictures {#avatars}

Everybody can choose a color and upload a picture under **Preferences → Profile → Picture**: PNG, JPEG, GIF or WebP up to 5 MB. An administrator can remove one.
