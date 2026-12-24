---
icon: lucide/terminal
---

# Makefile

For work on Danbyte. `make` alone lists all targets.

## Services {#per-service-control}

For `infra`, `backend`, `workers`, `fastlane`, `scheduler`, `docs` and `mockups`:

```bash
make backend-up        # also -down, -restart, -logs
make up                # infra, backend, workers and docs. Also down, restart, status, logs
```

`make up` doesn't start the frontend: use `make frontend-dev`.
{ #bulk-control }

| Target | What it does |
|---|---|
| `install-services` | Links the units in `services/`, turns on the timers, starts the scheduler and the fast lane {: #setup } |
| `uninstall-services`, `reload` | Removes the links, reads them again |
| `linger` | Keeps the services running when you log out |
| `retire-timers` | Removes the timers of older releases |
| `logs-file` | Follows the files in `/var/log/danbyte` |

## Django {#django-shortcuts}

| Target | What it does |
|---|---|
| `migrate`, `makemigrations`, `superuser`, `shell`, `check` | `manage.py` with the project's Python |
| `test`, `test-fast` | All tests. `test-fast` uses every core. `ARGS=` picks some |
| `test-timings` | Measures again how long each module takes, for sharing them out in CI |
| `lock`, `lock-upgrade`, `lock-check` | Writes `requirements.lock` again, with new versions, or only checks it. See [Dependencies](../getting-started/dependencies.md) |
| `sbom` | Writes [Danbyte's SBOM](../getting-started/sbom.md) |
| `cad-tools` | Builds the converter for DWG |

## Demo data {#demo}

They only add, and can be run again. Never use them on an installation with real data.

| Target | What it makes |
|---|---|
| `seed-demo` | Prefixes, devices, monitoring in the tenant `acme` |
| `seed-fabric` | A leaf and spine network with EVPN |
| `seed-floorplan-demo TENANT=<slug>` | A [floor plan](../features/floor-plans.md) |
| `seed-building-demo TENANT=<slug>` | A building with [five levels](../features/floor-plans/floors.md) |

## As root {#root-steps}

| Target | What it does |
|---|---|
| `host-sync` | logrotate, the nginx site and the unit for the certificate. `APP=` is the installation, `HOST=` the name of a new site, `ADOPT=1` replaces a site you edited |
| `install-tls-unit` | Only the unit for the certificate |
| `proxy-install`, `proxy-reload` | The [proxy for development](nginx-proxy.md) |

They refuse a folder that belongs to the service account, since what it can change must not run as root. Use a copy that root made:

```bash
sudo make -C /root/danbyte-vX.Y.Z host-sync APP=/opt/danbyte/danbyte
```
