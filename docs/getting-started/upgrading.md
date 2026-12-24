---
icon: lucide/arrow-up-circle
---

# Upgrading

An upgrade keeps your data and `.env`. The site shows a maintenance page while the database is changed, usually for a few minutes. If something fails, everything is put back.

| Your installation | Do this |
|---|---|
| Ordinary, with internet access | [From Danbyte](#from-danbyte) |
| Without internet access | [With a bundle](#with-a-bundle) |
| Docker or Podman | [Upgrade in Docker](docker.md#upgrading) |
| From source | [A git checkout](#git) |

Read [Notes for some releases](upgrade-notes.md) first when you come from an older one than the last.

## From Danbyte {#from-danbyte}

You need to be an administrator of the installation.

1. Open [**Settings → Updates**](../reference/app-settings.md#updates). A blue **Update available** badge at the top leads there.
2. Read what is new, and press **Upgrade**.
3. Wait. The page shows each step and says when it is done. Closing it stops nothing.
4. Do the [steps after the upgrade](#after-an-upgrade), if there are any.

From a terminal, `danbyte upgrade online` does the same.

### Automatic updates

Turn them on on the same page, with days and times. The times are in UTC, and without any an update begins as soon as a release is out.

- *Stable* takes finished releases. *Any* also takes test releases.
- When nothing was stopped yet, a failed update is tried again after 1, 4 and 12 hours. A release that was rolled back isn't tried again by itself.
- You get a mail about each one, at the addresses of the [summary email](../features/email.md#email-digest).

## With a bundle {#with-a-bundle}

1. On another machine, download `danbyte-<version>-linux-x86_64.tar.gz` from the [releases](https://github.com/danbyte-net/danbyte/releases).
2. Upload it under **Settings → Updates → Upgrade with a release bundle**.

Or on the server, which also does the [steps that need root](#after-an-upgrade):

```bash
sudo tar xzf danbyte-<version>-linux-x86_64.tar.gz
cd danbyte-<version>-linux-x86_64
sudo ./install.sh
```

It finds your installation by itself. With your own proxy, add `--no-nginx`. If the connection drops, the upgrade goes on. Follow it with `sudo -iu danbyte danbyte status`.

When the server has no internet access at all, tick **This server has no internet access** under **Settings → Updates → Release source**. Danbyte then never looks for releases.

!!! warning "Unpack it as root"
    Then only root can change what root runs.

## A git checkout {#git}

The button under **Settings → Updates** works for a checkout too, and is the best way. By hand, as the service account:

```bash
cd ~/danbyte
pg_dump -Fc danbyte > ~/danbyte-before.dump
git fetch --tags --force && git checkout vX.Y.Z
VIRTUAL_ENV=$PWD/.venv uv pip install --require-hashes -r requirements.lock
.venv/bin/python manage.py migrate
make collectstatic frontend-build
systemctl --user restart danbyte-web danbyte-ws danbyte-workers danbyte-fastlane danbyte-scheduler danbyte-frontend-prod
```

## After an upgrade {#after-an-upgrade}

Some releases need a step that Danbyte can't do itself, mostly because it needs root. An amber badge, **After upgrade**, then shows at the top and leads to the list. A step goes away when it is done.

The steps that need root are done with one command, from the bundle of the release that runs now:

```bash
sudo ./install.sh --host-only
```

An nginx site that you have edited isn't replaced. The new one is put beside it as `danbyte.conf.new`. `--adopt` replaces it and keeps a copy. With a site of your own, compare it with `deploy/nginx/danbyte.prod.conf.template`.

On a git checkout, use a copy that root owns:

```bash
sudo git clone --depth 1 --branch vX.Y.Z https://github.com/danbyte-net/danbyte /root/danbyte-vX.Y.Z
sudo make -C /root/danbyte-vX.Y.Z host-sync APP=/opt/danbyte/danbyte
```

## When something goes wrong {#when-something-goes-wrong}

| You see | What it means | Do this |
|---|---|---|
| *nothing was changed* | It stopped before anything was touched | Read the reason, fix it and try again |
| *rolled back* | The old release runs again with its data | The same |
| *Danbyte is stopped* | The database couldn't be put back | `sudo danbyte upgrade recover` {: #when-the-restore-fails } |
| *An upgrade is already running* | An earlier one was cut off | It is finished or rolled back by itself within five minutes. If not, press **Clear interrupted upgrade** |
| *running code is behind the database* | Something wasn't restarted | Restart every service |
| *the database is behind the running code* | The migration didn't run | `manage.py migrate`, then restart |
| *not enough free space* | See [Room for upgrades](run-the-server.md#disk-space-for-upgrades) | |
| A list of prefixes | They aren't valid addresses, see [below](#prefixes-the-upgrade-cant-repair) | |
| Django's admin pages have no style | nginx can't read the files | `danbyte maintenance collectstatic` |

### When Danbyte stays stopped {#by-hand}

Do these in order, and stop when it runs again. Log in as the service user first, so that the commands go to its services. This works wherever Danbyte is installed:

```bash
sudo -iu danbyte
export XDG_RUNTIME_DIR=/run/user/$(id -u)
cd ~/danbyte
```

1. **Finish the upgrade or take it back.** As root: `sudo danbyte upgrade recover`. It restores the database and starts what ran before.
2. **Start what is still stopped:**

    ```bash
    make install-prod-services
    systemctl --user daemon-reload
    systemctl --user enable --now danbyte-web danbyte-ws danbyte-frontend-prod danbyte-workers danbyte-fastlane danbyte-scheduler
    curl -s http://127.0.0.1:8000/api/health/
    ```

3. **Restore the backup** from before the upgrade: `danbyte backup list`, then `danbyte backup restore <id> --yes`.

If every new upgrade says *already running*, and the button doesn't help, see first that none is, and then remove what an old one left:

```bash
ps -eo pid,cmd | grep -E "danbyte-upgrade|upgrade-bundle|upgrade/stage" | grep -v grep
rm -f ~/danbyte/.upgrade.lock ~/danbyte/.upgrade.lock.guard ~/danbyte/.upgrade-status.json ~/danbyte/.upgrade-bundle.tar.gz
```

Don't check out an older release by hand. Its code doesn't fit the database that the new one changed, and only the restore puts both back.

### Prefixes the upgrade can't repair {#prefixes-the-upgrade-cant-repair}

Old installations can have a prefix whose address isn't one, such as `10.0.0.0/33`. The upgrade then stops before it changes anything and lists them.

- **Danbyte is running:** open `/prefixes/<id>` for each and correct or delete it. Then upgrade again.
- **With Docker:**

    ```bash
    docker compose run --rm -e MIGRATE_ON_START=0 backend python manage.py prefix_cidrs
    docker compose run --rm -e MIGRATE_ON_START=0 backend python manage.py prefix_cidrs --set <id> 10.0.99.0/24
    docker compose up -d
    ```

- **By hand:** `manage.py prefix_cidrs --set <id> <cidr>` for each, then `migrate`.

It writes `10.0.20.0/255.255.255.0` and addresses with spaces correctly by itself.

## Good to know

- An older release can't be installed over a newer one.
- The backup taken before the upgrade is under [**Settings → Backups & retention**](../reference/app-settings.md#backups). The newest three are kept.
- `GET /api/health/` answers without signing in, with the release and whether the database can be reached. Use it for your own monitoring.
- An open browser tab says **Danbyte was updated** and offers to reload.
- Where Danbyte is installed doesn't matter. To move an old installation from `/srv` to `/opt`, run `sudo ./scripts/danbyte-relocate.sh` from the bundle. The database isn't touched.

How it works inside: [Upgrades: how it works](../architecture/upgrades.md).
