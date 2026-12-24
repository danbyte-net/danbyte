---
icon: lucide/monitor-check
---

# Zabbix

Use the Zabbix you have together with Danbyte. Zabbix's problems show on your devices and can raise Danbyte's alerts. If
you want, Danbyte also keeps the hosts in Zabbix up to date.

| To | See |
|---|---|
| Get alerts from Zabbix | [Below](#what-it-watches) |
| Let Danbyte add and update hosts in Zabbix | [Write hosts to Zabbix](zabbix/provisioning.md) |
| Make devices in Danbyte from the hosts in Zabbix | [Adopt hosts](zabbix/provisioning.md#adopting-zabbix-hosts) |
| Share maintenance windows and acknowledgements | [Below](#two-way) |

Items, triggers and graphs stay in Zabbix.

## Connect to Zabbix {#turning-it-on}

You need Zabbix 6.0 or later, and an API token from **Users → API tokens** in Zabbix. Give it an expiry date.

1. Turn on **Settings → Integrations → Integrations → Zabbix monitoring**. It is per tenant.
2. If Zabbix has an internal address, an administrator adds it under
    [**Settings → Network → Allowed internal addresses**](../reference/app-settings.md#network-allowed).
3. Open **Zabbix** in the menu and add a connection: a name, the **Frontend URL** and the **API token**.
4. Press **Test**. It shows Zabbix's version and how many hosts the token can see.

| You see | Do this |
|---|---|
| The test can't reach it | Do step 2. The variable `DANBYTE_SSRF_ALLOWLIST` on the server does the same |
| *The server's answer isn't from a Zabbix API* | The URL opens something else, or a proxy answers. Correct it |
| 0 hosts | The token's user has no access to them. Correct it in Zabbix |

The token is stored encrypted and never shown again. Leave **Verify TLS certificate** on.

## See Zabbix's problems on your devices {#host-status}

**Read host status** is on from the start. Every five minutes Danbyte reads the open problems of each linked host. They
show in the **Zabbix** panel on the device's **Checks** tab and on its addresses.

The panel also says when Zabbix can't reach the host over its agent, SNMP, IPMI or JMX, and why. Such a host has no
problems in Zabbix, because nothing is measured.

This only shows what Zabbix says. The status in Danbyte stays the one of its own checks. To change that, add a Zabbix
check.

## Get alerts from Zabbix {#what-it-watches}

1. Under **Monitoring → Engines**, add an engine of the kind **Zabbix**.
2. Edit the connection and add the engine under **Engines**.
3. Set the engine on the device, location, prefix or site that Zabbix watches.
4. Add a [check](checks.md) of the type **Zabbix** to an address, or in a policy.

The check finds the Zabbix host with the same address and takes its worst problem. Alerts, silences and SLAs then work
as for other checks.

Your other checks go on as before. An engine for Zabbix only answers Zabbix checks, so a ping on the same device is
still done by Danbyte.

| In Zabbix | In Danbyte |
|---|---|
| No problems | Up |
| Not classified, Information | Up |
| Warning, Average | Degraded |
| High, Disaster | Down |
| The host is disabled or in maintenance | Unknown |
| No host has this address, or two have it | Unknown |

Change what a severity means under **Severity mapping** on the connection. Unknown raises no alert.

If you turn the integration off, the checks go to the engine they would have without it.

## Share maintenance and acknowledgements {#two-way}

Both are off from the start. They need a
[link between the device and its host](zabbix/provisioning.md#matching-an-existing-host).

### Maintenance windows {#maintenance-windows}

With **Sync maintenance windows**, a confirmed window in Danbyte that silences devices becomes a maintenance period in
Zabbix. It follows when you move or close the window. The tab **Maintenance** shows each one, and what Zabbix said if it
was refused.

- Danbyte only deletes periods it made.
- If you change such a period in Zabbix, it stays like that until the window in Danbyte changes.
- For [repeating windows](../features/maintenance.md#repeating-windows), set **Server time zone** to the time zone of
  the Zabbix server. Left empty, the window's own time zone is used.
- When the clocks change to or from summer time, the period follows at the next sync. Press **Sync** to do it at once.

If a period is stuck, this shows what the next sync would do, and `--apply` does it:

```sh
manage.py zabbix_maintenance_repair
manage.py zabbix_maintenance_repair --apply
```

### Acknowledgements {#acknowledgements}

With **Write acknowledgements**, acknowledging an alert from a Zabbix check also acknowledges the problems in Zabbix,
with your name and note. Taking it back does so there too. The alert says *· Zabbix* when it has been written, or *· not
in Zabbix* with the reason.

## Compare names and serial numbers {#host-inventory}

With **Read host inventory**, a name or serial number in Zabbix that differs from Danbyte shows in the device's
[drift](../features/snmp-discovery/drift.md). Nothing changes until you accept it, which needs *change* on the device.

- It needs **Provisioning** set to **Review** or **Auto**.
- When Danbyte reads the device over SNMP itself, that answer is used.
- Model and operating system are read, but not offered.

How it works inside: [Zabbix: how it works](../architecture/zabbix.md).
