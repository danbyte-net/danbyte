---
icon: lucide/square-terminal
title: danbyte-admin
description: The program for the server - services, upgrade, backup, certificate and users, from a terminal.
---

# danbyte-admin

A program on the server for what the pages can't do, or can't do while they are down: restart, upgrade, back up, restore, change the certificate, and let an administrator in again.

```bash
sudo -iu danbyte
danbyte                 # the console, on the whole screen
danbyte status          # one command
```

It is installed as `danbyte`. In a source checkout, `make admin-link` does that. With Docker, start it with `scripts/danbyte-admin`: it uses the containers.

`systemctl restart danbyte-web` with `sudo` doesn't work, because the services belong to the user `danbyte`. This program does it right.
{ #where-it-works }

## Commands {#commands}

### Look {#status}

| Command | |
|---|---|
| `danbyte status` | Services, database, Redis, version and disk |
| `danbyte diagnostics` | Checks the settings. `--deploy` adds hardening, `--url <address>` tests if Danbyte [may connect](settings.md#outbound-requests-ssrf-guard) to it {: #diagnostics } |

### Services {#services}

```bash
danbyte services list
danbyte services restart                       # those that run now
danbyte services restart danbyte-web           # one
danbyte services logs danbyte-workers -n 500 -f
```

Don't use `restart --all` on a server in use. It also starts what was off, such as development services.

### Upgrade {#upgrade}

```bash
danbyte upgrade online                         # the newest release
danbyte upgrade online --tag v0.21.1
danbyte upgrade bundle ~/danbyte-0.21.1-linux-x86_64.tar.gz
danbyte upgrade recover                        # finish one that was cut off, or take it back
```

`online` also works on a server that was installed with the installer. It downloads the release and shows how far it is. Without `--tag` it takes the newest release: a finished one on a git checkout, else of the **Versions** chosen under **Settings → Updates**.

It goes on when your connection drops. Start `danbyte` again to follow it. `--skip-backup` makes no backup first. See [Upgrading](../getting-started/upgrading.md).

### Rebuild {#rebuild}

`danbyte rebuild` installs packages, migrates, builds the pages and restarts, with the code that is there. Use it after `git pull` or a change by hand. `--skip-deps` and `--skip-frontend` leave out parts.

### Backup {#backup}

```bash
danbyte backup run
danbyte backup list
danbyte backup path <id>                       # where the file is
danbyte backup restore <id>                    # only checks
danbyte backup restore <id> --yes              # restores
danbyte backup unstick                         # the maintenance page stays after a restore
```

### Certificate {#tls}

```bash
danbyte tls show
danbyte tls install --cert new.crt --key new.key --chain intermediates.crt
danbyte tls install /etc/letsencrypt/live/danbyte.example.com/
danbyte tls install danbyte.pem                # all in one file
danbyte tls self-signed --host danbyte.example.com
danbyte tls reload
```

It checks the pair, keeps a copy of the old one, and puts that back if nginx refuses the new. `danbyte tls renew` renews the certificates in Danbyte's inventory, not the one of the site.

It is easier under [**Settings → Network → Site certificate**](app-settings.md#network-certificate). See [Danbyte's own certificate](../monitoring/certificates/site.md).

### Harden {#harden}

`danbyte harden` locks down the server with a firewall and fail2ban. Run it from your own account, because `danbyte` can't use `sudo`.

```bash
danbyte harden                                 # ask and do it
danbyte harden status
danbyte harden allow 10.0.0.7                  # add --ssh for the SSH list
danbyte harden remove 10.0.0.7
danbyte harden unban 10.0.0.7
danbyte harden undo
```

It is the same as [`sudo danbyte-harden`](../getting-started/hardening.md#firewall), with the same options.

### Users {#users}

| Command | |
|---|---|
| `danbyte users create` | A new superuser |
| `danbyte users passwd <name>` | A new password |
| `danbyte users clear-mfa <name>` | The phone with the authenticator is lost |
| `danbyte users unlock <name>` | Too many wrong passwords, or the account was disabled |
| `danbyte users show <name>` | How the account is set |

### Maintenance {#maintenance}

| Command | |
|---|---|
| `danbyte maintenance list` | All that can be run |
| `danbyte maintenance reindex` | Search finds too little |
| `danbyte maintenance prune` | Deletes old data now |
| `danbyte maintenance collectstatic` | Django's admin pages have no style |
| `danbyte maintenance count-records`, `file-records` | Moves [vulnerability records](../getting-started/upgrade-notes.md#records-by-cve) to their CVE. The first only counts |

## The console {#the-console}

`danbyte` alone shows everything on nine tabs. It still works when the pages don't.

| Tab | |
|---|---|
| **1 overview** | Services, timers, the server and the log |
| **2 logs** | The log of one service or all. `/` searches, `p` shows only warnings, space pauses |
| **3 backups**, **4 upgrade**, **5 tls**, **6 users**, **7 maintenance**, **8 diagnostics**, **9 harden** | The commands above |

| Key | |
|---|---|
| Numbers, arrows, `tab` | Move |
| `enter` | The log of the chosen service |
| `r`, `s`, `x` | Restart, start, stop |
| `e` | On or off. A service that is off stays off after a restart and an upgrade |
| `a` | Restart all that run |
| `?`, `q` | Help, back |

What takes the site down asks you to type its name first. A color always means a state: a screen without any is a healthy one.

It needs a terminal of 80 by 24. In a smaller one, or with `--plain`, you get a menu with numbers.

How it works inside: [Server: how it works](../architecture/server.md#danbyte-admin).
