---
icon: lucide/shield
---

# Zones

A zone is a security zone of your firewalls, such as `trust`, `dmz` or `guest-wifi`. A VLAN can be in one zone. The VLAN, and the prefixes on it,
then show the zone.

1. Open **IPAM → Zones** and press **Add zone**.
2. Type a **Name** and pick a **Color**.
3. Save, and pick the zone under **Zone** on your VLANs.

You need *add* on zones, and *change* on VLANs.

A zone is for all sites, or [for one site](../access/site-separation.md#local-vs-global-catalog-entries). A lower **Weight** puts it higher in
the lists. Deleting a zone keeps its VLANs. They then have no zone.
