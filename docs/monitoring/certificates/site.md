---
icon: lucide/globe
---

# Certificates: Danbyte's own

The certificate that browsers see when they open Danbyte is under **Settings → Network → Site certificate**. Only a
superuser can change it. The card shows the certificate in use, its names and when it expires.

## Get one from Let's Encrypt or your own CA {#from-acme}

1. Turn on a [secret store](../../access/secret-store.md). The private key is kept there between renewals.
2. Press **Replace certificate → Get from Let's Encrypt or another CA**.
3. Pick **Let's Encrypt** and enter your email, or pick an [issuer](request.md#issuers-acme-automated-issuance) you
    added.
4. Enter the **Names**. A public CA takes no IP addresses.
5. Choose the challenge and start.

| Challenge | Needs |
|---|---|
| **HTTP-01, over port 80** | The CA reaches Danbyte on port 80 under each name. For Let's Encrypt that is from the internet |
| DNS-01 | An issuer with [automatic DNS](request.md#publishing-the-challenge). Danbyte needn't be reachable |

Danbyte installs the certificate and renews it by itself.

### Names and nginx {#http-01-and-host-names}

- With the nginx file of the installer you do nothing. In your own, send `location /.well-known/acme-challenge/` on port
  80 to Danbyte, for all the names.
- To open Danbyte under a name, it must also be in `ALLOWED_HOSTS`. For the certificate alone it needn't be.

## Use a certificate you have {#upload}

Press **Replace certificate → Upload certificate** and paste the certificate, its private key and the chain. Danbyte checks that they belong
together and are in date.

## Self-signed {#self-signed}

Press **Replace certificate → New self-signed certificate** and check the names. It is valid for 825 days. Browsers show
a warning until users trust it.

**Renews by itself** is on from the start. Danbyte makes a new one when fewer than 30 days are left.

## If it isn't installed {#the-sites-own-certificate}

A small service on the server, `danbyte-tls.path`, installs the certificate in nginx. The card has a row **Installation** when
something is wrong or not finished.

| The card says | What to do |
|---|---|
| **waiting for the server** | Wait some seconds |
| **older certificate installed** | The last one you saved isn't the one in nginx. Save it again |
| **installation failed** | Read the reason below it. nginx uses the old certificate |
| **not set up** | Run `sudo ./install.sh --host-only` once, from the unpacked release bundle. Until then, install by hand with `danbyte tls install deploy/nginx/certs/` |
| **folder is read-only** | Run the `chown` command the card shows |

If nginx uses files from certbot, Danbyte leaves them alone. Renew those with certbot.

On the server, `manage.py site_certificate` does the same with `status`, `self-signed`, `upload` or `acme`.

Turn on **Expiry alert**, and Danbyte alerts before its own certificate expires. The alerts are in the tenant you are in, and the certificate is one of its
[watched endpoints](../certificates.md#watched-endpoints).
