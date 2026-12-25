---
icon: lucide/circle-check
---

# Checks and policies

A check asks one address one question, such as *does it answer on TCP 443*. You add it to an address or a prefix, or let a
policy add it to everything of a kind.

## Check types {#check-types}

| Type | Up when | Degraded when |
|---|---|---|
| ICMP (ping) | It answers | It is slower, or loses more, than the limit you set |
| TCP port | It connects | The text it sends isn't the one you expect |
| UDP port | It sends the reply you expect | The reply is another |
| HTTP(S) | The status code is the one you expect | It answers with something else |
| SNMP | The value passes your test | The value fails your test |
| SSH | It signs in, and the command gives what you expect | The sign-in or the command fails |
| Telnet | It connects | The text it sends isn't the one you expect |
| TLS certificate | The certificate is valid and trusted | It is expired, self-signed or not trusted |
| Script / exec | The script ends with 0 | It ends with 1. A 2 is down |

With Zabbix or PRTG turned on, there is a type for each, which takes the status from there. See
[Zabbix](zabbix.md) and [PRTG](../features/prtg.md).

- An HTTP check always connects to the address it is set on. Set the **Host** header for a virtual host.
- Passwords, keys and SNMP communities are stored encrypted and are never shown again.
- A certificate read by a TLS check is filed under [Certificates](certificates.md).

!!! warning "Script / exec is off by default"
    It runs a program on the Danbyte server. An administrator of the server turns it on with `MONITORING_EXEC_ENABLED` and
    puts the allowed programs in `MONITORING_PLUGIN_DIR`. A check can only name a program in that directory. Write `{host}`
    where the address goes. It is never run through a shell.

    For a command on the host itself, use an SSH check. This one is up while nginx runs:
    `systemctl is-active --quiet nginx`, with expected exit code `0`.

### Templates

Each check is saved as a template under **Monitoring → Checks → Templates**. Use it again on other addresses. A change to the
template changes every place that uses it.

## Where checks apply {#where-checks-apply}

| Where you set it | Covers |
|---|---|
| An IP address | That address |
| A prefix | Every address in it. **Also in child prefixes** includes the ones below. **Not on these addresses** leaves some out |
| A policy | Everything of a kind, for example all access switches |

### Add a policy

1. Open **Monitoring → Policies** and pick the tab: regions, sites, prefixes, platforms, device types, device roles or devices.
2. Press **Monitor** on the row, for example for the role *Switch*. It is now checked with ping.
3. To check more, open the last button on the row and tick **Profiles** or **Templates**. The interval is there too, under **Frequency**.
4. With **All IPs**, choose which addresses are checked: **All IPs**, **Interface IPs**, **Primary IP** or **OOB / management IP**.

![The device roles under Policies. Each row has four buttons: Monitor, a filter, which addresses, and what is checked](../assets/monitoring/policy.png)

A profile is a named set of templates. Make one on the **Global templates** tab. New checks appear within five minutes, marked *from policy*.

When two policies set the same check, the more specific one is used. From least to most specific: region, site, VRF, platform,
device type, device role, device.

!!! warning "Prefix policies are ranked by their mask"
    A policy on a `/22` or smaller prefix wins over one on a device role. A policy on a `/9` or larger loses to one on a VRF. Use a
    policy on the device when you must be sure.

### Narrow a policy {#narrowing-a-policy}

The button **Any** on the row limits it to some devices. It can only leave things out.

| Filter | Matches |
|---|---|
| **Name** | The device's name, such as `core-*` |
| **Interface** | The interface the address is on, such as `Gi0/0/*` |
| **Tags** | Devices that have all of these tags |
| **Hardware** | A part or module by name or part number, such as `*PSU*` |

### Check a service {#monitoring-a-service}

A device's **Services** tab lists what it offers, such as *HTTPS on TCP 443*. Turn on **Monitored** to check each port. To do
it for all devices of a type, add the service on the device type with **Monitor** ticked.

## How often {#schedule-modes}

Checks run every five minutes unless you change it.

Each check has its own place in its interval, so thousands of checks don't start at the same time. Checks that are due start in
groups, every 10 seconds, so a check can run up to 10 seconds late. After the scheduler has been
stopped, up to 1,000 waiting checks run at once. More than that are spread over at most five minutes. **Check now** always runs at once.

| To change it for | Where |
|---|---|
| The tenant | **Monitoring → Settings**, **Default check interval** |
| One policy | **Frequency**, behind the last button on its row |
| One template | **Interval** on the template |
| One address or prefix | Open the check's row on its **Monitoring** tab |

**Schedule** on a check is **Follow global**, **Always on** or **Off**. *Always on* runs even when **Run checks** is off for the
tenant.

### Checks under a minute {#fast-lane}

Pick an **Interval** of 200 ms to 30 seconds for the few things that matter most. Ping can run every 200 ms, the others once a
second.

- A status change is seen after *interval × fall*. A check every second is down after three seconds.
- The results are stored once a minute, with the lowest, average and highest latency and the loss. **Recent probes** shows each
  answer from the last ten minutes, while you look.
- A tenant can have 500 of them. Change it with **Checks under a minute** in the settings, where 0 turns them off.
- They run in their own service, `danbyte-fastlane`. When it is stopped, these checks run every minute or slower, and **Status**
  says so.
- An Outpost needs version 0.8 or later.

## Names from reverse DNS {#reverse-dns}

With **Get DNS names from reverse DNS** on, under **Monitoring → Settings**, Danbyte looks up the name of each address it checks
and fills in the DNS name.

By default the server's own DNS is asked. List others under **Nameservers**, as IP addresses in the order to ask. The next one is
only asked when the one before doesn't answer, and the server's own DNS is then never used.

An address behind an Outpost can be looked up by the Outpost. See
[Reverse DNS from an Outpost](outposts.md#reverse-dns-from-an-outpost).

## Addresses that are never checked

| Setting | Leaves out |
|---|---|
| **Do not check IP addresses with this status** | Every address with that status, such as *Reserved* |
| **Policies → Prefix deny** | A range that no check and no scan may touch |
| **Exclude from monitoring** | [One address](../features/monitoring.md#excluding-an-address) |
