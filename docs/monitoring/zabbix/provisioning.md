---
icon: lucide/pencil
---

# Zabbix: write hosts to Zabbix

Danbyte knows the name, address, site and serial number of each device. It can keep the hosts in Zabbix in step with
that, or make devices from the hosts Zabbix already has.

## Turn it on {#provisioning-danbytes-inventory-into-zabbix}

1. Edit the connection on the **Zabbix** page and set **Provisioning** to **Review**.
2. Under **Which devices**, choose one:

    | Choice | Use it when |
    |---|---|
    | **Devices with a Zabbix check** | Zabbix is what watches these devices |
    | **Every device the rules match** | Zabbix should know all your devices, whatever Danbyte checks |

3. On the **Rules** tab, add a rule for the templates.
4. Press **Sync**.
5. On **Overview**, look at the list **To review** and press **Apply** on each row.

When it does what you want, set **Provisioning** to **Auto**. The same changes are then applied without asking.

| Provisioning | |
|---|---|
| **Off** | Nothing is written. This is the start |
| **Review** | Each change waits for you |
| **Auto** | Changes are applied at once |

With **Sync automatically**, Danbyte does this by itself, every hour unless you change **Interval** (5 minutes to 24
hours).

Devices without an address are left out, because Zabbix needs one. The tab **Hosts** lists every device in scope and how
far it is.

## Rules for templates, groups and proxy {#templates-and-host-groups}

A host without a template collects nothing. A rule says which devices get which templates: all devices, or those of a
site, role, platform, device type or manufacturer.

| Field | |
|---|---|
| **Templates** | Rules add up. A Cisco switch gets those for all devices, for switches and for Cisco |
| **Host groups** | They also add up, and are made if they don't exist. Without a rule, a new host goes in a group named after its site |
| **Proxy** | Only one. The most exact rule wins, a site first |

- Danbyte only adds templates and groups. It never takes one away.
- The proxy is set only on a host that the Zabbix server itself polls.
- A template or proxy that Zabbix doesn't have is reported.

If Zabbix refuses a host, the row has Zabbix's reason. Often two templates have the same item: most SNMP templates
already have ICMP ping.

## What Danbyte writes {#what-danbyte-writes}

The name, the addresses, the serial number, and the groups, templates and proxy from your rules. Never items or
triggers.

### SNMP {#snmp-interfaces-and-credentials}

A device with an [SNMP profile](../../features/snmp-discovery.md#snmp-profiles) also gets an SNMP interface in Zabbix,
with the macro `{$SNMP_COMMUNITY}`. You fill in the macro in Zabbix, or let Danbyte do it with
**Send SNMP credentials**.

!!! warning "This gives the login to another system"
    With **Send SNMP credentials**, Danbyte writes the community or the v3 passphrases into Zabbix as secret macros.
    Zabbix doesn't show them again. A macro that is already there is left alone.

    To turn it on you need *reveal* on SNMP profiles, and Danbyte asks you to
    [prove it's you](../../access/prove-its-you.md). When someone without that right changes the connection's address,
    token or certificate check, Danbyte stops sending logins. Check that the new address is your Zabbix before you press
    **Send logins to the new address**.

### Removing hosts {#removing-hosts}

With **Remove unwanted hosts**, a host is deleted when nothing wants it any more for the days in **Grace period**. It is
off from the start.

!!! warning "This can't be undone"
    Zabbix deletes the host with its items and history. In **Review**, Danbyte asks first. It only ever deletes hosts it
    made itself.

If Danbyte can't read the list of hosts, it proposes nothing at all.

## How a device finds its host {#matching-an-existing-host}

The first of these with exactly one answer is used, and is then remembered:

1. An address
2. The serial number
3. The name

Two answers count as none, and the row says **Not applicable**. Correct it in Zabbix or in Danbyte. The tab **Hosts**
lists all pairs. **Unlink** takes one apart, and the next sync looks again.

## The list of changes {#working-the-queue}

| You see | Do this |
|---|---|
| **Apply** | It is ready. Press it, or **Dismiss** |
| **Set defaults** | A site, role or device type is missing. Fill it in on the connection |
| **Not applicable** | Two hosts or devices match. The row says which |

**Apply all** leaves out the last two. **Dismissed** has the rows you dismissed, with **Restore**. A change that is no
longer needed goes away at the next sync.

## Make devices from Zabbix's hosts {#adopting-zabbix-hosts}

Turn on **Adopt hosts** on the connection. Each host that no device has the address, serial number or name of is offered
under **To review**. Applying it makes the device, with the host's name, serial number and address. In **Auto** that
happens without asking.

Where the device goes is decided in this order:

1. The first **adoption rule** that matches, lowest **Order** first
2. A host group with the name of a site, and a model with the name of a device type
3. The **Site**, **Role** and device type on the connection

A rule matches the host's name, a host group or the address. The pattern is a glob such as `kbh-*`, `regex:` with a
regular expression, or a range such as `10.20.0.0/16`.

- An address is only added when it fits in a prefix you have.
- An adopted device has no Zabbix check yet. Add one, or use a policy.
- Danbyte never deletes the host of an adopted device.

## Permissions

These are in the group *Monitoring*: *Zabbix connections* for the connection, and *change* on the pending changes to
apply them. The rules and the linked hosts have their own.
