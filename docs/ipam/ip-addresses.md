---
icon: lucide/locate
---

# IP addresses

An IP address is always in a prefix, and gets its VRF from it. It can be on an interface of a device or a VM. All of them are under
**IPAM → IP addresses**, and those of one network on the prefix's **IPs** tab.

| To | See |
|---|---|
| Put an address on an interface | [IP addresses on interfaces](../dcim/ip-assignment.md) |
| Let Danbyte find the addresses in use | [Address discovery](../monitoring/address-discovery.md) |
| Set apart a part of a prefix | [IP ranges](ranges.md#ip-ranges) |
| Use the API | [Prefixes API](../reference/api/prefixes.md#addresses) |

## Add an address {#add-an-address}

1. Open the prefix and press **Add IP**. Or open **Subnet details** on its **Overview** and click an address under **Next available**.
2. Type the address.
3. Pick the **Status** and, if it has one, the **Role**.
4. Under **Assignment**, pick the device and interface, or the VM.
5. Save.

You need *add* on IP addresses. An address can exist once in each VRF.

| Field | Worth knowing |
|---|---|
| **Prefix** | **Site** and **VRF** beside it only make the list shorter |
| **Range** | Shown when the prefix has IP ranges. Offers the free addresses in it, and **Next free** |
| **Mask length** | Only when it differs from the prefix, such as a `/31` link inside a `/24` |
| **Status** | Where the address is in its life: assigned, reserved. Some statuses ask for a **Reservation note** |
| **Role** | What it does: gateway, loopback, VIP |
| **Switch**, **Switch port** | [Where the host is plugged in](../dcim/ip-assignment.md#switch-switch-port-link-l2-edge) |
| **Make this the device's primary IP** | Monitoring and logins use the primary address |
| **DNS name** | Can be filled in from [reverse DNS](../monitoring/checks.md#reverse-dns) |

Your own statuses and roles are made in the [catalogs](../features/catalogs-and-settings.md).

## See the free addresses {#free-addresses}

On the **IPs** tab, tick **Show available**. The free addresses are then listed between the others, and a click on one adds it. **Compact**
shows only the first one and how many more there are. **Show DHCP pool** shows the free addresses of a DHCP scope.

This works for a prefix with at most 4,096 addresses that has no smaller prefixes and isn't a container.

## Add many addresses {#add-a-pool-of-addresses}

1. Open the prefix and choose **More → Add pool**.
2. Pick a DHCP pool, a range or the whole prefix under **Populate from**, or type the **Start address** and **End address**.
3. Pick what all of them get: status, role and description.
4. Save.

Addresses that exist are left as they are. The network and broadcast addresses are never added. A pool has at most 1,024 addresses.

## Make it the gateway {#set-as-gateway}

Open the address and choose **More → Set as gateway**. It is then the **Gateway** of its prefix, and gets the gateway role if it has no role. The one that had that role
loses it. You need *change* on the address and on the prefix.

Giving an address the gateway role in its form changes only the role, not the prefix.

## Move an address {#move}

An address gets its VRF from its prefix. To move it to another VRF, edit it and pick a prefix there. When you change the VRF of a prefix, its
addresses go with it.

## Change or delete many

Tick addresses in the list. The bar at the bottom has **Check now**, **Edit**, **Export** and **Delete**. **Edit** changes the status, the
role and the tags.

## The addresses of a device {#addresses-a-device-or-vm-uses}

The **IPs** tab of a device or a VM has every address it uses: those on it, those on its interfaces, and its primary and out-of-band address.

## Who sees what {#site-scope}

An address belongs to its own site, or else to the site of its prefix. A user with permissions for some sites sees only the addresses of those
sites. An address without any site is shared. The names of devices and interfaces that a user can't view are left out.

How it works inside: [Prefixes and addresses: how it works](../architecture/addresses.md).
