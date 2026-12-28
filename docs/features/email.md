---
icon: lucide/mail
---

# Email and the address of Danbyte

Danbyte sends mail for alerts, invitations, sign-in codes and summaries. It needs a mail server, and an address to put in the links.

## Set up the mail server {#email-and-outbound-delivery-deployment-wide}

1. Open **Settings → Email** and turn on **Send email**.
2. Fill in the mail server, port, security, and the username and password if it needs them.
3. Fill in the sender.
4. Press **Send test**. An error from the mail server is shown as it is.

Danbyte sends no mail without a mail server, and email can't be turned on without one.

This is for all tenants. A tenant can have its own server. The password is stored encrypted and is never shown again.

A proxy and a timeout for webhooks are under **Settings → Network → Notification channels**.

## Address of Danbyte {#address-of-danbyte}

Links in mails, chat messages and webhooks start with this address. Set it under **Settings → Network → Address of Danbyte**, with
`https://` or `http://` in front. Until it is set, messages have no links or buttons, and the card says so.

When the address you use in the browser is named in `ALLOWED_HOSTS`, one button fills it in. With a wildcard there you must type it.

An invitation or password link that an administrator sends works without it, when the administrator's own address is named in
`ALLOWED_HOSTS`.

## See what the mails look like

**Settings → Email → Preview** shows every mail Danbyte can send, with example data. **Send this email** sends one to you, with
`[Preview]` in the subject.

Mails have your logo when a login logo is uploaded under **Settings → General**. Use a PNG, because mail programs don't show SVG.

A mail to one person holds only what that person may see in Danbyte. Times are in the reader's time zone, or in the tenant's when
the mail goes to several.

## Summary email {#email-digest}

A mail each day or week with the number of addresses in each status, what went up and down, open alerts, certificates and support contracts that
end soon.

1. Open **Settings → Email** and turn on **Send a summary email**.
2. Choose daily or weekly, and the recipients.
3. Press **Send test**. It goes to your own address.

A tenant can have its own under **Own settings**.

**Send a separate email about certificates** adds a second mail with expired and expiring certificates, for example to the security
team under **Recipients for certificates**. It isn't sent when there is nothing to report.

To send one now from the server:

```bash
.venv/bin/python manage.py send_digest --tenant <slug> --force
```
