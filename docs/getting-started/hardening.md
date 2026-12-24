---
icon: lucide/shield-check
---

# Hardening

What the installation does to protect the server, and what you can add. Start with the [checklist](installation.md#security-checklist).

| Protection | On from the start |
|---|---|
| Only TLS 1.2 and 1.3 | Yes |
| Few sign-ins a second from one address | Yes |
| No scripts from outside in the pages | Yes |
| Services can't use more of the system than they need | Yes |
| No terminal in the browser | Yes, and you can [forbid it](#terminal) |
| Password for a stored password | Yes, [Confirm it's you](../access/prove-its-you.md) |
| Password for Redis | No, [turn it on](#redis-authentication) on a shared server |
| Two-factor sign-in | No, [require it](../features/sign-in.md#two-factor-sign-in-mfa) for each user |

After an upgrade from the application, run the [steps that need root](upgrading.md#after-an-upgrade). Otherwise nginx keeps its old site. With a site of your own, compare it with `deploy/nginx/danbyte.prod.conf.template`.

## Limits on signing in {#edge-rate-limits}

One address can try to sign in once a second, with five at once. More get a 429.

!!! warning "Behind another proxy"
    nginx then sees only the proxy, and all people share one limit. Say which proxy to trust, in a file of its own. Only name proxies that you run:

    ```nginx
    # /etc/nginx/conf.d/danbyte-real-ip.conf
    set_real_ip_from 192.0.2.5;
    real_ip_header X-Forwarded-For;
    real_ip_recursive on;
    ```

    Then `sudo nginx -t && sudo systemctl reload nginx`.

The Docker image has no such limits. Put them on the proxy in front.

## A page stops working {#content-security-policy}

If a page stops working and the browser's console says *Refused to execute … Content Security Policy*:

1. Put `DANBYTE_CSP_MODE=report` in `.env` and restart `danbyte-frontend-prod`. The page then works, and the fault is still written to the log.
2. Report the line from the console and this one:

    ```bash
    journalctl --user -u danbyte-web | grep 'CSP violation'
    ```

3. Set it back to `enforce` when it is solved. `off` turns it off altogether.


## A password for Redis {#redis-authentication}

Give Redis a password when others can log in to the server too. Without one, every account there can use it.

**New installation:** use [`--redis-password`](../reference/installer.md).

**Later:** choose a time when nothing runs under **Jobs**, and run this as root:

```bash
pw=$(openssl rand -hex 32)
( umask 027; printf 'requirepass %s\n' "$pw" > /etc/redis/danbyte-auth.conf )
chgrp redis /etc/redis/danbyte-auth.conf
grep -qx 'include /etc/redis/danbyte-auth.conf' /etc/redis/redis.conf \
  || printf '\ninclude /etc/redis/danbyte-auth.conf\n' >> /etc/redis/redis.conf
printf '\nREDIS_PASSWORD=%s\n' "$pw" | sudo -u danbyte tee -a /opt/danbyte/danbyte/.env >/dev/null
systemctl restart redis-server
danbyte services restart
```

Other programs that use this Redis need the password too. To undo it, remove the `include` line and `REDIS_PASSWORD`, and restart both.

**A socket instead of a port:** set `unixsocket /run/redis/redis-server.sock` and `unixsocketperm 770` in `redis.conf`, add `danbyte` to the group `redis`, restart the server, and set:

```ini
REDIS_URL=unix:///run/redis/redis-server.sock?db=0
```

**Docker:** set `REDIS_PASSWORD` in `.env` and run `up -d`.

## Forbid the terminal in the browser {#terminal}

The [SSH terminal](../features/device-access.md#the-in-browser-ssh-terminal) is off until an administrator turns it on. If you never want it, put this in `.env`. Nobody can then turn it on in Danbyte, not even a superuser:

```ini
DANBYTE_TERMINAL_ALLOWED=False
```

Then restart `danbyte-ws` and `danbyte-web`. See [Server settings](../reference/settings.md#terminal).

## What the services may do {#systemd-sandboxing}

When you see *Read-only file system*, for example for a backup directory outside the usual one, allow it:

```bash
echo 'DANBYTE_UNIT_WRITABLE_PATHS=/srv/danbyte-backups /mnt/nas' >> ~/danbyte/.env
make -C ~/danbyte unit-hardening
systemctl --user restart danbyte-web danbyte-workers
```


`DANBYTE_UNIT_HARDENING=base` in `.env` keeps only the basic rules, and `off` removes them. Run `make unit-hardening` after it. For one service, put a file of your own beside the others, such as `~/.config/systemd/user/danbyte-web.service.d/50-local.conf`. It is never overwritten.
{ #opting-out }

How it works inside: [Hardening: how it works](../architecture/hardening.md).
