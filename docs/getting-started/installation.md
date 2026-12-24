---
icon: lucide/rocket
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
- 2 vCPU, 4 GB of memory and 30 GB of disk. That is enough for 5 people, 500 devices and 1,000 checks.
- A name in DNS for it, such as `danbyte.example.com`.
- The right to run commands as root.

PostgreSQL 15 or later, Redis and nginx come from your distribution. The installer adds them. Python and all else is in the
download.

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

The download is the latest release, and its checksum is verified. For another release, put its number before `bash`:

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

The bundle needs nothing from the internet. Only `postgresql`, `redis-server`, `nginx` and `bubblewrap` come from your distribution, so point `apt` at a
local mirror or install them first.

## Get a real certificate

Open [**Settings → Network → Site certificate**](../reference/app-settings.md#network-certificate). Get one from Let's Encrypt, or upload your own. See
[The site's own certificate](../monitoring/certificates.md#the-sites-own-certificate).

## Check it {#security-checklist}

- `https://danbyte.example.com/api/health/` answers `"status": "ok"`.
- The admin password is changed and is no longer in `.env`.
- Port 8000 can't be reached from other machines. Only nginx can.
- PostgreSQL and Redis can only be reached from the server itself. The installer leaves them so.
- `.env` belongs to `danbyte` and has mode `600`.
- [Backups](backup-restore.md) go to another machine.

!!! warning "Keep `.env` safe"
    It has the key that encrypts every password stored in Danbyte (`MONITORING_SECRET_KEY`). Without it a backup can't be read. Never replace the key,
    [rotate it](../reference/settings.md#rotating-the-monitoring-key).

More about protecting the server is in [Hardening](hardening.md).

## If it goes wrong

| You see | Do this |
|---|---|
| The page doesn't open | `sudo -iu danbyte danbyte status` shows which service is stopped |
| *Bad Request (400)* | The name you use isn't in `ALLOWED_HOSTS` in `.env` |
| Checks never run | [The scheduler is not running](run-the-server.md#scheduler-not-running) |

Run the installer again after fixing something. It keeps `.env` and the data, and [upgrades](upgrading.md) when the bundle is newer.
