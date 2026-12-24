---
icon: lucide/archive
---

# Backup and restore

Danbyte can back itself up by the clock and put a backup back. Both are under [**Settings → Backups & retention**](../reference/app-settings.md#backups) and need an administrator of the installation.

!!! warning "Keep `.env` in another place too"
    A backup is encrypted with `MONITORING_SECRET_KEY` from `.env`, and the key isn't in the backup. Without it nobody can read the backup.

A backup holds the database, uploaded files and settings. It doesn't hold the keys and passwords in `.env`, nor the certificate of the site.

## Back up every night {#schedules}

1. Under **Targets**, add a place on another machine, and press **Test**. See [Targets](#targets).
2. Under **Schedules**, add a schedule: hourly, daily, weekly or monthly, with a time.
3. Choose how many backups to keep, or for how many days.
4. Choose a [notification channel](../monitoring/notifications.md) that is told how it went.

A backup that failed is also mailed to the addresses of the [summary email](../features/email.md#email-digest).

To make one now, press **Back up now**.

A **protected** backup is never deleted, not even by the schedule.

## Restore {#restore}

!!! danger "A restore replaces everything"
    What was changed after the backup is lost. Danbyte first makes a protected backup, *Before restore*, of how it is now.

1. Press **Restore…** on a backup.
2. Look at the checks and at what will be replaced.
3. Choose what to restore, type the name of the installation and confirm.

The site shows a maintenance page until it is done. Nobody has to sign in again. When it fails, the old data is still there, or in the backup *Before restore*.

A backup from a newer Danbyte is refused. Upgrade first. Settings are also from the day of the backup, so look at [**Settings → Security → Confirm it's you**](../reference/app-settings.md#security-confirm).

### Move to another server {#moving-to-a-new-host}

1. Install Danbyte there, with the same `MONITORING_SECRET_KEY` in `.env`.
2. Download the backup from the old server, and press **Upload backup** on the new one.
3. **Restore…** it.
4. Fill in the other passwords in `.env` again.

If the key has been [rotated](../reference/settings.md#rotating-the-monitoring-key), the old one must be in the list as long as you keep backups from its time.

## Targets {#targets}

| Kind | What you need |
|---|---|
| Local directory | Nothing. Made by the installation, in `danbyte-backups` beside the application. Set another with `DANBYTE_BACKUP_DIR` |
| S3 | Bucket, region, a key pair, and an address for others than AWS. Needs the package `boto3` |
| SFTP | Host, user, directory, and a password or private key |

An address in a private network must first be allowed under [**Settings → Network → Allowed internal addresses**](../reference/app-settings.md#network-allowed).

**Find existing backups** adds `.dbk` files that are on the target but not in the list.

### SFTP {#sftp-targets}

The first **Test** shows the fingerprint of the server and signs in nowhere. Compare it with what this shows on that server, then press **Accept and test**:

```bash
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

When the server later shows another key, everything is refused. If the key was changed on purpose, clear the fingerprint and test again.

Passwords and keys are stored encrypted and are never shown again.

## Old files {#housekeeping}

**Disk cleanup**, under **Retention** on the same page, removes old upgrade backups (3 are kept), logs older than 30 days and leftovers of upgrades. It also runs every night. Backups that a person or a schedule made are never touched here.

## From the server {#from-the-shell}

```bash
danbyte backup run
danbyte backup list
danbyte backup restore <id> --yes
```

## Your own nginx {#reverse-proxy}

The installer's nginx site has this already. A site of your own needs it before its `/api/`, with `^~` if that one is a regular expression:

```nginx
location ^~ /api/backups/ {
    proxy_pass http://127.0.0.1:8000;
    proxy_set_header Host $http_host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_request_buffering on;
    proxy_max_temp_file_size 10240m;   # k or m, nginx refuses 10g here
    proxy_read_timeout 600s;
    client_max_body_size 8g;
}
```

nginx needs room for one backup in `/var/lib/nginx`. Without this block backups are made, but large ones can't be uploaded or downloaded.

## Docker {#docker}

The local target is `/app/backup-archives`, in the volume `backups`. Download the backups, or copy them out:

```bash
docker compose -f docker-compose.prod.yml cp workers:/app/backup-archives/<file> .
```

How it works inside: [Backups: how it works](../architecture/upgrades.md#backups).
