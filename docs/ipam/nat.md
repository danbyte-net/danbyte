---
icon: lucide/arrow-left-right
---

# NAT, FHRP groups and services

These describe what stands behind an address: a translation in a firewall, a gateway shared by two routers, or a service on a port.

## NAT rules {#nat-rules}

A NAT rule describes a translation, so that everyone can see what `203.0.113.10:443` leads to.

!!! note
    Danbyte only records it. It changes nothing on your firewall.

1. Open **IPAM → NAT rules** and press **Add NAT rule**.
2. Type a **Name**, and pick the **Type** and **Protocol**.
3. Under **Outside**, pick the address and port that are reached.
4. Under **Inside**, pick the address and port they lead to.
5. Save.

| Field | Worth knowing |
|---|---|
| **Type** | Destination NAT (port forward), source NAT, static (1:1) or masquerade |
| **Firewall** | The device that does it. Its page then shows the rule. If the device is deleted, the rule stays |
| **Out interface** | The port of the firewall that traffic leaves through |
| **Source prefix**, **Source address** | Who the rule is for. Empty means everyone |

Leave an address empty if you don't have it in Danbyte yet, or if the rule has none.

### Ports {#ports}

A port is one number (`443`) or a range (`8000-8100`).

- ICMP and **Any** have no ports.
- An outside range needs an inside range of the same size. Or leave the inside port empty to keep the port numbers.

### An address for one device or VM {#one-to-one}

A **Static (1:1) NAT** rule without ports translates a whole address, as a cloud does for the public address of a VM. The
page of the device or VM inside then shows the address outside:

- On the **Overview**, under **Management**, as **Public IP**. If it is a private address, it is called **External IP**.
- On the **IPs** tab, in the table **Reached through NAT**.
- In [**Connect**](../features/device-access.md#address), where you can choose it.

The page of the address outside shows the same device or VM, with the badge **NAT**, and the address it is **Translated to**.
The page of the address inside shows the **Address outside**.

The address is not assigned to the device or VM, so it isn't counted with its IPs. A rule with ports, for UDP or ICMP, or with
the status *Planned* or *Disabled* isn't shown there. You need *view* on NAT rules and IP addresses.

In [export templates](../features/export-templates.md), a device has its rules as `nat_rules`.

## FHRP groups {#fhrp-groups}

An FHRP group is one gateway address that several routers share: VRRP, HSRP, GLBP, CARP or an
[EVPN anycast gateway](../features/routing/overlay.md#anycast-gateway).

1. Open **IPAM → FHRP groups** and press **Add FHRP group**.
2. Pick the **Protocol** and type the **Group ID**, from 0 to 255.
3. Pick the **Virtual IP**.
4. Save, and add the interfaces on the group's page. Each has a priority.

### The key {#the-authentication-key}

Pick an **Auth type**, then type the **Auth key**.

- The key is kept in the [secret store](../reference/app-settings.md#security-secrets). Without one, a key can't be saved.
- On a group that has a key, leave the field empty to keep it. **None** as auth type deletes it.
- The eye shows the key. You need *reveal* on FHRP groups, and must [confirm it's you](../access/prove-its-you.md). It is written to the change
  log.
- Exports and imports never have the key. In a config template it is a [placeholder](../features/config-templates.md#secrets-in-a-render).
- The [import from NetBox](../features/netbox-import.md) takes keys along when there is a secret store.

## Service templates {#service-templates}

A service is a name and its ports, such as *HTTPS on TCP 443*. A template saves it once, so that you can add it to many devices and VMs.

1. Open **IPAM → Service templates** and press **Add template**.
2. Type the **Name** and the ports, for TCP and UDP apart. At least one is needed.
3. Save.

On the **Services** tab of a device or VM, pick it under **From template**. All of them are under **IPAM → Services**. To watch the ports, see
[Check a service](../monitoring/checks.md#monitoring-a-service).
