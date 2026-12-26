---
icon: lucide/shield-plus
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
| Firewall, fail2ban and security updates | No, [turn them on](#firewall) |
| Password for Redis | Yes, when the installer put Redis on the server. Else [turn it on](#redis-authentication) |
| Two-factor sign-in | No, [require it](../features/sign-in.md#two-factor-sign-in-mfa) for each user |

After an upgrade from the application, run the [steps that need root](upgrading.md#after-an-upgrade). Otherwise nginx keeps its old site. With a site of your own, compare it with `deploy/nginx/danbyte.prod.conf.template`.

## Firewall and fail2ban {#firewall}

One command closes the server for everybody who isn't on your list. It works on Ubuntu 22.04, 24.04 and 26.04 and on Debian 12 and 13.

- **New server:** add [`--harden`](../reference/installer.md#harden) to the installer.
- **Existing server:** run `sudo danbyte-harden`. If the command isn't there, get it with [`install.sh --host-only`](upgrading.md#after-an-upgrade).

It asks:

1. Who may open Danbyte. For example `192.168.0.0/24, 10.0.0.5`. Also add your Outposts, and other systems that use the API.
2. Who may use SSH.
3. If there is a proxy in front of Danbyte.
4. If Let's Encrypt must reach port 80.
5. If SSH should only take keys. It only asks when you have one.
6. For each other program on the server: if it stays open.

Then it shows the plan and asks **Go on?** `--dry-run` stops there.

**After it is done, you have 5 minutes.** Open a new SSH session and run `sudo danbyte-harden keep`. If you don't, everything is put back. So you can't lock yourself out. After a restart of the server, the 5 minutes start again. With `-y` it doesn't wait for this.

| Part | What it does |
|---|---|
| Firewall (`ufw`) | Closes all ports. Opens 443 and 80 for your list, SSH for its list, and ping. The server itself can still reach everything |
| fail2ban | Blocks an address after many wrong passwords. See below |
| SSH | No sign-in as root with a password, 4 tries for each connection, no X11 |
| Kernel | Refuses redirects and packets that choose their own route. Makes room for the connections of large sweeps |
| Security updates | Install by themselves. The server never restarts by itself |
| Checks | Says if `.env`, PostgreSQL, Redis or the certificate need work. Changes nothing |

| Who is blocked | For how long |
|---|---|
| 5 wrong SSH sign-ins in 10 minutes | 1 hour, for SSH |
| 10 wrong sign-ins to Danbyte in 10 minutes | 30 minutes, for Danbyte |
| 3 requests in 10 minutes for files that only attackers look for, such as `/.env` | 1 day, for Danbyte |
| 5 times blocked in a day | 1 week, for everything |

The address you were signed in from is never blocked.

```bash
danbyte-harden status                     # what is on, and who is blocked
sudo danbyte-harden allow 10.0.0.7        # add --ssh for the SSH list
sudo danbyte-harden remove 10.0.0.7
sudo danbyte-harden unban 10.0.0.7
sudo danbyte-harden                       # change the answers
sudo danbyte-harden update                # open ports that a new release needs
sudo danbyte-harden undo                  # take it all away
```

An [Outpost](../monitoring/outposts.md#harden) can be hardened too, without the parts for the web.

[**Settings → Network → Server protection**](../reference/app-settings.md#network-protection) shows the same as `status`. `danbyte harden` does what the commands above do, and has a screen for it in the [`danbyte` program](../reference/danbyte-admin.md#harden).

- **Rules you already have in `ufw` stay.** The plan says when one of them opens more than your list.
- **Another firewall:** with firewalld, or your own nftables or iptables rules, it stops and changes nothing.
- **Docker:** ports that containers publish stay open, because Docker goes past `ufw`. Danbyte in Docker can't be hardened this way.
- **A cloud:** the provider's own firewall comes first. Danbyte can't see it.
- **Behind a proxy:** who comes through the proxy isn't checked against your list. Limit that on the proxy.
- **A security scanner** gets blocked for a day. To leave it out, put this in `/etc/fail2ban/jail.local` with its address and run `sudo systemctl restart fail2ban`:

    ```ini
    [danbyte-probe]
    ignoreip = 127.0.0.0/8 ::1 10.0.0.20
    ```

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

    Then `sudo nginx -t && sudo systemctl reload nginx`. [`danbyte-harden`](#firewall) writes this file for you.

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

Without a password, every account on the server can use Redis.

**New installation:** Redis gets a random password when the installer puts it on the server. If Redis was there before, it stays as it is, because other programs may use it. Add [`--redis-password`](../reference/installer.md) to give it one anyway.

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
