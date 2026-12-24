---
icon: lucide/sliders-horizontal
---

# Discovery: settings

## In Danbyte {#switches-in-danbyte}

All are under **Settings → Monitoring → Discovery → Host discovery**, except the second.

| Setting | For | At first | |
|---|---|---|---|
| **All tenants** | The installation | Off | Whether any tenant may use Discovery. Only an administrator of all tenants can change it |
| **Discovery**, under **Settings → Integrations** | The tenant | Off | Whether this tenant uses it |
| **SSH key login**, **SSH password login** | The tenant | On | [How it may sign in](discovery-credentials.md#transports) |
| **WinRM over HTTPS** | The tenant | Off | For [Windows](discovery-windows.md#over-winrm) |
| **nmap** | The tenant | Off | For [service scans](service-discovery.md#the-nmap-engine) |
| **Accept findings automatically** | The tenant | Off | For profiles [without a choice of their own](discovery-findings.md#accept-automatically) |
| **Map software to its product** | The tenant | When the source names the product | With the one above: [which applications it maps](discovery-findings.md#map-software) |
| **Never scan these prefixes** | The tenant | Empty | [Left alone](discovery-safety.md#deny-subnets) by everything in Discovery |

Discovery works when both of the first two are on. If you turn one off, its pages and schedules stop, and the CVEs found
from packages and Windows builds go away. They come back when you turn it on.

## On the server {#environment-variables}

Set these for the web server, the workers and the scheduler, and restart them.

| Variable | Default | |
|---|---|---|
| `DANBYTE_DISCOVERY_ENABLED` | not set | `True` turns Discovery on for the installation, any other value off. Then nobody can change **All tenants** |
| `DANBYTE_DISCOVERY_ALLOW_FIRST_USE_KEYS` | `True` | `False` takes away **Accept new host keys** |
| `DANBYTE_DISCOVERY_SCAN_MAX_RATE` | `200` | The most connections per second of a scan, 1 to 2000 |
| `DANBYTE_DISCOVERY_WINRM_ALLOWED` | `True` | `False` forbids WinRM |
| `DANBYTE_DISCOVERY_WINRM_CA_BUNDLE` | the system's | File with the CAs that Windows hosts' certificates may come from |
| `DANBYTE_DISCOVERY_NMAP_ALLOWED` | `True` | `False` forbids nmap, also on Outposts |
| `NMAP_BINARY` | not set | Full path of nmap, if it isn't found by itself |
| `DANBYTE_VULN_MSRC_MONTHS` | `12` | How many months of Microsoft's data are fetched, 1 to 36 |
| `DANBYTE_CHECK_BLOCK_INTERNAL` | `False` | `True` also refuses [internal addresses](discovery-safety.md#the-target-policy) |
| `DANBYTE_SSRF_ALLOWLIST` | empty | Prefixes that are allowed all the same |

On an Outpost, `OUTPOST_NMAP_BINARY` names its own nmap.

## Workers and scheduler {#queue-and-timer}

- **Workers.** Runs use the queue `discovery`. The workers that come with Danbyte listen on it. If you start workers
  with a command of your own, add `discovery` to it, or runs stay *Queued*.
- **Scheduler.** Every 15 minutes it starts the profiles that are due. You see it under **Jobs → Scheduled tasks** as
  *Package inventory*. **Run now** works without it.
