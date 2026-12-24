---
icon: lucide/file-badge
---

# Certificates

Danbyte reads the TLS certificates your servers use, lists when each expires, and warns you in time. It can also request
new certificates from a CA.

| To | See |
|---|---|
| Request a certificate, from any CA or automatically with ACME | [Request a certificate](certificates/request.md) |
| Change the certificate of Danbyte's own website | [Danbyte's own certificate](certificates/site.md) |
| Choose where private keys are stored | [Secret store](../access/secret-store.md) |
| Use the API | [Certificates API](../reference/api/certificates.md) |

!!! danger "The list never holds a private key"
    Only the public part of a certificate is stored, the part a server shows to everyone who connects. An upload with a
    private key is refused.

    Private keys are only stored for certificates that Danbyte itself requests. They go in the
    [secret store](../access/secret-store.md), which an administrator must turn on.

## Read certificates {#the-tls_cert-check}

1. Open an IP address or a prefix and go to **Monitoring**.
2. Press **Add check** and pick **TLS certificate**.
3. Set the **Port**, 443 if you leave it. Set the **Server name** when one address has several websites.
4. Set the interval to one day, and save.

A certificate then shows under **Governance → Certificates** when the check has run. To cover many servers, use a
[policy](checks.md#where-checks-apply).

| Status | Means |
|---|---|
| **Up** | The certificate is valid and trusted |
| **Degraded** | It is expired, not valid yet, self-signed or not trusted |
| **Down** | No TLS answer |
| **Unknown** | The check is wrong, for example an address that must not be checked |

Trusted means that the Danbyte server trusts the CA. For your own CA, install its root on the server, else its
certificates are shown as not verified. Danbyte only reports this, it blocks nothing.

When a server can't be reached, nothing in the list changes. An old certificate never looks newly checked.

### A name that isn't in Danbyte {#watched-endpoints}

Under **Governance → Watched endpoints** you add a host name and port that is not one of your addresses. Danbyte reads
its certificate once a day, or as often as you set. **Accept self-signed certificate** shows a self-signed one as up.

It alerts before the certificate expires, like a certificate on one of your addresses. The alert is on the name, such as
`shop.example.com:443`. When Danbyte can't read the certificate for a week, you get an alert for that too.

A silence for one address, device or tag doesn't cover it, since it has none of them. One for the check type
*TLS certificate*, or for everything, does.

## The list {#viewing-certificates}

**Governance → Certificates** has the soonest to expire first. The same certificate on ten servers is one row, with the
number of servers in **Endpoints**.

![The list of certificates. One has expired, one is critical with 5 days left and one is a warning with 21 days left](../assets/monitoring/certificates.png)

| Tab on a certificate | What it shows |
|---|---|
| **Overview** | Names, issuer, dates and key |
| **Chain** | The CAs above it, each with its own expiry |
| **Bindings** | The servers that use it. These stop working when it expires |
| **Assignments** | Where it should be used |

A renewed certificate is a new row. The old one stays, so you can see what a server used before. A binding is stale when
it hasn't been seen for 7 days.

## Alerts before it expires {#expiry-alerting}

Alerts go through the same [rules and channels](alerts.md) as all others.

| When | Severity |
|---|---|
| 30 days before | Warning |
| 7 days before | Critical |
| Expired | Critical |
| A watched endpoint can't be read for 7 days | Warning |

- When the server gets a new certificate, the alert closes by itself.
- Only the server's own certificate raises an alert, not the CAs above it.
- A certificate that isn't used any more raises none.
- They are checked after each reading, and once a day.
- What opens at the same time comes as one message.

Change the days under [**Settings → Monitoring → Alerts → Certificates**](../reference/app-settings.md).

!!! tip "Short certificates"
    For certificates that are valid for less than 30 days, set the warning lower. Otherwise the alert never closes.

For a list by email, turn on **Send a separate email about certificates** in the
[summary email](../features/email.md#email-digest).

## Say which certificate a server should have {#source-of-truth-authoring-and-assignment}

Danbyte can warn you when a server uses another certificate than the one you planned.

1. Open a device and go to **Access → Certificates & keys**, or a VM and go to **Certificates**. On an IP address it is
    on the **Monitoring** tab.
2. Choose one that is in the list, or press **Upload**.
3. For an upload, paste the certificate as PEM or choose the file. Don't include the private key.

Good to know:

- What you set on a device or VM counts for all its addresses.
- If the server uses another certificate, you get a warning alert, and the page shows it. After a renewal, press
  **Accept served** to make the new one the right one.
- A certificate you upload and assign also raises alerts before it expires, when no check has seen it. The device or VM
  needs an IP address for that.

**Import bundle** on the list adds several certificates at once, such as a chain with its CAs.

## Permissions {#permissions}

The permissions are **Certificates**, **Certificate bindings** and **Certificate assignments**, in the group
*Monitoring*. You can only change a certificate's name and notes. If you delete one that is in use, the next reading
adds it again.

How it works inside: [Certificates: how it works](../architecture/certificates.md).
