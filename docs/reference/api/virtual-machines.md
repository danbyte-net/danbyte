---
icon: lucide/monitor-smartphone
---

# Virtual machines API

The endpoints behind [virtual machines](../../features/virtual-machines.md), [clusters](../../features/clusters.md) and
[virtual switches](../../features/virtual-switches.md). Every field with its type is in the [OpenAPI reference](../api.md) on your own Danbyte.

| Call | What it does |
|---|---|
| `/api/virtual-machines/` | VMs. Filters such as `cluster`, `intended`, `represents_device` and `vmid` |
| `GET /api/virtual-machines/<id>/addresses/` | Where it can be reached, with the public address of a NAT rule |
| `POST /api/virtual-machines/bulk-update/` | Changes several. `GET …/bulk-edit-fields/` lists the fields |
| `POST /api/virtual-machines/bulk-delete/` | Deletes several. `"dry_run": true` only shows what goes |
| `/api/vm-interfaces/` | Interfaces |
| `/api/virtual-disks/` | Disks. `?vm=<id>` |
| `GET /api/clusters/<id>/render/?template=<id>` | A file from an export template |
| `GET /api/devices/?cluster=<id>` | The hosts of a cluster |
| `GET /api/virt-networks/` | Networks with their VLAN and the VMs you can view |
| `POST /api/virt-changes/<id>/accept/` | Applies one change of a review |

- `prtg_sync` is `inherit`, `always` or `never`.
- `local_context_data` is JSON and wins over every config context.
- A disk has a `key` such as `scsi0`, once in a VM.
- An interface has `circuit_termination`, which can only be read and is `null` when you can't view the circuit.
- `sdn_zone`, `sdn_alias` and `sdn_tag` of a network are from Proxmox SDN.
- `facts`, `prefixes` and `state` of a network are for Azure. Its VRF is that of its prefixes, so `vrf_id` can't be set.
- `region_name` is the name of the region whose code is in `facts`.
- `network_known` of a change says that some of the Azure network is in Danbyte already.
- To accept an Azure network, send `"own_vrf": true` for a new VRF or `"vrf_id"` for one you have, where `null` is Global. Without either it goes where the change proposes.

## Intended VMs

| Field | Meaning |
|---|---|
| `intended` | Danbyte decides, the sync only compares |
| `represents_device_id` | The device this VM is. The same tenant, one VM for each device, and never its own host |
| `vmid`, `cpu_type`, `sockets`, `image`, `storage` | How to build it. `image` is free text |
| `hypervisor_options` | An object with more options (`machine`, `bios`, `agent`, `onboot`). Handed on and never compared. Only in the API |
| `missing_since` | Since when it isn't on the hypervisor |

An interface has `index` (the number of `netN` on Proxmox), `model`, `bridge` and `firewall`. A device has `backing_vm`, also in its
[render](../template-variables.md#vm).
