---
icon: lucide/code
---

# Install from source

Installs Danbyte from the source code on a new Ubuntu or Debian server. Most people should use the [installer](installation.md) instead.

To work on Danbyte itself, see [Dev workflow](dev-workflow.md).

## 1. Packages and the account

```bash
sudo apt update && sudo apt install -y postgresql redis-server git curl nginx bubblewrap
curl -LsSf https://astral.sh/uv/install.sh | sh
sudo adduser --disabled-password --gecos "Danbyte" --home /opt/danbyte danbyte
sudo loginctl enable-linger danbyte
sudo install -d -o danbyte -g danbyte -m 755 /var/log/danbyte
```

`enable-linger` starts the services when the server starts, without anybody signing in.

## 2. The database

The passwords and keys on this page are made in your browser when it loads, and each block uses the same ones. Write them down.

<button type="button" data-secret-regen>↻ Make new ones</button>

```bash
sudo -u postgres psql <<SQL
CREATE ROLE danbyte LOGIN PASSWORD 'GENDBPASSWORD';
CREATE DATABASE danbyte OWNER danbyte;
SQL
```

## 3. The code

Become the service account with `sudo machinectl shell danbyte@`, then:

```bash
git clone https://github.com/danbyte-net/danbyte.git ~/danbyte && cd ~/danbyte
uv python install 3.13 && uv venv --python 3.13 .venv
VIRTUAL_ENV=$PWD/.venv uv pip install --require-hashes -r requirements.lock
```

## 4. The settings

Write `~/danbyte/.env` with your own name in `ALLOWED_HOSTS`:

```ini
DJANGO_SECRET_KEY=GENDJANGOKEY
MONITORING_SECRET_KEY=GENMONITORINGKEY
DEBUG=False
ALLOWED_HOSTS=danbyte.example.com
CSRF_TRUSTED_ORIGINS=https://danbyte.example.com
DANBYTE_HTTPS=True
DB_NAME=danbyte
DB_USER=danbyte
DB_PASSWORD=GENDBPASSWORD
DB_HOST=127.0.0.1
DB_PORT=5432
REDIS_URL=redis://localhost:6379/0
DANBYTE_LOG_DIR=/var/log/danbyte
DJANGO_SUPERUSER_USERNAME=admin
DJANGO_SUPERUSER_EMAIL=admin@example.com
DJANGO_SUPERUSER_PASSWORD=GENADMINPASSWORD
```

```bash
chmod 600 ~/danbyte/.env
```

## 5. Build and start

```bash
.venv/bin/python manage.py migrate
.venv/bin/python manage.py bootstrap
make frontend-install frontend-build collectstatic
make install-services install-prod-services
systemctl --user enable --now danbyte-web danbyte-ws danbyte-frontend-prod danbyte-workers danbyte-fastlane danbyte-scheduler
```

`bootstrap` makes the first tenant and the user `admin`. It stops when the password is too short or too common.

## 6. nginx and the certificate

Do this from your own account:

```bash
sudo git clone https://github.com/danbyte-net/danbyte.git /root/danbyte-src
sudo make -C /root/danbyte-src host-sync APP=/opt/danbyte/danbyte HOST=danbyte.example.com
```

!!! warning "Never run root steps from the application's directory"
    The account `danbyte` can write in `/opt/danbyte/danbyte`. A file changed there would run as root. Use a copy that root owns.

Do it again from the new release after each [upgrade](upgrading.md).

## 7. Finish

Open `https://danbyte.example.com/`, sign in as `admin`, and go on with [step 4 of the installation](installation.md#install).

## DWG drawings {#dwg-converter}

A source checkout has no converter for DWG files. Build it as the service account:

```bash
sudo apt install build-essential pkg-config curl xz-utils file bubblewrap
make cad-tools
make restart
```

It downloads LibreDWG from `ftp.gnu.org` and checks it. `GNU_MIRROR=<url>` uses another mirror, and `LIBREDWG_TARBALL=<path>` a file you already have.

To use another converter, or none, see [`DANBYTE_CAD_CONVERTER`](../reference/settings.md#cad-drawings-danbyte_cad_converter).
