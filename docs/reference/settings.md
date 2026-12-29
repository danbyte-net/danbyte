---
icon: lucide/settings-2
---

# Settings on the server {#settings}

What you can put in `.env` on the server. Most things are set in Danbyte itself, see [Settings in Danbyte](app-settings.md). You rarely need more than the first table.

After a change, restart Danbyte with `danbyte services restart`. With Docker, run `docker compose -f docker-compose.prod.yml --env-file .env up -d`. A value that can't be used stops the service, and its log names the variable.

## The most used {#environment-variables}

| Variable | Default | What it is |
|---|---|---|
| `ALLOWED_HOSTS` | `localhost,127.0.0.1` | Names and addresses people use for Danbyte, with commas {: #hosts } |
| `CSRF_TRUSTED_ORIGINS` | | The same with `https://`, and the port if it isn't 443 |
| `DANBYTE_HTTPS` | `False` | `True` when people come over HTTPS. The installer sets it {: #tls-transport-hardening-danbyte_https } |
| `DJANGO_SECRET_KEY` | | Signs sessions. A new one signs everybody out |
| `MONITORING_SECRET_KEY` | | Encrypts stored passwords. [Never just replace it](#rotating-the-monitoring-key) |
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | `127.0.0.1`, `5432`, `danbyte` | The [database](#database-postgres-only) |
| `REDIS_URL`, `REDIS_PASSWORD` | | [Redis](#redis-redis_url-redis_password-redis_socket) |
| `WEB_CONCURRENCY` | 2 for each CPU and 1 more, at most 8 | [Web workers](../getting-started/run-the-server.md#web-workers) |
| `RQ_WORKERS` | 8, with Docker 4 | [Background workers](../getting-started/run-the-server.md#background-workers) |
| `DANBYTE_LOG_DIR` | | Folder for log files. Empty writes to the journal {: #logging } |
| `DANBYTE_BACKUP_DIR` | `danbyte-backups` beside the application | Folder of the local [backup target](../getting-started/backup-restore.md#targets) |
| `DANBYTE_SSRF_ALLOWLIST` | | [Internal addresses](#outbound-requests-ssrf-guard) that Danbyte may connect to |
| `DEBUG` | `False` | Only `True` on a development machine {: #debug-default-closed } |

!!! warning "Signing in leads back to the sign-in page"
    `DANBYTE_HTTPS` is `True`, but you use `http://`. Use HTTPS, or set it to `False`.

## Database {#database-postgres-only}

Danbyte needs PostgreSQL 15 or later.

| Variable | Default | What it does |
|---|---|---|
| `DB_CONN_MAX_AGE` | `60` | Seconds a web worker keeps its connection. `0` makes a new one each time |
| `DB_LOCK_TIMEOUT` | `10` | Seconds to wait for something that somebody else is saving. Then the user is asked to try again {: #waiting-for-a-row } |
| `DB_JIT` | `off` | `on` leaves it to the server {: #jit } |

**With PgBouncer** in transaction mode, set `DB_LOCK_TIMEOUT=0` and `DB_JIT=on`. Then turn JIT off in the database: `ALTER DATABASE danbyte SET jit = off;`

### How many connections {#persistent-connections}

Set `max_connections` in PostgreSQL to at least the sum of these. It is 100 unless you change it.

- the web workers and the background workers,
- one for each `danbyte-fastlane` worker,
- 20 for live pages, jobs, backups and upgrades.

### Make PostgreSQL faster {#tuning-postgresql}

For a large installation, set these in `postgresql.conf` and restart PostgreSQL. With Docker, give them to the service `postgres` as `postgres -c shared_buffers=2GB`.

| Setting | Begin with |
|---|---|
| `shared_buffers` | A quarter of the memory |
| `effective_cache_size` | Half of the memory |
| `work_mem` | `16MB` |
| `maintenance_work_mem` | `256MB` |
| `random_page_cost` | `1.1` with SSDs |

### Find slow queries {#finding-slow-queries-with-pg_stat_statements}

1. Put `shared_preload_libraries = 'pg_stat_statements'` in `postgresql.conf` and restart PostgreSQL.
2. Turn it on, in the database `postgres` and **not** in Danbyte's. Otherwise your backups can't be restored:

    ```bash
    sudo -u postgres psql -d postgres -c 'CREATE EXTENSION IF NOT EXISTS pg_stat_statements'
    ```

3. After some time, see what takes longest:

    ```sql
    SELECT round(total_exec_time) AS ms, calls, round(mean_exec_time::numeric, 1) AS mean_ms,
           left(query, 120) AS query
    FROM pg_stat_statements
    WHERE dbid = (SELECT oid FROM pg_database WHERE datname = 'danbyte')
    ORDER BY total_exec_time DESC
    LIMIT 10;
    ```

## Redis {#redis-redis_url-redis_password-redis_socket}

| Variable | Default | What it is |
|---|---|---|
| `REDIS_URL` | | `redis://host:port/db`, `rediss://…` for TLS, or `unix:///path/redis.sock?db=0` |
| `REDIS_SOCKET` | | Path of a socket, in place of `REDIS_URL` |
| `REDIS_HOST`, `REDIS_PORT` | `localhost`, `6379` | When neither of these is set |
| `REDIS_USERNAME`, `REDIS_PASSWORD` | | The login. In `REDIS_URL`, write `@` as `%40` |
| `RQ_REDIS_DB` | `0` | The database for jobs. Two installations on one Redis need different ones |

With `rediss://`, the certificate is checked against the system's CAs. For your own CA, add `?ssl_ca_certs=/path/ca.pem`. To give Redis a password, see [Hardening](../getting-started/hardening.md#redis-authentication).

## Internal addresses {#outbound-requests-ssrf-guard}

Danbyte refuses to connect to private and other internal addresses when somebody types one in a webhook, an integration, a notification channel or a tenant's mail server. Allow the ones you need, in Danbyte under [**Settings → Network → Allowed internal addresses**](app-settings.md#network-allowed) or here:

```ini
DANBYTE_SSRF_ALLOWLIST=192.168.0.0/24,10.1.2.3
```

Addresses in `100.64.0.0/10`, as Tailscale and NetBird use, count as internal too. The mail server, LDAP and sign-in provider of the whole installation, and certificate authorities, are always allowed.

### Checks {#check-engine-targets-central-runner-ssrf}

Checks may go to internal addresses. When tenants you don't know share the server, forbid it for checks from the server itself:

```ini
DANBYTE_CHECK_BLOCK_INTERNAL=True
```

The addresses in the list above are still allowed, and Outposts aren't affected.

### Your own CA {#ca-trust-for-acme-issuers-requests_ca_bundle}

For integrations: install the CA with `update-ca-certificates`, and set `REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt`. A certificate authority under [Certificates](../monitoring/certificates/request.md#private-cas-and-trust) uses the system's CAs without it.

## Stored passwords {#secrets}

`MONITORING_SECRET_KEY` encrypts the passwords and keys in Danbyte's database, and the backups. Keep a copy outside the server.
{ #what-the-monitoring-key-protects }

Where the passwords of devices are kept is chosen in Danbyte: see [Secret store](../access/secret-store.md).
{ #the-secret-store }

### Replace the key {#rotating-the-monitoring-key}

1. Put the new key **before** the old one in `.env`, with a comma, and restart everything:

    ```ini
    MONITORING_SECRET_KEY=<new>,<old>
    ```

2. Encrypt all again with the new one. You can stop it and run it again:

    ```bash
    .venv/bin/python manage.py rotate_monitoring_key --dry-run
    .venv/bin/python manage.py rotate_monitoring_key
    ```

3. Check that nothing is left. It must end without an error:

    ```bash
    .venv/bin/python manage.py rotate_monitoring_key --check
    ```

4. Take the old key out of `.env`, and restart everything.

!!! warning "Keep the old key as long as you have backups from its time"
    To restore one, put it back in the list, after the present key.

To make a new key: `python3 -c "import secrets; print(secrets.token_urlsafe(64))"`.

### The address of a connection changed {#a-stored-secret-stays-with-its-server}

When you change the host or port of a connection, or turn off its certificate check, you must type its password again. A stored one is never sent to a new place.

## Sign-in and mail {#password-reset-password_reset_enabled}

| Variable | Default | What it does |
|---|---|---|
| `PASSWORD_RESET_ENABLED` | `false` | Shows [Forgot password?](../features/sign-in.md#forgot-password-reset-by-email) |
| `PASSWORD_RESET_LINK_TIMEOUT` | `3600` | Seconds that such a link works |
| `DANBYTE_TRUSTED_PROXY_DEPTH` | | How many proxies are in front, see [Docker](../getting-started/docker.md#environment) |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`, `DEFAULT_FROM_EMAIL` | | Used when no [mail server](app-settings.md#email-server) is set in Danbyte. Also set `EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend` |
| `LDAP_LOG_LEVEL` | `WARNING` | `DEBUG` shows why a directory login fails |

## How long data is kept {#retention}

| Variable | Default | What it is |
|---|---|---|
| `MONITORING_RESULT_RETENTION_DAYS` | `30` | Each result of a check. Takes most of the disk |
| `MONITORING_TRANSITION_RETENTION_DAYS` | `365` | Each change of status |
| `MONITORING_ROLLUP_HOURLY_RETENTION_DAYS` | `30` | Figures per hour. Those per day stay |
| `MONITORING_SNMP_SAMPLE_RETENTION_DAYS` | `3` | Traffic on interfaces |
| `CHANGELOG_RETENTION_DAYS` | `730` | The change log, unless it is [set in Danbyte](app-settings.md#backups-change-log). `0` keeps all |

## Checks {#monitoring}

| Variable | Default | What it is |
|---|---|---|
| `MONITORING_GLOBAL_INTERVAL_SECONDS` | `300` | How often checks run that follow the default |
| `MONITORING_GLOBAL_ENABLED` | `True` | `False` stops all of those |
| `MONITORING_EXEC_ENABLED` | `False` | Allows [checks that run a program](../monitoring/checks.md#check-types) on the server. Also needs the next |
| `MONITORING_PLUGIN_DIR` | | Folder of the programs that may be run |
| `MONITORING_WEBHOOK_TIMEOUT` | `5` | Seconds to wait for a notification webhook |
| `MONITORING_UTIL_ALERT_THRESHOLD`, `MONITORING_UTIL_ALERT_CLEAR` | `90`, `80` | Percent at which a full prefix is reported, and when it is over |
| `MONITORING_CONCURRENCY` | `100` | Checks at the same time in one worker. For more, raise `LimitNOFILE` of the workers too |
| `MONITORING_SWEEP_CONCURRENCY` | `2000` | Pings at the same time in address discovery |
| `MONITORING_DISCOVER_SYNC_LIMIT` | `4096` | A larger prefix is discovered in the background |
| `MONITORING_SHARD_SIZE`, `MONITORING_GENERIC_SHARD_SIZE` | `2000`, `200` | Targets in one job, for ping and for others |
| `MONITORING_INFLIGHT_DEADLINE_SECONDS` | `600` | When a check that never ended is started again |
| `MONITORING_SECRETS_BACKEND` | | Python path of a store of your own for these passwords |

Those of Discovery are on [Discovery: settings](../features/discovery-settings.md#environment-variables).
{ #discovery }

## Periodic jobs {#periodic-jobs}

`DANBYTE_SCHEDULER_OFF=digest,discover` keeps those jobs off. Only use it when you manage the server by files. Otherwise use the switch under [**Jobs → Scheduled**](../features/jobs.md#switch-a-job-on-or-off), which this one overrules. `manage.py run_scheduler --list` shows the names.

To turn a job on again, remove its name and restart `danbyte-scheduler` and `danbyte-web`.

## Scripts {#scripts-danbyte_script_sandbox}

`DANBYTE_SCRIPT_SANDBOX` says how much a [script](../features/scripts.md) can reach:

| Value | A script |
|---|---|
| `auto` | Is held as tightly as the server can. The default |
| `bwrap` | Reaches only the Danbyte API. It isn't run if the server can't do that |
| `landlock` | Can also reach the network, such as your devices |
| `none` | Can read all that Danbyte can, `.env` too. Avoid it |

Except for `none`, Linux 5.13 or later is needed. `DANBYTE_INTERNAL_URL` (`http://127.0.0.1:8000`) is where scripts find the API.

## DWG drawings {#cad-drawings-danbyte_cad_converter}

| Variable | Default | What it is |
|---|---|---|
| `DANBYTE_CAD_CONVERTER` | `vendor/cad/bin/dwg2dxf` | Full path of `dwg2dxf` or of `ODAFileConverter`. `off` refuses DWG files |
| `DANBYTE_CAD_SANDBOX` | `bwrap` | `off` runs it without protection {: #converter-sandbox-danbyte_cad_sandbox } |

!!! danger "Don't turn the sandbox off without need"
    A made-up drawing could then use a fault in the converter to read Danbyte's passwords. Save the drawing as DXF instead: that needs no converter.

## Sizes of uploads {#uploads}

nginx has a limit of its own, `client_max_body_size`: 512 MB as installed, 100 MB with Docker. Raise both.

| Variable | Default | What it is |
|---|---|---|
| `DEVICE_MODEL_MAX_BYTES` | `26214400` (25 MB) | A [3D model](../dcim/device-catalog/3d.md#3d-models) {: #device-3d-models-device_model_max_bytes } |
| `MODEL_PACK_MAX_BYTES` | `536870912` (512 MB) | A [model pack](../dcim/model-packs.md) |
| `DANBYTE_VULN_IMPORT_MAX_BYTES` | `536870912` (512 MB) | A file with [vulnerability data](../features/vulnerabilities/data.md#upload-airgapped-installs) {: #vulnerability-data-uploads-danbyte_vuln_import_max_bytes } |

## Where the device library comes from {#3d-model-packs-model_pack_}

Only for a copy of the library on your own network:

| Variable | What it is |
|---|---|
| `MODEL_PACK_CATALOG_URL` | The address of `packs.json`. Copy `catalog.json`, `community.json`, `packs/` and `community/` beside it. Empty turns the library off |
| `MODEL_PACK_BACKUP_URL` | A second address with the same files, used when the first doesn't answer. Danbyte's own library has one. Yours has none until you name it here |
| `MODEL_PACK_ALLOWED_HOSTS` | Hosts that packs may come from, with commas. Replaces `library.danbyte.net` and `danbyte-net.github.io`, so name those too if you still want them |
| `MODEL_PACK_SOURCE_URL` | One more address that is allowed. At first the releases on GitHub |
| `MODEL_PACK_REDIRECT_HOSTS` | Hosts that a download may be sent on to. At first those of GitHub |

## Limits {#limits}

### Of the API {#drf}

| Variable | Default | What it is |
|---|---|---|
| `API_PAGE_SIZE` | `100` | Rows in an answer without `page_size` |
| `API_MAX_PAGE_SIZE` | `2000` | The most that `page_size` gives |
| `API_LARGE_PAGE_THRESHOLD`, `API_LARGE_PAGE_CONCURRENCY` | `1000`, `2` | Pages above this size, and how many of them a user can load at once |
| `API_MAX_TOKENS_PER_USER` | `25` | API tokens for each user |
| `API_STRICT_QUERY_PARAMS` | `1` | `0` ignores [parameters a list doesn't know](api.md#unknown-query-parameters) instead of refusing them |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:3000` | Other web pages that may use the API {: #cors } |

### Of templates and reports {#template-render-limits-danbyte_template_render_}

| Variable | Default | What it is |
|---|---|---|
| `DANBYTE_TEMPLATE_RENDER_SECONDS` | `30` | How long a template may run. Keep it under 60 |
| `DANBYTE_TEMPLATE_RENDER_MAX_CHARS` | `33554432` | The longest result |
| `DANBYTE_TEMPLATE_RENDER_MAX_ITERATIONS` | `10000000` | Steps in loops |
| `DANBYTE_RENDER_CONCURRENCY`, `DANBYTE_RENDER_TENANT_CONCURRENCY` | `2`, `3` | Templates and PDFs at the same time, for a user and for a tenant {: #renders-at-once } |
| `DANBYTE_REPORT_JOB_TIMEOUT` | `300` | Seconds a [report](../features/reports.md) in the background may take {: #pdf-reports-danbyte_report_job_timeout } |
| `DANBYTE_REPORT_JOB_KEEP` | `3600` | Seconds it can be downloaded |

### Others

| Variable | Default | What it is |
|---|---|---|
| `FLOW_REQUIREMENT_WARN_PAIRS`, `FLOW_REQUIREMENT_MAX_PAIRS` | `500`, `5000` | Flows that one [requirement](../features/application-flows.md#requirements) may make: when it warns, and the most {: #application-flow-requirements } |
| `DANBYTE_VULN_MSRC_MONTHS` | `12` | Months of [Microsoft's data](../features/vulnerabilities/mappings.md#windows-hosts-microsoft-data) to fetch, at most 36 {: #microsoft-data-window-danbyte_vuln_msrc_months } |

A search pattern (regular expression) that takes longer than a fifth of a second is stopped, and the field says so. Write it simpler.
{ #pattern-deadline }

## Security headers and scripts in pages {#security-headers}

nginx sends the headers. In a site of your own, take them from `deploy/nginx/danbyte.prod.conf.template`, with its lines `proxy_hide_header`. Otherwise they are sent twice.

`DANBYTE_CSP_MODE` is `enforce`, `report` or `off`. Use `report` when a page stops working, see [Hardening](../getting-started/hardening.md#content-security-policy).
{ #page-script-policy-danbyte_csp_mode }

The map of another tile server needs its address in the header `Content-Security-Policy`, under `connect-src`.

## Terminal in the browser {#terminal}

The [terminal](../features/device-access.md#the-in-browser-ssh-terminal) is off until an administrator turns it on. To forbid it for everybody, superusers too:

```ini
DANBYTE_TERMINAL_ALLOWED=False
```

Then restart both services that read it. This also closes the open terminals:

```bash
danbyte services restart danbyte-ws danbyte-web
```

In Docker, run `docker compose -f docker-compose.prod.yml --env-file .env up -d` instead.

| Value | |
|---|---|
| Not set, or `True` | The setting in Danbyte decides |
| `False` | The terminal is off and can't be turned on |
| Anything else, also empty | Off as well. The log says that the value isn't clear |

When you remove the line, the setting in Danbyte is as it was before.

## Upgrades and plugins

| Variable | Default | What it does |
|---|---|---|
| `DANBYTE_SKIP_BACKUP` | | `1` upgrades even when the backup before it fails {: #backups-danbyte_backup_dir-danbyte_skip_backup } |
| `PLUGINS` | | Installed [plugins](../architecture/plugins.md), with commas |
| `DANBYTE_PLUGIN_DIR` | `plugins_local` | Folder for plugins that are uploaded |

How it works inside: [Server: how it works](../architecture/server.md), [Hardening: how it works](../architecture/hardening.md).
