---
icon: lucide/file-badge
---

# Certificates: how it works

How [Certificates](../monitoring/certificates.md) is built, and why. For developers of Danbyte. The modules are in
`monitoring/`, unless another is named.

| Module | What it does |
|---|---|
| `danbyte_checks/tls_cert.py` | Reads the chain. Shared with Outposts |
| `certificates.py` | Stores what was read or uploaded, and links each to its CA |
| `cert_expiry.py`, `cert_drift.py`, `cert_digest.py` | Alerts and the email |
| `watched_endpoints.py` | Reads names that have no IP address |
| `csr.py`, `acme_engine.py`, `acme_trust.py`, `acme_renew.py` | Requests and ACME |
| `secret_store*.py`, `secret_refs.py` | The secret store |
| `core/site_tls.py` | Danbyte's own certificate |

## What a row is {#identity-and-renewal}

A certificate is its bytes, so the SHA-256 fingerprint is its identity, per tenant. A renewal has other bytes and is a
new row. The facts of a row are never written again.

The row holds what is true of the certificate everywhere. What depends on the server is on the *binding*: the address,
port and server name, the place in the chain, and whether that chain could be verified. The same intermediate can be
sent by one server and missing on another.

Bindings hang on the IP address, not on a Service. Services are only there when somebody made them, and an inventory
with hidden gaps is worse than none.

Bindings are never deleted, only stale. They aren't in the change log, because `last_seen` moves on each reading.

### No private key

`contains_private_key_material` is asked before the PEM is parsed, and by the model again on save. No code path can
store a key on a certificate, whoever calls it.

## Reading what isn't trusted {#reading-a-certificate-you-dont-trust}

There are two passes:

1. A normal handshake that verifies.
2. Only if that fails, one that doesn't, to read the chain. The result is marked as not verified, with the reason of the
    first.

The second uses a context of its own that is never reused. Turning verification off from the start would make a bad
reading look like a good one. A reading without a chain writes nothing.

`target_allowed` refuses loopback, link-local and multicast. Private addresses follow the policy of the check engine.

## Links to the CA {#certificate-authorities-and-chains}

A certificate's *authority key identifier* is the *subject key identifier* of its CA. When they are missing, the
issuer's name is compared. Links are made in both directions, so the order in which they arrive doesn't matter.

## Alerts {#the-alert-is-about-the-endpoint-not-the-certificate}

The key of an alert is the endpoint, not the certificate. If it were the certificate, each renewal would leave an alert
on a row nobody uses, and nothing could close it. Now the question is *what does this endpoint have now?*, and the
answer after a renewal closes it.

- Only the end of the chain alerts. A CA above it would double each alert.
- A stale binding raises nothing. A server that is gone has its own alert.
- A certificate that is assigned but never seen alerts on the assignment (`cert-expiry-sot:`), at the primary address of
  the object. Once it is seen, the endpoint takes over.
- Another certificate than the assigned one is `cert_mismatch`. It is read only. *Accept served* is the only thing that
  writes.

A watched endpoint has no `IPAddress`, so it makes a certificate row but no binding. Its alert hangs on the endpoint
(`Alert.watched_endpoint`, `target_ip` is null). When a check on an address reads the same certificate at the same port
and name, only that check alerts. A read that fails keeps the last certificate, so its expiry isn't missed.

## ACME {#the-issuance-flow}

- The account key is an ECDSA key in the secret store. Without a store, registering fails.
- Finalizing asks the CA for up to 90 seconds, so it runs on a worker and answers 202.
- A renewal uses the same CSR. The rule is a part of the lifetime (`RENEW_AFTER_FRACTION`, 2/3), so that it fits both 24
  hours and 90 days. One that is on its way isn't started twice.
- DNS publishers implement `ChallengePublisher`. Built in are RFC2136 and GSS-TSIG. The GSS part follows dnspython's API
  and hasn't been tested with a real domain controller.
- The CA's text is foreign. Control characters are removed, its length is limited, and it is shown as plain text.
- The directory URL doesn't go through the outbound guard. An internal CA on a private address is the normal case, and
  only who may add or change issuers sets it.

### What is trusted

First `REQUESTS_CA_BUNDLE` or `CURL_CA_BUNDLE`, else the system's store, else `certifi`, and always the issuer's own CA
certificate as well. It is added and never replaces the others: a root that is pasted can't silently drop the public
ones.

`requests` wants a file. It is written to `<tmp>/danbyte-acme-trust-<uid>/<sha256>.pem`, in a folder with mode 0700 that
is never a link, first under another name and then renamed. Workers can't see half a file. It is deleted after a day
without use.

## The site's own certificate {#the-sites-own-certificate}

The app never has root and never touches nginx. It writes the pair and a stamp into `deploy/nginx/certs/`. The root unit
`danbyte-tls.path` sees the stamp and runs a copy of `scripts/danbyte-tls-apply.sh` that root owns, in
`/usr/local/libexec/danbyte/`. The one in the app's folder is never run, because the service account could change it.

The script checks the pair, keeps the old one, installs it, runs `nginx -t` and reloads. If nginx refuses, the old pair
comes back. It takes the paths only from Danbyte's own site in the nginx configuration. The result is in
`/var/lib/danbyte-tls/applied.json`.

A key goes through memory and into one file with mode 0600. It is never on a row or in an answer.

### The path for HTTP-01

A middleware answers `/.well-known/acme-challenge/<token>` before Django looks at the host name. Else each new name had
to be in `ALLOWED_HOSTS` before it could get its certificate. The exception is narrow:

- only `GET` and `HEAD`;
- only a token of 22 to 128 characters of base64url;
- only the answer of a challenge that is open now. All others are a 404, and nothing can be listed.

## The secret store {#what-lives-in-the-store}

Every secret has a folder and the id of its row. `MANAGED_SECRETS` in `secret_refs.py` is the list.

- It is one choice for the installation, never per tenant: where private keys are is a decision of the organisation.
- Each row remembers which store took its secret (`secret_provider` and others). That is why changing the store breaks
  nothing. A row without it is looked for in all stores.
- A reference that could leave the tenant's folder (`..`, a leading `/`, empty or encoded parts) is refused at the
  store, not only in the form. A row that was written by hand is refused too. One token serves all tenants, so Vault
  can't do this for us.
- In the local store the secret goes in the same transaction as its row. In the others it is deleted after the commit,
  so a delete that is rolled back keeps it.
- Vault is reached directly, without the outbound guard, because an administrator of all tenants sets the address.

Azure needs only three REST calls, so there is no Azure package. Names there allow only letters, digits and hyphens, so
they are `danbyte-<tenant>-<ref>-<digest>`. A deleted name can't be written again; Danbyte recovers it and writes a new
version. The token is kept until five minutes before it ends.
