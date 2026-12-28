# Contributing to Danbyte

Thanks for helping. Bug reports, feature ideas, docs fixes and pull requests
are all welcome.

Security problems go through [SECURITY.md](SECURITY.md), never a public issue.
Everyone taking part follows the [code of conduct](CODE_OF_CONDUCT.md).

## Issues

- **Bugs:** use the bug template. Say what you did, what you expected and
  what happened, with the version (user menu or Settings → Updates) and how
  you installed Danbyte. Screenshots and the browser console's error help.
- **Features:** describe the problem you have before the solution you want.
  For anything larger than a small change, agree on the idea in an issue
  before writing the code - it saves rework on both sides.

## Get the issue assigned to you first

**Before you write any code, make sure the issue is assigned to you.** Someone
else may already be working on it, and then one of you did the work for
nothing.

1. Find the issue, or open one.
2. Is somebody assigned? Then ask in a comment before you start.
3. Is nobody assigned? Write in a comment that you want to work on it, and
   say in short how.
4. Start when the issue is assigned to you.

Can't finish it? Say so in the issue, so someone else can take it. A typo or
another small docs fix needs no issue.

## Branches

`main` holds the latest release. New work goes into the development branch
of the next version, `dev/vX.Y.0` (for example `dev/v0.23.0`).

**Open pull requests against the current `dev/` branch, not `main`.** Released
versions get no patch releases, so fixes go there too.

## Development setup

You need Python 3.13, Node.js 20.19 or newer, and Docker (or your own
PostgreSQL 17 and Redis 7).

```bash
git clone https://github.com/danbyte-net/danbyte.git && cd danbyte
git switch dev/v0.23.0            # the current dev/ branch

# PostgreSQL and Redis
docker compose -f docker-compose.dev.yml up -d postgres redis

# Backend
uv venv --python 3.13 .venv
VIRTUAL_ENV=$PWD/.venv uv pip install --require-hashes -r requirements.lock
cp .env.example .env               # set DJANGO_SECRET_KEY
make migrate
make bootstrap
make seed-demo                     # optional example data
.venv/bin/python manage.py runserver    # :8000

# Background jobs (scans, checks, imports), in a second terminal
.venv/bin/python manage.py rqworker default high low discovery

# Frontend, in a third terminal
cd frontend && npm ci && npm run dev    # :3000, proxies the API to :8000
```

Open <http://localhost:3000>. [docs/getting-started](docs/getting-started/)
covers installation, Docker and upgrades in more depth.

Use **npm** for the frontend; `package-lock.json` is its only lockfile. A
Python dependency changes in `requirements.txt`; then `make lock` regenerates
`requirements.lock` and you commit both. See
[Dependencies](docs/getting-started/dependencies.md) for the scanner gate.

## Before you open a pull request

**Backend**

```bash
.venv/bin/ruff check <changed paths>
.venv/bin/python manage.py makemigrations --check
.venv/bin/python manage.py test <app.tests_module>   # the suites you touched
```

**Frontend** - build first, it regenerates the route tree:

```bash
cd frontend
npm run build
npm run typecheck
npm run lint:hooks
npm test
```

**The rules a review checks:**

- **Tenant, site and permission checks happen on the server.** Scope every
  query to the tenant and the user's permissions before filtering by an id
  from the request. Hiding a button is not access control.
- **Schema changes come with a forward migration.** Never edit or delete a
  committed migration.
- **New features and fixes come with tests.** The test of a fix fails without the
  fix.
- **User-visible changes update `docs/`** in the same pull request.
- **No illustrative data in migrations or bootstrap.** Example devices,
  prefixes and the like belong in the opt-in demo seeders.
- **The UI reuses the shared components** - list and detail shells, pickers,
  badges, loading and empty states. The design system is in
  [docs/design/visual-language.md](docs/design/visual-language.md).
- **Keep the change focused:** no unrelated refactors, reformatting or
  dependency bumps.

[AGENTS.md](AGENTS.md) has the full set of conventions, for people and
coding assistants alike.

## Commits and pull requests

- Short, plain commit subjects that say what changed: `Rack list sorts by
  name naturally (#412)`.
- Reference the issue as `(#N)`. Issues close when the fix is released, so
  avoid `Fixes #N` in commits.
- In the pull request, say what changed and how you tested it, with a
  screenshot for UI changes.

## Licence

Danbyte is licensed under the [Apache License 2.0](LICENSE). By submitting a
contribution you agree it is licensed under the same terms (section 5 of the
licence); no separate agreement is needed.
