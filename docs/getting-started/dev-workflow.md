---
icon: lucide/wrench
---

# Dev workflow

Everyday commands for work on Danbyte. To set up a checkout, see [From source](from-source.md).

| Service | Port | |
|---|---|---|
| `make frontend-dev` | 3000 | Open this one in the browser |
| `danbyte-backend` | 8000 | Django. Loads changes by itself |
| `danbyte-workers`, `danbyte-fastlane`, `danbyte-scheduler` | | Background work. Restart them after a change |
| `danbyte-docs` | 8001 | These pages |
| `danbyte-infra` | 5432, 6379 | PostgreSQL and Redis in Docker |

## The loop {#the-most-common-loop}

```bash
make up                                         # all but the frontend
make frontend-dev                               # in a second terminal
make workers-restart scheduler-restart          # after a change in background work
make backend-logs                               # what Django says
make migrate                                    # after pulling
```

Before you hand something in:

```bash
.venv/bin/python manage.py test <app>.<module>  # the tests of what you touched
.venv/bin/python manage.py makemigrations --check
.venv/bin/ruff check <files>
cd frontend && npm run build && npm run typecheck && npm test
```

Build before `typecheck`: it writes `routeTree.gen.ts` again.

## Demo data {#demo}

```bash
make seed-demo                                       # prefixes, devices, monitoring
.venv/bin/python manage.py seed_demo --wipe          # again from the beginning
.venv/bin/python manage.py seed_dc_test --wipe       # a hall with 100 racks and 1,100 cables, for the 3D view
```

## Begin with an empty database {#reseeding-from-scratch}

!!! danger "This deletes everything in it"
    Only on your own machine. Never delete migrations that are committed: installations in use have run them.

```bash
make down
sudo -u postgres psql -c "DROP DATABASE danbyte;"
sudo -u postgres psql -c "CREATE DATABASE danbyte OWNER danbyte;"
make migrate bootstrap seed-demo
make up
```

## Docs {#docs-while-you-work}

`make docs-up` shows them at `http://localhost:8001` and follows your changes. After a change in `zensical.toml`, run `make docs-restart`. How to write them is in [Visual language](../design/visual-language.md#docs).

To make a release, see [Releases](../architecture/releases.md).
