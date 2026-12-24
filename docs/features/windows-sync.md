---
icon: lucide/server
---

# Windows DHCP

Danbyte reads scopes, reservations and leases from Windows DHCP, and can add reservations and scopes there. Nothing is installed on the server: it uses WinRM. For DNS on the same connection, see [Windows DNS](windows-dns.md).

## Connect a server {#the-connection}

1. In Windows, make an account for Danbyte in the group **DHCP Administrators**. For DNS it also needs the right to manage DNS.
2. In the firewall of the server, allow WinRM only from Danbyte. The account can change every scope on that server, because Windows can't limit it.
3. Turn on DHCP sync under [**Settings → Integrations → Integrations**](../reference/app-settings.md#integrations), and [allow the address](external-sync.md#turning-it-on).
4. Open **Integrations → Windows servers**, press **Add server** and fill in the form.
5. Press **Test connection**, then **Sync now**.

![The form for a Windows server, with address, login, and what to sync](../assets/integrations/windows.png){ width="620" }

It is then read every 5 minutes unless you change **Poll interval**. With **Use TLS (port 5986)** the port changes too. Turn on **Verify TLS certificate** if the server has a certificate [from a CA you trust](external-sync.md#own-ca).

## What you get {#what-syncs-in}

| In Windows | In Danbyte |
|---|---|
| Scope | DHCP scope on a [prefix](prefix-crud.md). The prefix is made if you don't have it |
| Exclusion | [IP range](../ipam/vlans.md) |
| Reservation | IP address with its MAC address |
| Lease | IP address, if you turn on **Lease sync** for the scope |
| Options of a scope | Kept on the scope |

They are under **IPAM → DHCP**. What you typed on a prefix or address stays.

- An address that only came from a lease goes away with the lease.
- When a scope is deleted in Windows, the prefix stays.
- **Address VRF** says in which VRF new prefixes are made. If the same prefix is in several, the scope has none, and **Last sync** says so.
- A device whose DHCP id isn't a MAC address has none in Danbyte.

### See DHCP in your prefixes {#spotting-dhcp-in-ipam}

| Badge **DHCP** | The address |
|---|---|
| Solid | Is in use: a reservation or a lease |
| Outline | Is in the range that DHCP gives out |
| **DHCP EXCL** | Is excluded, so DHCP never gives it out |

On the **IPs** tab of a prefix, **Show DHCP pool** also shows the addresses of the range that aren't in Danbyte.

## Add a reservation {#adding-reservations}

Use **Add** on **DHCP reservations**. Or open an IP address in a scope, and tick **Reserve in DHCP (MAC binding)**. Untick it to remove the reservation.

It is written to the Windows server at once. If Windows refuses it, nothing is saved. Its description there has `[danbyte]`, so you can tell them apart.

## Add a scope {#authoring-scopes-and-zones}

Press **Add scope** on **DHCP scopes**. Pick the server, the prefix, and the first and last address. The scope is made on the server first.

With **Local - Danbyte-managed** it is only kept in Danbyte, for a DHCP server that Danbyte can't reach. Deleting a scope that Danbyte made deletes it in Windows too.

## Somebody changed it in Windows {#drift}

For a reservation that Danbyte made, the next sync says **modified on server** or **missing on server**. Press **Accept** to take what Windows has, or **Push ours** to write yours again. Reservations made in Windows are just updated.

## Many at once {#dhcp-bulk}

| List | You can |
|---|---|
| Scopes | Turn **Lease sync** on or off, delete, export |
| Reservations | Delete, export |
| Leases | Export |

Deleting also deletes on the server. What the server refuses stays, with its answer.

How it works inside: [Integrations: how it works](../architecture/integrations.md#windows).
