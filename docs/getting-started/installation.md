---
icon: lucide/download
---

# Installation

One command installs Danbyte on a new Ubuntu or Debian server. It takes a few minutes. To run it in containers, see [Docker](docker.md).

| To | See |
|---|---|
| Choose a server | [Sizing](sizing.md) |
| Install without internet access | [Offline](#offline) |
| Change where or how it installs | [Installer options](../reference/installer.md) |
| Build it from the source code | [From source](from-source.md) |
| Look after it later | [Run the server](run-the-server.md) |

## What you need

- A server with Ubuntu or Debian, x86-64.
- 2 vCPU, 4 GB of memory and 30 GB of disk, for up to 500 devices. For more, see [Sizing](sizing.md).
- A name in DNS for it, such as `danbyte.example.com`.
- The right to run commands as root.

The installer adds PostgreSQL, Redis, nginx and everything else.

## Install

1. Run this with your own name:

    ```bash
    curl -fsSL https://danbyte.net/install.sh | bash -s -- --host danbyte.example.com
    ```

2. Write down the **admin password** it shows at the end.
3. Open `https://danbyte.example.com/` and sign in as `admin`. The browser warns about the certificate, because it is self-signed.
4. Change the password under [**Preferences → Sign-in & keys → Password**](../reference/app-settings.md#prefs-password).
5. Remove `DJANGO_SUPERUSER_PASSWORD` from `/opt/danbyte/danbyte/.env`.
6. Follow the [first-time setup](../features/onboarding.md) that opens.

This installs the latest release. For another one, put its number before `bash`:

```bash
curl -fsSL https://danbyte.net/install.sh | DANBYTE_VERSION=0.21.1 bash -s -- --host danbyte.example.com
```

### Without internet access {#offline}

1. On a machine with internet access, download the bundle and its checksum from the
   [latest release](https://github.com/danbyte-net/danbyte/releases/latest), and check it:

    ```bash
    sha256sum -c danbyte-<version>-linux-x86_64.tar.gz.sha256
    ```

2. Copy it to the server and unpack it as root:

    ```bash
    sudo tar xzf danbyte-<version>-linux-x86_64.tar.gz
    cd danbyte-<version>-linux-x86_64
    sudo ./install.sh --host danbyte.example.com
    ```

`postgresql`, `redis-server`, `nginx` and `bubblewrap` aren't in the bundle. Point `apt` at a local mirror, or install them first.

## Get a real certificate

Open [**Settings → Network → Site certificate**](../reference/app-settings.md#network-certificate). Get one from Let's Encrypt, or upload your own. See
[The site's own certificate](../monitoring/certificates/site.md).

## Check it {#security-checklist}

- `https://danbyte.example.com/api/health/` answers `"status": "ok"`.
- The admin password is changed and is no longer in `.env`.
- Port 8000 can't be reached from other machines. Only nginx can.
- PostgreSQL and Redis can only be reached from the server itself.
- `.env` belongs to `danbyte` and has mode `600`.
- [Backups](backup-restore.md) go to another machine.

!!! warning "Keep `.env` safe"
    Copy it to another place. Without its `MONITORING_SECRET_KEY` nobody can read your backups or the passwords stored in Danbyte. Never replace the key,
    [rotate it](../reference/settings.md#rotating-the-monitoring-key).

More about protecting the server is in [Hardening](hardening.md).

## If it goes wrong

| You see | Do this |
|---|---|
| The page doesn't open | `sudo -iu danbyte danbyte status` shows which service is stopped |
| *Bad Request (400)* | The name you use isn't in `ALLOWED_HOSTS` in `.env` |
| Checks never run | [The scheduler is not running](run-the-server.md#scheduler-not-running) |

Run the installer again after fixing something. It keeps `.env` and the data, and [upgrades](upgrading.md) when the bundle is newer.
