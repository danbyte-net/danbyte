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
2. Read what is new under **Releases**, and press **Upgrade to** at the top.
3. Wait. The bar at the top shows the download and then each step, also on **Jobs** and to other administrators. Closing the page stops nothing.
4. When it is done, press **Reload** and do the [steps after the upgrade](#after-an-upgrade), if there are any.

The download has no time limit. If the connection drops, it goes on where it stopped. Until it is done nothing has changed, and you can use Danbyte and press **Cancel**. The rest can't be cancelled.

!!! warning "From 0.21.1 or older, with a line slower than about 100 Mbit/s"
    There the button stops after a minute and nothing happens. Run the [install command](installation.md) on the server again instead. It finds your installation and upgrades it.

### Security problems in your version {#security-problems}

When your version has a security problem that Danbyte has published, the badge at the top says **Security update** in red. **Settings → Updates** lists the problems under **Security problems**, with how serious they are and the release that fixes them. Click one to read about it.

The list comes from [Danbyte's security page](https://github.com/danbyte-net/danbyte/security/advisories) every 6 hours. A server without internet access doesn't get it.

### Take a test release {#test-releases}

A test release, such as `v0.23.0-dev2`, is only for an installation you can lose, and can't be taken back without a backup. The page doesn't list them at first. Use the [command](#terminal) or the [bundle](#with-a-bundle) of that release. It goes the same way from the last finished release and from an earlier test release.

To have them in the list, set **Versions** on that page to **Also pre-releases**. [Automatic updates](#automatic-updates) then take them too.

### From a terminal {#terminal}

| Installed | Command |
|---|---|
| As a git checkout | `danbyte upgrade online`, or `danbyte upgrade online --tag v0.23.0-dev2` for a certain release |
| With the installer | The same, from 0.22.0 on. Or `danbyte upgrade bundle danbyte-<version>-linux-x86_64.tar.gz`, with the [bundle](#with-a-bundle) you downloaded |

Without `--tag` a git checkout takes the newest finished release. With the installer it is the newest of what you chose at **Versions** on the page.

### Automatic updates

Turn them on on the same page, with days and times. The times are in UTC, and without any an update begins as soon as a release is out.

- **Stable only** takes finished releases. **Also pre-releases** takes test releases too.
- A release that was rolled back isn't tried again by itself. Install it with the button when you have solved the problem.
- You get a mail about each update, at the addresses of the [summary email](../features/email.md#email-digest).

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

Use the button under [**Settings → Updates**](#from-danbyte), or the [command](#terminal). Both make a backup, build the pages, change the services and put everything back if a step fails.

The checkout must be on `main` or on a release, without changes of your own. If it isn't, the upgrade says so and changes nothing.

When the button doesn't work, start it as the service account:

```bash
cd ~/danbyte
.venv/bin/python manage.py start_upgrade --tag vX.Y.Z
```

## After an upgrade {#after-an-upgrade}

When an amber badge **After upgrade** shows at the top, click it and do the steps in the list. Each goes away when it is done.

For the steps that need root, run this on the server with the version that runs now. It downloads the release again and asks for your sudo password:

```bash
curl -fsSL https://danbyte.net/install.sh | sudo DANBYTE_VERSION=<version> \
  sh -c 'cd /root && bash -s -- --host-only && rm -rf danbyte-install-<version>'
```

Without internet, copy the release bundle to the server, unpack it there and run `sudo ./install.sh --host-only` in its folder.

An nginx site that you have edited isn't replaced. The new one is put beside it as `danbyte.conf.new`. `--adopt` replaces it and keeps a copy. With a site of your own, compare it with `deploy/nginx/danbyte.prod.conf.template`.

On a git checkout, use a copy that root owns:

```bash
sudo git clone --depth 1 --branch vX.Y.Z https://github.com/danbyte-net/danbyte /root/danbyte-vX.Y.Z
sudo make -C /root/danbyte-vX.Y.Z host-sync APP=/opt/danbyte/danbyte
```

## When something goes wrong {#when-something-goes-wrong}

| You see | Do this |
|---|---|
| *nothing was changed*, *rolled back* | Danbyte runs as before. Read the reason, fix it and try again |
| *Danbyte is stopped* | `sudo danbyte upgrade recover` {: #when-the-restore-fails } |
| *The download stopped*, *The connection was lost* | Nothing has changed. Start the upgrade again: it goes on where the download stopped |
| *Not enough free disk space* | See [Room for upgrades](run-the-server.md#disk-space-for-upgrades) |
| *An upgrade is already running* | Wait five minutes: one that was cut off is finished or rolled back by itself. If not, press **Clear interrupted upgrade**, which then shows at the top of the page |
| *running code is behind the database* | Restart every service |
| *the database is behind the running code* | `manage.py migrate`, then restart |
| *not enough free space* | See [Room for upgrades](run-the-server.md#disk-space-for-upgrades) |
| A list of prefixes | [Correct them](#prefixes-the-upgrade-cant-repair) |
| Django's admin pages have no style | `danbyte maintenance collectstatic` |

### When Danbyte stays stopped {#by-hand}

Do these in order, and stop when it runs again. Begin as the service user:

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
rm -f ~/danbyte/.upgrade.lock ~/danbyte/.upgrade.lock.guard ~/danbyte/.upgrade-status.json ~/danbyte/.upgrade-bundle.tar.gz*
```

!!! warning "Don't check out an older release by hand"
    It doesn't work with the changed database. Use the restore, which puts both back.

### Prefixes the upgrade can't repair {#prefixes-the-upgrade-cant-repair}

When the upgrade lists prefixes with an address that isn't valid, such as `10.0.0.0/33`, correct them first.

- **Danbyte is running:** open `/prefixes/<id>` for each and correct or delete it. Then upgrade again.
- **With Docker:**

    ```bash
    docker compose -f docker-compose.prod.yml run --rm -e MIGRATE_ON_START=0 backend python manage.py prefix_cidrs
    docker compose -f docker-compose.prod.yml run --rm -e MIGRATE_ON_START=0 backend python manage.py prefix_cidrs --set <id> 10.0.99.0/24
    docker compose -f docker-compose.prod.yml up -d
    ```

- **By hand:** `manage.py prefix_cidrs --set <id> <cidr>` for each, then `migrate`.

## Good to know

- An older release can't be installed over a newer one.
- The backup taken before the upgrade is under [**Settings → Backups & retention**](../reference/app-settings.md#backups). The newest three are kept.
- `GET /api/health/` has the release that runs. See [Watch it from your own monitoring](run-the-server.md#watch-the-scheduler).
- To move an old installation from `/srv` to `/opt`, run `sudo ./scripts/danbyte-relocate.sh` from the bundle. You don't have to.

How it works inside: [Upgrades: how it works](../architecture/upgrades.md).
