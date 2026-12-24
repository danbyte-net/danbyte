---
icon: lucide/arrow-down-to-line
---

# Synced objects: what can be written

Which objects from [syncs](../features/external-sync.md) can be made by hand, and why some can't. For developers of Danbyte.

Danbyte is the source of truth. An object that people plan can be made by hand, and the sync fills in or compares. An object that is only seen, or that records something that happened, can't.

| Object | By hand | Notes |
|---|---|---|
| DHCP scope | Yes | Made and deleted on the Windows server |
| DHCP reservation | Yes | Written to the Windows server |
| DHCP exclusion | No | Only the sync makes them, and there is no endpoint. Missing, not decided |
| DNS zone, DNS record | Yes, for zones that Danbyte owns | A sync never deletes those |
| Virtual disk | Yes | A sync deletes only its own, and never on an intended VM |
| DHCP lease | No, only read | Short-lived, and seen on the server |
| `VirtGuest`, the link from a VM to its hypervisor | No | Internal. The VM itself is `api.VirtualMachine` |
| Deploy run, DNS difference, change from a hypervisor, stored device state | No | Records. They have actions instead: try again, resolve, accept, ignore |
