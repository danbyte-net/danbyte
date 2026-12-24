"""Proxmox sync engine: cluster/VM/interface/IP mapping, adoption, pruning."""
from __future__ import annotations

from datetime import timedelta
from unittest import mock

import requests
from django.test import TestCase
from django.utils import timezone

from api.models import (
    VLAN,
    Cluster,
    ClusterGroup,
    ClusterType,
    Device,
    DeviceRole,
    IPAddress,
    NATRule,
    Prefix,
    VirtualDisk,
    VirtualMachine,
    VirtualMachineGroup,
    VirtualSwitch,
    VMInterface,
)
from core.models import Organization, Tenant
from integrations import vcloud_client, virt_sync
from integrations.models import (
    VirtChange,
    VirtGuest,
    VirtNatLink,
    VirtualizationSource,
)
from integrations.virt_client import VirtAPIError

CLUSTER_STATUS = [
    {"type": "cluster", "name": "PVE-CLUSTER01"},
    {"type": "node", "name": "pve1", "online": 1},
    {"type": "node", "name": "pve2", "online": 1},
]

RESOURCES = [
    {"vmid": 100, "name": "router-vm", "node": "pve1", "type": "qemu",
     "status": "running", "maxcpu": 4, "maxmem": 4 * 1024**3,
     "maxdisk": 32 * 1024**3},
    {"vmid": 101, "name": "lxc-dns", "node": "pve2", "type": "lxc",
     "status": "running", "maxcpu": 2, "maxmem": 1024**3,
     "maxdisk": 8 * 1024**3},
    {"vmid": 900, "name": "tmpl", "node": "pve1", "type": "qemu",
     "status": "stopped", "template": 1},
]

QEMU_CONFIG = {
    "ostype": "l26",
    "net0": "virtio=AA:BB:CC:00:11:22,bridge=vmbr0,tag=10",
    "scsi0": "local-lvm:vm-100-disk-0,size=32G,ssd=1",
    "scsi1": "ceph-vm:vm-100-disk-1,size=100G",
    "ide2": "local:iso/debian.iso,media=cdrom",  # optical - must be ignored
    "cores": 4,
    "tags": "prod;web",
    "description": "Frontend router",
}
LXC_CONFIG = {
    "ostype": "debian",
    "net0": "name=eth0,bridge=vmbr0,hwaddr=AA:BB:CC:00:11:33,ip=dhcp",
}
AGENT = {
    "result": [
        {"name": "lo", "hardware-address": "00:00:00:00:00:00",
         "ip-addresses": [{"ip-address": "127.0.0.1", "prefix": 8}]},
        {"name": "eth0", "hardware-address": "aa:bb:cc:00:11:22",
         "ip-addresses": [
             {"ip-address": "10.77.0.30", "prefix": 24},
             {"ip-address": "fe80::1", "prefix": 64},
         ]},
    ]
}


NODE_NET_PVE1 = [
    {"iface": "vmbr0", "type": "bridge", "bridge_ports": "eno1 eno2"},
    {"iface": "eno1", "type": "eth"},
    {"iface": "eno2", "type": "eth"},
]


def fake_get(source, path):
    if path == "cluster/status":
        return CLUSTER_STATUS
    if path == "cluster/options":
        # Explicit tag colors for `prod`; `web` falls back to uncoloured.
        return {"tag-style": "color-map=prod:EF4444:FFFFFF,shape=full"}
    if path.startswith("cluster/resources"):
        return RESOURCES
    if path == "nodes/pve1/qemu/100/config":
        return QEMU_CONFIG
    if path == "nodes/pve2/lxc/101/config":
        return LXC_CONFIG
    if path == "nodes/pve1/qemu/100/agent/network-get-interfaces":
        return AGENT
    if path == "nodes/pve1/network":
        return NODE_NET_PVE1
    if path == "nodes/pve2/network":
        return []
    if path.startswith("cluster/sdn/"):
        return []  # no SDN configured
    raise AssertionError(f"unexpected path {path}")


class ProxmoxSyncTests(TestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.source = VirtualizationSource.objects.create(
            tenant=self.tenant, name="pve", host="192.0.2.30",
            credentials={"token_id": "a@pam!t", "secret": "s"},
            sync_mode="auto",  # these tests exercise the mirror path
        )
        self.prefix = Prefix.objects.create(tenant=self.tenant, cidr="10.77.0.0/24")

    def sync(self):
        with mock.patch.object(virt_sync, "proxmox_get", side_effect=fake_get):
            return virt_sync.sync_proxmox(self.source)

    def test_full_sync_maps_cluster_vms_interfaces_ips(self):
        counts = self.sync()
        self.assertEqual(counts["vms"], 2)  # the template is skipped
        self.assertEqual(counts["vms_created"], 2)

        cluster = Cluster.objects.get(tenant=self.tenant, name="PVE-CLUSTER01")
        self.assertEqual(cluster.type.name, "Proxmox VE")

        vm = VirtualMachine.objects.get(name="router-vm")
        self.assertEqual(vm.cluster, cluster)
        self.assertEqual(vm.vcpus, 4)
        self.assertEqual(vm.memory_mb, 4096)
        self.assertEqual(vm.disk_gb, 32)

        iface = VMInterface.objects.get(vm=vm)
        self.assertEqual(iface.name, "net0")
        self.assertEqual(iface.mac_address, "aa:bb:cc:00:11:22")

        ip = IPAddress.objects.get(ip_address="10.77.0.30")
        self.assertEqual(ip.assigned_vm, vm)
        self.assertEqual(ip.assigned_vm_interface, iface)
        vm.refresh_from_db()
        self.assertEqual(vm.primary_ip, ip)

        lxc = VirtualMachine.objects.get(name="lxc-dns")
        self.assertEqual(VMInterface.objects.get(vm=lxc).name, "eth0")

    def test_sync_is_idempotent(self):
        self.sync()
        self.sync()
        self.assertEqual(VirtualMachine.objects.count(), 2)
        self.assertEqual(VMInterface.objects.count(), 2)
        self.assertEqual(IPAddress.objects.count(), 1)
        self.assertEqual(ClusterType.objects.count(), 1)

    def test_existing_vm_adopted_and_not_clobbered(self):
        ctype = ClusterType.objects.create(
            tenant=self.tenant, name="Mine", slug="mine"
        )
        cluster = Cluster.objects.create(
            tenant=self.tenant, name="ops", type=ctype
        )
        role = DeviceRole.objects.create(tenant=self.tenant, name="router")
        vm = VirtualMachine.objects.create(
            tenant=self.tenant, name="router-vm", cluster=cluster, role=role,
            vcpus=99,
        )
        counts = self.sync()
        self.assertEqual(counts["vms_created"], 1)  # only lxc-dns
        vm.refresh_from_db()
        self.assertEqual(vm.vcpus, 99)  # operator value kept
        self.assertEqual(vm.cluster, cluster)  # not re-homed
        self.assertEqual(vm.memory_mb, 4096)  # blank filled
        guest = VirtGuest.objects.get(vmid=100)
        self.assertEqual(guest.vm, vm)
        self.assertFalse(guest.created_vm)

    def test_node_maps_to_device_blank_fill(self):
        host = Device.objects.create(tenant=self.tenant, name="pve1")
        self.sync()
        vm = VirtualMachine.objects.get(name="router-vm")
        self.assertEqual(vm.device, host)

    def test_gone_guest_pruned_only_if_sync_created(self):
        # Deleting is opt-in, and no grace period here - this is the
        # ownership rule, not the timing.
        self.source.auto_prune = True
        self.source.auto_prune_after_days = 0
        self.source.save(update_fields=["auto_prune", "auto_prune_after_days"])
        self.sync()
        with mock.patch.object(
            virt_sync, "proxmox_get",
            side_effect=lambda s, p: CLUSTER_STATUS
            if p == "cluster/status" else [],
        ):
            virt_sync.sync_proxmox(self.source)
        self.assertEqual(VirtGuest.objects.count(), 0)
        self.assertEqual(VirtualMachine.objects.count(), 0)  # ours → removed

    def _vanish(self):
        """A second sync where the hypervisor reports no guests at all."""
        with mock.patch.object(
            virt_sync, "proxmox_get",
            side_effect=lambda s, p: CLUSTER_STATUS
            if p == "cluster/status" else [],
        ):
            return virt_sync.sync_proxmox(self.source)

    def test_a_missing_vm_survives_its_grace_period(self):
        """#160: one bad poll must not cost a VM record. The guest is marked
        missing and kept until the delay has actually elapsed."""
        self.source.auto_prune = True
        self.source.auto_prune_after_days = 7
        self.source.save(update_fields=["auto_prune", "auto_prune_after_days"])
        self.sync()
        counts = self._vanish()

        self.assertEqual(counts["vms_missing"], 2)
        self.assertEqual(VirtualMachine.objects.count(), 2)
        for g in VirtGuest.objects.all():
            self.assertIsNotNone(g.missing_since)

    def test_a_vm_still_missing_after_the_delay_is_pruned(self):
        self.source.auto_prune = True
        self.source.auto_prune_after_days = 7
        self.source.save(update_fields=["auto_prune", "auto_prune_after_days"])
        self.sync()
        self._vanish()
        # Back-date the mark rather than the clock: the delay is measured
        # from when the guest went missing, which is what we store.
        VirtGuest.objects.update(
            missing_since=timezone.now() - timedelta(days=8)
        )
        self._vanish()
        self.assertEqual(VirtualMachine.objects.count(), 0)
        self.assertEqual(VirtGuest.objects.count(), 0)

    def test_a_vm_that_comes_back_starts_the_delay_over(self):
        self.source.auto_prune = True
        self.source.auto_prune_after_days = 7
        self.source.save(update_fields=["auto_prune", "auto_prune_after_days"])
        self.sync()
        self._vanish()
        VirtGuest.objects.update(
            missing_since=timezone.now() - timedelta(days=6)
        )
        self.sync()  # the hypervisor reports them again

        self.assertFalse(
            VirtGuest.objects.exclude(missing_since=None).exists()
        )
        # And a later disappearance does not inherit the spent six days.
        counts = self._vanish()
        self.assertEqual(counts["vms_missing"], 2)
        self.assertEqual(VirtualMachine.objects.count(), 2)

    def test_danbyte_does_not_delete_a_vm_unless_asked(self):
        """The default. A guest the hypervisor stopped reporting is kept and
        flagged; nothing is removed until an operator turns deleting on."""
        self.assertFalse(self.source.auto_prune)  # the shipped default
        self.source.auto_prune_after_days = 0
        self.source.save(update_fields=["auto_prune_after_days"])
        self.sync()
        counts = self._vanish()
        self.assertEqual(counts["vms_missing"], 2)
        self.assertEqual(VirtualMachine.objects.count(), 2)
        # And it stays that way, however long it is gone.
        VirtGuest.objects.update(
            missing_since=timezone.now() - timedelta(days=400)
        )
        self._vanish()
        self.assertEqual(VirtualMachine.objects.count(), 2)

    def test_a_powered_off_vm_is_skipped_but_never_counted_missing(self):
        """#160's own caveat: skip_offline_vms and auto_prune together must
        not delete a VM that is merely switched off."""
        self.source.skip_offline_vms = True
        self.source.auto_prune = True
        self.source.auto_prune_after_days = 0
        self.source.save(
            update_fields=["skip_offline_vms", "auto_prune",
                           "auto_prune_after_days"]
        )
        off = [dict(r, status="stopped") for r in RESOURCES]
        with mock.patch.object(
            virt_sync, "proxmox_get",
            side_effect=lambda s, p: CLUSTER_STATUS
            if p == "cluster/status" else (off if p.startswith("cluster/resources") else []),
        ):
            counts = virt_sync.sync_proxmox(self.source)

        self.assertEqual(counts["vms_skipped_offline"], 2)
        # Present, so not missing - and nothing was pruned.
        self.assertFalse(
            VirtGuest.objects.exclude(missing_since=None).exists()
        )
        # No detail was read: no interfaces created for a skipped guest.
        self.assertEqual(counts["interfaces"], 0)

    def _sync_with_mtu(self, mtu=9000):
        """The lxc guest's NIC, with an MTU the hypervisor states."""
        cfg = dict(LXC_CONFIG, net0=LXC_CONFIG["net0"] + f",mtu={mtu}")

        def get(source, path):
            if path == "nodes/pve2/lxc/101/config":
                return cfg
            return fake_get(source, path)

        with mock.patch.object(virt_sync, "proxmox_get", side_effect=get):
            return virt_sync.sync_proxmox(self.source)

    def test_mtu_on_fills_a_blank_interface(self):
        self._sync_with_mtu()
        iface = VMInterface.objects.get(vm__name="lxc-dns", name="eth0")
        self.assertEqual(iface.mtu, 9000)

    def test_mtu_off_neither_fills_nor_diffs(self):
        """MTU sync off makes Danbyte the source of truth for MTU (#160):
        the hypervisor's value is not copied in, and a different one is not
        raised as drift."""
        from integrations.models import VirtChange

        self.source.sync_vm_interface_mtu = False
        self.source.save(update_fields=["sync_vm_interface_mtu"])
        self._sync_with_mtu()

        iface = VMInterface.objects.get(vm__name="lxc-dns", name="eth0")
        self.assertIsNone(iface.mtu)
        iface.mtu = 1400
        iface.save(update_fields=["mtu"])
        self._sync_with_mtu()
        iface.refresh_from_db()
        self.assertEqual(iface.mtu, 1400)  # ours, untouched
        self.assertFalse(
            VirtChange.objects.filter(kind="iface_drift").exists()
        )

    def test_gone_guest_keeps_adopted_vm(self):
        ctype = ClusterType.objects.create(
            tenant=self.tenant, name="Mine", slug="mine"
        )
        cluster = Cluster.objects.create(tenant=self.tenant, name="ops", type=ctype)
        VirtualMachine.objects.create(
            tenant=self.tenant, name="router-vm", cluster=cluster
        )
        self.source.sync_mode = "auto"
        self.source.save(update_fields=["sync_mode"])
        self.sync()
        with mock.patch.object(
            virt_sync, "proxmox_get",
            side_effect=lambda s, p: CLUSTER_STATUS
            if p == "cluster/status" else [],
        ):
            virt_sync.sync_proxmox(self.source)
        self.assertTrue(
            VirtualMachine.objects.filter(name="router-vm").exists()
        )

    def test_cluster_status_403_falls_back_to_nodes(self):
        """A token denied cluster/status still syncs VMs via /nodes."""
        def denied(source, path):
            if path == "cluster/status":
                raise virt_sync.VirtAPIError("403")
            if path == "nodes":
                return [{"node": "pve1"}, {"node": "pve2"}]
            return fake_get(source, path)

        with mock.patch.object(virt_sync, "proxmox_get", side_effect=denied):
            counts = virt_sync.sync_proxmox(self.source)
        self.assertEqual(counts["nodes"], 2)
        self.assertEqual(counts["vms"], 2)
        # Cluster name falls back to the source name.
        self.assertTrue(Cluster.objects.filter(name="pve").exists())

    def test_ip_without_containing_prefix_skipped(self):
        Prefix.objects.all().delete()
        counts = self.sync()
        self.assertEqual(counts["ips"], 0)
        self.assertEqual(IPAddress.objects.count(), 0)
        # Dropping the address is by design; doing it silently was not.
        self.assertEqual(counts["ips_skipped"], 1)

    def test_prefix_in_a_vrf_makes_the_address_unplaced(self):
        """Today's behaviour, now visible: the sync only searches the Global VRF.

        Moving a prefix into a VRF therefore hides it, and the guest address is
        dropped rather than mis-filed. The count is what tells the operator.
        """
        from api.models import VRF

        vrf = VRF.objects.create(tenant=self.tenant, name="prod")
        Prefix.objects.all().update(vrf=vrf)

        counts = self.sync()

        self.assertEqual(counts["ips"], 0)
        self.assertEqual(counts["ips_skipped"], 1)
        self.assertEqual(IPAddress.objects.count(), 0)

    def test_placed_addresses_are_not_counted_as_skipped(self):
        counts = self.sync()
        self.assertEqual(counts["ips"], 1)
        self.assertEqual(counts["ips_skipped"], 0)

    def test_disks_synced_cdrom_ignored(self):
        counts = self.sync()
        self.assertEqual(counts["disks"], 2)  # scsi0 + scsi1, ide2 cdrom skipped
        vm = VirtualMachine.objects.get(name="router-vm")
        disks = {d.key: d for d in vm.disks.all()}
        self.assertEqual(set(disks), {"scsi0", "scsi1"})
        self.assertEqual(disks["scsi0"].size_gb, 32)
        self.assertEqual(disks["scsi0"].storage, "local-lvm")
        self.assertEqual(disks["scsi0"].controller, "scsi")
        self.assertEqual(disks["scsi1"].size_gb, 100)

    def test_disks_off_when_toggle_disabled(self):
        self.source.sync_disks = False
        self.source.save(update_fields=["sync_disks"])
        counts = self.sync()
        self.assertEqual(counts["disks"], 0)
        self.assertEqual(VirtualDisk.objects.count(), 0)

    def test_disk_pruned_when_removed(self):
        self.sync()
        self.assertEqual(VirtualDisk.objects.filter(key="scsi1").count(), 1)
        shrunk = dict(QEMU_CONFIG)
        shrunk.pop("scsi1")

        def fewer(s, p):
            return shrunk if p == "nodes/pve1/qemu/100/config" else fake_get(s, p)

        with mock.patch.object(virt_sync, "proxmox_get", side_effect=fewer):
            virt_sync.sync_proxmox(self.source)
        self.assertEqual(VirtualDisk.objects.filter(key="scsi1").count(), 0)
        self.assertEqual(VirtualDisk.objects.filter(key="scsi0").count(), 1)

    def test_networks_synced_switch_vlan_and_iface_link(self):
        self.source.sync_networks = True
        self.source.save(update_fields=["sync_networks"])
        counts = self.sync()
        # router-vm net0 (tag=10) + lxc-dns eth0 (untagged) both on vmbr0.
        self.assertEqual(counts["networks"], 2)
        cluster = Cluster.objects.get(name="PVE-CLUSTER01")
        sw = VirtualSwitch.objects.get(name="vmbr0", cluster=cluster)
        self.assertEqual(sw.kind, "linux-bridge")
        self.assertEqual(VirtualSwitch.objects.count(), 1)  # one shared bridge
        vlan = VLAN.objects.get(vlan_id=10)
        iface = VMInterface.objects.get(vm__name="router-vm", name="net0")
        self.assertEqual(iface.vlan, vlan)
        self.assertEqual(iface.mode, "access")

    def test_match_existing_vlans_links_the_operators_vlan(self):
        """#116: with the toggle on, a tagged network resolves to the tenant's
        own VLAN with that VID - and through Prefix.vlan, its prefixes -
        instead of minting a duplicate in the per-source group."""
        from integrations.models import VirtNetwork

        mine = VLAN.objects.create(
            tenant=self.tenant, vlan_id=10, name="corp-10"
        )
        self.prefix.vlan = mine
        self.prefix.save(update_fields=["vlan"])
        self.source.sync_networks = True
        self.source.match_existing_vlans = True
        self.source.save(update_fields=["sync_networks", "match_existing_vlans"])
        self.sync()

        vn = VirtNetwork.objects.get(ext_key="vmbr0:10")
        self.assertEqual(vn.vlan, mine)
        # Never marked sync-created: pruning must not take an operator VLAN.
        self.assertFalse(vn.created_vlan)
        # No duplicate row in the source's own group.
        self.assertEqual(VLAN.objects.filter(vlan_id=10).count(), 1)
        # The NIC lands on the operator VLAN, whose prefixes follow via the
        # existing Prefix.vlan FK.
        iface = VMInterface.objects.get(vm__name="router-vm", name="net0")
        self.assertEqual(iface.vlan, mine)
        self.assertIn(self.prefix, mine.prefixes.all())

    def test_match_existing_vlans_off_keeps_minting(self):
        # Flag off: shipped behavior unchanged - a new VLAN in the virt group
        # even though VID 10 exists ungrouped.
        VLAN.objects.create(tenant=self.tenant, vlan_id=10, name="corp-10")
        self.source.sync_networks = True
        self.source.save(update_fields=["sync_networks"])
        self.sync()
        self.assertEqual(VLAN.objects.filter(vlan_id=10).count(), 2)

    def test_enabling_match_repoints_a_minted_network(self):
        """Turning the toggle on after networks already minted their own VLANs
        must migrate them: the network keeps its hypervisor name but its VLAN
        link (and every NIC the sync parked on the minted copy) moves to the
        operator's VLAN. The reported symptom was both VLANs staying attached."""
        from integrations.models import VirtNetwork

        # Pass 1, toggle off: the sync mints VID 10 in the per-source group.
        self.source.sync_networks = True
        self.source.save(update_fields=["sync_networks"])
        self.sync()
        vn = VirtNetwork.objects.get(ext_key="vmbr0:10")
        minted = vn.vlan
        self.assertTrue(vn.created_vlan)

        # The operator's own VLAN 10 appears, and the toggle goes on.
        mine = VLAN.objects.create(
            tenant=self.tenant, vlan_id=10, name="corp-10"
        )
        self.source.match_existing_vlans = True
        self.source.save(update_fields=["match_existing_vlans"])
        self.sync()

        vn.refresh_from_db()
        self.assertEqual(vn.vlan, mine)
        self.assertFalse(vn.created_vlan)
        iface = VMInterface.objects.get(vm__name="router-vm", name="net0")
        self.assertEqual(iface.vlan, mine)
        # The minted copy is left for the operator to delete - never pruned
        # automatically while anything else might reference it.
        self.assertTrue(VLAN.objects.filter(pk=minted.pk).exists())

    def test_match_never_repoints_an_operator_chosen_vlan(self):
        """A VLAN the operator set on the network by hand (created_vlan False)
        stays, even when a VID match exists elsewhere."""
        from integrations.models import VirtNetwork

        self.source.sync_networks = True
        self.source.match_existing_vlans = True
        self.source.save(update_fields=["sync_networks", "match_existing_vlans"])
        chosen = VLAN.objects.create(
            tenant=self.tenant, vlan_id=999, name="hand-picked"
        )
        self.sync()
        vn = VirtNetwork.objects.get(ext_key="vmbr0:10")
        VirtNetwork.objects.filter(pk=vn.pk).update(
            vlan=chosen, created_vlan=False
        )
        mine = VLAN.objects.create(
            tenant=self.tenant, vlan_id=10, name="corp-10"
        )
        self.sync()
        vn.refresh_from_db()
        self.assertEqual(vn.vlan, chosen)
        self.assertTrue(mine.pk)  # the match target existed and was ignored

    def test_match_prefers_ungrouped_then_group_name(self):
        from api.models import VLANGroup

        g_a = VLANGroup.objects.create(tenant=self.tenant, name="Alpha", slug="alpha")
        g_b = VLANGroup.objects.create(tenant=self.tenant, name="Beta", slug="beta")
        in_b = VLAN.objects.create(
            tenant=self.tenant, vlan_id=10, name="in-beta", group=g_b
        )
        in_a = VLAN.objects.create(
            tenant=self.tenant, vlan_id=10, name="in-alpha", group=g_a
        )
        self.source.sync_networks = True
        self.source.match_existing_vlans = True
        self.source.save(update_fields=["sync_networks", "match_existing_vlans"])
        self.sync()
        from integrations.models import VirtNetwork

        vn = VirtNetwork.objects.get(ext_key="vmbr0:10")
        # Two unscoped groups both hold VID 10 and neither is bound to this
        # cluster or its site, so there is nothing to choose between them.
        # Picking the alphabetically-first one was deterministic but arbitrary
        # - and arbitrary here means a NIC on the wrong network (#159). The
        # sync mints its own instead, which is visible and reversible.
        self.assertNotEqual(vn.vlan, in_a)
        self.assertNotEqual(vn.vlan, in_b)
        self.assertTrue(vn.created_vlan)
        self.assertTrue(vn.vlan.group.slug.startswith("virt-"))

    def test_match_prefers_a_group_bound_to_this_cluster(self):
        """Scoping one of the groups to this cluster makes the VID
        unambiguous again, and the operator's VLAN wins (#159)."""
        from api.models import VLANGroup
        from integrations.models import VirtNetwork

        # Pass 1 creates the cluster, so the group can be bound to it.
        self.source.sync_networks = True
        self.source.save(update_fields=["sync_networks"])
        self.sync()
        cluster = Cluster.objects.get(tenant=self.tenant, name="PVE-CLUSTER01")

        mine_grp = VLANGroup.objects.create(
            tenant=self.tenant, name="Alpha", slug="alpha2", cluster=cluster
        )
        other = VLANGroup.objects.create(
            tenant=self.tenant, name="Beta", slug="beta2"
        )
        VLAN.objects.create(
            tenant=self.tenant, vlan_id=10, name="in-beta", group=other
        )
        mine = VLAN.objects.create(
            tenant=self.tenant, vlan_id=10, name="in-alpha", group=mine_grp
        )
        self.source.match_existing_vlans = True
        self.source.save(update_fields=["match_existing_vlans"])
        self.sync()

        vn = VirtNetwork.objects.get(ext_key="vmbr0:10")
        self.assertEqual(vn.vlan, mine)
        self.assertFalse(vn.created_vlan)

    def test_networks_off_by_default(self):
        self.sync()  # source.sync_networks defaults False
        self.assertEqual(VirtualSwitch.objects.count(), 0)
        self.assertFalse(VMInterface.objects.exclude(vlan__isnull=True).exists())

    def test_tags_and_notes_synced(self):
        self.sync()
        vm = VirtualMachine.objects.get(name="router-vm")
        self.assertEqual(vm.description, "Frontend router")  # notes → description
        self.assertEqual(
            set(vm.tags.values_list("name", flat=True)), {"prod", "web"}
        )
        # Cluster color-map colors ride along; unmapped tags stay uncoloured.
        colors = dict(vm.tags.values_list("name", "color"))
        self.assertEqual(colors["prod"], "#ef4444")
        self.assertEqual(colors["web"], "")

    def test_tag_color_never_overwrites_operator_choice(self):
        from core.models import Tag

        Tag.objects.create(
            tenant=self.tenant, name="prod", slug="prod", color="#123456"
        )
        self.sync()
        self.assertEqual(
            Tag.objects.get(tenant=self.tenant, slug="prod").color, "#123456"
        )

    def test_notes_dont_overwrite_operator_description(self):
        ctype = ClusterType.objects.create(tenant=self.tenant, name="M", slug="m")
        cl = Cluster.objects.create(tenant=self.tenant, name="ops", type=ctype)
        VirtualMachine.objects.create(
            tenant=self.tenant, name="router-vm", cluster=cl,
            description="hand-written",
        )
        self.sync()
        vm = VirtualMachine.objects.get(name="router-vm")
        self.assertEqual(vm.description, "hand-written")  # kept
        # tags still added (additive)
        self.assertIn("prod", set(vm.tags.values_list("name", flat=True)))

    def test_uplinks_linked_from_bridge_ports(self):
        from api.models import Device, Interface

        self.source.sync_networks = True
        self.source.save(update_fields=["sync_networks"])
        dev = Device.objects.create(tenant=self.tenant, name="pve1")
        Interface.objects.create(device=dev, name="eno1")
        Interface.objects.create(device=dev, name="eno2")
        counts = self.sync()
        self.assertEqual(counts["uplinks"], 2)  # vmbr0 ports eno1 + eno2
        sw = VirtualSwitch.objects.get(name="vmbr0")
        self.assertEqual(
            set(sw.uplink_interfaces.values_list("name", flat=True)),
            {"eno1", "eno2"},
        )
        # Additive + idempotent - a second sync doesn't duplicate.
        self.sync()
        self.assertEqual(sw.uplink_interfaces.count(), 2)


class ProxmoxOddShapeTests(TestCase):
    """One odd reply from a Proxmox API must not fail the whole pass (#232).

    A guest-agent ``result`` that is a string was iterated character by
    character and every character asked for ``.get`` - "'str' object has no
    attribute 'get'", and no VM synced at all.
    """

    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.source = VirtualizationSource.objects.create(
            tenant=self.tenant, name="pve", kind="proxmox", host="192.0.2.10",
            credentials={"token_id": "a@pam!t", "secret": "s"}, sync_mode="auto",
        )
        Prefix.objects.create(tenant=self.tenant, cidr="10.77.0.0/24")

    def _sync_with(self, agent_reply, config_reply=None):
        def get(source, path):
            if path.endswith("agent/network-get-interfaces"):
                return agent_reply
            if config_reply is not None and path == "nodes/pve1/qemu/100/config":
                return config_reply
            return fake_get(source, path)

        with mock.patch.object(virt_sync, "proxmox_get", side_effect=get):
            return virt_sync.sync_proxmox(self.source)

    def test_a_string_agent_result_skips_that_guests_addresses_only(self):
        counts = self._sync_with({"result": "guest agent not running"})
        self.assertEqual(counts["vms"], 2)
        self.assertTrue(VirtualMachine.objects.filter(name="router-vm").exists())
        self.assertEqual(counts["ips"], 0)

    def test_an_error_object_or_a_bare_string_is_not_fatal_either(self):
        for reply in ("error", {"result": {"error": "x"}}, ["eth0", 7]):
            with self.subTest(reply=reply):
                counts = self._sync_with(reply)
                self.assertEqual(counts["vms"], 2)

    def test_a_bare_interface_list_is_read_like_the_wrapped_one(self):
        counts = self._sync_with(AGENT["result"])
        self.assertGreater(counts["ips"], 0)

    def test_a_config_that_is_not_an_object_is_skipped(self):
        counts = self._sync_with(AGENT, config_reply="locked")
        self.assertEqual(counts["vms"], 2)

    def test_an_internal_fault_is_a_500_with_a_traceback_in_the_log(self):
        from django.contrib.auth import get_user_model
        from rest_framework.test import APIClient

        from integrations.models import IntegrationSettings

        IntegrationSettings.objects.create(tenant=self.tenant, virt_proxmox_enabled=True)
        admin = get_user_model().objects.create_superuser("a", "a@x.y", "x")
        client = APIClient()
        client.force_login(admin)
        sess = client.session
        sess["current_tenant_id"] = str(self.tenant.id)
        sess.save()
        with mock.patch.object(virt_sync, "sync_proxmox", side_effect=AttributeError("boom")):
            res = client.post(f"/api/virtualization-sources/{self.source.id}/sync/")
        self.assertEqual(res.status_code, 500, res.content)
        self.source.refresh_from_db()
        self.assertIn("traceback", self.source.last_sync_log)
        self.assertIn("AttributeError", self.source.last_sync_log)


class ProxmoxModeTests(TestCase):
    """Review/manual modes queue changes; accept applies, ignore dismisses."""

    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.source = VirtualizationSource.objects.create(
            tenant=self.tenant, name="pve", host="192.0.2.30",
            credentials={"token_id": "a@pam!t", "secret": "s"},
            sync_mode="review",
        )
        self.prefix = Prefix.objects.create(tenant=self.tenant, cidr="10.77.0.0/24")

    def sync(self):
        with mock.patch.object(virt_sync, "proxmox_get", side_effect=fake_get):
            return virt_sync.sync_proxmox(self.source)

    def test_review_mode_creates_no_vms_only_pending(self):
        from integrations.models import VirtChange

        counts = self.sync()
        self.assertEqual(counts["vms_created"], 0)
        self.assertEqual(VirtualMachine.objects.count(), 0)
        # Two guests → two new_guest changes.
        changes = VirtChange.objects.filter(kind="new_guest")
        self.assertEqual(changes.count(), 2)
        self.assertEqual(counts["pending"], 2)
        # The change carries the proposed specs for the accept path.
        c = changes.get(guest__vmid=100)
        self.assertEqual(c.detail["name"], "router-vm")
        self.assertEqual(c.detail["vcpus"], 4)

    def test_review_is_idempotent(self):
        from integrations.models import VirtChange

        self.sync()
        self.sync()
        self.assertEqual(VirtChange.objects.filter(kind="new_guest").count(), 2)

    def test_accept_new_guest_creates_vm(self):
        from integrations.models import VirtChange, VirtGuest
        from integrations.virt_sync import apply_change

        self.sync()
        c = VirtChange.objects.get(guest__vmid=100, kind="new_guest")
        apply_change(c)
        vm = VirtualMachine.objects.get(name="router-vm")
        self.assertEqual(vm.vcpus, 4)
        self.assertEqual(vm.memory_mb, 4096)
        g = VirtGuest.objects.get(vmid=100)
        self.assertEqual(g.vm, vm)
        self.assertTrue(g.created_vm)
        self.assertFalse(VirtChange.objects.filter(id=c.id).exists())
        # Next sync enriches the accepted VM with interfaces/IPs.
        self.sync()
        self.assertTrue(vm.interfaces.exists() if hasattr(vm, "interfaces")
                        else True)

    def test_ignore_hides_and_survives_resync(self):
        from integrations.models import VirtChange

        self.sync()
        c = VirtChange.objects.get(guest__vmid=100, kind="new_guest")
        from integrations.virt_sync import ignore_change

        ignore_change(c)
        counts = self.sync()
        c.refresh_from_db()
        self.assertTrue(c.ignored)  # preserved across sync
        self.assertEqual(counts["pending"], 1)  # only vmid 101 still pending

    def _bumped_sync(self, **over):
        """Re-sync with vmid 100's resource row altered."""
        bumped = [dict(r) for r in RESOURCES]
        bumped[0] = {**bumped[0], **over}

        def bumped_get(source, path):
            if path.startswith("cluster/resources"):
                return bumped
            return fake_get(source, path)

        with mock.patch.object(virt_sync, "proxmox_get", side_effect=bumped_get):
            return virt_sync.sync_proxmox(self.source)

    def test_auto_mode_applies_a_spec_change_directly(self):
        # The mirror branch itself - a changed value, not an idempotent
        # re-sync. Was only ever exercised via review + accept before.
        self.source.sync_mode = "auto"
        self.source.save(update_fields=["sync_mode"])
        self.sync()
        vm = VirtualMachine.objects.get(name="router-vm")
        self.assertEqual((vm.vcpus, vm.memory_mb), (4, 4096))
        self._bumped_sync(maxcpu=8, maxmem=8 * 1024**3)
        vm.refresh_from_db()
        self.assertEqual((vm.vcpus, vm.memory_mb), (8, 8192))
        from integrations.models import VirtChange

        self.assertFalse(VirtChange.objects.filter(kind="spec_change").exists())

    def test_adopted_vm_spec_drift_is_raised_never_applied(self):
        # An operator's own VM re-sized on the hypervisor: the change must
        # surface as drift - the silence used to hide it forever - but mirror
        # mode must NOT rewrite an operator-owned row. Same contract as
        # operator-created interfaces in _diff_interfaces.
        cluster_type = ClusterType.objects.create(
            tenant=self.tenant, name="Proxmox VE"
        )
        cluster = Cluster.objects.create(
            tenant=self.tenant, name="PVE-CLUSTER01", type=cluster_type
        )
        VirtualMachine.objects.create(
            tenant=self.tenant, name="router-vm", cluster=cluster,
            vcpus=4, memory_mb=4096,
        )
        # Mirror mode on purpose: the point is that even auto must not
        # rewrite an operator-owned row.
        self.source.sync_mode = "auto"
        self.source.save(update_fields=["sync_mode"])
        self.sync()  # adopts by name; created_vm stays False
        from integrations.models import VirtChange, VirtGuest

        guest = VirtGuest.objects.get(vmid="100")
        self.assertFalse(guest.created_vm)

        self._bumped_sync(maxmem=8 * 1024**3)
        vm = VirtualMachine.objects.get(name="router-vm")
        self.assertEqual(vm.memory_mb, 4096)  # never auto-applied
        change = VirtChange.objects.get(kind="spec_change")
        self.assertEqual(
            change.detail["memory_mb"], {"danbyte": 4096, "hypervisor": 8192}
        )
        # Accepting it is the human decision that applies it.
        virt_sync.apply_change(change)
        vm.refresh_from_db()
        self.assertEqual(vm.memory_mb, 8192)

    def test_adopted_vm_blank_specs_fill_without_drift(self):
        # A blank field is not a disagreement - filling it must not queue a
        # review item.
        cluster_type = ClusterType.objects.create(
            tenant=self.tenant, name="Proxmox VE"
        )
        cluster = Cluster.objects.create(
            tenant=self.tenant, name="PVE-CLUSTER01", type=cluster_type
        )
        VirtualMachine.objects.create(
            tenant=self.tenant, name="router-vm", cluster=cluster
        )
        self.sync()
        vm = VirtualMachine.objects.get(name="router-vm")
        self.assertEqual((vm.vcpus, vm.memory_mb), (4, 4096))
        from integrations.models import VirtChange

        self.assertFalse(VirtChange.objects.filter(kind="spec_change").exists())

    def test_spec_change_queued_in_review_applied_on_accept(self):
        from integrations.models import VirtChange, VirtGuest
        from integrations.virt_sync import apply_change

        # Adopt vmid 100 as a sync-created VM first (auto once), then review.
        self.source.sync_mode = "auto"
        self.source.save(update_fields=["sync_mode"])
        self.sync()
        vm = VirtualMachine.objects.get(name="router-vm")
        self.assertEqual(vm.vcpus, 4)
        self.source.sync_mode = "review"
        self.source.save(update_fields=["sync_mode"])

        bumped = [dict(r) for r in RESOURCES]
        bumped[0] = {**bumped[0], "maxcpu": 8}

        def bumped_get(source, path):
            if path.startswith("cluster/resources"):
                return bumped
            return fake_get(source, path)

        with mock.patch.object(virt_sync, "proxmox_get", side_effect=bumped_get):
            virt_sync.sync_proxmox(self.source)
        vm.refresh_from_db()
        self.assertEqual(vm.vcpus, 4)  # not applied in review
        c = VirtChange.objects.get(kind="spec_change")
        self.assertEqual(c.detail["vcpus"], {"danbyte": 4, "hypervisor": 8})
        apply_change(c)
        vm.refresh_from_db()
        self.assertEqual(vm.vcpus, 8)

    def test_removed_guest_queued_in_review_not_deleted(self):
        from integrations.models import VirtChange

        self.source.sync_mode = "auto"
        # No grace period: this is about review mode queueing rather than
        # deleting, not about when the proposal appears. Deliberately leaves
        # auto_prune off - a proposal is not a deletion, so it does not need
        # the switch.
        self.source.auto_prune_after_days = 0
        self.source.save(update_fields=["sync_mode", "auto_prune_after_days"])
        self.sync()
        self.source.sync_mode = "review"
        self.source.save(update_fields=["sync_mode"])
        with mock.patch.object(
            virt_sync, "proxmox_get",
            side_effect=lambda s, p: CLUSTER_STATUS if p == "cluster/status"
            else ([] if p.startswith("cluster/resources") else fake_get(s, p)),
        ):
            virt_sync.sync_proxmox(self.source)
        # VMs kept; two removed_guest changes queued.
        self.assertEqual(VirtualMachine.objects.count(), 2)
        self.assertEqual(VirtChange.objects.filter(kind="removed_guest").count(), 2)

    def test_review_mode_waits_out_the_grace_period_too(self):
        """The proposal is the dangerous part in review mode - an operator
        approving "this VM is gone" that a flaky poll invented is the same
        data loss. So it waits (#160)."""
        from integrations.models import VirtChange

        self.source.sync_mode = "auto"
        self.source.auto_prune_after_days = 7
        self.source.save(update_fields=["sync_mode", "auto_prune_after_days"])
        self.sync()
        self.source.sync_mode = "review"
        self.source.save(update_fields=["sync_mode"])
        with mock.patch.object(
            virt_sync, "proxmox_get",
            side_effect=lambda s, p: CLUSTER_STATUS if p == "cluster/status"
            else ([] if p.startswith("cluster/resources") else fake_get(s, p)),
        ):
            virt_sync.sync_proxmox(self.source)
        self.assertEqual(
            VirtChange.objects.filter(kind="removed_guest").count(), 0
        )
        self.assertEqual(VirtualMachine.objects.count(), 2)

    def test_manual_source_skipped_by_beat(self):
        from integrations.models import IntegrationSettings
        from integrations.sync_tasks import enqueue_due_virt_syncs

        IntegrationSettings.objects.create(
            tenant=self.tenant, virt_proxmox_enabled=True, virt_vcenter_enabled=True
        )
        self.source.sync_mode = "manual"
        self.source.save(update_fields=["sync_mode"])
        with mock.patch("integrations.sync_tasks.django_rq") as rq:
            queued = enqueue_due_virt_syncs()
        self.assertEqual(queued, 0)
        rq.get_queue.return_value.enqueue.assert_not_called()


VC_VMS = [
    {"vm": "vm-100", "name": "web01", "power_state": "POWERED_ON",
     "cpu_count": 4, "memory_size_MiB": 8192},
    {"vm": "vm-101", "name": "db01", "power_state": "POWERED_OFF",
     "cpu_count": 2, "memory_size_MiB": 4096},
]
VC_HOSTS = [{"host": "host-1", "name": "esxi-lab-01",
             "connection_state": "CONNECTED"},
            {"host": "host-2", "name": "esxi-lab-02",
             "connection_state": "CONNECTED"}]
# Two clusters on purpose: a single-cluster fixture is what let a
# multi-cluster vCenter collapse every guest into one cluster unnoticed.
VC_CLUSTERS = [{"cluster": "domain-c1", "name": "Lab-Cluster"},
               {"cluster": "domain-c2", "name": "DR-Cluster"}]
# vm-100 runs on Lab-Cluster/host-1, vm-101 on DR-Cluster/host-2.
VC_BY_CLUSTER = {"domain-c1": ["vm-100"], "domain-c2": ["vm-101"]}
VC_HOSTS_BY_CLUSTER = {"domain-c1": ["host-1"], "domain-c2": ["host-2"]}
VC_DATACENTERS = [{"datacenter": "datacenter-3", "name": "Lab"}]
# A distributed port-group beside a standard one, so the switch kind is a
# fact read off the hypervisor rather than guessed from the connector.
VC_NETWORKS = [
    {"network": "network-1", "name": "VM Network", "type": "STANDARD_PORTGROUP"},
    {"network": "dvpg-1", "name": "DSwitch-Prod",
     "type": "DISTRIBUTED_PORTGROUP"},
]
# The folder tree, as `?parent_folders=` walks it: "vm" is a vCenter
# built-in and gets stripped, so web01 reads as "Test site / Linux".
VC_FOLDERS = [
    {"folder": "group-v1", "name": "vm", "type": "VIRTUAL_MACHINE"},
    {"folder": "group-v2", "name": "Test site", "type": "VIRTUAL_MACHINE"},
    {"folder": "group-v3", "name": "Linux", "type": "VIRTUAL_MACHINE"},
]
VC_FOLDER_KIDS = {"group-v1": ["group-v2"], "group-v2": ["group-v3"]}
VC_VMS_BY_FOLDER = {"group-v3": ["vm-100"]}
VC_DETAIL = {
    "vm-100": {
        "name": "web01", "power_state": "POWERED_ON",
        "guest_OS": "RHEL_8_64",
        # The detail's identity is the VM's, not the guest's: no OS name
        # here, as a real vCenter 8.0.3 answers.
        "identity": {"bios_uuid": "4211aaaa", "instance_uuid": "5011bbbb",
                     "name": "web01"},
        "cpu": {"count": 4}, "memory": {"size_MiB": 8192},
        "disks": {"2000": {"capacity": 40 * 1024**3}},
        "nics": {"4000": {"label": "Network adapter 1",
                          "mac_address": "00:50:56:AA:BB:CC",
                          "backing": {"type": "STANDARD_PORTGROUP",
                                      "network": "network-1",
                                      "network_name": "VM Network"}}},
    },
    "vm-101": {
        "name": "db01", "power_state": "POWERED_OFF",
        "cpu": {"count": 2}, "memory": {"size_MiB": 4096},
        "disks": {"2000": {"capacity": 20 * 1024**3}},
        # A real vDS backing has no network_name - only the MoRef. That
        # omission is the whole #46 vDS naming bug, so the fixture keeps it.
        "nics": {"4000": {"label": "Network adapter 1",
                          "mac_address": "00:50:56:DD:EE:FF",
                          "backing": {"type": "DISTRIBUTED_PORTGROUP",
                                      "network": "dvpg-1"}}},
    },
}
VC_GUEST_NET = {
    "vm-100": [{
        "mac_address": "00:50:56:AA:BB:CC", "nic": "4000",
        "ip": {"ip_addresses": [
            {"ip_address": "10.77.0.40", "prefix_length": 24,
             "state": "PREFERRED"},
            {"ip_address": "fe80::5", "prefix_length": 64},
        ]},
    }],
}


class FakeVCenter:
    """Stand-in for VCenterClient - routes REST paths to the fixtures above."""

    #: ``/guest/identity`` bodies by MoRef. Empty by default, so every VM
    #: answers as if VMware Tools were not running and the platform comes
    #: from the guest_OS enum.
    identities: dict = {}

    def __init__(self, source):
        self.source = source

    def login(self):
        return self

    def get(self, path):
        if path == "vcenter/vm":
            return VC_VMS
        if path == "vcenter/host":
            return VC_HOSTS
        if path == "vcenter/cluster":
            return VC_CLUSTERS
        if path == "vcenter/vm?hosts=host-1":
            return [{"vm": "vm-100"}]
        if path == "vcenter/vm?hosts=host-2":
            return [{"vm": "vm-101"}]
        if path.startswith("vcenter/vm?clusters="):
            cm = path.split("=", 1)[1]
            return [{"vm": v} for v in VC_BY_CLUSTER.get(cm, [])]
        if path.startswith("vcenter/host?clusters="):
            cm = path.split("=", 1)[1]
            return [{"host": h} for h in VC_HOSTS_BY_CLUSTER.get(cm, [])]
        if path == "vcenter/network":
            return VC_NETWORKS
        if path == "vcenter/datacenter":
            return VC_DATACENTERS
        if path == "vcenter/folder":
            return VC_FOLDERS
        if path.startswith("vcenter/folder?parent_folders="):
            fid = path.split("=", 1)[1]
            kids = VC_FOLDER_KIDS.get(fid, [])
            return [f for f in VC_FOLDERS if f["folder"] in kids]
        if path.startswith("vcenter/vm?folders="):
            fid = path.split("=", 1)[1]
            return [{"vm": v} for v in VC_VMS_BY_FOLDER.get(fid, [])]
        if path.startswith("vcenter/vm?datacenters="):
            return [{"vm": v["vm"]} for v in VC_VMS]
        if path.startswith("vcenter/host?datacenters="):
            return [{"host": h["host"]} for h in VC_HOSTS]
        if path.endswith("/guest/networking/interfaces"):
            moref = path.split("/")[2]  # vcenter/vm/<moref>/guest/...
            return VC_GUEST_NET.get(moref, [])
        if path.endswith("/guest/identity"):
            moref = path.split("/")[2]
            if moref not in self.identities:
                # What vCenter 7.0U2+/8 answers while Tools is not running.
                raise VirtAPIError(f"vCenter API returned 503 for {path}.")
            return self.identities[moref]
        if path.startswith("vcenter/vm/"):
            return VC_DETAIL.get(path.split("/")[-1], {})
        raise AssertionError(f"unexpected path {path}")

    def close(self):
        pass


class VCenterSyncTests(TestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.source = VirtualizationSource.objects.create(
            tenant=self.tenant, name="vc", kind="vcenter", host="192.0.2.40",
            port=443, credentials={"username": "administrator@vsphere.local",
                                   "password": "s"},
            sync_mode="auto",
        )
        self.prefix = Prefix.objects.create(tenant=self.tenant, cidr="10.77.0.0/24")

    def sync(self):
        with mock.patch("integrations.virt_client.VCenterClient", FakeVCenter):
            return virt_sync.sync_vcenter(self.source)

    def test_guests_land_in_the_cluster_they_actually_run_on(self):
        """Multi-cluster vCenters used to collapse into one fake cluster.

        The VM summary carries no cluster, so the sync named a single cluster
        after the source and put every guest in it. `?clusters=` filters by
        cluster the same way `?hosts=` already did - so each guest now lands
        where it runs, which is also what makes site inheritance meaningful.
        """
        self.sync()

        self.assertEqual(
            VirtualMachine.objects.get(name="web01").cluster.name, "Lab-Cluster"
        )
        self.assertEqual(
            VirtualMachine.objects.get(name="db01").cluster.name, "DR-Cluster"
        )
        # Both clusters are real rows, and nothing was named after the source.
        self.assertEqual(Cluster.objects.count(), 2)
        self.assertFalse(Cluster.objects.filter(name=self.source.name).exists())

    def test_a_guest_on_no_cluster_falls_back_to_the_source_name(self):
        """Standalone ESXi has no cluster at all - that path must stay green.

        It is also the shape of the dev box, so this is the case a live run
        actually exercises.
        """
        class NoClusters(FakeVCenter):
            def get(self, path):
                if path == "vcenter/cluster":
                    return []
                if path.startswith(("vcenter/vm?clusters=",
                                    "vcenter/host?clusters=")):
                    return []
                return super().get(path)

        with mock.patch("integrations.virt_client.VCenterClient", NoClusters):
            virt_sync.sync_vcenter(self.source)

        self.assertEqual(
            VirtualMachine.objects.get(name="web01").cluster.name,
            self.source.name,
        )

    def test_full_sync_maps_cluster_vms_interfaces_ips(self):
        counts = self.sync()
        self.assertEqual(counts["vms"], 2)
        self.assertEqual(counts["vms_created"], 2)

        cluster = Cluster.objects.get(tenant=self.tenant, name="Lab-Cluster")
        self.assertEqual(cluster.type.name, "VMware vCenter")

        vm = VirtualMachine.objects.get(name="web01")
        self.assertEqual(vm.cluster, cluster)
        self.assertEqual(vm.vcpus, 4)
        self.assertEqual(vm.memory_mb, 8192)
        self.assertEqual(vm.disk_gb, 40)

        iface = VMInterface.objects.get(vm=vm)
        self.assertEqual(iface.name, "Network adapter 1")
        self.assertEqual(iface.mac_address, "00:50:56:aa:bb:cc")

        ip = IPAddress.objects.get(ip_address="10.77.0.40")
        self.assertEqual(ip.assigned_vm, vm)
        self.assertEqual(ip.assigned_vm_interface, iface)
        vm.refresh_from_db()
        self.assertEqual(vm.primary_ip, ip)

    def test_a_nic_is_matched_by_mac_before_name(self):
        """An adapter whose MAC is on an interface the operator named
        differently is that interface - not a second one with the same MAC."""
        ctype = ClusterType.objects.create(tenant=self.tenant, name="Mine", slug="mine")
        cluster = Cluster.objects.create(tenant=self.tenant, name="ops", type=ctype)
        vm = VirtualMachine.objects.create(tenant=self.tenant, name="web01",
                                           cluster=cluster)
        eth0 = VMInterface.objects.create(vm=vm, name="eth0",
                                          mac_address="00-50-56-AA-BB-CC")
        self.sync()
        self.sync()
        self.assertEqual(list(VMInterface.objects.filter(vm=vm)), [eth0])
        ip = IPAddress.objects.get(ip_address="10.77.0.40")
        self.assertEqual(ip.assigned_vm_interface, eth0)

    def test_moref_becomes_integer_vmid(self):
        self.sync()
        self.assertTrue(VirtGuest.objects.filter(vmid=100, kind="vmware").exists())
        self.assertTrue(VirtGuest.objects.filter(vmid=101).exists())

    def test_powered_off_vm_gets_no_guest_ip(self):
        self.sync()
        db = VirtualMachine.objects.get(name="db01")
        # NIC still comes from hardware; no guest-tools IP for a powered-off VM.
        self.assertTrue(VMInterface.objects.filter(vm=db).exists())
        self.assertFalse(IPAddress.objects.filter(assigned_vm=db).exists())

    def test_node_maps_to_esxi_host_device(self):
        host = Device.objects.create(tenant=self.tenant, name="esxi-lab-01")
        self.sync()
        vm = VirtualMachine.objects.get(name="web01")
        self.assertEqual(vm.device, host)

    def test_sync_is_idempotent(self):
        self.sync()
        self.sync()
        self.assertEqual(VirtualMachine.objects.count(), 2)
        self.assertEqual(VMInterface.objects.count(), 2)
        self.assertEqual(IPAddress.objects.count(), 1)

    def test_review_mode_queues_changes(self):
        from integrations.models import VirtChange

        self.source.sync_mode = "review"
        self.source.save(update_fields=["sync_mode"])
        counts = self.sync()
        self.assertEqual(counts["vms_created"], 0)
        self.assertEqual(VirtualMachine.objects.count(), 0)
        self.assertEqual(VirtChange.objects.filter(kind="new_guest").count(), 2)

    def test_dispatch_routes_vcenter_engine(self):
        from integrations.models import IntegrationSettings
        from integrations.sync_tasks import run_virt_sync

        IntegrationSettings.objects.create(
            tenant=self.tenant, virt_proxmox_enabled=True, virt_vcenter_enabled=True
        )
        with mock.patch("integrations.virt_client.VCenterClient", FakeVCenter):
            counts = run_virt_sync(str(self.source.id))
        self.assertEqual(counts["vms"], 2)


class VirtChangeApiTests(TestCase):
    """The review inbox API: list (non-ignored default), accept, ignore."""

    def setUp(self):
        from django.contrib.auth.models import User
        from rest_framework.test import APIClient

        from auth_api.models import ObjectPermission, UserProfile
        from integrations.models import IntegrationSettings, VirtChange, VirtGuest

        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        IntegrationSettings.objects.create(
            tenant=self.tenant, virt_proxmox_enabled=True, virt_vcenter_enabled=True
        )
        self.source = VirtualizationSource.objects.create(
            tenant=self.tenant, name="pve", host="192.0.2.30",
            credentials={"token_id": "a@pam!t", "secret": "s"},
            sync_mode="review",
        )
        self.guest = VirtGuest.objects.create(
            source=self.source, vmid=100, node="pve1", kind="qemu"
        )
        self.change = VirtChange.objects.create(
            source=self.source, guest=self.guest, kind="new_guest",
            detail={"name": "router-vm", "vcpus": 4, "memory_mb": 4096,
                    "cluster": "PVE-CLUSTER01"},
        )
        self.user = User.objects.create_user("op", password="x")
        UserProfile.objects.create(user=self.user).tenants.add(self.tenant)
        p = ObjectPermission.objects.create(
            name="virt-op", object_types=["virtchange"],
            actions=["view", "change"],
        )
        p.users.add(self.user)
        p.tenants.set([self.tenant])
        self.client = APIClient()
        self.client.force_login(self.user)
        self.client.post(f"/api/tenants/{self.tenant.id}/switch/")

    def test_accepting_iface_extra_deletes_the_named_interfaces(self):
        """Accept on "Interface not on hypervisor" takes the hypervisor's
        word: the Danbyte rows go. It used to no-op, so the button dismissed
        the row while claiming to apply it."""
        from api.models import Cluster, ClusterType, VirtualMachine, VMInterface
        from integrations.models import VirtChange

        ctype = ClusterType.objects.create(tenant=self.tenant, name="pve")
        cluster = Cluster.objects.create(
            tenant=self.tenant, name="c1", type=ctype
        )
        vm = VirtualMachine.objects.create(
            tenant=self.tenant, name="vm1", cluster=cluster
        )
        self.guest.vm = vm
        self.guest.save(update_fields=["vm"])
        VMInterface.objects.create(vm=vm, name="Network Adapter 1")
        VMInterface.objects.create(vm=vm, name="keep-me")
        change = VirtChange.objects.create(
            source=self.source, guest=self.guest, kind="iface_extra",
            detail={"names": ["Network Adapter 1"]},
        )

        r = self.client.post(f"/api/virt-changes/{change.id}/accept/")
        self.assertEqual(r.status_code, 200, r.content)
        names = set(VMInterface.objects.filter(vm=vm).values_list("name", flat=True))
        self.assertEqual(names, {"keep-me"})
        self.assertFalse(VirtChange.objects.filter(pk=change.pk).exists())

    def test_list_hides_ignored_by_default(self):
        from integrations.models import VirtChange, VirtGuest

        g2 = VirtGuest.objects.create(source=self.source, vmid=101, kind="lxc")
        VirtChange.objects.create(
            source=self.source, guest=g2, kind="new_guest", ignored=True,
            detail={"name": "x"},
        )
        res = self.client.get("/api/virt-changes/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["count"], 1)
        res = self.client.get("/api/virt-changes/?ignored=1")
        self.assertEqual(res.json()["count"], 2)

    def test_accept_creates_vm(self):
        res = self.client.post(f"/api/virt-changes/{self.change.id}/accept/")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertTrue(VirtualMachine.objects.filter(name="router-vm").exists())

    def test_ignore_marks_row(self):
        from integrations.models import VirtChange

        res = self.client.post(f"/api/virt-changes/{self.change.id}/ignore/")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertTrue(VirtChange.objects.get(id=self.change.id).ignored)

    def test_endpoint_404_without_toggle(self):
        from integrations.models import IntegrationSettings

        IntegrationSettings.objects.filter(tenant=self.tenant).update(
            virt_proxmox_enabled=False, virt_vcenter_enabled=False
        )
        self.assertEqual(self.client.get("/api/virt-changes/").status_code, 404)

    def test_cannot_create_via_post(self):
        # No `add` grant (and create() 405s anyway) - either way it's refused.
        res = self.client.post("/api/virt-changes/", {}, format="json")
        self.assertIn(res.status_code, (403, 405))


class AddressPlacementTests(TestCase):
    """Which VRF's prefixes a synced address may land in.

    The default (pinned + no VRF = Global) is exactly what shipped before
    placement existed, so the tests above must keep passing untouched. These
    cover what an operator can now choose instead.
    """

    def setUp(self):
        from api.models import VRF

        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.source = VirtualizationSource.objects.create(
            tenant=self.tenant, name="pve", host="192.0.2.30",
            credentials={"token_id": "a@pam!t", "secret": "s"},
            sync_mode="auto",
        )
        self.prod = VRF.objects.create(tenant=self.tenant, name="prod")
        self.dr = VRF.objects.create(tenant=self.tenant, name="dr")

    def sync(self):
        with mock.patch.object(virt_sync, "proxmox_get", side_effect=fake_get):
            return virt_sync.sync_proxmox(self.source)

    def _prefix(self, cidr="10.77.0.0/24", vrf=None):
        return Prefix.objects.create(tenant=self.tenant, cidr=cidr, vrf=vrf)

    def _pin(self, vrf, *, search=False):
        self.source.vrf = vrf
        self.source.vrf_mode = "search" if search else "pinned"
        self.source.save(update_fields=["vrf", "vrf_mode"])

    # ── pinned ───────────────────────────────────────────────────────────
    def test_pinned_to_a_vrf_places_the_address_there(self):
        self._prefix(vrf=self.prod)
        self._pin(self.prod)
        counts = self.sync()
        self.assertEqual(counts["ips"], 1)
        self.assertEqual(counts["ips_skipped"], 0)
        self.assertEqual(
            IPAddress.objects.get(ip_address="10.77.0.30").vrf_id, self.prod.id
        )

    def test_a_pin_is_a_hard_scope_not_a_preference(self):
        """Pinned to a VRF with no matching prefix must skip, not fall back.

        A Global prefix exists and would fit - using it anyway would file the
        address in a routing domain the operator explicitly didn't name.
        """
        self._prefix()  # Global
        self._pin(self.dr)  # …but the source says dr
        counts = self.sync()
        self.assertEqual(counts["ips"], 0)
        self.assertEqual(counts["ips_skipped"], 1)
        self.assertEqual(IPAddress.objects.count(), 0)

    # ── search ───────────────────────────────────────────────────────────
    def test_search_finds_a_prefix_outside_the_preferred_vrf(self):
        self._prefix(vrf=self.prod)
        self._pin(None, search=True)  # prefer Global, allowed to look further
        counts = self.sync()
        self.assertEqual(counts["ips"], 1)
        self.assertEqual(
            IPAddress.objects.get(ip_address="10.77.0.30").vrf_id, self.prod.id
        )

    def test_search_is_additive_and_never_relocates(self):
        """Preference beats specificity, deliberately.

        A plain longest-match across all VRFs would move an address that sits
        happily in a Global /8 today into a /24 in some other VRF - a silent
        data change on upgrade. The preferred VRF is always tried first.
        """
        self._prefix("10.0.0.0/8")            # Global, less specific
        self._prefix("10.77.0.0/24", self.prod)  # prod, more specific
        self._pin(None, search=True)
        self.sync()
        self.assertIsNone(
            IPAddress.objects.get(ip_address="10.77.0.30").vrf_id,
            "search relocated an address that already placed in Global",
        )

    def test_search_skips_rather_than_guessing_between_vrfs(self):
        self._prefix("10.77.0.0/24", self.prod)
        self._prefix("10.77.0.0/24", self.dr)
        self._pin(None, search=True)  # nothing in Global to prefer
        counts = self.sync()
        self.assertEqual(counts["ips"], 0)
        self.assertEqual(counts["ips_skipped"], 1)
        self.source.refresh_from_db()
        warning = " ".join(self.source.last_sync_skipped)
        self.assertIn("prod", warning)
        self.assertIn("dr", warning)

    # ── the interface override ───────────────────────────────────────────
    def test_interface_vrf_overrides_the_source_policy(self):
        self._prefix(vrf=self.prod)
        self._prefix("10.99.0.0/24", self.dr)  # so dr isn't simply empty
        self._pin(self.dr)  # source says dr…
        self.sync()  # first pass creates the interface
        iface = VMInterface.objects.get(mac_address="aa:bb:cc:00:11:22")
        iface.vrf = self.prod  # …the operator says prod for this NIC
        iface.save(update_fields=["vrf"])

        counts = self.sync()

        self.assertEqual(counts["ips"], 1)
        self.assertEqual(
            IPAddress.objects.get(ip_address="10.77.0.30").vrf_id, self.prod.id
        )

    def test_sync_never_writes_the_interface_vrf(self):
        """Layer 1 is the operator's field - reading it is the whole contract."""
        self._prefix(vrf=self.prod)
        self._pin(self.prod)
        self.sync()
        iface = VMInterface.objects.get(mac_address="aa:bb:cc:00:11:22")
        self.assertIsNone(iface.vrf_id)

    # ── diagnostics ──────────────────────────────────────────────────────
    def test_unplaceable_addresses_are_explained_on_the_source(self):
        self._pin(self.prod)  # no prefix anywhere
        self.sync()
        self.source.refresh_from_db()
        self.assertTrue(self.source.last_sync_skipped)
        self.assertIn("prod", " ".join(self.source.last_sync_skipped))

    def test_a_clean_run_clears_stale_warnings(self):
        self._pin(self.prod)
        self.sync()
        self.assertTrue(self.source.__class__.objects.get(
            pk=self.source.pk).last_sync_skipped)
        self._prefix(vrf=self.prod)
        self.sync()
        self.source.refresh_from_db()
        self.assertEqual(self.source.last_sync_skipped, [])


class NetworkPlacementTests(TestCase):
    """The vSwitch / port-group layers - "on this switch it's this VRF".

    A vSwitch trunks many VLANs, so both levels exist: the switch is the
    default, a network on it overrides. Both are read live at sync time, so
    changing one takes effect on the next pass with nothing to backfill.
    """

    def setUp(self):
        from api.models import VRF

        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.source = VirtualizationSource.objects.create(
            tenant=self.tenant, name="pve", host="192.0.2.30",
            credentials={"token_id": "a@pam!t", "secret": "s"},
            sync_mode="auto", sync_networks=True,
        )
        self.prod = VRF.objects.create(tenant=self.tenant, name="prod")
        self.dmz = VRF.objects.create(tenant=self.tenant, name="dmz")
        self.dr = VRF.objects.create(tenant=self.tenant, name="dr")

    def sync(self):
        with mock.patch.object(virt_sync, "proxmox_get", side_effect=fake_get):
            return virt_sync.sync_proxmox(self.source)

    def _prefix(self, vrf=None, cidr="10.77.0.0/24"):
        return Prefix.objects.create(tenant=self.tenant, cidr=cidr, vrf=vrf)

    def _discover(self):
        """First pass: materialise the switch/network rows so they can be set."""
        self.sync()
        from integrations.models import VirtNetwork

        # The fixture NIC is on vmbr0 tag 10 → ext_key "vmbr0:10".
        return VirtNetwork.objects.get(source=self.source, ext_key="vmbr0:10")

    def test_switch_vrf_places_the_address(self):
        self._prefix(self.prod)
        net = self._discover()
        sw = net.vswitch
        sw.vrf = self.prod
        sw.save(update_fields=["vrf"])

        counts = self.sync()

        self.assertEqual(counts["ips"], 1)
        self.assertEqual(
            IPAddress.objects.get(ip_address="10.77.0.30").vrf_id, self.prod.id
        )

    def test_network_vrf_overrides_its_switch(self):
        self._prefix(self.dmz)
        self._prefix(self.prod, cidr="10.90.0.0/24")  # so prod isn't just empty
        net = self._discover()
        net.vswitch.vrf = self.prod  # switch-wide default…
        net.vswitch.save(update_fields=["vrf"])
        net.vrf = self.dmz  # …overridden for this port-group
        net.save(update_fields=["vrf"])

        counts = self.sync()

        self.assertEqual(counts["ips"], 1)
        self.assertEqual(
            IPAddress.objects.get(ip_address="10.77.0.30").vrf_id, self.dmz.id
        )

    def test_interface_vrf_beats_the_network(self):
        self._prefix(self.prod)
        self._prefix(self.dmz, cidr="10.90.0.0/24")
        net = self._discover()
        net.vrf = self.dmz
        net.save(update_fields=["vrf"])
        iface = VMInterface.objects.get(mac_address="aa:bb:cc:00:11:22")
        iface.vrf = self.prod
        iface.save(update_fields=["vrf"])

        self.sync()

        self.assertEqual(
            IPAddress.objects.get(ip_address="10.77.0.30").vrf_id, self.prod.id
        )

    def test_network_without_a_vrf_falls_through_to_the_source(self):
        """Empty means "no opinion", which is not the same as Global."""
        self._prefix(self.dr)
        self.source.vrf = self.dr
        self.source.save(update_fields=["vrf"])
        net = self._discover()
        self.assertIsNone(net.vrf_id)
        self.assertIsNone(net.vswitch.vrf_id)

        counts = self.sync()

        self.assertEqual(counts["ips"], 1)
        self.assertEqual(
            IPAddress.objects.get(ip_address="10.77.0.30").vrf_id, self.dr.id
        )

    def test_layer_is_inert_when_networks_are_not_synced(self):
        self.source.sync_networks = False
        self.source.save(update_fields=["sync_networks"])
        self._prefix()  # Global
        counts = self.sync()
        self.assertEqual(counts["ips"], 1)
        self.assertIsNone(
            IPAddress.objects.get(ip_address="10.77.0.30").vrf_id
        )


class VirtNetworkVrfApiTests(TestCase):
    """The port-group VRF is the one writable field on an otherwise mirrored row."""

    def setUp(self):
        from django.contrib.auth import get_user_model

        from api.models import VRF
        from integrations.models import IntegrationSettings, VirtNetwork

        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        IntegrationSettings.objects.create(
            tenant=self.tenant, virt_proxmox_enabled=True, virt_vcenter_enabled=True
        )
        self.source = VirtualizationSource.objects.create(
            tenant=self.tenant, name="pve", host="192.0.2.30",
            credentials={"token_id": "a@pam!t", "secret": "s"},
        )
        self.sw = VirtualSwitch.objects.create(tenant=self.tenant, name="vmbr0")
        self.net = VirtNetwork.objects.create(
            source=self.source, ext_key="vmbr0:10", name="DMZ", vswitch=self.sw
        )
        self.vrf = VRF.objects.create(tenant=self.tenant, name="dmz")
        user = get_user_model().objects.create_superuser("admin", "a@b.c", "pw")
        self.client.force_login(user)
        sess = self.client.session
        sess["current_tenant_id"] = str(self.tenant.id)
        sess.save()

    def test_patching_the_vrf(self):
        r = self.client.patch(
            f"/api/virt-networks/{self.net.id}/",
            {"vrf_id": str(self.vrf.id)}, content_type="application/json",
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.net.refresh_from_db()
        self.assertEqual(self.net.vrf_id, self.vrf.id)
        self.assertEqual(r.json()["vrf"], {
            "id": str(self.vrf.id), "name": "dmz", "inherited": False,
        })

    def test_an_unset_network_reports_the_switchs_vrf_as_inherited(self):
        self.sw.vrf = self.vrf
        self.sw.save(update_fields=["vrf"])
        r = self.client.get(f"/api/virt-networks/?vswitch={self.sw.id}")
        row = r.json()["results"][0]
        self.assertEqual(row["vrf"]["name"], "dmz")
        self.assertTrue(row["vrf"]["inherited"])
        # vrf_id is write-only; `inherited` is what tells a reader the value
        # came from the switch rather than from this network.
        self.assertNotIn("vrf_id", row)

    def test_mirrored_fields_stay_read_only(self):
        r = self.client.patch(
            f"/api/virt-networks/{self.net.id}/",
            {"name": "renamed", "ext_key": "hacked"},
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.net.refresh_from_db()
        self.assertEqual(self.net.name, "DMZ")
        self.assertEqual(self.net.ext_key, "vmbr0:10")

    def test_a_foreign_tenants_vrf_is_refused(self):
        from api.models import VRF

        other_org = Organization.objects.create(name="X", slug="x")
        other = Tenant.objects.create(org=other_org, name="X", slug="x")
        foreign = VRF.objects.create(tenant=other, name="theirs")
        r = self.client.patch(
            f"/api/virt-networks/{self.net.id}/",
            {"vrf_id": str(foreign.id)}, content_type="application/json",
        )
        self.assertEqual(r.status_code, 400, r.content)
        self.net.refresh_from_db()
        self.assertIsNone(self.net.vrf_id)


class HostDeviceTests(TestCase):
    """Opt-in: the hypervisor's own nodes become Devices (#34).

    Off by default because this writes into the *physical* inventory, which is
    the operator's territory. On, it fills only what the hypervisor actually
    reports and leaves the judgement calls - device type, site - alone.
    """

    def setUp(self):
        from api.status_registry import seed_builtin_statuses

        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        seed_builtin_statuses(self.tenant)
        self.source = VirtualizationSource.objects.create(
            tenant=self.tenant, name="pve", host="192.0.2.30",
            credentials={"token_id": "a@pam!t", "secret": "s"},
            sync_mode="auto",
        )
        Prefix.objects.create(tenant=self.tenant, cidr="10.77.0.0/24")

    def sync(self):
        with mock.patch.object(virt_sync, "proxmox_get", side_effect=fake_get):
            return virt_sync.sync_proxmox(self.source)

    def _enable(self):
        self.source.sync_hosts = True
        self.source.save(update_fields=["sync_hosts"])

    def test_off_by_default_creates_no_devices(self):
        counts = self.sync()
        self.assertEqual(Device.objects.count(), 0)
        self.assertEqual(counts["hosts"], 0)

    def test_nodes_become_devices(self):
        self._enable()
        counts = self.sync()
        self.assertEqual(counts["hosts"], 2)
        names = set(Device.objects.values_list("name", flat=True))
        self.assertEqual(names, {"pve1", "pve2"})
        dev = Device.objects.get(name="pve1")
        self.assertEqual(dev.role.name, "Hypervisor")
        self.assertEqual(dev.cluster.name, "PVE-CLUSTER01")
        self.assertIsNotNone(dev.status)

    def test_type_and_site_are_left_to_the_operator(self):
        """Nothing on the wire says what they are, so nothing is invented."""
        self._enable()
        self.sync()
        dev = Device.objects.get(name="pve1")
        self.assertIsNone(dev.device_type_id)
        self.assertIsNone(dev.site_id)

    def test_idempotent(self):
        self._enable()
        self.sync()
        counts = self.sync()
        self.assertEqual(Device.objects.count(), 2)
        self.assertEqual(counts["hosts"], 0)  # nothing new the second time
        self.assertEqual(DeviceRole.objects.filter(name="Hypervisor").count(), 1)

    def test_an_existing_host_is_matched_case_insensitively(self):
        """The uniqueness constraint is case-sensitive but the lookup isn't.

        Matching any other way would mint "pve1" beside the operator's "PVE1".
        """
        mine = Device.objects.create(
            tenant=self.tenant, name="PVE1", description="mine"
        )
        self._enable()
        counts = self.sync()
        self.assertEqual(counts["hosts"], 1)  # only pve2 was new
        self.assertEqual(Device.objects.filter(name__iexact="pve1").count(), 1)
        mine.refresh_from_db()
        self.assertEqual(mine.description, "mine")  # never restyled
        self.assertEqual(mine.cluster.name, "PVE-CLUSTER01")  # blank-filled

    def test_vms_link_to_their_host(self):
        """The payoff: no hand-created Devices needed for host linkage."""
        self._enable()
        self.sync()
        vm = VirtualMachine.objects.get(name="router-vm")
        self.assertEqual(vm.device.name, "pve1")

    def test_bridge_uplinks_find_the_created_hosts_nics(self):
        """The bigger payoff - uplink auto-sync used to bail with no Device."""
        from api.models import Interface

        self._enable()
        self.source.sync_networks = True
        self.source.save(update_fields=["sync_networks"])
        self.sync()  # creates pve1 as a Device

        # Model the node's real NICs, as an operator would (or an SNMP sync).
        dev = Device.objects.get(name="pve1")
        for nic in ("eno1", "eno2"):
            Interface.objects.create(device=dev, name=nic)

        counts = self.sync()

        self.assertEqual(counts["uplinks"], 2)
        sw = VirtualSwitch.objects.get(name="vmbr0")
        self.assertEqual(
            set(sw.uplink_interfaces.values_list("name", flat=True)),
            {"eno1", "eno2"},
        )

    def test_an_existing_role_holding_the_slug_is_reused(self):
        """(tenant, slug) is unique - creating past it would 500 the sync."""
        mine = DeviceRole.objects.create(
            tenant=self.tenant, name="HV", slug="hypervisor"
        )
        self._enable()
        self.sync()
        self.assertEqual(DeviceRole.objects.count(), 1)
        self.assertEqual(Device.objects.get(name="pve1").role_id, mine.id)


class SitePlacementSyncTests(TestCase):
    """Placement wired through the vCenter sync (#34).

    The reporter asked for site assignment driven by structure rather than IP
    addresses. These cover the whole path: hierarchy fallback, explicit rules,
    folder inheritance, and the refusal to invent a Site.
    """

    def setUp(self):
        from api.models import Site

        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.source = VirtualizationSource.objects.create(
            tenant=self.tenant, name="vc", host="192.0.2.20", kind="vcenter",
            credentials={"username": "u", "password": "p"}, sync_mode="auto",
            sync_hosts=True,
        )
        Prefix.objects.create(tenant=self.tenant, cidr="10.77.0.0/24")
        self.Site = Site

    def sync(self):
        with mock.patch("integrations.virt_client.VCenterClient", FakeVCenter):
            return virt_sync.sync_vcenter(self.source)

    def _rule(self, scope, pattern, site, **kw):
        from integrations.models import VirtPlacementRule

        return VirtPlacementRule.objects.create(
            source=self.source, scope=scope, pattern=pattern, site=site, **kw
        )

    def test_a_site_named_after_the_datacenter_is_used(self):
        """The hierarchy, as the implicit last rule - zero configuration."""
        lab = self.Site.objects.create(tenant=self.tenant, name="Lab")
        self.sync()
        self.assertEqual(VirtualMachine.objects.get(name="web01").site_id, lab.id)
        self.assertEqual(Device.objects.get(name="esxi-lab-01").site_id, lab.id)

    def test_nothing_is_placed_when_no_site_matches(self):
        """A Site is a physical fact - the sync must never invent one.

        A site exists but isn't named after anything here, which is the real
        "why didn't my host get a site?" case.
        """
        self.Site.objects.create(tenant=self.tenant, name="Somewhere else")
        self.sync()
        self.assertEqual(self.Site.objects.count(), 1)
        self.assertIsNone(VirtualMachine.objects.get(name="web01").site_id)
        self.source.refresh_from_db()
        self.assertTrue(
            any("Lab" in w for w in self.source.last_sync_skipped),
            f"expected an unplaced warning, got {self.source.last_sync_skipped}",
        )

    def test_a_rule_beats_the_datacenter_name(self):
        self.Site.objects.create(tenant=self.tenant, name="Lab")
        dr = self.Site.objects.create(tenant=self.tenant, name="DR")
        self._rule("cluster", "DR-*", dr)
        self.sync()
        # db01 runs on DR-Cluster, web01 on Lab-Cluster.
        self.assertEqual(VirtualMachine.objects.get(name="db01").site_id, dr.id)
        self.assertEqual(
            VirtualMachine.objects.get(name="web01").site.name, "Lab"
        )

    def test_a_folder_rule_reaches_a_vm_in_a_subfolder(self):
        """web01 sits in "Test site / Linux"; the rule names only "Test site"."""
        branch = self.Site.objects.create(tenant=self.tenant, name="Branch")
        self._rule("folder", "Test site", branch)
        self.sync()
        self.assertEqual(
            VirtualMachine.objects.get(name="web01").site_id, branch.id
        )

    def test_a_deeper_folder_rule_wins(self):
        branch = self.Site.objects.create(tenant=self.tenant, name="Branch")
        inner = self.Site.objects.create(tenant=self.tenant, name="Inner")
        self._rule("folder", "Test site", branch)
        self._rule("folder", "Linux", inner)
        self.sync()
        self.assertEqual(
            VirtualMachine.objects.get(name="web01").site_id, inner.id
        )

    def test_an_operator_site_is_never_overwritten(self):
        lab = self.Site.objects.create(tenant=self.tenant, name="Lab")
        other = self.Site.objects.create(tenant=self.tenant, name="Mine")
        self.sync()
        vm = VirtualMachine.objects.get(name="web01")
        vm.site = other
        vm.save(update_fields=["site"])

        self.sync()

        vm.refresh_from_db()
        self.assertEqual(vm.site_id, other.id)
        self.assertNotEqual(vm.site_id, lab.id)

    def test_folders_are_not_walked_without_a_folder_rule(self):
        """The tree walk is a call per folder - it must not run for nothing.

        Folder groups are the other reader, so they are switched off here.
        """
        self.Site.objects.create(tenant=self.tenant, name="Lab")
        self.source.sync_vm_groups = False
        self.source.save(update_fields=["sync_vm_groups"])
        seen = []
        real = FakeVCenter.get

        def spy(self_, path):
            seen.append(path)
            return real(self_, path)

        with mock.patch.object(FakeVCenter, "get", spy):
            self.sync()
        self.assertFalse(
            [p for p in seen if "parent_folders" in p],
            "walked the folder tree with no folder rules configured",
        )


class InterfaceDriftTests(TestCase):
    """An interface Danbyte has but the hypervisor doesn't (#34 follow-up).

    Both engines were additive only: they created what was missing and never
    noticed the reverse. Disks already pruned their own rows via
    `created_disk`; VMInterface had no equivalent, so nothing could safely be
    removed - an operator's hand-made NIC was indistinguishable from a stale
    synced one.
    """

    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.source = VirtualizationSource.objects.create(
            tenant=self.tenant, name="pve", host="192.0.2.30",
            credentials={"token_id": "a@pam!t", "secret": "s"},
            sync_mode="auto",
        )
        Prefix.objects.create(tenant=self.tenant, cidr="10.77.0.0/24")

    def sync(self):
        with mock.patch.object(virt_sync, "proxmox_get", side_effect=fake_get):
            return virt_sync.sync_proxmox(self.source)

    def _guest(self, name="router-vm"):
        from integrations.models import VirtGuest

        return VirtGuest.objects.get(vm__name=name)

    def test_synced_interfaces_are_marked_as_ours(self):
        self.sync()
        iface = VMInterface.objects.get(vm__name="router-vm")
        self.assertTrue(iface.created_interface)

    def test_an_operator_interface_is_flagged_not_deleted(self):
        """The case reported: a hand-added NIC should raise drift."""
        from integrations.models import VirtChange

        self.sync()
        vm = VirtualMachine.objects.get(name="router-vm")
        VMInterface.objects.create(vm=vm, name="etc 01")

        self.sync()

        self.assertTrue(
            VMInterface.objects.filter(vm=vm, name="etc 01").exists(),
            "an operator's interface must never be deleted by a sync",
        )
        change = VirtChange.objects.get(kind="iface_extra", vm=vm)
        self.assertEqual(change.detail["names"], ["etc 01"])

    def test_a_stale_synced_interface_is_pruned(self):
        """Sync-created bookkeeping that vanished is the sync's to clean up."""
        self.sync()
        vm = VirtualMachine.objects.get(name="router-vm")
        VMInterface.objects.create(
            vm=vm, name="net9", created_interface=True
        )

        self.sync()

        self.assertFalse(VMInterface.objects.filter(vm=vm, name="net9").exists())

    def test_the_flag_clears_once_the_interface_goes(self):
        from integrations.models import VirtChange

        self.sync()
        vm = VirtualMachine.objects.get(name="router-vm")
        VMInterface.objects.create(vm=vm, name="etc 01")
        self.sync()
        self.assertTrue(VirtChange.objects.filter(kind="iface_extra").exists())

        VMInterface.objects.filter(vm=vm, name="etc 01").delete()
        self.sync()

        self.assertFalse(
            VirtChange.objects.filter(kind="iface_extra", ignored=False).exists()
        )

    def test_no_drift_when_everything_matches(self):
        from integrations.models import VirtChange

        self.sync()
        self.sync()
        self.assertFalse(VirtChange.objects.filter(kind="iface_extra").exists())


class SwitchKindTests(TestCase):
    """The switch kind comes from vCenter, not from the connector (#34).

    Every vCenter switch used to be labelled "Standard switch" because the
    kind was inferred from the source's platform. vCenter reports the
    port-group type directly, so a distributed switch can be recognised.
    """

    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.source = VirtualizationSource.objects.create(
            tenant=self.tenant, name="vc", host="192.0.2.20", kind="vcenter",
            credentials={"username": "u", "password": "p"}, sync_mode="auto",
            sync_networks=True,
        )
        Prefix.objects.create(tenant=self.tenant, cidr="10.77.0.0/24")

    def sync(self):
        with mock.patch("integrations.virt_client.VCenterClient", FakeVCenter):
            return virt_sync.sync_vcenter(self.source)

    def test_a_standard_portgroup_makes_a_standard_switch(self):
        self.sync()
        self.assertEqual(
            VirtualSwitch.objects.get(name="VM Network").kind, "standard"
        )

    def test_a_distributed_portgroup_is_recognised(self):
        """This is the case that used to be mislabelled as Standard."""
        self.sync()
        self.assertEqual(
            VirtualSwitch.objects.get(name="DSwitch-Prod").kind, "distributed"
        )

    def test_an_unknown_backing_still_falls_back(self):
        """No type reported means the old behaviour, not a blank kind."""
        self.sync()
        for sw in VirtualSwitch.objects.all():
            self.assertTrue(sw.kind, f"{sw.name} ended up with no kind")

    def test_an_operator_kind_is_not_overwritten(self):
        self.sync()
        sw = VirtualSwitch.objects.get(name="VM Network")
        sw.kind = "bond"
        sw.created_switch = False  # adopted by the operator
        sw.save(update_fields=["kind", "created_switch"])

        self.sync()

        sw.refresh_from_db()
        self.assertEqual(sw.kind, "bond")


class VmNetworkLinkTests(SwitchKindTests):
    """Issue #46: the VM page renders networks from direct links, not VLANs.

    vCenter never states a VLAN on the NIC, so VLAN inference showed every
    vCenter VM as unmapped - even the reporter's standard vSwitch with a
    tagged port group full of VMs.
    """

    def _links(self):
        from integrations.models import VirtNetworkLink

        return VirtNetworkLink.objects.select_related(
            "network", "vm_interface__vm"
        )

    def test_sync_records_the_nic_to_network_link(self):
        self.sync()
        by_vm = {
            l.vm_interface.vm.name: l.network.name or l.network.ext_key
            for l in self._links()
        }
        self.assertEqual(by_vm, {"web01": "VM Network", "db01": "DSwitch-Prod"})

    def test_vds_network_gets_its_real_name_not_the_moref(self):
        """The backing carries only dvpg-1; the name comes from the network
        listing already fetched for the kind."""
        self.sync()
        from integrations.models import VirtNetwork

        names = set(VirtNetwork.objects.values_list("ext_key", flat=True))
        self.assertIn("DSwitch-Prod", names)
        self.assertNotIn("dvpg-1", names)
        self.assertFalse(
            VirtualSwitch.objects.filter(name="dvpg-1").exists(),
            "the switch must be named after the port group, not its MoRef",
        )

    def test_a_removed_nic_prunes_its_link(self):
        self.sync()
        self.assertEqual(self._links().count(), 2)
        trimmed = dict(VC_DETAIL)
        trimmed["vm-101"] = {**VC_DETAIL["vm-101"], "nics": {}}
        with mock.patch.dict(VC_DETAIL, trimmed, clear=True):
            self.sync()
        self.assertEqual(
            [l.vm_interface.vm.name for l in self._links()], ["web01"]
        )

    def test_networks_off_never_prunes(self):
        """Turning the toggle off must read as "stop syncing", not "everything
        disconnected"."""
        self.sync()
        self.assertEqual(self._links().count(), 2)
        self.source.sync_networks = False
        self.source.save(update_fields=["sync_networks"])
        self.sync()
        self.assertEqual(self._links().count(), 2)  # untouched

    def test_soap_portgroup_vlans_blank_fill_the_interface(self):
        """The reporter's case: a standard port group tagged VLAN 50. REST
        never states the tag; the SOAP read supplies it and the interface's
        access VLAN blank-fills like Proxmox."""
        with mock.patch(
            "integrations.vsphere_soap.VSphereSoap.connect"
        ), mock.patch(
            "integrations.vsphere_soap.VSphereSoap.portgroup_vlans",
            return_value={"VM Network": 50},
        ):
            self.sync()
        iface = VMInterface.objects.get(vm__name="web01")
        self.assertIsNotNone(iface.vlan_id)
        self.assertEqual(iface.vlan.vlan_id, 50)
        self.assertEqual(iface.mode, "access")

    def test_soap_unreachable_still_maps_networks(self):
        """No pyvmomi / SOAP down = links without VLANs, never a dead sync."""
        self.sync()  # FakeVCenter host is unreachable for SOAP
        self.assertEqual(self._links().count(), 2)

    def test_vm_filter_returns_linked_networks(self):
        from api.models import VirtualMachine
        from django.contrib.auth import get_user_model

        from integrations.models import IntegrationSettings

        self.sync()
        IntegrationSettings.objects.create(
            tenant=self.tenant, virt_proxmox_enabled=True, virt_vcenter_enabled=True
        )
        admin = get_user_model().objects.create_superuser("a", "a@x.dk", "pw")
        self.client.force_login(admin)
        session = self.client.session
        session["current_tenant_id"] = str(self.tenant.id)
        session.save()
        vm = VirtualMachine.objects.get(name="db01")
        r = self.client.get(f"/api/virt-networks/?vm={vm.id}")
        self.assertEqual(r.status_code, 200, r.content)
        rows = r.json()["results"]
        self.assertEqual([x["name"] for x in rows], ["DSwitch-Prod"])
        # ...and the serializer names the connecting interface.
        self.assertEqual(rows[0]["vms"][0]["iface"], "Network adapter 1")


class DuplicateVmNameTests(TestCase):
    """Two hypervisors, two machines, one name.

    VM names are unique per tenant and the sync adopts by name, so a `web01`
    on Proxmox and a different `web01` on vCenter used to collapse into one
    row that both syncs then wrote to - wrong cluster, wrong host, wrong
    specs, and nothing to show it had happened.
    """

    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        Prefix.objects.create(tenant=self.tenant, cidr="10.77.0.0/24")
        self.pve = VirtualizationSource.objects.create(
            tenant=self.tenant, name="pve", host="192.0.2.30",
            credentials={"token_id": "a@pam!t", "secret": "s"}, sync_mode="auto",
        )
        self.vc = VirtualizationSource.objects.create(
            tenant=self.tenant, name="vc", host="192.0.2.20", kind="vcenter",
            credentials={"username": "u", "password": "p"}, sync_mode="auto",
        )

    def _collide(self):
        """Sync Proxmox, then rename one of its VMs onto a vCenter name."""
        with mock.patch.object(virt_sync, "proxmox_get", side_effect=fake_get):
            virt_sync.sync_proxmox(self.pve)
        vm = VirtualMachine.objects.get(name="router-vm")
        vm.name = "web01"
        vm.save(update_fields=["name"])
        return vm

    def _sync_vc(self):
        with mock.patch("integrations.virt_client.VCenterClient", FakeVCenter):
            return virt_sync.sync_vcenter(self.vc)

    def test_the_two_machines_are_not_merged(self):
        from integrations.models import VirtGuest

        mine = self._collide()
        self._sync_vc()

        guests = VirtGuest.objects.filter(vm=mine).select_related("source")
        self.assertEqual(
            [g.source.name for g in guests], ["pve"],
            "a second source adopted a VM that already belonged to another",
        )

    def test_the_proxmox_vm_keeps_its_own_placement(self):
        mine = self._collide()
        self._sync_vc()
        mine.refresh_from_db()
        self.assertEqual(mine.cluster.name, "PVE-CLUSTER01")

    def test_the_clash_is_reported(self):
        self._collide()
        self._sync_vc()
        self.vc.refresh_from_db()
        joined = " ".join(self.vc.last_sync_skipped)
        self.assertIn("web01", joined)
        self.assertIn("another virtualization source", joined)

    def test_a_normal_adoption_still_works(self):
        """The guard must only fire for a VM another source already owns."""
        from api.models import Cluster, ClusterType
        from integrations.models import VirtGuest

        ctype = ClusterType.objects.create(
            tenant=self.tenant, name="Mine", slug="mine"
        )
        cluster = Cluster.objects.create(
            tenant=self.tenant, name="ops", type=ctype
        )
        mine = VirtualMachine.objects.create(
            tenant=self.tenant, name="web01", cluster=cluster
        )

        self._sync_vc()

        self.assertTrue(
            VirtGuest.objects.filter(vm=mine, source=self.vc).exists(),
            "an operator's own VM should still be adopted",
        )


class HostHardwareTests(TestCase):
    """Host model, vendor and serial - the part of #34 REST cannot answer.

    `vcenter/host` returns four fields and there is no host-detail endpoint, so
    this comes from the vim25 SOAP API. Opt-in separately from `sync_hosts`,
    because minting DeviceTypes in a curated catalog is a bigger ask than
    creating a placeholder Device.
    """

    HW = {
        "name": "esxi-lab-01",
        "vendor": "Dell Inc.",
        "model": "PowerEdge R640",
        "serial": "ABC1234",
        "platform": "VMware ESXi 8.0.3",
    }

    def setUp(self):
        from api.status_registry import seed_builtin_statuses

        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        seed_builtin_statuses(self.tenant)
        self.source = VirtualizationSource.objects.create(
            tenant=self.tenant, name="vc", host="192.0.2.20", kind="vcenter",
            credentials={"username": "u", "password": "p"}, sync_mode="auto",
            sync_hosts=True, sync_host_hardware=True,
        )
        Prefix.objects.create(tenant=self.tenant, cidr="10.77.0.0/24")

    def sync(self, hosts=None):
        fake = mock.MagicMock()
        fake.hosts.return_value = [self.HW] if hosts is None else hosts
        with mock.patch("integrations.virt_client.VCenterClient", FakeVCenter), \
             mock.patch("integrations.vsphere_soap.VSphereSoap",
                        return_value=fake):
            return virt_sync.sync_vcenter(self.source)

    def test_hardware_lands_on_the_device(self):
        from api.models import Device

        self.sync()
        dev = Device.objects.get(name="esxi-lab-01")
        self.assertEqual(dev.serial_number, "ABC1234")
        self.assertEqual(dev.device_type.name, "PowerEdge R640")
        self.assertEqual(dev.device_type.manufacturer.name, "Dell Inc.")
        self.assertEqual(dev.platform.name, "VMware ESXi 8.0.3")

    def test_it_is_idempotent(self):
        """A second pass must not mint a duplicate type or manufacturer."""
        from api.models import DeviceType, Manufacturer, Platform

        self.sync()
        self.sync()
        self.assertEqual(DeviceType.objects.count(), 1)
        self.assertEqual(Manufacturer.objects.count(), 1)
        self.assertEqual(Platform.objects.count(), 1)

    def test_operator_values_are_never_overwritten(self):
        from api.models import Device, DeviceType

        self.sync()
        dev = Device.objects.get(name="esxi-lab-01")
        mine = DeviceType.objects.create(tenant=self.tenant, name="My model")
        dev.device_type = mine
        dev.serial_number = "MINE-1"
        dev.save(update_fields=["device_type", "serial_number"])

        self.sync()

        dev.refresh_from_db()
        self.assertEqual(dev.device_type_id, mine.id)
        self.assertEqual(dev.serial_number, "MINE-1")

    def test_host_version_fills_the_software_version(self):
        """#395: the bare ESXi version, stamped as integration-filled, and it
        follows the host on the next upgrade."""
        from api.models import Device

        self.sync([{**self.HW, "version": "8.0.3"}])
        dev = Device.objects.get(name="esxi-lab-01")
        self.assertEqual(dev.software_version, "8.0.3")
        self.assertIsNotNone(dev.software_version_seen_at)
        self.assertEqual(dev.software_version_source, "virtualization")

        self.sync([{**self.HW, "version": "8.0.4"}])
        dev.refresh_from_db()
        self.assertEqual(dev.software_version, "8.0.4")
        self.assertEqual(dev.software_version_source, "virtualization")

    def test_a_manual_source_wins_over_the_sync(self):
        """#451: a value marked manual stays, even with seen_at left set."""
        from api.models import Device

        self.sync([{**self.HW, "version": "8.0.3"}])
        dev = Device.objects.get(name="esxi-lab-01")
        dev.software_version = "8.0.2"
        dev.software_version_source = "manual"
        dev.save(update_fields=["software_version", "software_version_source"])

        self.sync([{**self.HW, "version": "8.0.4"}])
        dev.refresh_from_db()
        self.assertEqual(dev.software_version, "8.0.2")
        self.assertEqual(dev.software_version_source, "manual")

    def test_a_typed_software_version_is_never_overwritten(self):
        from api.models import Device

        self.sync([{**self.HW, "version": ""}])
        dev = Device.objects.get(name="esxi-lab-01")
        self.assertEqual(dev.software_version, "")
        dev.software_version = "8.0.2"
        dev.save(update_fields=["software_version"])

        self.sync([{**self.HW, "version": "8.0.3"}])
        dev.refresh_from_db()
        self.assertEqual(dev.software_version, "8.0.2")
        self.assertIsNone(dev.software_version_seen_at)

    def test_a_blank_serial_is_not_written(self):
        """Nested ESXi reports no service tag - that must stay empty."""
        from api.models import Device

        self.sync([{**self.HW, "serial": ""}])
        self.assertEqual(Device.objects.get(name="esxi-lab-01").serial_number, "")

    def test_the_flag_is_off_by_default(self):
        from api.models import Device, DeviceType

        self.source.sync_host_hardware = False
        self.source.save(update_fields=["sync_host_hardware"])
        self.sync()
        self.assertTrue(Device.objects.filter(name="esxi-lab-01").exists())
        self.assertEqual(DeviceType.objects.count(), 0)

    def test_a_soap_failure_does_not_fail_the_sync(self):
        from api.models import Device
        from integrations.virt_client import VirtAPIError

        fake = mock.MagicMock()
        fake.connect.side_effect = VirtAPIError("SOAP down")
        with mock.patch("integrations.virt_client.VCenterClient", FakeVCenter), \
             mock.patch("integrations.vsphere_soap.VSphereSoap",
                        return_value=fake):
            counts = virt_sync.sync_vcenter(self.source)

        self.assertEqual(counts["vms"], 2)  # the rest of the sync still ran
        self.assertTrue(Device.objects.filter(name="esxi-lab-01").exists())
        self.source.refresh_from_db()
        self.assertIn(
            "Host hardware unavailable",
            " ".join(self.source.last_sync_skipped),
        )


class PlatformSyncTests(TestCase):
    """Guest OS -> Platform, opt-in (#34).

    No 200-row lookup table: vCenter's own label is preferred, and the enum is
    unpacked mechanically otherwise. That is safe because matching is by name
    *or* slug, so renaming the Platform keeps it matched.
    """

    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.source = VirtualizationSource.objects.create(
            tenant=self.tenant, name="vc", host="192.0.2.20", kind="vcenter",
            credentials={"username": "u", "password": "p"}, sync_mode="auto",
            sync_platforms=True,
        )
        Prefix.objects.create(tenant=self.tenant, cidr="10.77.0.0/24")

    def sync(self):
        with mock.patch("integrations.virt_client.VCenterClient", FakeVCenter):
            return virt_sync.sync_vcenter(self.source)

    def test_the_enum_becomes_a_readable_platform(self):
        from api.models import Platform

        self.sync()
        vm = VirtualMachine.objects.get(name="web01")
        self.assertEqual(vm.platform.name, "RHEL 8 (64-bit)")
        self.assertEqual(Platform.objects.count(), 1)

    def test_renaming_the_platform_keeps_it_matched(self):
        """The slug is the key, so an operator can make the name readable."""
        from api.models import Platform

        self.sync()
        plat = Platform.objects.get()
        plat.name = "Red Hat 8"
        plat.save(update_fields=["name"])

        self.sync()

        self.assertEqual(Platform.objects.count(), 1, "a duplicate was minted")

    def test_an_operator_platform_is_not_overwritten(self):
        from api.models import Platform

        self.sync()
        vm = VirtualMachine.objects.get(name="web01")
        mine = Platform.objects.create(
            tenant=self.tenant, name="Mine", slug="mine"
        )
        vm.platform = mine
        vm.save(update_fields=["platform"])

        self.sync()

        vm.refresh_from_db()
        self.assertEqual(vm.platform_id, mine.id)

    def test_an_existing_platform_is_reused(self):
        """Join the operator's catalog rather than growing one beside it."""
        from api.models import Platform

        mine = Platform.objects.create(
            tenant=self.tenant, name="RHEL 8", slug="rhel-8"
        )

        self.sync()

        self.assertEqual(Platform.objects.count(), 1, "a near-duplicate appeared")
        self.assertEqual(
            VirtualMachine.objects.get(name="web01").platform_id, mine.id
        )

    def test_a_different_version_is_not_folded_together(self):
        """A wrong match is worse than an extra row."""
        from api.models import Platform

        Platform.objects.create(
            tenant=self.tenant, name="RHEL 9", slug="rhel-9"
        )

        self.sync()

        self.assertEqual(Platform.objects.count(), 2)
        self.assertEqual(
            VirtualMachine.objects.get(name="web01").platform.name,
            "RHEL 8 (64-bit)",
        )

    def test_off_by_default_mints_nothing(self):
        from api.models import Platform

        self.source.sync_platforms = False
        self.source.save(update_fields=["sync_platforms"])
        self.sync()
        self.assertEqual(Platform.objects.count(), 0)
        self.assertIsNone(VirtualMachine.objects.get(name="web01").platform_id)


class InterfaceFieldDriftTests(InterfaceDriftTests):
    """Issue #38: an interface on both sides whose *fields* disagree.

    Presence drift already worked; a MAC, MTU or VLAN that differed between
    Danbyte and the hypervisor went unnoticed entirely.
    """

    def _iface(self):
        return VMInterface.objects.get(vm__name="router-vm", name="net0")

    def _change(self):
        from integrations.models import VirtChange

        return VirtChange.objects.filter(kind="iface_change").first()

    def test_a_matching_interface_is_not_drift(self):
        self.sync()
        self.sync()
        self.assertIsNone(self._change())

    def test_a_differing_mac_is_drift(self):
        self.sync()
        iface = self._iface()
        iface.mac_address = "aa:bb:cc:00:11:99"
        iface.created_interface = False  # operator-owned, so it is raised
        iface.save(update_fields=["mac_address", "created_interface"])

        self.sync()
        change = self._change()
        self.assertIsNotNone(change, "a differing MAC should be raised")
        diff = change.detail["interfaces"]["net0"]["mac_address"]
        self.assertEqual(diff["danbyte"], "aa:bb:cc:00:11:99")
        self.assertEqual(diff["hypervisor"], "aa:bb:cc:00:11:22")

    def test_mac_formatting_is_not_drift(self):
        """AA-BB-CC and aa:bb:cc are the same address, not a disagreement."""
        self.sync()
        iface = self._iface()
        iface.mac_address = "AA-BB-CC-00-11-22"
        iface.created_interface = False
        iface.save(update_fields=["mac_address", "created_interface"])

        self.sync()
        self.assertIsNone(self._change())

    def test_a_blank_danbyte_field_is_filled_not_flagged(self):
        """Blank-fill stays blank-fill: asking a human to approve filling in an
        empty field would make the inbox useless."""
        self.sync()
        iface = self._iface()
        iface.mac_address = ""
        iface.created_interface = False
        iface.save(update_fields=["mac_address", "created_interface"])

        self.sync()
        self.assertIsNone(self._change())
        self.assertEqual(self._iface().mac_address, "aa:bb:cc:00:11:22")

    def test_a_field_the_hypervisor_never_reports_is_not_drift(self):
        """Proxmox states no MTU here, so Danbyte's MTU is not contradicted.
        Treating silence as disagreement would flag every interface."""
        self.sync()
        iface = self._iface()
        iface.mtu = 9000
        iface.created_interface = False
        iface.save(update_fields=["mtu", "created_interface"])

        self.sync()
        self.assertIsNone(self._change())
        self.assertEqual(self._iface().mtu, 9000)  # and it is left alone

    def test_mirror_mode_applies_it_to_its_own_rows(self):
        """A sync-created interface is the sync's to correct, like spec_change
        does for a sync-created VM."""
        self.sync()
        iface = self._iface()
        self.assertTrue(iface.created_interface)
        iface.mac_address = "aa:bb:cc:00:11:99"
        iface.save(update_fields=["mac_address"])

        self.sync()  # source is sync_mode="auto"
        self.assertEqual(self._iface().mac_address, "aa:bb:cc:00:11:22")
        self.assertIsNone(self._change())

    def test_accepting_takes_the_hypervisor_value(self):
        from integrations.virt_sync import apply_change

        self.sync()
        iface = self._iface()
        iface.mac_address = "aa:bb:cc:00:11:99"
        iface.created_interface = False
        iface.save(update_fields=["mac_address", "created_interface"])
        self.sync()

        apply_change(self._change())
        self.assertEqual(self._iface().mac_address, "aa:bb:cc:00:11:22")
        self.assertIsNone(self._change())

    def test_drift_clears_when_the_operator_fixes_it(self):
        self.sync()
        iface = self._iface()
        iface.mac_address = "aa:bb:cc:00:11:99"
        iface.created_interface = False
        iface.save(update_fields=["mac_address", "created_interface"])
        self.sync()
        self.assertIsNotNone(self._change())

        iface.mac_address = "aa:bb:cc:00:11:22"
        iface.save(update_fields=["mac_address"])
        self.sync()
        self.assertIsNone(self._change())


class SyncLogCaptureTests(SwitchKindTests):
    """Each run's log lands on the source row, so a user can hand it over
    from the UI without shell or container access."""

    def setUp(self):
        super().setUp()
        from integrations.models import IntegrationSettings

        IntegrationSettings.objects.create(
            tenant=self.tenant, virt_proxmox_enabled=True, virt_vcenter_enabled=True
        )

    def _run(self):
        from integrations.sync_tasks import run_virt_sync

        with mock.patch("integrations.virt_client.VCenterClient", FakeVCenter):
            return run_virt_sync(str(self.source.id))

    def test_the_run_log_is_stored_on_the_source(self):
        self._run()
        self.source.refresh_from_db()
        log = self.source.last_sync_log
        self.assertIn("created VM", log)            # actions...
        self.assertIn("created virtual switch", log)
        self.assertIn("linked", log)                # ...including network links
        self.assertIn("vcenter sync", log)          # and the summary line

    def test_the_log_is_a_rolling_history(self):
        """Later runs append rather than replace, so the lines that led up to
        a failure several runs back are still on the page - bounded to the
        newest ~100 lines."""
        self._run()
        self._run()
        self.source.refresh_from_db()
        log = self.source.last_sync_log
        self.assertIn("created VM", log)  # the first run's actions survive
        self.assertEqual(log.count("vcenter sync"), 2)  # both summaries

    def test_the_history_is_bounded(self):
        for _ in range(3):
            self._run()
        self.source.refresh_from_db()
        self.assertLessEqual(len(self.source.last_sync_log.split("\n")), 100)

    def test_a_failed_run_still_stores_its_log(self):
        from integrations.sync_tasks import run_virt_sync

        class Boom:
            def __init__(self, source): ...
            def login(self):
                raise RuntimeError("credentials exploded")
            def close(self): ...

        with mock.patch("integrations.virt_client.VCenterClient", Boom):
            run_virt_sync(str(self.source.id))
        self.source.refresh_from_db()
        self.assertIn("failed", self.source.last_sync_log)

    def test_capture_is_bounded(self):
        import logging

        from integrations.synclog import MAX_LINES, capture_sync_log, text_of

        lg = logging.getLogger("danbyte.virt_sync")
        with capture_sync_log() as h:
            for i in range(MAX_LINES + 50):
                lg.info("line %d", i)
        lines = text_of(h).split("\n")
        self.assertEqual(len(lines), MAX_LINES + 1)  # + the truncation marker
        self.assertIn("truncated", lines[-1])


class VmHostFilterTests(SwitchKindTests):
    """`?device=` on the VM list: the device page's "N hosted" link (#54)."""

    def test_vms_filter_by_host_device(self):
        from django.contrib.auth import get_user_model

        from api.models import Device, VirtualMachine

        self.sync()
        host = Device.objects.create(tenant=self.tenant, name="esx-a")
        vm = VirtualMachine.objects.get(name="web01")
        vm.device = host
        vm.save(update_fields=["device"])

        admin = get_user_model().objects.create_superuser("h", "h@x.dk", "pw")
        self.client.force_login(admin)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()
        r = self.client.get(f"/api/virtual-machines/?device={host.id}")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(
            [x["name"] for x in r.json()["results"]], ["web01"]
        )
        self.assertEqual(r.json()["count"], 1)


class ProxmoxPlatformTests(TestCase):
    """#57: Proxmox ostype de-enums into readable platforms - QEMU via the
    fixed table, LXC distro identifiers title-cased."""

    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.source = VirtualizationSource.objects.create(
            tenant=self.tenant, name="pve", host="192.0.2.30",
            credentials={"token_id": "a@pam!t", "secret": "s"},
            sync_mode="auto", sync_platforms=True,
        )

    def sync(self):
        with mock.patch.object(virt_sync, "proxmox_get", side_effect=fake_get):
            return virt_sync.sync_proxmox(self.source)

    def test_qemu_and_lxc_get_readable_platforms(self):
        self.sync()
        vm = VirtualMachine.objects.get(name="router-vm")
        self.assertEqual(vm.platform.name, "Linux 6.x/2.6 Kernel")
        lxc = VirtualMachine.objects.get(name="lxc-dns")
        self.assertEqual(lxc.platform.name, "Debian")

    def test_mapping_table(self):
        f = virt_sync._proxmox_platform_name
        self.assertEqual(f("win11"), "Windows 11/2022/2025")
        self.assertEqual(f("w2k22"), "W2K22")  # unknown enum falls through
        self.assertEqual(f("other"), "")
        self.assertEqual(f(""), "")
        self.assertEqual(f("alpine"), "Alpine")

    def test_toggle_off_sets_nothing(self):
        self.source.sync_platforms = False
        self.source.save(update_fields=["sync_platforms"])
        self.sync()
        vm = VirtualMachine.objects.get(name="router-vm")
        self.assertIsNone(vm.platform_id)


DOCKER_AGENT = {
    "result": [
        {"name": "eth0", "hardware-address": "aa:bb:cc:00:11:22",
         "ip-addresses": [
             {"ip-address": "10.77.0.30", "prefix": 24},
             {"ip-address": "172.17.0.5", "prefix": 16},  # docker bridge
         ]},
    ]
}


def docker_fake_get(source, path):
    if path == "nodes/pve1/qemu/100/agent/network-get-interfaces":
        return DOCKER_AGENT
    return fake_get(source, path)


class AllowedNetworksTests(TestCase):
    """#61: the source's CIDR allow-list drops container noise silently."""

    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.source = VirtualizationSource.objects.create(
            tenant=self.tenant, name="pve", host="192.0.2.30",
            credentials={"token_id": "a@pam!t", "secret": "s"},
            sync_mode="auto",
        )
        self.prefix = Prefix.objects.create(tenant=self.tenant, cidr="10.77.0.0/24")
        # A prefix that WOULD match the docker address - the allow-list must
        # beat prefix matching, not depend on its absence.
        Prefix.objects.create(tenant=self.tenant, cidr="172.17.0.0/16")

    def sync(self):
        with mock.patch.object(virt_sync, "proxmox_get",
                               side_effect=docker_fake_get):
            return virt_sync.sync_proxmox(self.source)

    def test_out_of_list_addresses_are_dropped_silently(self):
        self.source.sync_allowed_networks = ["10.77.0.0/24"]
        self.source.save(update_fields=["sync_allowed_networks"])
        self.sync()
        self.assertTrue(
            IPAddress.objects.filter(ip_address="10.77.0.30").exists()
        )
        self.assertFalse(
            IPAddress.objects.filter(ip_address="172.17.0.5").exists()
        )
        self.source.refresh_from_db()
        self.assertNotIn("172.17.0.5", self.source.last_sync_log or "")

    def test_empty_list_keeps_everything(self):
        self.sync()
        self.assertTrue(
            IPAddress.objects.filter(ip_address="172.17.0.5").exists()
        )

    def test_interface_ignore_flag_skips_its_ips(self):
        self.sync()
        vm = VirtualMachine.objects.get(name="router-vm")
        iface = vm.interfaces.get(mac_address__iexact="aa:bb:cc:00:11:22")
        IPAddress.objects.all().delete()
        iface.sync_ignore_ips = True
        iface.save(update_fields=["sync_ignore_ips"])
        self.sync()
        self.assertFalse(
            IPAddress.objects.filter(ip_address="10.77.0.30").exists()
        )


class VcenterHostNicTests(TestCase):
    """#55: host pNICs become Interface rows and switch uplinks self-link."""

    HW = {
        "name": "esxi-lab-01",
        "vendor": "Dell Inc.",
        "model": "PowerEdge R640",
        "serial": "ABC1234",
        "platform": "VMware ESXi 8.0.3",
        "pnics": [
            {"name": "vmnic0", "mac": "aa:bb:cc:dd:00:00", "speed_mb": 10000},
            {"name": "vmnic1", "mac": "aa:bb:cc:dd:00:01", "speed_mb": 1000},
        ],
        "switch_uplinks": {"vSwitch0": ["vmnic0", "vmnic1"]},
    }

    def setUp(self):
        from api.status_registry import seed_builtin_statuses

        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        seed_builtin_statuses(self.tenant)
        self.source = VirtualizationSource.objects.create(
            tenant=self.tenant, name="vc", host="192.0.2.20", kind="vcenter",
            credentials={"username": "u", "password": "p"}, sync_mode="auto",
            sync_hosts=True,
        )

    def sync(self):
        fake = mock.MagicMock()
        fake.hosts.return_value = [self.HW]
        with mock.patch("integrations.virt_client.VCenterClient", FakeVCenter), \
             mock.patch("integrations.vsphere_soap.VSphereSoap",
                        return_value=fake):
            return virt_sync.sync_vcenter(self.source)

    def test_pnics_become_interfaces(self):
        self.sync()
        dev = Device.objects.get(name="esxi-lab-01")
        nic = dev.interfaces.get(name="vmnic0")
        self.assertEqual(nic.mac_address, "aa:bb:cc:dd:00:00")
        self.assertEqual(nic.speed, "10G")
        self.assertEqual(dev.interfaces.get(name="vmnic1").speed, "1G")

    def test_uplinks_link_to_the_switch(self):
        from api.models import Cluster, VirtualSwitch

        self.sync()  # creates the cluster + host device + pnics
        cluster = Cluster.objects.get(
            tenant=self.tenant, name="Lab-Cluster"
        )
        sw = VirtualSwitch.objects.create(
            tenant=self.tenant, cluster=cluster, name="vSwitch0",
            kind="standard",
        )
        self.sync()
        names = set(sw.uplink_interfaces.values_list("name", flat=True))
        self.assertEqual(names, {"vmnic0", "vmnic1"})
        # Idempotent: another pass adds nothing twice.
        self.sync()
        self.assertEqual(sw.uplink_interfaces.count(), 2)

    def test_operator_values_survive(self):
        self.sync()
        dev = Device.objects.get(name="esxi-lab-01")
        nic = dev.interfaces.get(name="vmnic0")
        nic.speed = "25G"
        nic.save(update_fields=["speed"])
        self.sync()
        nic.refresh_from_db()
        self.assertEqual(nic.speed, "25G")


# ─── VMware Cloud Director ───────────────────────────────────────────────────
#
# The reporter's sample is redacted, so the fixtures below reproduce the two
# things it does prove about a real appliance: the query record's ``id`` is
# null, and a VM's addressing only arrives from the per-VM detail fetch.

VCD_A = "vm-11111111-1111-1111-1111-111111111111"
VCD_B = "vm-22222222-2222-2222-2222-222222222222"
VCD_C = "vm-33333333-3333-3333-3333-333333333333"
VCD_T = "vm-44444444-4444-4444-4444-444444444444"

VCD_BASE = "https://vcd.example.net/api/vApp"


def _vcd_record(urn, name, vapp, **over):
    rec = {
        "id": None,
        "href": f"{VCD_BASE}/{urn}",
        "name": name,
        "containerName": vapp,
        "vdcName": "Prod-VDC",
        "orgName": "Acme",
        "status": "POWERED_ON",
        "isVAppTemplate": "false",
        "numberOfCpus": 4,
        "memoryMB": 8192,
        "totalStorageAllocatedMb": 51200,
        "guestOs": "Ubuntu Linux (64-bit)",
    }
    rec.update(over)
    return rec


VCD_RECORDS = [
    _vcd_record(VCD_A, "web01", "web-stack"),
    _vcd_record(VCD_B, "db01", "db-stack", vdcName="DR-VDC",
                status="POWERED_OFF", numberOfCpus=2, memoryMB=4096),
    _vcd_record(VCD_C, "edge01", "web-stack"),
    _vcd_record(VCD_T, "golden-ubuntu", "templates",
                isVAppTemplate="true"),
]


def _vcd_detail(*conns, description=""):
    return {
        "description": description,
        "section": [
            {"_type": "GuestCustomizationSectionType"},
            {"_type": "NetworkConnectionSectionType",
             "networkConnection": list(conns)},
        ],
    }


VCD_DETAIL = {
    VCD_A: _vcd_detail(
        {"networkConnectionIndex": 0, "network": "lan_2",
         "ipAddress": "10.77.0.10", "externalIpAddress": "198.51.100.10",
         "macAddress": "02:20:36:04:21:53", "isConnected": "true"},
        # A second NIC with no address at all - 23 of the reporter's 45 VMs
        # have one, so it must not become an empty IPAddress row.
        {"networkConnectionIndex": 1, "network": "lan_9",
         "ipAddress": "", "externalIpAddress": "",
         "macAddress": "02:20:36:04:21:54", "isConnected": "false"},
        description="the web head",
    ),
    VCD_B: _vcd_detail(
        {"networkConnectionIndex": 0, "network": "lan_2",
         "ipAddress": "10.77.0.11", "externalIpAddress": "",
         "macAddress": "02:20:36:04:21:55", "isConnected": "true"},
    ),
    VCD_C: _vcd_detail(
        {"networkConnectionIndex": 0, "network": "lan_2",
         "ipAddress": "10.77.0.12", "externalIpAddress": "",
         "macAddress": "02:20:36:04:21:56", "isConnected": "true"},
    ),
    VCD_T: _vcd_detail(),
}


class FakeVCloud:
    """Stand-in for VCloudClient. Serves the fixtures above and records use."""

    records = VCD_RECORDS
    version = (38, 1)
    version_note = ""

    def __init__(self, source):
        self.source = source
        self.hrefs: list = []

    def login(self):
        return self

    def query(self, type_, **kw):
        assert type_ == "vm", type_
        return list(self.records)

    def query_page(self, type_, **kw):
        return {"total": len(self.records), "record": list(self.records)[:1]}

    def get_href(self, href):
        self.hrefs.append(href)
        urn = href.rsplit("/", 1)[-1]
        if urn not in VCD_DETAIL:
            raise AssertionError(f"unexpected href {href}")
        return VCD_DETAIL[urn]

    def close(self):
        pass


class VCloudSyncTests(TestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.source = VirtualizationSource.objects.create(
            tenant=self.tenant, name="vcd", kind="vcloud",
            host="192.0.2.60", port=443,
            credentials={"username": "sync@acme", "password": "s"},
            sync_mode="auto",
        )
        Prefix.objects.create(tenant=self.tenant, cidr="10.77.0.0/24")

    def sync(self, cls=FakeVCloud):
        with mock.patch("integrations.vcloud_client.VCloudClient", cls):
            return virt_sync.sync_vcloud(self.source)

    def test_vms_land_in_the_vdc_they_run_in(self):
        """The Org VDC is the only cluster-shaped thing Cloud Director has."""
        counts = self.sync()

        self.assertEqual(counts["vms"], 3)  # the template is not one
        self.assertEqual(
            VirtualMachine.objects.get(name="web01").cluster.name, "Prod-VDC"
        )
        self.assertEqual(
            VirtualMachine.objects.get(name="db01").cluster.name, "DR-VDC"
        )
        self.assertFalse(Cluster.objects.filter(name=self.source.name).exists())

    def test_the_org_becomes_a_cluster_group(self):
        self.sync()

        cluster = Cluster.objects.get(name="Prod-VDC")
        self.assertIsNotNone(cluster.group)
        self.assertEqual(cluster.group.name, "Acme")
        # Both VDCs of one org share it rather than minting two.
        self.assertEqual(
            Cluster.objects.get(name="DR-VDC").group_id, cluster.group_id
        )
        self.assertEqual(ClusterGroup.objects.count(), 1)

    def test_the_cluster_type_is_cloud_director_not_proxmox(self):
        """_cluster_for used to fall back to Proxmox VE for an unknown kind."""
        self.sync()

        self.assertEqual(
            Cluster.objects.get(name="Prod-VDC").type.name,
            "VMware Cloud Director",
        )
        self.assertFalse(
            ClusterType.objects.filter(name="Proxmox VE").exists()
        )

    def test_vapps_become_vm_groups(self):
        self.sync()

        group = VirtualMachineGroup.objects.get(name="web-stack")
        self.assertEqual(group.kind, "vapp")
        self.assertEqual(group.cluster.name, "Prod-VDC")
        self.assertEqual(
            {vm.name for vm in group.virtual_machines.all()},
            {"web01", "edge01"},
        )

    def test_vapp_grouping_is_off_when_the_switch_is(self):
        self.source.sync_vm_groups = False
        self.source.save(update_fields=["sync_vm_groups"])

        self.sync()

        self.assertEqual(VirtualMachineGroup.objects.count(), 0)
        self.assertIsNone(VirtualMachine.objects.get(name="web01").group_id)

    def test_an_operators_own_grouping_is_not_replaced(self):
        """The hypervisor owns membership only until a human says otherwise."""
        self.sync()
        vm = VirtualMachine.objects.get(name="web01")
        mine = VirtualMachineGroup.objects.create(
            tenant=self.tenant, cluster=vm.cluster, name="mine", kind="other"
        )
        vm.group = mine
        vm.save(update_fields=["group"])

        # A sync-created row in auto mode follows the hypervisor - but only
        # back into the vApp it actually reports, which is the point: the
        # operator moved it, so the next pass must not silently undo that.
        self.source.sync_mode = "review"
        self.source.save(update_fields=["sync_mode"])
        self.sync()

        self.assertEqual(
            VirtualMachine.objects.get(name="web01").group_id, mine.id
        )

    def test_templates_are_skipped_unless_asked_for(self):
        self.sync()
        self.assertFalse(
            VirtualMachine.objects.filter(name="golden-ubuntu").exists()
        )

        self.source.sync_templates = True
        self.source.save(update_fields=["sync_templates"])
        self.sync()

        self.assertTrue(
            VirtualMachine.objects.filter(name="golden-ubuntu").exists()
        )

    def test_a_string_isVAppTemplate_is_not_truthy(self):
        """``bool("false")`` is True - the likeliest bug to inherit here.

        Every fixture record carries the STRING "false", so if that were read
        with bool() the template filter would drop all four VMs.
        """
        self.sync()

        self.assertEqual(VirtualMachine.objects.count(), 3)

    def test_interfaces_and_addresses_come_from_the_detail_fetch(self):
        self.sync()

        web = VirtualMachine.objects.get(name="web01")
        self.assertEqual(
            sorted(i.name for i in web.interfaces.all()), ["nic0", "nic1"]
        )
        self.assertEqual(
            IPAddress.objects.get(ip_address="10.77.0.10").assigned_vm_id,
            web.id,
        )
        # The NIC with no address must not invent one.
        self.assertFalse(
            IPAddress.objects.filter(
                assigned_vm_interface__name="nic1"
            ).exists()
        )

    def test_a_powered_off_vm_is_never_pruned_for_being_off(self):
        """skip_offline_vms skips a guest's detail, never its existence.

        The dangerous reading is "not synced this pass" = "gone", which with
        auto-prune on would delete a VM for being switched off.
        """
        self.source.auto_prune = True
        self.source.auto_prune_after_days = 0
        self.source.save()
        self.sync()
        self.assertTrue(VirtualMachine.objects.filter(name="db01").exists())

        self.source.skip_offline_vms = True
        self.source.save(update_fields=["skip_offline_vms"])
        self.sync()
        self.sync()

        db = VirtualMachine.objects.filter(name="db01").first()
        self.assertIsNotNone(db)
        self.assertIsNone(VirtGuest.objects.get(vm=db).missing_since)


class VCloudIdentityTests(TestCase):
    """A real appliance sends ``id: null``, so identity comes from the href."""

    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.source = VirtualizationSource.objects.create(
            tenant=self.tenant, name="vcd", kind="vcloud",
            host="192.0.2.60", port=443,
            credentials={"username": "sync@acme", "password": "s"},
            sync_mode="auto",
        )

    def sync(self, cls=FakeVCloud):
        with mock.patch("integrations.vcloud_client.VCloudClient", cls):
            return virt_sync.sync_vcloud(self.source)

    def test_the_guest_is_keyed_by_urn_and_has_no_vmid(self):
        self.sync()

        guest = VirtGuest.objects.get(vm__name="web01")
        self.assertEqual(guest.ext_id, VCD_A)
        self.assertIsNone(guest.vmid)
        self.assertEqual(guest.key(), VCD_A)

    def test_a_second_pass_does_not_duplicate_anything(self):
        self.sync()
        self.sync()

        self.assertEqual(VirtGuest.objects.count(), 3)
        self.assertEqual(VirtualMachine.objects.count(), 3)

    def test_a_rename_on_the_hypervisor_keeps_the_same_guest(self):
        self.sync()
        first = VirtGuest.objects.get(ext_id=VCD_A).id

        class Renamed(FakeVCloud):
            records = [
                {**r, "name": "web01-prod"} if r["href"].endswith(VCD_A) else r
                for r in VCD_RECORDS
            ]

        self.sync(Renamed)

        self.assertEqual(VirtGuest.objects.get(ext_id=VCD_A).id, first)
        self.assertEqual(VirtGuest.objects.count(), 3)

    def test_a_rename_on_the_hypervisor_renames_a_sync_created_vm(self):
        """The vApp used to follow a rename and the VM did not (#98)."""
        self.sync()

        class Renamed(FakeVCloud):
            records = [
                {**r, "name": "web01-prod"} if r["href"].endswith(VCD_A) else r
                for r in VCD_RECORDS
            ]

        self.sync(Renamed)

        self.assertTrue(VirtualMachine.objects.filter(name="web01-prod").exists())
        self.assertFalse(VirtualMachine.objects.filter(name="web01").exists())

    def test_a_rename_in_review_mode_is_proposed_not_applied(self):
        self.sync()
        self.source.sync_mode = "review"
        self.source.save(update_fields=["sync_mode"])

        class Renamed(FakeVCloud):
            records = [
                {**r, "name": "web01-prod"} if r["href"].endswith(VCD_A) else r
                for r in VCD_RECORDS
            ]

        self.sync(Renamed)

        self.assertTrue(VirtualMachine.objects.filter(name="web01").exists())
        change = VirtChange.objects.get(
            guest__ext_id=VCD_A, kind="spec_change"
        )
        self.assertEqual(
            change.detail["name"], {"danbyte": "web01", "hypervisor": "web01-prod"}
        )
        virt_sync.apply_change(change)
        self.assertTrue(VirtualMachine.objects.filter(name="web01-prod").exists())

    def test_a_rename_onto_a_taken_name_is_reported_not_forced(self):
        self.sync()
        VirtualMachine.objects.create(
            tenant=self.tenant, name="edge01-new",
            cluster=VirtualMachine.objects.get(name="web01").cluster,
        )

        class Renamed(FakeVCloud):
            records = [
                {**r, "name": "edge01-new"} if r["href"].endswith(VCD_C) else r
                for r in VCD_RECORDS
            ]

        self.sync(Renamed)

        self.assertTrue(VirtualMachine.objects.filter(name="edge01").exists())
        self.source.refresh_from_db()
        self.assertTrue(
            any("rename was not applied" in w for w in self.source.last_sync_skipped),
            self.source.last_sync_skipped,
        )

    def test_a_guest_that_vanishes_is_pruned_by_row_not_by_vmid(self):
        self.source.auto_prune = True
        self.source.auto_prune_after_days = 0
        self.source.save()
        self.sync()

        class Fewer(FakeVCloud):
            records = [r for r in VCD_RECORDS if not r["href"].endswith(VCD_C)]

        self.sync(Fewer)

        self.assertFalse(VirtGuest.objects.filter(ext_id=VCD_C).exists())
        self.assertFalse(VirtualMachine.objects.filter(name="edge01").exists())
        self.assertEqual(VirtGuest.objects.count(), 2)

    def test_one_urn_reported_twice_imports_one_machine(self):
        """Redacted exports collapse every href to a placeholder; a real
        appliance should never do this, so take the first and say so."""
        class Doubled(FakeVCloud):
            records = [
                _vcd_record(VCD_A, "web01", "web-stack"),
                _vcd_record(VCD_A, "web01-copy", "other-stack"),
            ]

        self.sync(Doubled)

        self.assertEqual(VirtGuest.objects.count(), 1)
        self.assertEqual(
            [vm.name for vm in VirtualMachine.objects.all()], ["web01"]
        )

    def test_two_machines_of_one_name_are_reported_not_merged(self):
        """Cloud Director scopes a VM name to its vApp; Danbyte does not."""
        class Clashing(FakeVCloud):
            records = [
                _vcd_record(VCD_A, "web01", "web-stack"),
                _vcd_record(VCD_B, "web01", "other-stack"),
            ]

        self.sync(Clashing)

        self.assertEqual(VirtualMachine.objects.filter(name="web01").count(), 1)
        self.source.refresh_from_db()
        self.assertTrue(
            any("more than one machine" in line
                for line in self.source.last_sync_skipped),
            self.source.last_sync_skipped,
        )


class VCloudNatTests(TestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.source = VirtualizationSource.objects.create(
            tenant=self.tenant, name="vcd", kind="vcloud",
            host="192.0.2.60", port=443,
            credentials={"username": "sync@acme", "password": "s"},
            sync_mode="auto", sync_nat=True,
        )
        Prefix.objects.create(tenant=self.tenant, cidr="10.77.0.0/24")
        Prefix.objects.create(tenant=self.tenant, cidr="198.51.100.0/24")

    def sync(self, cls=FakeVCloud):
        with mock.patch("integrations.vcloud_client.VCloudClient", cls):
            return virt_sync.sync_vcloud(self.source)

    def test_an_external_address_becomes_one_nat_rule(self):
        self.sync()

        rule = NATRule.objects.get()
        self.assertEqual(rule.external_ip.ip_address, "198.51.100.10")
        self.assertEqual(rule.internal_ip.ip_address, "10.77.0.10")
        # The translation happens on an edge gateway Danbyte cannot see, so
        # no Device is invented for it.
        self.assertIsNone(rule.device_id)

    def test_resyncing_does_not_pile_up_duplicate_rules(self):
        self.sync()
        self.sync()

        self.assertEqual(NATRule.objects.count(), 1)
        self.assertEqual(VirtNatLink.objects.count(), 1)

    def test_nothing_is_written_while_the_switch_is_off(self):
        self.source.sync_nat = False
        self.source.save(update_fields=["sync_nat"])

        self.sync()

        self.assertEqual(NATRule.objects.count(), 0)

    def test_an_excluded_inside_address_writes_no_rule(self):
        """The allow-list is the operator saying that network is noise."""
        self.source.sync_allowed_networks = ["192.168.0.0/16"]
        self.source.save(update_fields=["sync_allowed_networks"])

        self.sync()

        self.assertEqual(NATRule.objects.count(), 0)

    def test_a_translation_that_goes_away_takes_its_rule_with_it(self):
        self.sync()

        class NoNat(FakeVCloud):
            pass

        detail = VCD_DETAIL[VCD_A]
        stripped = {
            **detail,
            "section": [
                detail["section"][0],
                {"_type": "NetworkConnectionSectionType",
                 "networkConnection": [
                     {**detail["section"][1]["networkConnection"][0],
                      "externalIpAddress": ""},
                     detail["section"][1]["networkConnection"][1],
                 ]},
            ],
        }
        with mock.patch.dict(VCD_DETAIL, {VCD_A: stripped}):
            self.sync(NoNat)

        self.assertEqual(NATRule.objects.count(), 0)
        self.assertEqual(VirtNatLink.objects.count(), 0)


class VCloudVersionTests(TestCase):
    """The API version is negotiated, so the choosing is its own contract."""

    def test_json_versions_drop_the_deprecated_ones(self):
        body = (
            '{"versionInfo": [{"version": "33.0", "deprecated": "true"},'
            ' {"version": "36.0"}, {"version": "38.1"}]}'
        )
        self.assertEqual(
            vcloud_client.parse_versions(body), [(36, 0), (38, 1)]
        )

    def test_an_xml_document_parses_too(self):
        """The endpoint ignores a JSON Accept header on some appliances."""
        body = (
            '<SupportedVersions xmlns="http://www.vmware.com/vcloud/versions">'
            '<VersionInfo deprecated="true"><Version>33.0</Version>'
            "</VersionInfo>"
            "<VersionInfo><Version>37.2</Version></VersionInfo>"
            "<VersionInfo><Version>38.1</Version></VersionInfo>"
            "</SupportedVersions>"
        )
        self.assertEqual(
            vcloud_client.parse_versions(body), [(37, 2), (38, 1)]
        )

    def test_the_newest_tested_version_wins(self):
        chosen, note = vcloud_client.choose_version([(36, 0), (37, 2), (38, 1)])
        self.assertEqual(chosen, (38, 1))
        self.assertEqual(note, "")

    def test_an_appliance_ahead_of_danbyte_still_syncs(self):
        chosen, note = vcloud_client.choose_version([(38, 1), (39, 0)])
        self.assertEqual(chosen, (38, 1))
        self.assertIn("39.0", note)
        self.assertIn("38.1", note)

    def test_an_appliance_below_the_floor_is_refused_by_name(self):
        with self.assertRaises(VirtAPIError) as caught:
            vcloud_client.choose_version([(33, 0), (34, 0)])
        self.assertIn("34.0", str(caught.exception))
        self.assertIn("36.0", str(caught.exception))

    def test_everything_offered_above_the_ceiling_takes_the_lowest(self):
        chosen, note = vcloud_client.choose_version([(39, 0), (40, 0)])
        self.assertEqual(chosen, (39, 0))
        self.assertIn("newer", note)

    def test_a_string_false_is_not_truthy(self):
        self.assertFalse(vcloud_client._truthy("false"))
        self.assertFalse(vcloud_client._truthy("False"))
        self.assertTrue(vcloud_client._truthy("true"))
        self.assertTrue(vcloud_client._truthy(True))


class _Resp:
    def __init__(self, status=200, body=None, text=None, headers=None):
        import json as _json

        self.status_code = status
        self._body = body
        self.text = text if text is not None else (
            _json.dumps(body) if body is not None else ""
        )
        self.headers = headers or {}

    @property
    def ok(self):
        return 200 <= self.status_code < 300

    def json(self):
        if self._body is None:
            raise ValueError("not json")
        return self._body


class _Session:
    def __init__(self, handler):
        self.handler = handler
        self.headers: dict = {}
        self.verify = True
        self.calls: list = []

    def _go(self, method, url, kw):
        self.calls.append((method, url, kw))
        return self.handler(method, url, kw)

    def get(self, url, **kw):
        return self._go("GET", url, kw)

    def post(self, url, **kw):
        return self._go("POST", url, kw)

    def delete(self, url, **kw):
        return self._go("DELETE", url, kw)

    def close(self):
        pass


class VCloudClientTests(TestCase):
    """The transport itself: negotiation, pagination and the href guard."""

    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.source = VirtualizationSource.objects.create(
            tenant=self.tenant, name="vcd", kind="vcloud",
            host="vcd.example.net", port=443,
            credentials={"username": "sync@acme", "password": "s"},
        )

    def make_client(self, handler):
        c = vcloud_client.VCloudClient(self.source)
        c._http = _Session(handler)
        return c

    @staticmethod
    def _default(method, url, kw):
        if url.endswith("/api/versions"):
            return _Resp(body={"versionInfo": [{"version": "38.1"},
                                               {"version": "36.0"}]})
        if url.endswith("/cloudapi/1.0.0/sessions"):
            return _Resp(headers={"X-VMWARE-VCLOUD-ACCESS-TOKEN": "tok"})
        raise AssertionError(f"unexpected {method} {url}")

    def test_login_negotiates_and_carries_a_bearer_token(self):
        with mock.patch.object(vcloud_client, "assert_public_host"):
            c = self.make_client(self._default)
            c.login()

        self.assertEqual(c.version, (38, 1))
        self.assertEqual(c._http.headers["Authorization"], "Bearer tok")

    def test_a_pinned_version_skips_negotiation_entirely(self):
        self.source.api_version = "36.0"
        self.source.save(update_fields=["api_version"])

        with mock.patch.object(vcloud_client, "assert_public_host"):
            c = self.make_client(self._default)
            c.login()

        self.assertEqual(c.version, (36, 0))
        self.assertNotIn(
            "/api/versions", " ".join(url for _, url, _ in c._http.calls)
        )

    def test_a_missing_token_is_a_named_failure_not_a_silent_success(self):
        def handler(method, url, kw):
            if url.endswith("/api/versions"):
                return _Resp(body={"versionInfo": [{"version": "38.1"}]})
            return _Resp()  # 200 with no token header

        with mock.patch.object(vcloud_client, "assert_public_host"), \
                self.assertRaises(VirtAPIError) as caught:
            self.make_client(handler).login()
        self.assertIn("access token", str(caught.exception))

    def test_pagination_walks_pages_and_stops_past_the_end(self):
        pages = {
            1: _Resp(body={"record": [{"name": f"vm{i}"} for i in range(2)]}),
            2: _Resp(body={"record": [{"name": "vm2"}, {"name": "vm3"}]}),
            3: _Resp(status=400),
        }

        def handler(method, url, kw):
            if url.endswith("/api/query"):
                return pages[kw["params"]["page"]]
            return self._default(method, url, kw)

        with mock.patch.object(vcloud_client, "assert_public_host"):
            c = self.make_client(handler)
            c.login()
            rows = c.query("vm", page_size=2)

        self.assertEqual([r["name"] for r in rows],
                         ["vm0", "vm1", "vm2", "vm3"])

    def test_a_short_page_ends_the_walk_without_a_further_request(self):
        def handler(method, url, kw):
            if url.endswith("/api/query"):
                page = kw["params"]["page"]
                if page > 1:
                    raise AssertionError("asked for a page it did not need")
                return _Resp(body={"record": [{"name": "only"}]})
            return self._default(method, url, kw)

        with mock.patch.object(vcloud_client, "assert_public_host"):
            c = self.make_client(handler)
            c.login()
            self.assertEqual(len(c.query("vm", page_size=128)), 1)

    def test_an_href_is_refetched_on_the_validated_base_not_its_own_host(self):
        """A record's href names whatever address the appliance publishes.

        Following it verbatim would be a server-side request forgery, so the
        scheme and host are dropped and only the path is kept.
        """
        seen: list = []

        def handler(method, url, kw):
            if "/api/vApp/" in url:
                seen.append(url)
                return _Resp(body={"ok": True})
            return self._default(method, url, kw)

        with mock.patch.object(vcloud_client, "assert_public_host"):
            c = self.make_client(handler)
            c.login()
            c.get_href("https://attacker.example/api/vApp/vm-1")

        self.assertEqual(seen, ["https://vcd.example.net:443/api/vApp/vm-1"])

    def test_an_href_outside_the_api_tree_is_refused(self):
        with mock.patch.object(vcloud_client, "assert_public_host"):
            c = self.make_client(self._default)
            c.login()
            with self.assertRaises(VirtAPIError):
                c.get_href("https://vcd.example.net/latest/meta-data/")

    def test_an_unreachable_appliance_says_which_one(self):
        def handler(method, url, kw):
            raise requests.RequestException("no route to host")

        with mock.patch.object(vcloud_client, "assert_public_host"), \
                self.assertRaises(VirtAPIError) as caught:
            self.make_client(handler).login()
        self.assertIn("vcd.example.net:443", str(caught.exception))

    def test_a_blocked_host_never_reaches_the_network(self):
        from core.ssrf import SSRFError

        with mock.patch.object(
            vcloud_client, "assert_public_host",
            side_effect=SSRFError("not public"),
        ), self.assertRaises(VirtAPIError):
            self.make_client(self._default).login()
