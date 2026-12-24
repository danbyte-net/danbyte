---
icon: lucide/file-signature
---

# Certificates: request one

Danbyte can make the private key and the request (CSR) for a new certificate. Send the request to your CA yourself, or
let Danbyte get the certificate with ACME, as from Let's Encrypt or step-ca.

A [secret store](../../access/secret-store.md) must be turned on first, because Danbyte keeps the private key.

## Send the request yourself {#requesting-a-certificate-csr}

1. Open **Governance → Certificate requests** and add one.
2. Enter the **Common name** and all names under **Subject alternative names**. Pick the **Key**.
3. Save. Copy the **Private key** and the **CSR** now.
4. Give the CSR to your CA.
5. When you have the certificate, open the request and press **Import issued**. Danbyte refuses a certificate that
    doesn't belong to the key.

You can see the private key again with **Private key** on the request. You need *change* on certificate requests, and
Danbyte asks you to [prove it's you](../../access/prove-its-you.md).

Deleting a request also deletes its private key.

## Get it with ACME {#issuers-acme-automated-issuance}

### Add the CA

1. Open **Governance → Certificate authorities** and add an issuer.
2. Enter its **Directory URL**. For Let's Encrypt it is `https://acme-v02.api.letsencrypt.org/directory`.
3. Enter a **Contact email**. Some CAs, such as ZeroSSL, also need an **EAB key id** and **EAB HMAC key**.
4. Choose how to prove that you own the names, under **DNS-01 auto-publish**. See below.
5. Save, and press **Register account**.

### Get the certificate {#the-issuance-flow}

1. Make a request as above, and open its **ACME** tab.
2. Pick the **Issuer**.
3. If the issuer has automatic DNS, press **Issue automatically**. That is all.
4. If not, pick the **Challenge** and press **Open order**. Publish what Danbyte shows, then press **Finalize**.

| Challenge | What you publish |
|---|---|
| **DNS-01** | A TXT record, `_acme-challenge.<name>` |
| **HTTP-01** | A file on the web server, under `/.well-known/acme-challenge/` |

An order waits 90 seconds for the CA. If it says *Still pending*, press **Finalize** again.

### Automatic DNS {#publishing-the-challenge}

| **DNS-01 auto-publish** | For | You enter |
|---|---|---|
| Manual | Any DNS | Nothing. You add the records |
| **RFC2136 / TSIG** | BIND, Samba, PowerDNS and Knot | **DNS server**, **Zone**, **TSIG key name**, **TSIG algorithm** and **TSIG secret** |
| **Windows AD (GSS-TSIG)** | Windows DNS | **DNS server (FQDN)**, **Zone**, **Client principal** and **Keytab path** |

For Windows, the keytab must be on the Danbyte server, with a Kerberos configuration and the package `gssapi`.

!!! note "Test Windows DNS first"
    GSS-TSIG hasn't been tested against a real domain controller. If it doesn't work for you, send the zone
    `_acme-challenge` to a server that takes RFC2136.

### Renewal {#renewal}

Certificates from an issuer with automatic DNS are renewed when two thirds of their time has passed. For one of 90 days
that is 30 days before the end, for one of 24 hours 8 hours before. Danbyte looks every four hours. The private key stays
the same.

Others are not renewed by themselves. You get the [alert](../certificates.md#expiry-alerting) before they expire.

## Your own CA {#private-cas-and-trust}

An internal CA, such as step-ca, has a certificate that nobody knows. Make Danbyte trust it in one of two ways:

- Paste its root as **CA certificate** on the issuer. For step-ca it is `root_ca.crt`, and `step ca root` prints it.
- Or install the root on the Danbyte server, with `update-ca-certificates` (Debian, Ubuntu) or `update-ca-trust` (Red
  Hat, Fedora). It then counts for all issuers.

The field takes up to ten CA certificates, 64 KB in all. A server's own certificate, an expired one and a private key
are refused.

!!! warning "Leave the check on"
    Without **Verify the CA's TLS certificate**, anyone who can answer at the CA's address can issue your certificates.

A CA on an internal address needs no entry in *Allowed internal addresses*.

## If it doesn't work {#when-the-ca-cannot-be-reached-or-trusted}

The reason is on the order, one line for each name.

| Message | What to do |
|---|---|
| The certificate of the CA isn't trusted | Add its root, see above |
| It is for another name, or has expired | Correct the **Directory URL**, or renew the CA's own certificate. Check the clocks |
| The name isn't found, or the connection is refused | Check DNS and the firewall from the Danbyte server |
| No answer | The CA didn't answer within 30 seconds |
| Not an ACME directory | Correct the **Directory URL** |
| `unauthorized … 404` | The CA didn't find your file. Check HTTP-01 on port 80 |
| `dns - no valid A records` | The name has no address in DNS |

## Permissions

The permissions are **Certificate requests** and **Certificate issuers**. Whoever may add or change issuers decides
which CA Danbyte contacts. Passwords and keys of an issuer are stored and never shown again.
