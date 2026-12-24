---
icon: lucide/shield-check
---

# RPKI

RPKI checks that an AS may announce a prefix. Your routers ask an RPKI cache, and a [routing policy](policies.md#routing-policies) decides what
happens to the routes. Danbyte has the caches, the policy and your own ROAs.

## Drop invalid routes {#rpki}

1. Open **Routing → RPKI → RPKI caches** and press **Add cache**. Type the **Address** of your cache, such as Routinator. The port is 3323 unless
   you change it.
2. Open the BGP instance on the device and pick it under **RPKI caches**.
3. Add a rule at the start of your import policy: **deny**, with the **RPKI state** *Invalid*.
4. Add the lines to your [template](#rendering-the-rpki-block), if they aren't there.

| Field of a cache | Worth knowing |
|---|---|
| **Preference** | 1 to 255. The router uses the lowest one it reaches |
| **Transport** | TCP or SSH |
| **Username**, **Host key**, **Private key** | For SSH only. The key is kept in the [secret store](../../reference/app-settings.md#security-secrets), and is deleted when you change to TCP |

To see the private key, you need *reveal* on RPKI caches.

*Not found* means that no ROA covers the prefix.

## Your own ROAs {#roas-and-slurm}

The public RPKI has nothing about private networks. Add ROAs for those under **Routing → RPKI → ROAs**.

| Field | Worth knowing |
|---|---|
| **Prefix** | IPv4 or IPv6 |
| **Max length** | The smallest network that may be announced. Empty is the length of the prefix |
| **Origin AS** | One of your [ASNs](../../ipam/ranges.md#asns) |
| **Aggregate** | Optional. The prefix must be inside it |

**Export SLURM** saves them as a file (RFC 8416) for your RPKI server.

### Give them to Routinator {#feeding-routinator}

Make an [API token](../../reference/api.md#authenticating) of a user with *view* on ROAs, and fetch the file every five minutes:

```sh
#!/bin/sh
# /usr/local/bin/danbyte-slurm
set -e
out=/var/lib/routinator/danbyte-slurm.json
curl -fsS -H "Authorization: Token $(cat /etc/routinator/danbyte.token)" \
  -o "$out.tmp" https://danbyte.example.net/api/routing/roas/slurm/
mv "$out.tmp" "$out"
```

```
# /etc/cron.d/danbyte-slurm
*/5 * * * * routinator /usr/local/bin/danbyte-slurm
```

```sh
routinator --exceptions /var/lib/routinator/danbyte-slurm.json \
  server --rtr 0.0.0.0:3323
```

Or set `exceptions = ["/var/lib/routinator/danbyte-slurm.json"]` in `routinator.conf`. If a fetch fails, the last good file stays. Add `?aggregate=<id>`
or `?tag=<slug>` to the address to get only some of the ROAs.

## In a template {#rendering-the-rpki-block}

For FRR. Start `bgpd` with the module, `bgpd_options=" -A 127.0.0.1 -M rpki"` in `/etc/frr/daemons`.

```jinja
{% if routing.rpki_caches %}
rpki
{% for c in routing.rpki_caches %}
{% if c.transport == "ssh" %}
 rpki cache ssh {{ c.address }} {{ c.port }} {{ c.ssh_username }} /etc/frr/rpki/{{ c.name }}.key preference {{ c.preference }}
{% else %}
 rpki cache tcp {{ c.address }} {{ c.port }} preference {{ c.preference }}
{% endif %}
{% endfor %}
exit
!
{% endif %}
{% for name, p in routing.policies.items() %}
{% for r in p.rules %}
route-map {{ name }} {{ r.action }} {{ r.sequence }}
{% if r.match.rpki %}
 match rpki {{ r.match.rpki }}
{% endif %}
{% for pl in r.match.prefix_lists %}
 match ip address prefix-list {{ pl }}
{% endfor %}
exit
{% endfor %}
{% endfor %}
```

It gives, for example:

```
rpki
 rpki cache tcp 10.0.0.65 3323 preference 1
exit
!
route-map NSP1-IN deny 5
 match rpki invalid
exit
```

Outside Danbyte, the same is in the [API](../../reference/api/routing.md): `rpki_caches` of a BGP instance and `match_rpki` of a policy rule.
