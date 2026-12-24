---
icon: lucide/container
---

# Docker and Podman

Runs Danbyte in containers. It has everything in it: PostgreSQL, Redis and nginx too. On a server that only runs Danbyte, the [installer](installation.md) is simpler, and there the upgrade is one button.

## Install {#quick-start}

1. Get the files:

    ```bash
    git clone https://github.com/danbyte-net/danbyte.git
    cd danbyte
    cp deploy/docker/.env.example .env
    ```

2. Fill in `DJANGO_SECRET_KEY`, `MONITORING_SECRET_KEY` and `DB_PASSWORD` in `.env`. Make each one with:

    ```bash
    python3 -c "import secrets; print(secrets.token_urlsafe(64))"
    ```

3. Add the server's name to `ALLOWED_HOSTS`, and set `CSRF_TRUSTED_ORIGINS` to the address you will open, with the port:

    ```ini
    ALLOWED_HOSTS=localhost,127.0.0.1,danbyte.example.com
    CSRF_TRUSTED_ORIGINS=https://danbyte.example.com:8443
    ```

    !!! warning "Keep `localhost` and `127.0.0.1`"
        Docker asks the backend at `127.0.0.1` whether it runs. Without that address it never counts as started, and the workers and the scheduler wait for it.
4. Start it. This builds the images, which takes a while the first time:

    ```bash
    docker compose -f docker-compose.prod.yml --env-file .env up -d --build
    ```

5. Make the first administrator:

    ```bash
    docker compose -f docker-compose.prod.yml exec backend python manage.py createsuperuser
    ```

6. Open `http://localhost:8080`, or `https://localhost:8443`, which has a self-signed certificate.

With Podman write `podman-compose` instead of `docker compose`. Without root it can't use ports under 1024, so keep 8080 and 8443 and put a proxy in front.

### Use ready images {#prebuilt-images-ghcrio}

Instead of building, add `docker-compose.ghcr.yml`, and say which release in `.env`:

```bash
echo "DANBYTE_IMAGE_TAG=0.21.1" >> .env
docker compose -f docker-compose.prod.yml -f docker-compose.ghcr.yml pull
docker compose -f docker-compose.prod.yml -f docker-compose.ghcr.yml up -d --no-build
```

The images are public. The tag is the release without `v`. Always name one: without it you get `latest`, which can also be a test release.

## Settings {#environment}

| Variable in `.env` | What it is |
|---|---|
| `DJANGO_SECRET_KEY` | Signs sessions |
| `MONITORING_SECRET_KEY` | Encrypts stored passwords. Never replace it, [rotate it](../reference/settings.md#rotating-the-monitoring-key) |
| `DB_PASSWORD` | The database password |
| `REDIS_PASSWORD` | Blank for none. See [Redis](hardening.md#redis-authentication) |
| `ALLOWED_HOSTS` | The names and addresses it answers on. Always with `localhost` and `127.0.0.1` |
| `CSRF_TRUSTED_ORIGINS` | The same with `https://` in front, and the port if there is one |
| `DANBYTE_HTTPS` | `True` when TLS is in front |
| `DANBYTE_TRUSTED_PROXY_DEPTH` | How many proxies there are, with the stack's own. 1, or 2 with one in front |
| `HTTP_PORT`, `HTTPS_PORT` | 8080 and 8443 |
| `RQ_WORKERS` | [Background workers](run-the-server.md#background-workers), 4 |
| `DANBYTE_CSP_MODE` | [Script policy](hardening.md#content-security-policy) |
| `BASE_IMAGE_REGISTRY` | Where the base images come from, see [Another registry](#base-images) |

All of them are explained in `deploy/docker/.env.example`.

## What runs {#what-runs}

| Service | What it does |
|---|---|
| `web` | nginx. Pages, API, files and the documentation under `/docs/` |
| `frontend` | Draws the pages |
| `backend` | Django. Migrates the database when it starts |
| `ws` | Live pages and the SSH terminal |
| `workers` | Checks, syncs and other background work |
| `fastlane` | [Checks under a minute](../monitoring/checks.md#fast-lane) |
| `scheduler` | Starts what happens by the clock. **Without it nothing is ever checked** |
| `postgres`, `redis` | The data is in the volume `postgres_data` |

Run one job by hand with:

```bash
docker compose -f docker-compose.prod.yml exec scheduler python manage.py run_scheduler --run dispatch
```


## Behind your own nginx {#behind-your-own-nginx}

Send requests to the **HTTPS** port, 8443. The stack tells Django how the request came in, and the plain port would say `http`. You would then get endless redirects, or every change would be refused.

```nginx
# /etc/nginx/sites-available/danbyte.conf
upstream danbyte_stack { server 127.0.0.1:8443; }

server {
    listen 80;
    server_name danbyte.example.com;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl;
    http2 on;
    server_name danbyte.example.com;

    ssl_certificate     /etc/letsencrypt/live/danbyte.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/danbyte.example.com/privkey.pem;

    client_max_body_size 100m;

    # Live pages and the SSH terminal need the Upgrade headers.
    location /ws/ {
        proxy_pass https://danbyte_stack;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $http_host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_read_timeout 3600s;
    }

    location / {
        proxy_pass https://danbyte_stack;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }
}
```

In `.env`:

```ini
ALLOWED_HOSTS=localhost,127.0.0.1,danbyte.example.com
CSRF_TRUSTED_ORIGINS=https://danbyte.example.com
DANBYTE_HTTPS=True
DANBYTE_TRUSTED_PROXY_DEPTH=2
```

!!! warning "Count the proxies right"
    `DANBYTE_TRUSTED_PROXY_DEPTH` tells which address a sign-in came from. Too low, and everybody shares the proxy's address. Too high, and a client can write any address it likes.

For uploads of [backups](backup-restore.md#reverse-proxy) through this proxy, allow larger requests on `/api/backups/`.

## Upgrade {#upgrading}

The button under [**Settings → Updates**](../reference/app-settings.md#updates) is turned off here, because a container can't replace itself. Do it from the server.

Do everything in the folder with `docker-compose.prod.yml`. Nobody can use Danbyte from the moment it stops until it has started again.

1. Get the new release and build it. Danbyte runs meanwhile:

    ```bash
    git fetch --tags --force
    git checkout vX.Y.Z
    docker compose -f docker-compose.prod.yml build
    ```

2. Stop what uses the database, and save it. Without this file you can't go back:

    ```bash
    docker compose -f docker-compose.prod.yml stop scheduler workers fastlane ws backend
    docker compose -f docker-compose.prod.yml exec -T postgres sh -c 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > ~/danbyte-before.dump
    ls -lh ~/danbyte-before.dump
    ```

    An empty file means that it failed. Then start the old release again as under [Go back](#go-back), without the restore.

3. Start the new release. `backend` changes the database first, which can take up to 30 minutes, and the others wait for it:

    ```bash
    docker compose -f docker-compose.prod.yml up -d
    ```

4. Check that every service runs, and that `version` is the new one:

    ```bash
    docker compose -f docker-compose.prod.yml ps
    curl -s http://localhost:8080/api/health/
    ```

If some don't run afterwards, run `up -d` again.

**With ready images**, write `-f docker-compose.prod.yml -f docker-compose.ghcr.yml` in every command. In step 1, also change `DANBYTE_IMAGE_TAG` in `.env`, and run `pull` instead of `build`. In step 3, add `--no-build`.

### Go back {#go-back}

The old release doesn't work with a database that the new one changed, so both go back. What was changed in Danbyte after the upgrade is lost.

1. Stop the new release:

    ```bash
    docker compose -f docker-compose.prod.yml stop scheduler workers fastlane ws backend
    ```

2. Put the database back, and empty the queue of the new release:

    ```bash
    docker compose -f docker-compose.prod.yml exec -T postgres sh -c 'dropdb --force -U "$POSTGRES_USER" "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
    docker compose -f docker-compose.prod.yml exec -T postgres sh -c 'pg_restore --exit-on-error -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < ~/danbyte-before.dump
    docker compose -f docker-compose.prod.yml exec -T redis sh -c '[ -z "$REDIS_PASSWORD" ] || export REDISCLI_AUTH="$REDIS_PASSWORD"; redis-cli FLUSHALL'
    ```

3. Start the old release, here 0.21.1:

    ```bash
    git checkout v0.21.1
    docker compose -f docker-compose.prod.yml build
    docker compose -f docker-compose.prod.yml up -d
    ```

    With ready images, set `DANBYTE_IMAGE_TAG` back, then `pull` and `up -d --no-build`.

Uploaded files aren't touched by an upgrade, so they need nothing.

If the backend stops with a list of prefixes, see [Prefixes the upgrade can't repair](upgrading.md#prefixes-the-upgrade-cant-repair).

## When something doesn't work

| You see | Reason |
|---|---|
| Checks have never run | `scheduler` isn't running. If `backend` is *unhealthy*, `127.0.0.1` is missing in `ALLOWED_HOSTS` |
| Ping checks are **unknown** | The host is an unprivileged LXC container, which can't allow ping. Use a VM or a privileged container, or a TCP check {: #icmp } |
| Changes are refused (403) | The address in the browser isn't in `CSRF_TRUSTED_ORIGINS`, with `https://` and port |
| Endless redirects | Your proxy sends to port 8080 instead of 8443 |
| DWG files are refused | See [Scripts and DWG files](#script-sandbox) |
| Pages don't update by themselves | See below {: #websocket-troubleshooting } |

For live pages, read `docker compose -f docker-compose.prod.yml logs ws`:

| The log says | Reason |
|---|---|
| Nothing at all | The request never came. Check `location /ws/` in every proxy |
| `WSREJECT`, and the browser shows 4401 | The session wasn't sent on, or `ws` has another `DJANGO_SECRET_KEY` |
| `WSREJECT`, and the browser shows 4400 | The user has no tenant chosen |
| A Python error | `ws` can't reach Redis |

## Scripts and DWG files {#script-sandbox}

Scripts and the DWG converter run in a sandbox that Docker's own rules don't allow. Scripts then run with fewer walls around them, and DWG files are refused. DXF files work.

To allow it, take away Docker's rules for `workers` only. The lines are in `docker-compose.prod.yml`:

```yaml
  workers:
    security_opt:
      - seccomp=unconfined
      - apparmor=unconfined
```

Tested with Docker 29. Podman is not tested. A host without AppArmor only needs the first line.

!!! warning "Don't turn the DWG sandbox off"
    With `DANBYTE_CAD_SANDBOX=off` a bad file could reach the database password and the keys of the workers.

## Another registry {#base-images}

The base images come from ECR Public (`public.ecr.aws/docker/library`), a copy of Docker's official ones. For your own mirror, set in `.env`:

```ini
BASE_IMAGE_REGISTRY=harbor.example.com/dockerhub-proxy/library
```

It needs `postgres:17`, `redis:7`, `node:22-trixie-slim`, `nginx:1.30.9-alpine`, `python:3.13-slim` and `alpine:3.22`.

How it works inside: [Server: how it works](../architecture/server.md#containers).
