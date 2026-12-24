---
icon: lucide/file-badge
---

# Certificates API

The endpoints behind [Certificates](../../monitoring/certificates.md), under `/api/monitoring/`. Every field with its
type is in the [OpenAPI reference](../api.md) on your own Danbyte. This page has the rules and limits that one can't
say.

## Certificates

| Call | What it does |
|---|---|
| `GET certificates/` | The list. Filters below |
| `POST certificates/` | Uploads one: `pem`, `name`, `notes`. 201 when it is new, 200 when it was there already |
| `POST certificates/import-bundle/` | `pem` with several certificates |
| `PATCH certificates/<id>/` | Only `name` and `notes`. Others are ignored |
| `GET certificates/<id>/chain/` | From the certificate up to its root |
| `GET certificates/authorities/` | The CAs, with how many each has issued |
| `GET certificates/health/` | The counts by expiry |

A PEM with a private key is a 400, and nothing is stored.

| Filter | |
|---|---|
| `expiring_in_days=N` | Expires within N days, or has expired |
| `expired`, `self_signed`, `assigned`, `is_ca` | `1` or `0` |
| `origin` | `observed`, `uploaded` or `both` |
| `issued_by` | The id of a CA |
| `search` | Subject, issuer, name, or the start of the fingerprint |

## Where they are used

| Call | What it does |
|---|---|
| `GET certificate-bindings/` | Which server used which certificate. Filters: `certificate`, `target_ip`, `endpoint_key`, `leaf` and `stale` |
| `certificate-assignments/` | Which certificate an object should have. `object_type` is `api.device`, `api.virtualmachine` or `api.ipaddress`, with `object_id` |
| `POST certificate-assignments/accept-served/` | `binding`. Makes the certificate in use the right one |
| `watched-endpoints/` | Host names that are read without an IP address |

## Requests and ACME

| Call | What it does |
|---|---|
| `POST certificate-requests/` | Makes the key and the CSR. The answer has the private key. 400 without a secret store |
| `GET certificate-requests/<id>/csr/` | The CSR |
| `GET certificate-requests/<id>/private-key/` | The private key again. Needs *change*, and a user who proves who they are or a token that may read stored secrets |
| `POST certificate-requests/<id>/import-issued/` | `pem` |
| `POST certificate-requests/<id>/acme-order/` | `issuer` and `challenge_type`, `dns-01` or `http-01` |
| `POST certificate-requests/<id>/acme-finalize/` | `order`. 202, it goes on in the background |
| `POST certificate-requests/<id>/acme-issue/` | `issuer`. All of it, for an issuer with automatic DNS |
| `issuers/`, `POST issuers/<id>/register-account/` | The CAs |
| `GET acme-orders/` | Read only |

When the CA is the cause, the answer is a 502 with a `code`:

| `code` | Means |
|---|---|
| `acme_tls_untrusted`, `acme_tls_hostname`, `acme_tls_expired`, `acme_tls_handshake` | The CA's own certificate is the problem |
| `acme_dns`, `acme_refused`, `acme_timeout` | It can't be reached |
| `acme_ca_refused` | The CA said no, with its reason |
| `acme_ca_error`, `acme_not_acme` | It failed, or isn't an ACME server |

A 400 names the field of the issuer to correct.

## Many at once

`certificates/`, `certificate-requests/` and `issuers/` have `bulk-update/` and `bulk-delete/`. With `dry_run` nothing
is deleted, and the answer says what would be. On requests and certificates only `notes` can be changed; on issuers
`enabled`, `contact_email` and `verify_tls`.

## Days before an alert {#alert-limits}

`PATCH settings/`, for an administrator of the tenant:

| Field | Default |
|---|---:|
| `cert_expiry_alerts_enabled` | `true` |
| `cert_expiry_warning_days` | 30 |
| `cert_expiry_critical_days` | 7 |
| `cert_binding_stale_days` | 7 |
