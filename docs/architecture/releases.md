---
icon: lucide/tag
---

# Releases

How a release of Danbyte is made, and what has to be written for it. For developers of Danbyte.

## Releases that need an operator step

When a change needs something on the host that no migration can do (a
reverse-proxy location, a volume, a package), add an `UpgradeNote` to
`core/upgrade_notes.py` in the same change: id, version, title, a short
body, the snippet to paste, the docs anchor, and the platforms it applies
to. Admins see it after upgrading until they mark it done - see
[Upgrading → After an upgrade](../getting-started/upgrading.md#after-an-upgrade).

## Cutting a release {#cutting-a-release}

Pushing a `v*` tag runs `.github/workflows/release.yml`:

```text
test (tests.yml) ─┬─ bundle ─ smoke ─ publish ─ docs   GitHub Release + offline bundle, docs of every version
                  └─ images (container.yml)             ghcr.io images
```

`tests.yml` is the one test gate: the backend suite, migrations and
`makemigrations --check`, the OpenAPI schema, and the frontend's React hooks
rules (`npm run lint:hooks`), build, typecheck and unit tests. Nothing
publishes unless it passes, and it runs once per tag. A manual run of the
*Container images* workflow runs `tests.yml` itself before it builds. `ci.yml`
runs the same `tests.yml` on every pull request and every push to `main` or a
`dev/**` branch, so a failing test shows up when the change lands, not on
release day.

The backend suite runs as twelve parallel shard jobs, each
`manage.py test --keepdb --parallel auto --shard K/12` on a copy of one test
database that the *test-db* job migrated once (applying the migration graph
takes about ten minutes). The test runner (`danbyte/test_runner.py`) cuts the
slices from the whole discovered suite at run time, one test module per
slice, balanced by the measured seconds in `danbyte/test_timings.json`. A new
test module needs no CI change: it lands in a slice with an estimated weight,
and the *checks* job's `manage.py test --shard-check 12` fails unless every
test is in exactly one slice.

After the shards, the *Shard balance* job prints how long each one took and warns
when one took much longer than the others, or when a module of over a minute is
missing from the file or no longer what it says there. Then renew the file from
that run and commit it:

```bash
gh run download <run> -p 'test-timings-*' -D /tmp/timings
python3 scripts/test_timings.py /tmp/timings --write
```

A test of a migration builds the few tables it works on as they were, with
`core.migration_testing.OldTables`, and runs the real migration on those. Don't
take the test database back with `MigrationExecutor`: that unapplies everything
built on that migration since, and takes a quarter of an hour. Whether an older
installation as a whole comes forward is the *Upgrade migration rehearsal*'s job.

Locally, `make test-fast` runs the suite across every core
(`--parallel auto`; `PARALLEL=<n>` caps it, `ARGS=` passes labels or
`--keepdb`). Each worker gets its own test database and its own cache key
prefix. The full-table flush after a `TransactionTestCase` runs one at a time
across workers: a single flush holds about 4,700 of the 6,400 locks a default
PostgreSQL has, so two at once fail with "out of shared memory".

After the tag, on the branch for the next release, record the release's
migration state and commit it:

```bash
.venv/bin/python scripts/upgrade/migration_baseline.py vX.Y.Z
```

It rewrites `scripts/upgrade/migration_baseline.json`. The test
`api.tests_upgrade_db_defaults` then requires a `db_default` on every NOT NULL
column added to an existing table since that release, because the previous
release's processes keep inserting rows without it while an upgrade runs.
Use final releases only, not `-devN` tags. Skipping the step is safe but
stale: the gate keeps comparing with the older release.

Before the tag, run `make new-install-schema` when there are new migrations, so that
[new installations](server.md#new-installation) stay fast.

## Docs of every version {#docs-versions}

The docs are in git with the code, so each tag has those that fit it. An installation serves its own under `/docs/` and needs no switch, only a link at the bottom (`copyright` in `zensical.toml`). For the public site, `scripts/docs_versions.py` builds one version for each 0.x:

```bash
.venv/bin/python scripts/docs_versions.py --out ~/docs-out --next HEAD
```

- `latest/` is the newest **final** release. A pre-release is only in `next/`, from `--next`, with a line at the top that it isn't out yet.
- Every version is built with today's Zensical. The script turns on the theme's own switch in a copy, so nothing in the docs of a release is changed. The switch reads `versions.json`, and finds the same page through `sitemap.xml`.
- What didn't change isn't built again. After a new release all are, because their line at the top names the latest.
- Old pages name the one in `latest/` as canonical, where there is one. `next/` has `noindex`.
- It fails when a version has no switch, or a link in it leads nowhere.

The job `docs` in `release.yml` does this for each tag and adds `docs-versions.tar.gz` to the GitHub release, about 45 MB. For a test release it has `next/`. It runs after *publish*, so a fault in it never holds back a release: correct the cause and run that job again. The website takes the file from there. Nothing is pushed to it, and the job uses only the token GitHub gives every run.

## Highlights {#highlights}

After an upgrade everybody sees a short list of [what is new](../features/whats-new.md). It is in `core/whats_new/`, one file for each release, such as `core/whats_new/0.21.0.json`. Keep it to a handful of lines.

```json
{
  "version": "0.21.0",
  "date": "2026-12-18",
  "title": "3D models and the device library",
  "items": [
    {
      "title": "3D device models",
      "body": "Racks and floor plans show devices in 3D, with clickable ports and LEDs.",
      "to": "/floorplans",
      "audience": "all"
    }
  ]
}
```

| Key | |
|---|---|
| `version` | `X.Y.Z`, the same as the file's name |
| `date` | `YYYY-MM-DD` |
| `title` | Optional. A few words |
| `title`, `body` in `items` | A few words, and one sentence |
| `to` | Optional. A page of the app |
| `audience` | `all`, or `admin` for people who may open Settings |

A test build counts as the release it leads to. The installation writes when each release first ran after every `migrate` (`DeploymentSettings.version_first_seen`), which is how somebody new never sees old highlights. `core/tests_whats_new.py` checks each file.

`GET /api/whats-new/` answers the list, and `POST /api/whats-new/seen/` marks it seen. The app opens the dialog with `openWhatsNew()`.

## Danbyte's SBOM {#sbom}

`scripts/release/sbom.py` writes a CycloneDX 1.6 file from an installed environment. It only uses the standard library and needs no internet access.

```bash
make sbom
/path/to/venv/bin/python scripts/release/sbom.py --output sbom.cdx.json
```

- Run `npm ci` in `frontend/` first. The lock file alone doesn't have all licences.
- Packages for development, and for other systems than linux-x64, are left out.
- A licence is only written when the package declares one. It is never guessed.
- The file is the same each time, except for the serial number and the time. `SOURCE_DATE_EPOCH` fixes the time.
- `scripts/build-release.sh` makes it from the environment that the bundle is built from, so that it lists what is shipped. The image makes its own.
- Danbyte never makes one when somebody asks for it, because the files may have been changed since the build.
