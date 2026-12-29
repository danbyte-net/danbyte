"""Proxmox VE sync engine (read-only, virtualization track).

One pass per source:

1. ``/cluster/status`` - cluster name + nodes.
2. ``/cluster/resources?type=vm`` - every guest (QEMU + LXC) with specs and
   power state.
3. Per guest, its config (``/nodes/<n>/qemu|lxc/<vmid>/config``) for NICs,
   and - for running QEMU guests - the guest agent's
   ``network-get-interfaces`` for live IPs.

Mapping: cluster → :class:`api.Cluster` (a "Proxmox VE" ClusterType is
created on demand - required structural data, editable); guest →
:class:`api.VirtualMachine`; NICs → :class:`api.VMInterface`; agent IPs →
:class:`api.IPAddress` assigned to the interface (only when a containing
Prefix exists - sync never invents address space).

Adoption rules mirror the DHCP/DNS engines: rows the operator already has are
adopted and blank-filled, never overwritten; only VMs the sync created are
removed again when their guest disappears.

An **intended** VM (``VirtualMachine.intended``) is one Danbyte holds the
intent for. Every rule below defaults to the behaviour above when the flag is
off; with it on:

* it is adopted by VMID (Proxmox) before the name match;
* when the guest it is linked to has gone and a new guest matches it by VMID
  or name (a rebuild), the stale tracking row is dropped and the new guest
  linked;
* spec and NIC differences are always queued as drift, in auto mode too and
  even for a VM the sync created - never applied;
* blank fields are still blank-filled;
* it is never deleted or proposed for removal, and its NICs and disks are
  never pruned. Its tracking row stays, flagged missing, so the VM page can
  say it is not running anywhere.
"""
from __future__ import annotations

import ipaddress
import logging
import re
from collections import Counter
from datetime import timedelta
from functools import partial

from django.db import DataError, IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.text import slugify

from api import vrf_placement
from core.storable import UNSTORABLE, storable

from . import placement, sync_changes
from .virt_client import VirtAPIError, proxmox_get

logger = logging.getLogger("danbyte.virt_sync")

_MAC_RE = re.compile(r"\b([0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5})\b")
_NET_KEY = re.compile(r"^net(\d+)$")
#: The NIC models VMInterface.model holds, as Proxmox spells them.
_NIC_MODELS = frozenset({"virtio", "e1000", "e1000e", "vmxnet3", "rtl8139"})


def _intended(vm) -> bool:
    """Whether Danbyte holds the intent for ``vm`` - see the intended-VM rules
    in the module docstring."""
    return bool(vm is not None and getattr(vm, "intended", False))


def _parse_net(value: str) -> dict:
    """Parse a Proxmox netX config value into {mac, name, bridge, tag, mtu}.

    QEMU: ``virtio=AA:BB:CC:DD:EE:FF,bridge=vmbr0,tag=10``
    LXC:  ``name=eth0,bridge=vmbr0,hwaddr=AA:…,ip=dhcp``
    """
    out = {"mac": "", "name": "", "bridge": "", "tag": None, "mtu": None,
           "model": "", "firewall": None}
    value = str(value or "")
    m = _MAC_RE.search(value)
    if m:
        out["mac"] = m.group(1).lower()
    for part in value.split(","):
        k, _, v = part.partition("=")
        k, v = k.strip(), v.strip()
        if k in _NIC_MODELS:
            out["model"] = k  # QEMU states the model as the key of its MAC
        elif k == "firewall" and v in ("0", "1"):
            out["firewall"] = v == "1"
        elif k == "name":
            out["name"] = v
        elif k == "bridge":
            out["bridge"] = v
        elif k == "tag" and v.isdecimal():
            out["tag"] = int(v)
        elif k == "mtu" and v.isdecimal():
            out["mtu"] = int(v)
    return out


# Proxmox disk buses (skip cdrom/efidisk/tpmstate/cloudinit - not data disks).
_DISK_KEY = re.compile(r"^(scsi|virtio|sata|ide|nvme)(\d+)$")


def _disk_size_gb(value: str):
    """``…,size=32G`` / ``size=1024M`` / ``size=1T`` → whole GB (min 1)."""
    m = re.search(r"size=(\d+(?:\.\d+)?)([KMGT])", value or "")
    if not m:
        return None
    num = float(m.group(1))
    gb = num * {"K": 1 / 1024 / 1024, "M": 1 / 1024, "G": 1, "T": 1024}[m.group(2)]
    return int(gb) or (1 if gb > 0 else None)


def _sync_disks(guest, cfg: dict) -> int:
    """Proxmox VM config disks (scsiN/virtioN/…) → VirtualDisk rows.

    Sync-created rows track the hypervisor; adopted (operator) rows are only
    blank-filled. Only sync-created disks that vanish are pruned."""
    from api.models import VirtualDisk

    if guest.vm is None or not cfg:
        return 0
    keep = _intended(guest.vm)
    seen, n = set(), 0
    for key, value in cfg.items():
        key = str(key)
        km = _DISK_KEY.match(key)
        if not km:
            continue
        val = str(value)
        head = val.split(",")[0]
        if "media=cdrom" in val or head in ("none", "") or head.endswith(".iso"):
            continue  # optical / empty bus, not a data disk
        storage = head.split(":")[0] if ":" in head else ""
        seen.add(key)
        n += 1
        _upsert_disk(guest.vm, key, name=key, size_gb=_disk_size_gb(val),
                     storage=storage, controller=km.group(1))
    if not keep:  # an intended VM's disks are its intent: never pruned
        VirtualDisk.objects.filter(
            vm=guest.vm, created_disk=True
        ).exclude(key__in=seen).delete()
    return n


def _upsert_disk(vm, key, *, name="", size_gb=None, storage="",
                 controller="", disk_format="") -> None:
    """Create or refresh one VirtualDisk. Sync-created rows track the
    hypervisor; adopted (operator) rows are only blank-filled."""
    from api.models import VirtualDisk

    controller = controller if controller in {
        "scsi", "virtio", "ide", "sata", "nvme"
    } else ""
    disk = VirtualDisk.objects.filter(vm=vm, key=key).first()
    if disk is None:
        VirtualDisk.objects.create(
            vm=vm, key=key, name=name or key, size_gb=size_gb, storage=storage,
            controller=controller, disk_format=disk_format, created_disk=True,
        )
        return
    changed = []
    # On an intended VM every disk is intent: blank-filled, never rewritten.
    follow = disk.created_disk and not _intended(vm)
    for f, v in (("name", name), ("size_gb", size_gb), ("storage", storage),
                 ("controller", controller), ("disk_format", disk_format)):
        if v in (None, ""):
            continue
        if follow or getattr(disk, f) in (None, ""):
            if getattr(disk, f) != v:
                setattr(disk, f, v)
                changed.append(f)
    if changed:
        disk.save(update_fields=changed)


def _apply_notes(vm, notes) -> None:
    """Blank-fill the VM description from the hypervisor's notes - only when the
    operator hasn't written one (a sync-created VM's «Synced from …» placeholder
    counts as empty). Never overwrites a real description."""
    notes = str(notes or "").strip()
    if not notes:
        return
    cur = (vm.description or "").strip()
    if cur and not cur.startswith("Synced from"):
        return
    if cur != notes:
        vm.description = notes
        vm.save(update_fields=["description"])


def _parse_tag_colors(tag_style) -> dict:
    """Parse Proxmox ``tag-style`` (cluster/options) into ``{name: "#rrggbb"}``.

    Format: ``color-map=<tag>:<RRGGBB>[:<text RRGGBB>];…,shape=…,…`` - only the
    explicit color-map is usable; without one Proxmox derives colors from a
    UI-side name hash, which isn't worth replicating.
    """
    out: dict = {}
    for part in str(tag_style or "").split(","):
        part = part.strip()
        if not part.startswith("color-map="):
            continue
        for entry in part[len("color-map="):].split(";"):
            bits = entry.split(":")
            if len(bits) >= 2 and bits[0] and re.fullmatch(r"[0-9a-fA-F]{6}", bits[1]):
                out[bits[0]] = f"#{bits[1].lower()}"
    return out


def _apply_tags(vm, names, colors: dict | None = None) -> None:
    """Additively attach hypervisor tags to the VM - get-or-create each Tag in
    the tenant, add the ones missing. Never removes operator-added tags. The
    hypervisor's tag color (Proxmox color-map) is blank-filled - set on create
    or on an uncoloured tag, never overwriting a color an operator picked."""
    from django.utils.text import slugify

    from core.models import Tag
    from core.tags import find_visible_tag

    want = [n.strip() for n in names if n and n.strip()]
    if not want:
        return
    colors = colors or {}
    have = {t.name: t for t in vm.tags.all()}
    for name in want:
        color = colors.get(name, "")
        tag = have.get(name)
        if tag is None:
            # A tag of that name the tenant already sees (its own or a
            # global one, case ignored) is reused, never doubled.
            tag = find_visible_tag(name, vm.tenant)
        if tag is None:
            tag, _ = Tag.objects.get_or_create(
                tenant=vm.tenant, slug=slugify(name)[:100] or name[:100],
                defaults={"name": name, "color": color},
            )
        if tag.pk not in {t.pk for t in have.values()}:
            vm.tags.add(tag)
        if color and not tag.color and tag.tenant_id is not None:
            tag.color = color
            tag.save(update_fields=["color"])


def _sync_meta_proxmox(guest, cfg, tag_colors: dict | None = None) -> None:
    """Proxmox VM tags (`tags: a;b`) → Tags (with color-map colors); Notes
    (`description`) → description."""
    if guest.vm is None or not cfg:
        return
    _apply_notes(guest.vm, cfg.get("description"))
    _apply_tags(
        guest.vm, re.split(r"[;,]", str(cfg.get("tags") or "")),
        colors=tag_colors,
    )


def _sync_meta_vcenter(guest, meta) -> None:
    """vCenter VM annotation (notes) → description. (vSphere tags live behind a
    separate tagging API - not synced here.)"""
    if guest.vm is None or not meta:
        return
    _apply_notes(guest.vm, meta.get("notes"))


def _network_group(source, cluster):
    """A dedicated VLANGroup for one source's synced VLANs - keeps their VIDs
    scoped so they never collide with operator-defined VLANs."""
    from api.models import VLANGroup

    grp, _ = VLANGroup.objects.get_or_create(
        tenant=source.tenant, slug=f"virt-{source.id.hex[:12]}",
        defaults={"name": f"{source.name} networks", "cluster": cluster},
    )
    return grp


def _link_network(source, cluster, guest, iface_name, bridge, tag, name, now,
                  kind=None, mac=""):
    """Shared: upsert VirtualSwitch(bridge) + VirtNetwork(→VLAN) and blank-fill
    the VM interface's VLAN. Returns 1 if a network row was touched."""
    from api.models import VLAN, VirtualSwitch
    from api.vlan_scope import resolve_vid

    from .models import VirtNetwork

    if not bridge:
        return 0
    c = cluster()
    # `kind` is what the hypervisor actually says, when it says anything.
    # Falling back to the connector guesses, which labelled every vCenter
    # switch "standard" even when it was distributed.
    vswitch, made_switch = VirtualSwitch.objects.get_or_create(
        tenant=source.tenant, cluster=c, name=bridge,
        defaults={
            "kind": kind or (
                "linux-bridge" if source.kind == "proxmox" else "standard"
            ),
            "created_switch": True,
        },
    )
    if made_switch:
        logger.info("created virtual switch %r (kind=%s) on cluster %r",
                    bridge, vswitch.kind, c.name)
    # A switch created before the type was known gets corrected once, but an
    # operator's own choice is left alone.
    if kind and vswitch.created_switch and vswitch.kind != kind:
        vswitch.kind = kind
        vswitch.save(update_fields=["kind"])
    vlan = None
    made_vlan = False
    if tag is not None:
        # Opt-in (#116): the operator's own VLAN with this VID, before minting
        # a duplicate in the per-source group. Scoped to the cluster's site
        # (#159) - a VID is unique within a site or a group, never across the
        # tenant, so matching on VID alone could bind this hypervisor's port
        # group to another site's segment. Ambiguous means no match, and the
        # per-source group below takes over: an extra VLAN in our own group is
        # a tidy-up, the wrong VLAN is a wrong network.
        if source.match_existing_vlans:
            vlan, why = resolve_vid(
                source.tenant, tag,
                site=c.site, cluster=c,
                exclude_group_prefix="virt-",
            )
            if why == "ambiguous":
                logger.info(
                    "VID %s exists at several sites and cluster %r has none - "
                    "using this source's own VLAN group", tag, c.name,
                )
            elif vlan is not None:
                logger.info("matched existing VLAN %s (%s) for %s",
                            tag, vlan.name, bridge)
        if vlan is None:
            grp = _network_group(source, c)
            vlan, made_vlan = VLAN.objects.get_or_create(
                tenant=source.tenant, group=grp, vlan_id=tag,
                defaults={"name": name or f"{bridge} VLAN {tag}"},
            )
            if made_vlan:
                logger.info("created VLAN %s (%s) in group %r",
                            tag, vlan.name, grp.name)
    ext_key = f"{bridge}:{tag}" if tag is not None else bridge
    vn, made_net = VirtNetwork.objects.get_or_create(
        source=source, ext_key=ext_key,
        defaults={"name": name or ext_key},
    )
    if made_net:
        logger.info("created network %r on switch %r", vn.name or ext_key,
                    bridge)
    changed = ["last_seen_at"]
    vn.last_seen_at = now
    if vn.vswitch_id is None:
        vn.vswitch = vswitch
        changed.append("vswitch")
    migrated_from = None
    if vlan is not None:
        if vn.vlan_id is None:
            vn.vlan = vlan
            # Only when the sync minted the row: a matched operator VLAN must
            # never be marked sync-created, or pruning could take it.
            vn.created_vlan = made_vlan
            changed += ["vlan", "created_vlan"]
        elif (
            source.match_existing_vlans
            and not made_vlan
            and vn.created_vlan
            and vn.vlan_id != vlan.id
        ):
            # Matching was turned on AFTER this network minted its own VLAN:
            # re-point the network at the operator's VLAN so prefixes and
            # addresses resolve through the real one, not the copy. The
            # network keeps its hypervisor name; only the VLAN link moves.
            # An operator-chosen VLAN (created_vlan False) is never touched.
            migrated_from = vn.vlan_id
            vn.vlan = vlan
            vn.created_vlan = False
            changed += ["vlan", "created_vlan"]
            logger.info(
                "re-pointed network %r from its minted VLAN to existing "
                "VLAN %s (%s)", vn.name or ext_key, vlan.vlan_id, vlan.name,
            )
    vn.save(update_fields=changed)
    # The direct NIC-to-network statement. The VM page renders from this, not
    # from a shared VLAN - vCenter never supplies a VLAN on the NIC, so the
    # VLAN inference left every vCenter VM looking unmapped (#46).
    if iface_name or mac:
        iface = _find_vm_iface(guest.vm, iface_name, mac)
        if iface is not None:
            from .models import VirtNetworkLink

            _, made_link = VirtNetworkLink.objects.update_or_create(
                network=vn, vm_interface=iface,
                defaults={"last_seen_at": now},
            )
            if made_link:
                logger.info("linked %s/%s to network %r",
                            guest.vm.name, iface.name, vn.name or ext_key)
            # Blank-fill the access VLAN (never overwrite operator intent).
            # A NIC still riding the minted VLAN this network just migrated
            # away from follows it to the operator's VLAN - that value came
            # from the sync, not the operator.
            if vlan is not None and (
                iface.vlan_id is None
                or (migrated_from and iface.vlan_id == migrated_from)
            ):
                iface.vlan = vlan
                if not iface.mode:
                    iface.mode = "access"
                iface.save(update_fields=["vlan", "mode"])
                logger.info("blank-filled %s/%s access VLAN to %s",
                            guest.vm.name, iface.name, vlan.vlan_id)
    return 1


def _sync_networks_proxmox(source, cluster, guest, cfg, now, sdn=None) -> int:
    """Proxmox NIC bridges/tags → VirtualSwitch + VirtNetwork(→VLAN). A NIC
    whose bridge is an SDN VNet links to that VNet's network instead."""
    if guest.vm is None or not cfg:
        return 0
    n = 0
    for key, value in cfg.items():
        if not _NET_KEY.match(str(key)):
            continue
        parsed = _parse_net(str(value))
        iface_name = parsed["name"] or str(key)
        if sdn is not None and parsed["bridge"] in sdn.vnets:
            n += _link_vnet(sdn, cluster(), guest, iface_name, parsed["bridge"], now,
                            mac=parsed["mac"])
            continue
        n += _link_network(
            source, cluster, guest, iface_name,
            parsed["bridge"], parsed["tag"], "", now, mac=parsed["mac"],
        )
    return n


def _link_vnet(sdn, cluster, guest, iface_name, vnet_id, now, mac="") -> int:
    """Link a VM interface to the SDN VNet its NIC sits on."""
    from .models import VirtNetworkLink

    vn = sdn.network(cluster, vnet_id)
    iface = _find_vm_iface(guest.vm, iface_name, mac)
    if iface is not None:
        VirtNetworkLink.objects.update_or_create(
            network=vn, vm_interface=iface, defaults={"last_seen_at": now},
        )
    return 1


def _sdn_post_pass(source, sdn, cluster_name, *, cluster_for, warnings, counts, **_pass):
    """After the guests: every VNet gets its row (an unused one too, for the
    network plan), then the opt-in cables from VNets."""
    from .models import VirtGuest
    from .virt_sdn import cables_from_vnets

    counts["sdn_zones"] = len(sdn.zones)
    counts["sdn_vnets"] = len(sdn.vnets)
    # Only once a guest has landed: a review-mode source with nothing
    # accepted stays inert, as for bridges.
    if sdn.vnets and VirtGuest.objects.filter(source=source, vm__isnull=False).exists():
        cluster = cluster_for(cluster_name)
        for vnet_id in sorted(sdn.vnets):
            sdn.network(cluster, vnet_id)
    if source.cables_from_vnets:
        cables_from_vnets(source, sdn.vnets, sdn.now, warnings, counts)


def _sync_proxmox_uplinks(source, cluster_name, nodes) -> int:
    """Link each bridge's physical ports to the node Device's interfaces - the
    switch's uplinks (physical adapters). A bridge (vmbrN) exists on every node,
    so a cluster switch gets the union of all hosts' ports (multi-hypervisor).

    Additive only: never removes uplinks an operator set. Matches when the node
    is modelled as a Device and the port name is one of its Interfaces."""
    from api.models import Cluster, Device, Interface, VirtualSwitch

    cluster = Cluster.objects.filter(
        tenant=source.tenant, name=cluster_name
    ).first()
    if cluster is None:
        return 0
    added = 0
    for node in nodes:
        if not node:
            continue
        try:
            netcfg = proxmox_get(source, f"nodes/{node}/network") or []
        except VirtAPIError:
            continue
        dev = Device.objects.filter(tenant=source.tenant, name=node).first()
        if dev is None:
            continue
        for entry in netcfg:
            if entry.get("type") not in ("bridge", "OVSBridge"):
                continue
            bridge = entry.get("iface")
            ports = (
                entry.get("bridge_ports") or entry.get("ovs_ports") or ""
            ).split()
            if not bridge or not ports:
                continue
            sw = VirtualSwitch.objects.filter(
                tenant=source.tenant, cluster=cluster, name=bridge
            ).first()
            if sw is None:
                continue  # only link switches the VM-NIC pass created
            existing = set(sw.uplink_interfaces.values_list("id", flat=True))
            for port in ports:
                iface = Interface.objects.filter(device=dev, name=port).first()
                if iface and iface.id not in existing:
                    sw.uplink_interfaces.add(iface)
                    existing.add(iface.id)
                    added += 1
    return added


def _sync_vcenter_host_nics(source, cluster_name, hw_by_name,
                            cluster_of_host=None) -> tuple[int, int]:
    """Host pNICs (vmnic0…) as Interface rows on the host Device, and each
    virtual switch's uplinks linked to them (issue #55) - the vCenter
    counterpart of :func:`_sync_proxmox_uplinks`.

    Additive and blank-fill only: missing interfaces are created, an empty
    MAC/speed is filled, and uplinks are added - nothing is removed.
    """
    from api.models import Cluster, Device, Interface, VirtualSwitch

    nics_created = 0
    uplinks_added = 0
    for host_name, hw in hw_by_name.items():
        # Switches are keyed per cluster - use the host's own when known.
        cluster = Cluster.objects.filter(
            tenant=source.tenant,
            name=(cluster_of_host or {}).get(host_name) or cluster_name,
        ).first()
        dev = Device.objects.filter(
            tenant=source.tenant, name__iexact=host_name
        ).first()
        if dev is None:
            continue
        by_name = {i.name: i for i in dev.interfaces.all()}
        for pnic in hw.get("pnics") or []:
            name = pnic.get("name") or ""
            if not name:
                continue
            speed_mb = pnic.get("speed_mb")
            speed = (
                f"{speed_mb // 1000}G" if speed_mb and speed_mb >= 1000
                else f"{speed_mb}M" if speed_mb else ""
            )
            iface = by_name.get(name)
            if iface is None:
                iface = Interface.objects.create(
                    device=dev, name=name,
                    mac_address=pnic.get("mac") or "",
                    speed=speed,
                    description=f"Synced from «{source.name}»",
                )
                by_name[name] = iface
                nics_created += 1
            else:
                changed = []
                if not iface.mac_address and pnic.get("mac"):
                    iface.mac_address = pnic["mac"]
                    changed.append("mac_address")
                if not iface.speed and speed:
                    iface.speed = speed
                    changed.append("speed")
                if changed:
                    iface.save(update_fields=changed)
        if cluster is None:
            continue
        for sw_name, pnic_names in (hw.get("switch_uplinks") or {}).items():
            sw = VirtualSwitch.objects.filter(
                tenant=source.tenant, cluster=cluster, name=sw_name
            ).first()
            if sw is None:
                continue  # only link switches the networks pass created
            existing = set(sw.uplink_interfaces.values_list("id", flat=True))
            for pnic_name in pnic_names:
                iface = by_name.get(pnic_name)
                if iface is not None and iface.id not in existing:
                    sw.uplink_interfaces.add(iface)
                    existing.add(iface.id)
                    uplinks_added += 1
    return nics_created, uplinks_added


def sync_proxmox(source) -> dict:
    # cluster/status needs Sys.Audit on / - a narrowly-scoped token may be
    # denied it while still seeing VMs. Fall back to /nodes + the source name.
    try:
        status = _dict_rows(proxmox_get(source, "cluster/status"))
    except VirtAPIError:
        status = []
    cluster_name = next(
        (s["name"] for s in status if s.get("type") == "cluster" and s.get("name")),
        source.name,
    )
    node_rows = [
        {"name": s.get("name"), "online": bool(s.get("online"))}
        for s in status if s.get("type") == "node"
    ]
    if not node_rows:
        node_rows = [
            {"name": n.get("node"), "online": n.get("status") == "online"}
            for n in _dict_rows(proxmox_get(source, "nodes"))
        ]
    nodes = [n["name"] for n in node_rows]
    resources = [
        r for r in _dict_rows(proxmox_get(source, "cluster/resources?type=vm"))
        if r.get("template") not in (1, True)  # VM templates aren't inventory
    ]

    now = timezone.now()
    counts = {"nodes": len(nodes), "vms": 0, "vms_created": 0, "hosts": 0,
              "interfaces": 0, "ips": 0, "ips_skipped": 0, "disks": 0,
              "networks": 0, "uplinks": 0, "pending": 0}

    # Guest details come over the network - fetch before the DB transaction.
    # The Proxmox config blob carries both NICs (netN) and disks (scsiN/…), so
    # one fetch feeds interfaces, disks and networks.
    details = {}
    for r in resources:
        vmid, node = r.get("vmid"), r.get("node")
        kind = "lxc" if r.get("type") == "lxc" else "qemu"
        try:
            cfg = proxmox_get(source, f"nodes/{node}/{kind}/{vmid}/config") or {}
        except VirtAPIError as exc:
            logger.warning("config fetch %s/%s failed: %s", node, vmid, exc)
            cfg = {}
        if not isinstance(cfg, dict):
            logger.warning("config for %s/%s is %s, not an object - skipped",
                           node, vmid, type(cfg).__name__)
            cfg = {}
        # Readable platform from the config's ostype (issue #57) - QEMU's
        # short enum via the fixed table, LXC's distro names title-cased.
        # Rides the same match-existing-before-minting path as vCenter.
        r["os_name"] = _proxmox_platform_name(cfg.get("ostype"))
        # Resource pool → VirtualMachineGroup. cluster/resources names the
        # pool on each guest it holds, so membership costs no request beyond
        # the list already fetched - walking /pools/{id} would be one per
        # pool for the same answer.
        r["group"] = str(r.get("pool") or "").strip()[:200]
        r["group_kind"] = "pool"
        agent_ifaces = []
        if kind == "qemu" and r.get("status") == "running":
            try:
                agent = proxmox_get(
                    source, f"nodes/{node}/qemu/{vmid}/agent/network-get-interfaces"
                )
                agent_ifaces = _agent_interfaces(agent, f"{node}/{vmid}")
            except VirtAPIError:
                pass  # agent not installed/running - IPs just stay unknown
        details[vmid] = {"ifaces": cfg, "ips": agent_ifaces,
                         "disks": cfg, "nets": cfg, "meta": cfg}

    # Cluster tag colors (explicit color-map only) ride along into Tag rows.
    try:
        opts = proxmox_get(source, "cluster/options") or {}
    except VirtAPIError:
        opts = {}
    tag_colors = _parse_tag_colors(
        opts.get("tag-style") if isinstance(opts, dict) else ""
    )

    # SDN zones and VNets (read-only). A token without SDN.Audit, or a
    # release without SDN, skips this with a warning; the pass carries on.
    sdn = None
    extra_warnings = []
    if source.sync_networks:
        from .virt_sdn import SdnState, fetch_sdn

        zones, vnets, sdn_warning = fetch_sdn(source, proxmox_get)
        if sdn_warning:
            extra_warnings.append(sdn_warning)
        else:
            sdn = SdnState(source, zones, vnets, now)

    # Hosts first: the VM pass links each guest to the Device of the same name,
    # and the uplink pass needs those Devices to hang bridge ports off.
    if source.sync_hosts:
        counts["hosts"] = _sync_hosts(source, cluster_name, node_rows)
    result = _run_pass(source, cluster_name, resources, details, now, counts,
                       _sync_interfaces, _sync_ips,
                       sync_disks_fn=_sync_disks,
                       sync_nets_fn=partial(_sync_networks_proxmox, sdn=sdn),
                       sync_meta_fn=partial(_sync_meta_proxmox,
                                            tag_colors=tag_colors),
                       extra_warnings=extra_warnings,
                       post_fn=(partial(_sdn_post_pass, source, sdn, cluster_name)
                                if sdn is not None else None),
                       label="proxmox")
    # Switches exist now - link their bridge uplinks to the node's real NICs.
    if source.sync_networks:
        result["uplinks"] = _sync_proxmox_uplinks(source, cluster_name, nodes)
    return result


def _run_pass(source, cluster_name, resources, details, now, counts,
              sync_ifaces, sync_ips, *, sync_disks_fn=None,
              sync_nets_fn=None, sync_meta_fn=None, extra_warnings=None,
              post_fn=None, label) -> dict:
    """Reconcile one fetched inventory against Danbyte - hypervisor-agnostic.

    ``resources`` is a list of normalised guest dicts (``vmid`` or ``ext_id``,
    ``name``, ``type``, ``node``, ``status`` + ``maxcpu``/``maxmem``/``maxdisk``
    specs); ``details`` is keyed by whichever of those two the resource
    carries, and holds the interface/IP data fetched before the transaction. ``sync_ifaces``/``sync_ips`` are the hypervisor-specific
    callables that turn that detail into VMInterface/IPAddress rows. Everything
    else - adoption, spec diffing, the review queue, orphan pruning - is shared.
    """
    from api.models import Site

    from .models import VirtChange, VirtGuest, VirtNetworkLink

    apply = source.sync_mode == "auto"
    # Load the tenant's prefixes once for the whole pass - this used to be a
    # full Prefix scan per guest - and collect the run's placement warnings so
    # a scheduled sync can report them without a toast to show.
    prefixes = vrf_placement.load_prefixes(source.tenant)
    # Which networks/switches state a routing context, read once per pass. A
    # network can only be configured after it has been discovered, so on the
    # pass that first creates one this is simply empty - no reordering needed.
    net_vrfs = _network_vrf_map(source)
    # Placement inputs, read once: the operator's rules and the tenant's sites
    # by name (the hierarchy fallback). Both are small.
    rules = list(
        source.placement_rules.select_related("site", "location").all()
    )
    site_by_name = {
        s.name.lower(): s
        for s in Site.objects.filter(tenant=source.tenant).only("id", "name")
    }
    if source.site_id:
        site_by_name = {}  # the source names the site itself
    warnings: list[str] = list(extra_warnings or [])
    nowhere: Counter = Counter()  # places nobody said the site of
    nowhere_networks: Counter = Counter()  # how many of those are networks
    with transaction.atomic():
        # Clusters are containers - only materialise one when a guest actually
        # lands on it (so a review-mode source with nothing accepted stays
        # inert), and materialise them **per name**. This used to be a single
        # cluster shared by the whole pass, which collapsed every guest in a
        # multi-cluster vCenter into one cluster named after the source.
        cluster_cache: dict = {}

        def cluster_for(name: str, group_name: str = ""):
            key = name or cluster_name
            if key not in cluster_cache:
                cluster_cache[key] = _cluster_for(
                    source, key, group_name=group_name
                )
            return cluster_cache[key]

        seen = set()
        fresh_changes: set = set()  # (guest_id, kind) queued this pass
        # Every guest key this pass reports, known before the loop: a rebuilt
        # intended VM's new guest may come before or after the old key in the
        # list, and only a key absent from the whole pass counts as gone.
        present = {
            r.get("ext_id") or r.get("vmid") for r in resources
            if (r.get("ext_id") or r.get("vmid")) not in (None, "")
        }
        def one(r):
            # Whichever identity the hypervisor keys its guests by: an
            # integer (Proxmox VMID, vCenter MoRef) or a string urn (Cloud
            # Director, which has no integer of its own). `seen` collects
            # guest rows rather than ids so the prune below does not have to
            # know which column this source uses.
            key = r.get("ext_id") or r.get("vmid")
            if key is None or key == "":
                return
            lookup = {"ext_id": key} if isinstance(key, str) else {"vmid": key}
            counts["vms"] += 1
            kind = r.get("kind") or ("lxc" if r.get("type") == "lxc" else "qemu")
            guest, _ = VirtGuest.objects.get_or_create(
                source=source, defaults={"kind": kind}, **lookup
            )
            seen.add(guest.pk)
            guest.kind = kind
            guest.node = r.get("node") or ""
            before, guest.power_state = guest.power_state, r.get("status") or ""
            if guest.vm_id and guest.power_state != before:
                sync_changes.say_power(guest.vm.name, guest.power_state, before)
            guest.last_seen_at = now
            # Back from the dead: a guest that reappears starts its grace
            # period over rather than resuming a part-spent one (#160).
            guest.missing_since = None
            facts = r.get("facts") or {}
            if guest.vm_id and guest.facts:
                sync_changes.say_facts(guest.vm.name, facts, guest.facts)
            guest.facts = facts
            guest.save()
            # Skipped, not absent. `seen` already has this vmid, so a powered
            # off guest is never a candidate for pruning - it exists, we are
            # simply not reading its detail this pass (#160).
            if source.skip_offline_vms and guest.power_state != "running":
                counts["vms_skipped_offline"] = (
                    counts.get("vms_skipped_offline", 0) + 1
                )
                return
            # Each guest carries the cluster it actually runs on; Proxmox
            # reports one for the whole source, so its behaviour is unchanged.
            guest_cluster_name = r.get("cluster") or cluster_name
            guest_cluster = partial(
                cluster_for, guest_cluster_name, r.get("cluster_group") or ""
            )
            guest_path = r.get("path") or placement.PlacementPath(
                datacenter=r.get("datacenter") or "",
                cluster=guest_cluster_name,
                host=r.get("node") or "",
                folders=list(r.get("folders") or []),
                # The guest's own addresses, as the hypervisor reports them -
                # this is what an "10.0.9.* is RS" rule matches on. Read here
                # rather than from IPAM because placement runs before the
                # addresses are attached, and must not depend on that having
                # worked.
                ips=_reported_ips((details.get(key) or {}).get("ips")),
            )
            if guest.place != (stored := guest_path.stored()):
                guest.place = stored
                guest.save(update_fields=["place"])
            place = placement.resolve(
                guest_path, rules, site_by_name=site_by_name
            )
            if not place.ok and source.site_id:
                place = placement.Placement(source.site, None, "the source's site")
            # Only worth saying when placement could plausibly have worked -
            # a deployment with no sites and no rules isn't using this, and
            # nagging it every pass would be noise. Duplicates collapse in
            # record_skipped, so this is one line per distinct location.
            if not place.ok and source.kind in PROVIDERS:
                # Somebody has to say where it is. A rented server waits for
                # that; one in a cloud needs no site.
                if guest.vm_id is None or guest.vm.site_id is None:
                    nowhere[guest_path.asked] += 1
                if guest.vm_id is None and source.kind == "datalix":
                    return
            elif not place.ok and (rules or site_by_name):
                warnings.append(placement.unplaced_warning(guest_path))
                if guest.vm_id is None or guest.vm.site_id is None:
                    nowhere[guest_path.asked] += 1
            _reconcile_guest(source, guest_cluster, guest_cluster_name, guest, r,
                             apply, now, counts, fresh_changes, place, warnings,
                             present=present)
            if guest.vm_id:
                # The hypervisor's own grouping - a vApp, a pool or a folder.
                # Blank-fill, or follow when the sync owns the row. A backend
                # that groups at all states `group_kind` even for an ungrouped
                # guest, so a followed row can leave its group too.
                if source.sync_vm_groups and r.get("group_kind"):
                    counts["vm_groups"] = counts.get("vm_groups", 0) + _link_group(
                        source, guest_cluster, guest.vm, r.get("group") or "",
                        kind=r["group_kind"],
                        follow=apply and guest.created_vm
                        and not _intended(guest.vm),
                    )
                d = details.get(key) or {}
                made, seen_ifaces = sync_ifaces(guest, d.get("ifaces"),
                                                 warnings=warnings)
                counts["interfaces"] += made
                # An interface Danbyte has but the hypervisor doesn't is either
                # stale bookkeeping or the operator's - see _reconcile_interfaces.
                if seen_ifaces:
                    _reconcile_interfaces(
                        guest, seen_ifaces, now, fresh_changes, apply
                    )
                attached, unplaced = sync_ips(
                    source, guest, d.get("ips"), nets=d.get("nets"),
                    prefixes=prefixes, warnings=warnings, net_vrfs=net_vrfs,
                )
                counts["ips"] += attached
                counts["ips_skipped"] += unplaced
                if source.sync_disks and sync_disks_fn:
                    counts["disks"] += sync_disks_fn(guest, d.get("disks"))
                if source.sync_networks and sync_nets_fn:
                    counts["networks"] += sync_nets_fn(
                        source, guest_cluster, guest, d.get("nets"), now
                    )
                if sync_meta_fn:
                    sync_meta_fn(guest, d.get("meta"))

        for r in resources:
            clusters = set(cluster_cache)
            try:
                with transaction.atomic(), sync_changes.if_kept():
                    one(r)
            except (DataError, ValueError) as exc:
                # Left out and named: one odd guest doesn't end the pass (#609).
                # The driver itself refuses a zero character, as a ValueError.
                logger.warning("guest %r of %s can't be stored: %s", r.get("name"), source, exc)
                name = storable(str(r.get("name") or r.get("ext_id") or r.get("vmid")))
                warnings.append(f"{name}: {UNSTORABLE}")
                for made in set(cluster_cache) - clusters:
                    del cluster_cache[made]

        if post_fn is not None:
            post_fn(cluster_for=cluster_for, warnings=warnings, counts=counts,
                    seen=seen, fresh_changes=fresh_changes, unplaced=nowhere,
                    unplaced_networks=nowhere_networks)

        # Guests gone from the hypervisor.
        grace = timedelta(days=source.auto_prune_after_days)
        for gone in (
            VirtGuest.objects.filter(source=source).exclude(pk__in=seen)
            .select_related("vm")
        ):
            if gone.missing_since is None:
                gone.missing_since = now
                gone.save(update_fields=["missing_since"])
                if gone.vm_id:
                    sync_changes.say(gone.vm.name, f"VM is no longer in {source.name}")
            if _intended(gone.vm):
                # Danbyte holds the intent: the VM is never deleted or
                # proposed for removal, whatever the mode or prune setting.
                # The tracking row stays, flagged missing, so the VM page can
                # say it is not running anywhere; a rebuild re-links it.
                counts["vms_missing_intended"] = (
                    counts.get("vms_missing_intended", 0) + 1
                )
                continue
            if source.kind in PROVIDERS and (gone.vm_id or gone.device_id):
                # A cancelled service: marked in every mode, never deleted.
                _queue_change(gone, "gone", {}, now, fresh_changes)
                counts["vms_missing"] = counts.get("vms_missing", 0) + 1
                continue
            if gone.vm_id and gone.created_vm:
                if now - gone.missing_since < grace:
                    # Not yet. A vCenter that 500s for one poll must not cost
                    # a VM record and everything hanging off it (#160).
                    counts["vms_missing"] = counts.get("vms_missing", 0) + 1
                    continue
                if not apply:
                    # Review mode proposes; the operator decides. That is not
                    # a deletion, so it does not need auto_prune.
                    _queue_change(gone, "removed_guest", {}, now, fresh_changes)
                elif source.auto_prune:
                    logger.info(
                        "pruning VM %r - missing since %s",
                        gone.vm.name, gone.missing_since.date(),
                    )
                    gone.vm.delete()
                    gone.delete()
                else:
                    # Danbyte does not delete a record you did not ask it to.
                    # The row stays, flagged, so the VM page can say the
                    # hypervisor stopped reporting it.
                    counts["vms_missing"] = counts.get("vms_missing", 0) + 1
            else:
                # An adopted (operator-owned) VM or one never accepted: drop the
                # tracking row, never the VM.
                gone.delete()

        if source.sync_networks:
            # Links the hypervisor stopped stating this pass are gone. Guarded
            # on the toggle: with networks sync off nothing is refreshed, and
            # pruning then would silently disconnect every VM.
            gone, _ = VirtNetworkLink.objects.filter(
                network__source=source
            ).exclude(last_seen_at=now).delete()
            if gone:
                logger.info("pruned %d stale network link(s)", gone)
        _prune_changes(source, fresh_changes)
        counts["pending"] = VirtChange.objects.filter(
            source=source, ignored=False
        ).count()

    source.last_sync_at = now
    source.last_sync_status = "ok"
    source.last_sync_error = ""
    unplaced = counts.get("ips_skipped") or 0
    summary = ""
    if unplaced:
        where = vrf_placement.vrf_label(source.vrf)
        summary = (
            f"{unplaced} address{'' if unplaced == 1 else 'es'} could not be "
            f"placed. Create a prefix that contains them in {where}, or change "
            f"this source's Address VRF."
        )
    source.record_skipped(warnings, summary=summary)
    source.unplaced = [
        {"scope": scope, "name": name, "count": n,
         **({"networks": nowhere_networks[scope, name]} if source.kind == "azure" else {})}
        for (scope, name), n in sorted(nowhere.items())]
    source.save(update_fields=["last_sync_at", "last_sync_status", "last_sync_error",
                               "last_sync_skipped", "unplaced"])
    for line in warnings:
        logger.warning("%s", line)
    logger.info("%s sync %s (%s): %s", label, source.name, source.sync_mode, counts)
    return counts


def _desired_specs(resource: dict) -> dict:
    maxmem = resource.get("maxmem") or 0
    maxdisk = resource.get("maxdisk") or 0
    return {
        "vcpus": int(resource.get("maxcpu") or 0) or None,
        "memory_mb": int(maxmem / 1024 / 1024) or None,
        "disk_gb": int(maxdisk / 1024 / 1024 / 1024) or None,
    }


#: Interface fields the sync can compare, and how to read each side. Only
#: fields a hypervisor genuinely reports belong here: one that is never stated
#: would read as "Danbyte disagrees with nothing" on every single interface.
_IFACE_FIELDS = ("mac_address", "mtu", "vlan_vid", "model", "bridge", "index")


def _iface_value(iface, field):
    """The Danbyte side of a comparable field."""
    if field == "vlan_vid":
        # iface.vlan_id is the FK column; the 802.1Q tag is VLAN.vlan_id.
        return iface.vlan.vlan_id if iface.vlan_id else None
    return getattr(iface, field, None)


def _iface_drift(iface, reported: dict) -> dict:
    """``{field: {danbyte, hypervisor}}`` for genuine disagreements only.

    Three things are deliberately *not* drift:

    * a field the hypervisor didn't report (key absent, or ``None``) - silence
      is not a claim;
    * a field empty on the Danbyte side - blank-fill handles that, and calling
      it drift would ask the operator to approve filling in a blank;
    * a MAC that differs only in case or separator style.
    """
    out = {}
    for field in _IFACE_FIELDS:
        theirs = reported.get(field)
        if theirs in (None, ""):
            continue
        ours = _iface_value(iface, field)
        if ours in (None, ""):
            continue  # blank-fill territory, not disagreement
        if field == "mac_address":
            if _norm_mac(ours) == _norm_mac(theirs):
                continue
        elif ours == theirs:
            continue
        out[field] = {"danbyte": ours, "hypervisor": theirs}
    return out


def _norm_mac(value) -> str:
    """Compare MACs by their digits - ``AA:BB`` and ``aa-bb`` are one address."""
    return "".join(c for c in str(value or "").lower() if c.isalnum())


def _vm_iface_rows(vm) -> list:
    """The VM's interfaces, loaded once per guest for :func:`_match_vm_iface`."""
    from api.models import VMInterface

    return list(VMInterface.objects.filter(vm=vm))


def _match_vm_iface(guest, rows, claimed, name, mac, warnings=None):
    """The VM interface a hypervisor NIC is: same MAC, else same name.

    Returns ``(row, ok)``. ``row`` is None when nothing matches and a new row
    may be created; ``ok`` is False when the NIC must be skipped because its
    name belongs to a row another NIC of this pass already matched.

    MAC first, so a NIC an operator named after the device port (``gi1``) is
    the same row as the hypervisor's ``net0`` - otherwise every pass would add
    a second NIC with the same MAC. Two rows sharing the MAC is not guessed
    at: the name decides and the duplicate is reported for the operator to
    remove; the sync never deletes it.
    """
    want = _norm_mac(mac)
    if want:
        hits = [r for r in rows
                if r.pk not in claimed and _norm_mac(r.mac_address) == want]
        if len(hits) == 1:
            return hits[0], True
        if len(hits) > 1 and warnings is not None:
            names = ", ".join(sorted(r.name for r in hits))
            dupes = sorted(r.name for r in hits if r.created_interface)
            note = (f"{guest.vm.name}: MAC {mac} is on more than one interface "
                    f"({names}); matched by name")
            if dupes:
                note += (f". {', '.join(dupes)} was added by a sync and is likely "
                         "a duplicate to delete")
            warnings.append(note)
    for r in rows:
        if r.name == name:
            if r.pk in claimed:
                if warnings is not None:
                    warnings.append(
                        f"{guest.vm.name}: NIC {name} skipped - that name is an "
                        "interface already matched to another NIC by MAC"
                    )
                return None, False
            return r, True
    return None, True


def _find_vm_iface(vm, name, mac=""):
    """Lookup-only twin of :func:`_match_vm_iface` for the network linkers:
    the one interface with this MAC, else the one with this name."""
    from api.models import VMInterface

    want = _norm_mac(mac)
    if want:
        hits = [i for i in VMInterface.objects.filter(vm=vm).exclude(mac_address="")
                if _norm_mac(i.mac_address) == want]
        if len(hits) == 1:
            return hits[0]
    if not name:
        return None
    return VMInterface.objects.filter(vm=vm, name=name).first()


def _follow_name(guest, iface, name, rows) -> None:
    """A sync-created NIC on a VM the sync owns follows the hypervisor's name
    when it was matched by MAC; an intended VM's or operator's name is kept."""
    if (iface.name == name or not iface.created_interface
            or _intended(guest.vm) or any(r.name == name for r in rows)):
        return
    iface.name = name
    iface.save(update_fields=["name"])


def _reconcile_interfaces(guest, seen, now, fresh_changes, apply=False) -> None:
    """Deal with VM interfaces the hypervisor no longer reports, and with those
    whose fields disagree.

    Two different situations for a missing NIC, and conflating them would lose
    operator data:

    * a NIC **the sync created** that has vanished is stale bookkeeping - prune
      it, exactly as ``_sync_disks`` prunes its own disks;
    * a NIC **the operator created** is theirs. It may be a typo, or it may be
      a NIC they are about to add on the hypervisor. Either way, deleting it is
      not the sync's call - it is raised as drift for a human to resolve.

    For a NIC that exists on both sides, a differing MAC, MTU or VLAN is raised
    as ``iface_change``. Mirror mode applies it directly for sync-created rows,
    matching how ``spec_change`` treats a sync-created VM.
    """
    from api.models import VMInterface

    if guest.vm is None:
        return
    seen_names = [r["name"] for r in seen]
    _diff_interfaces(guest, seen, now, fresh_changes, apply)
    extra = list(
        VMInterface.objects.filter(vm=guest.vm).exclude(name__in=seen_names)
    )
    if not extra:
        _clear_change(guest, "iface_extra")
        return
    if _intended(guest.vm):
        # Every NIC on an intended VM is intent, even one the sync created:
        # none is pruned, each missing one is raised.
        stale, theirs = [], extra
    else:
        stale = [i for i in extra if i.created_interface]
        theirs = [i for i in extra if not i.created_interface]
    if stale:
        VMInterface.objects.filter(pk__in=[i.pk for i in stale]).delete()
    if theirs:
        _queue_change(
            guest, "iface_extra",
            {"names": sorted(i.name for i in theirs)}, now, fresh_changes,
        )
    else:
        _clear_change(guest, "iface_extra")


def _diff_interfaces(guest, seen, now, fresh_changes, apply) -> None:
    """Raise (or apply) per-interface field drift."""
    from api.models import VMInterface

    by_name = {
        i.name: i for i in VMInterface.objects.filter(vm=guest.vm).select_related("vlan")
    }
    # An intended VM's NICs are raised, never rewritten - in mirror mode too.
    apply = apply and not _intended(guest.vm)
    drifted, applied = {}, []
    for reported in seen:
        iface = by_name.get(reported.get("name"))
        if iface is None:
            continue
        diff = _iface_drift(iface, reported)
        if not diff:
            continue
        # Mirror mode owns the rows it created; an adopted interface is the
        # operator's and is always raised rather than silently rewritten.
        if apply and iface.created_interface:
            fields = []
            for field, pair in diff.items():
                if field == "vlan_vid":
                    continue  # a VLAN row is resolved by _link_network, not here
                setattr(iface, field, pair["hypervisor"])
                fields.append(field)
            if fields:
                iface.save(update_fields=fields)
                applied.append(iface.name)
                continue
        drifted[iface.name] = diff
    if drifted:
        _queue_change(guest, "iface_change", {"interfaces": drifted}, now,
                      fresh_changes)
    else:
        _clear_change(guest, "iface_change")


def _owned_by_another_source(vm, source) -> bool:
    """Is this VM already tracked by a *different* virtualization source?"""
    from .models import VirtGuest

    return (
        VirtGuest.objects.filter(vm=vm)
        .exclude(source=source)
        .exists()
    )


def _name_taken(source, name: str, vm) -> bool:
    """Does another VM in this tenant already carry ``name``?"""
    from api.models import VirtualMachine

    return (
        VirtualMachine.objects.filter(tenant=source.tenant, name=name)
        .exclude(pk=vm.pk)
        .exists()
    )


def _owned_by_another_guest(vm, source, guest) -> bool:
    """Is it already tracked by a *different guest of the same source*?

    One hypervisor can hold two machines of the same name - Cloud Director
    scopes names per vApp, so two vApps may each have a ``web01``. VM names
    are unique per tenant, so adopting both onto one row would leave two
    guests writing conflicting specs to it every pass.
    """
    from .models import VirtGuest

    return (
        VirtGuest.objects.filter(vm=vm, source=source)
        .exclude(pk=guest.pk)
        .exists()
    )


def _intended_by_vmid(source, guest, cluster_name):
    """The intended VM whose VMID is this Proxmox guest's, if exactly one
    answers (a cluster of the same name breaks a tie)."""
    from api.models import VirtualMachine

    if source.kind != "proxmox" or guest.vmid is None:
        return None
    rows = list(
        VirtualMachine.objects.filter(
            tenant=source.tenant, intended=True, vmid=guest.vmid
        ).select_related("cluster")[:5]
    )
    if len(rows) > 1:
        rows = [v for v in rows if v.cluster.name == cluster_name]
    return rows[0] if len(rows) == 1 else None


def _stale_links(vm, source, guest, present) -> list | None:
    """The other tracking rows linking ``vm``, when every one of them has
    gone from its hypervisor - the rebuild case. ``None`` when one is still
    there. A guest of this source is gone when its key is absent from this
    pass (``present``); another source's when it is flagged missing."""
    from .models import VirtGuest

    others = list(VirtGuest.objects.filter(vm=vm).exclude(pk=guest.pk))
    for other in others:
        if other.source_id == source.pk:
            if other.key() in present:
                return None
        elif other.missing_since is None:
            return None
    return others


def _reconcile_guest(source, cluster, cluster_name, guest, resource, apply, now,
                     counts, fresh_changes, place=None, warnings=None,
                     present=frozenset()) -> None:
    """Bring one guest into line with the inventory - applying (auto) or
    queuing a change (review/manual)."""
    from api.models import VirtualMachine

    name = resource.get("name") or f"vm-{guest.key()}"
    specs = _desired_specs(resource)
    # (enum, human label) as the hypervisor reports them; Proxmox sends neither.
    os_info = (resource.get("os_kind") or "", resource.get("os_name") or "")

    if guest.vm_id is None:
        # Adopt an intended VM by its VMID first, then an operator's existing
        # VM of the same name - a non-destructive link, so it happens in
        # every mode.
        adopted = _intended_by_vmid(source, guest, cluster_name) or (
            VirtualMachine.objects.filter(tenant=source.tenant, name=name).first()
        )
        if _intended(adopted):
            stale = _stale_links(adopted, source, guest, present)
            if stale:
                # A rebuild: the guest it was linked to has gone and this one
                # answers to its VMID or name. Drop the stale tracking rows
                # (bookkeeping only - the VM is untouched) and link this one.
                logger.info("re-linking intended VM %r to guest %s",
                            adopted.name, guest.key())
                for row in stale:
                    row.delete()
                counts["vms_relinked"] = counts.get("vms_relinked", 0) + 1
        if adopted is not None and _owned_by_another_source(adopted, source):
            # Two hypervisors, two different machines, one name. VM names are
            # unique per tenant, so adopting would merge them into a single row
            # that both syncs then write to - wrong specs, wrong cluster, wrong
            # host, and no sign anything happened. Leave both alone and say so.
            if warnings is not None:
                warnings.append(
                    f'"{name}" already belongs to another virtualization '
                    f"source, so it was skipped - rename one of them, since a "
                    f"VM name has to be unique"
                )
            return
        if adopted is not None and _owned_by_another_guest(adopted, source, guest):
            # Same hypervisor, same name, two machines - legal in Cloud
            # Director, where the name is scoped to the vApp.
            if warnings is not None:
                warnings.append(
                    f'"{name}" is the name of more than one machine on this '
                    f"hypervisor, so only the first was imported - rename "
                    f"one of them, since a VM name has to be unique here"
                )
            return
        if adopted is not None:
            guest.vm = adopted
            guest.created_vm = False
            guest.save(update_fields=["vm", "created_vm"])
            logger.info("adopted existing VM %r for guest %s",
                        adopted.name, guest.key())
            _blank_fill(adopted, specs, source, guest, place, os_info)
            _clear_change(guest, "new_guest")
            return
        if apply:
            # No «Synced from …» description: a VM reports its source as a
            # real field, and this one belongs to the operator.
            vm = VirtualMachine.objects.create(
                tenant=source.tenant, name=name, cluster=cluster(),
                **_nonnull(specs),
            )
            guest.vm = vm
            guest.created_vm = True
            guest.save(update_fields=["vm", "created_vm"])
            logger.info("created VM %r (%s vCPU, %s MB)", name,
                        specs.get("vcpus"), specs.get("memory_mb"))
            _blank_fill(vm, {}, source, guest, place, os_info)  # node → device
            counts["vms_created"] += 1
        else:
            detail = {"name": name, "node": guest.node, "kind": guest.kind,
                      "cluster": cluster_name, **_nonnull(specs),
                      **(resource.get("detail") or {})}
            _queue_change(guest, "new_guest", detail, now, fresh_changes)
        return

    # Already linked. Sync-created rows track the hypervisor's specs. Adopted
    # rows are operator-owned: their drift is RAISED for a human, never applied
    # directly - the same treatment operator-created interfaces get in
    # _diff_interfaces. (They used to raise nothing at all, so a RAM change on
    # the hypervisor was silently invisible on an adopted VM forever.)
    vm = guest.vm
    intended = _intended(vm)
    diffs = {}
    for field, value in specs.items():
        if value is not None and getattr(vm, field) not in (None, 0) \
                and getattr(vm, field) != value:
            diffs[field] = {"danbyte": getattr(vm, field), "hypervisor": value}
    if intended and source.kind == "proxmox" and guest.vmid is not None:
        if vm.vmid is None:
            # Blank-fill, unless another VM of the cluster already claims it.
            if not VirtualMachine.objects.filter(
                cluster_id=vm.cluster_id, vmid=guest.vmid
            ).exclude(pk=vm.pk).exists():
                vm.vmid = guest.vmid
                vm.save(update_fields=["vmid"])
        elif vm.vmid != guest.vmid:
            diffs["vmid"] = {"danbyte": vm.vmid, "hypervisor": guest.vmid}
    # A rename is drift like any other spec. It used to be read only at
    # adoption, so a guest renamed on the hypervisor kept its old name here
    # for good - the vApp it sat in followed the rename and the VM did not.
    if resource.get("name") and vm.name != name:
        if _name_taken(source, name, vm):
            if warnings is not None:
                warnings.append(
                    f'"{vm.name}" was renamed to "{name}" on the hypervisor, '
                    f"but another VM here already has that name, so the "
                    f"rename was not applied"
                )
        else:
            diffs["name"] = {"danbyte": vm.name, "hypervisor": name}
    if diffs:
        # Danbyte holds an intended VM's intent: its drift is always raised.
        if apply and guest.created_vm and not intended:
            for field, pair in diffs.items():
                setattr(vm, field, pair["hypervisor"])
            vm.save(update_fields=list(diffs))
            if "name" in diffs:
                logger.info("renamed VM %r to %r", diffs["name"]["danbyte"], name)
            _clear_change(guest, "spec_change")
        else:
            _queue_change(guest, "spec_change", diffs, now, fresh_changes)
    else:
        _clear_change(guest, "spec_change")
    # Blank fields are blank-fill territory for BOTH kinds of row - filling an
    # empty value is not a disagreement, so it never goes through the drift
    # queue (and a sync-created VM whose spec arrived late still gets it).
    _blank_fill(vm, specs, source, guest, place, os_info)


def _dict_rows(value) -> list:
    """The dict entries of an API list, and nothing else.

    A hypervisor API is someone else's contract, and it moves between
    versions: a list that is usually objects can arrive as a string, an
    error text, or a list with a stray scalar in it. Iterating that and
    calling ``.get`` on each element is how one odd guest-agent reply used to
    fail the whole sync with "'str' object has no attribute 'get'" (#232).
    """
    if isinstance(value, dict):
        return [value]
    if not isinstance(value, list):
        return []
    return [row for row in value if isinstance(row, dict)]


def _agent_interfaces(agent, guest_label: str) -> list:
    """The interface list out of a Proxmox guest-agent reply.

    Normally ``{"result": [..]}``; some versions hand the list back bare,
    and an agent that errors answers with something else again. Anything
    that is not a list of interface objects reads as "no addresses" for this
    guest - logged, never fatal to the pass.
    """
    rows = agent.get("result") if isinstance(agent, dict) else agent
    good = _dict_rows(rows)
    if rows not in (None, [], {}) and not good:
        logger.warning(
            "%s: guest agent returned %s, not an interface list - skipping "
            "its addresses", guest_label, type(rows).__name__,
        )
    return good


def _reported_ips(entries) -> list:
    """Flatten the hypervisor's per-interface address lists into addresses.

    ``entries`` is the same ``[{"mac": .., "ips": [str, ..]}]`` shape both
    connectors already produce for ``sync_ips``; an ip-scope placement rule
    matches against these strings.
    """
    out = []
    for entry in _dict_rows(entries):
        addrs = entry.get("ips")
        if addrs is None:
            # A Proxmox guest-agent row, before _sync_ips normalises it: the
            # addresses are objects under "ip-addresses". Reading only "ips"
            # meant an address rule never matched a Proxmox guest.
            addrs = [
                a.get("ip-address")
                for a in _dict_rows(entry.get("ip-addresses"))
            ]
        for addr in addrs if isinstance(addrs, list) else []:
            addr = (addr or "").strip() if isinstance(addr, str) else ""
            if addr and addr not in out:
                out.append(addr)
    return out


def _nonnull(specs: dict) -> dict:
    return {k: v for k, v in specs.items() if v is not None}


def _blank_fill(vm, specs, source, guest, place=None, os_info=None) -> None:
    """Fill only empty spec fields (adopted rows) and the host device link.
    Never overwrites operator data."""
    from api.models import Device

    changed = []
    for field, value in (specs or {}).items():
        if value is not None and getattr(vm, field) in (None, 0):
            setattr(vm, field, value)
            changed.append(field)
    if guest.node and vm.device_id is None:
        host = Device.objects.filter(
            tenant=source.tenant, name__iexact=guest.node
        ).first()
        if host is not None:
            vm.device = host
            changed.append("device")
    # Site stays the operator's, but is blank-filled from two sources: a
    # placement rule (or a site named after the datacenter/cluster), and then
    # the cluster's own site when it opts in. Placement is the more specific
    # statement, so it goes first.
    # Platform is opt-in: it mints rows in a catalog the operator curates, and
    # a large estate would produce a lot of them on the first pass.
    if source.sync_platforms and vm.platform_id is None:
        name = _platform_name(*(os_info or ("", "")))
        plat = _platform_for(source.tenant, name) if name else None
        if plat is not None:
            vm.platform = plat
            changed.append("platform")
    elif source.sync_platforms and _platform_from_enum(vm.platform, os_info):
        # An earlier pass could only read the hypervisor's enum and named the
        # platform after it; now that VMware Tools reports a better name, move
        # to that. A platform the operator picked never matches the enum name.
        plat = _platform_for(source.tenant, _platform_name(*os_info))
        if plat is not None and plat.pk != vm.platform_id:
            vm.platform = plat
            changed.append("platform")
    _apply_placement(vm, place, changed)
    if vm.site_id is None and vm.cluster_id is not None:
        cl = vm.cluster
        if cl.apply_site_to_vms and cl.site_id is not None:
            vm.site_id = cl.site_id
            changed.append("site")
    if changed:
        vm.save(update_fields=changed)


def _queue_change(guest, kind, detail, now, fresh_changes) -> None:
    """Record (or refresh) a pending change without disturbing an ignore."""
    from .models import VirtChange

    row, created = VirtChange.objects.get_or_create(
        guest=guest, kind=kind,
        defaults={"source": guest.source, "vm": guest.vm, "device": guest.device,
                  "detail": detail, "last_seen_at": now},
    )
    if not created:
        row.detail = detail
        row.vm = guest.vm
        row.device = guest.device
        row.last_seen_at = now
        row.save(update_fields=["detail", "vm", "device", "last_seen_at"])
    else:
        logger.info("queued %s change for review: %s",
                    kind, guest.vm.name if guest.vm_id else guest.key())
    fresh_changes.add((guest.id, kind))


def _clear_change(guest, kind) -> None:
    from .models import VirtChange

    VirtChange.objects.filter(guest=guest, kind=kind).delete()


def _prune_changes(source, fresh_changes) -> None:
    """Drop change rows that no longer reproduce (resolved on the hypervisor)."""
    from .models import VirtChange

    for row in VirtChange.objects.filter(source=source):
        if (row.guest_id or row.network_id, row.kind) not in fresh_changes:
            row.delete()


#: Sources where servers are rented: what is gone there is marked and never
#: deleted here, and a place without a site is a question.
PROVIDERS = ("datalix", "azure")

_CLUSTER_TYPE = {
    "proxmox": ("Proxmox VE", "proxmox-ve"),
    "vcenter": ("VMware vCenter", "vmware-vcenter"),
    "vcloud": ("VMware Cloud Director", "vmware-cloud-director"),
    "datalix": ("Datalix", "datalix"),
    "azure": ("Microsoft Azure", "microsoft-azure"),
}


def _cluster_type_for(source):
    """The ClusterType a synced cluster gets.

    A kind missing from the table used to fall through to Proxmox VE, which
    labelled a VMware cluster "Proxmox VE" and gave no sign anything was
    wrong. Derive it from the kind's own label instead.
    """
    entry = _CLUSTER_TYPE.get(source.kind)
    if entry:
        return entry
    label = dict(source.KIND_CHOICES).get(source.kind) or source.kind
    return label, (slugify(label)[:100] or source.kind)


def _cluster_group_for(source, name: str):
    """A ClusterGroup for the hypervisor's outermost container - a Cloud
    Director org. Created on demand, and an operator may rename it freely
    because the slug is what the lookup uses."""
    from api.models import ClusterGroup

    slug = slugify(name)[:128] or f"virt-{source.id.hex[:12]}"
    existing = ClusterGroup.objects.filter(
        tenant=source.tenant, slug=slug
    ).first()
    if existing:
        return existing
    return ClusterGroup.objects.create(
        tenant=source.tenant, name=name, slug=slug,
        description=f"Synced from «{source.name}»",
    )


def _cluster_for(source, name: str, *, group_name: str = ""):
    from api.models import Cluster, ClusterType

    group = _cluster_group_for(source, group_name) if group_name else None
    existing = Cluster.objects.filter(tenant=source.tenant, name=name).first()
    if existing:
        # Blank-fill only: a cluster an operator already filed somewhere
        # stays where they put it.
        if group is not None and existing.group_id is None:
            existing.group = group
            existing.save(update_fields=["group"])
        return existing
    type_name, type_slug = _cluster_type_for(source)
    ctype = ClusterType.objects.filter(
        tenant=source.tenant, name__iexact=type_name
    ).first()
    if ctype is None:
        ctype = ClusterType.objects.create(
            tenant=source.tenant, name=type_name, slug=type_slug
        )
    return Cluster.objects.create(
        tenant=source.tenant, name=name, type=ctype, group=group,
        description=f"Synced from «{source.name}»",
    )


def _link_group(source, cluster, vm, name: str, *, kind: str = "other",
                follow: bool = False) -> int:
    """Put a VM in the group the hypervisor puts it in.

    ``follow`` lets a sync-created row in automatic mode move when the
    hypervisor moves it. Everything else is blank-fill: an operator who
    grouped a VM by hand keeps that grouping.
    """
    from api.models import VirtualMachineGroup

    if vm is None:
        return 0
    if not name:
        # Out of every group on the hypervisor - a guest taken out of its
        # pool, or moved to the root VM folder. Only a row the sync follows
        # lets go, and only of a group of this backend's kind: a hand-made
        # group is "other", and is never the sync's to clear.
        if follow and vm.group_id is not None and vm.group.kind == kind:
            vm.group = None
            vm.save(update_fields=["group"])
            return 1
        return 0
    c = cluster()
    group, made = VirtualMachineGroup.objects.get_or_create(
        tenant=source.tenant, cluster=c, name=name,
        defaults={"kind": kind,
                  "description": f"Synced from «{source.name}»"},
    )
    if made:
        logger.info("created VM group %r on cluster %r", name, c.name)
    if vm.group_id == group.id:
        return 0
    if vm.group_id is not None and not follow:
        return 0
    vm.group = group
    vm.save(update_fields=["group"])
    return 1


_HYPERVISOR_ROLE = ("Hypervisor", "hypervisor")


def _vcenter_folder_paths(client, want: bool) -> dict:
    """``{folder_moref: ["Test site", "Linux"]}`` for every VM/host folder.

    The REST payload carries no parent, so the tree is walked **downward** with
    ``?parent_folders=``. That is one call per folder, which is why it is
    skipped entirely unless the source actually has folder rules. Identity is
    the MoRef, never the name - vCenter happily hosts several folders called
    ``vm``.
    """
    if not want:
        return {}
    try:
        folders = client.get("vcenter/folder") or []
    except VirtAPIError:
        return {}
    parent_of: dict = {}
    for f in folders:
        fid = f.get("folder")
        if not fid:
            continue
        try:
            for kid in client.get(f"vcenter/folder?parent_folders={fid}") or []:
                if kid.get("folder"):
                    parent_of[kid["folder"]] = fid
        except VirtAPIError:
            continue
    name_of = {f.get("folder"): f.get("name") or "" for f in folders}

    paths: dict = {}
    for fid in name_of:
        chain, seen, cur = [], set(), fid
        while cur and cur not in seen:
            seen.add(cur)  # a cycle can't happen, but don't hang if it does
            chain.append(name_of.get(cur, ""))
            cur = parent_of.get(cur)
        paths[fid] = placement.strip_builtin_folders(reversed(chain))
    return paths


def _vcenter_placement_maps(client, source, datacenters, hosts) -> dict:
    """Everything the placement evaluator needs, fetched once per pass.

    Returns ``{"dc_of_vm", "dc_of_host", "folders_of_vm"}``. Each lookup is
    skipped when no rule needs it, so a source with no placement rules pays
    nothing beyond the datacenter list it already has.
    """
    scopes = set(source.placement_rules.values_list("scope", flat=True))
    # The datacenter is also the hierarchy fallback, so it is always useful.
    dc_of_vm: dict = {}
    dc_of_host: dict = {}
    for dc in datacenters:
        dm, dn = dc.get("datacenter"), dc.get("name") or ""
        if not dm:
            continue
        try:
            for v in client.get(f"vcenter/vm?datacenters={dm}") or []:
                dc_of_vm[v.get("vm")] = dn
        except VirtAPIError:
            pass
        try:
            for h in client.get(f"vcenter/host?datacenters={dm}") or []:
                dc_of_host[h.get("host")] = dn
        except VirtAPIError:
            pass

    folders_of_vm: dict = {}
    # Folders feed placement rules and, behind sync_vm_groups, the VM's
    # group - walked when either wants them.
    paths = _vcenter_folder_paths(
        client, "folder" in scopes or source.sync_vm_groups
    )
    complete = bool(paths)
    for fid, path in paths.items():
        if not path:
            continue  # a built-in folder, or the root
        try:
            for v in client.get(f"vcenter/vm?folders={fid}") or []:
                # Direct membership only - the ancestor chain is the path.
                folders_of_vm[v.get("vm")] = path
        except VirtAPIError:
            complete = False
            continue
    # Every vCenter has the built-in "vm" folder, so an empty map means the
    # walk failed or was skipped - not that no VM is in a folder. Group sync
    # must then leave memberships alone rather than read a gap as
    # "ungrouped", so it only trusts a walk that read every folder.
    return {"dc_of_vm": dc_of_vm, "dc_of_host": dc_of_host,
            "folders_of_vm": folders_of_vm, "folders_read": complete}


def _apply_placement(obj, place, changed: list) -> None:
    """Blank-fill a resolved site/location onto a Device, Cluster or VM."""
    if place is None or not place.ok:
        return
    if getattr(obj, "site_id", None) is None:
        obj.site = place.site
        changed.append("site")
        logger.info("placed %s %r into site %r (%s)",
                    type(obj).__name__.lower(), str(obj), place.site.name,
                    place.reason)
    if (
        place.location is not None
        and hasattr(obj, "location_id")
        and obj.location_id is None
        # Only inside the site the object actually ended up in.
        and getattr(obj, "site_id", None) == place.site.id
    ):
        obj.location = place.location
        changed.append("location")


# vCenter reports the guest OS as an enum (RHEL_8_64, OTHER_3X_LINUX_64). Short
# all-caps words are acronyms and stay as they are; the rest title-case. Four
# characters is the cut-off that keeps RHEL and SLES while letting OTHER and
# LINUX read normally.
_OS_TRAILING_BITS = {"64": "(64-bit)", "32": "(32-bit)"}


# Proxmox QEMU ostype enum → readable platform names. The value set is short
# and stable (matching the Proxmox UI's own labels); "other" maps to nothing
# rather than minting an "Other" platform row.
_PROXMOX_OSTYPE = {
    "l24": "Linux 2.4 Kernel",
    "l26": "Linux 6.x/2.6 Kernel",
    "wxp": "Windows XP",
    "w2k": "Windows 2000",
    "w2k3": "Windows Server 2003",
    "w2k8": "Windows Server 2008",
    "wvista": "Windows Vista",
    "win7": "Windows 7",
    "win8": "Windows 8/8.1",
    "win10": "Windows 10/2016/2019",
    "win11": "Windows 11/2022/2025",
    "solaris": "Solaris/OpenSolaris",
    "other": "",
}


def _proxmox_platform_name(ostype) -> str:
    """Readable name for a Proxmox ostype - QEMU enum via the table, LXC
    distro identifiers ("debian", "alpine", …) title-cased."""
    value = str(ostype or "").strip().lower()
    if not value:
        return ""
    if value in _PROXMOX_OSTYPE:
        return _PROXMOX_OSTYPE[value]
    return value.title()


def _platform_name(guest_os: str, full_name: str = "") -> str:
    """A human name for a guest OS.

    vCenter's own label is used when VMware Tools reports one, since it is
    better than anything derived. Otherwise the enum is unpacked mechanically -
    deliberately no 200-row lookup table, because the operator can rename the
    Platform afterwards and the slug keeps it matched.
    """
    full_name = (full_name or "").strip()
    if full_name:
        return full_name[:128]
    parts = [p for p in (guest_os or "").split("_") if p]
    if not parts:
        return ""
    suffix = _OS_TRAILING_BITS.get(parts[-1], "")
    if suffix:
        parts = parts[:-1]
    words = [w if (w.isupper() and len(w) <= 4) else w.title() for w in parts]
    return " ".join([*words, suffix]).strip()[:128]


def _platform_from_enum(platform, os_info) -> bool:
    """Whether ``platform`` is the name an earlier pass derived from the OS
    enum alone, while the hypervisor now also reports a full OS name that
    reads differently - so the sync may replace it with the better one."""
    if platform is None or not os_info:
        return False
    os_kind, full_name = os_info
    if not os_kind or not (full_name or "").strip():
        return False
    from_enum = _platform_name(os_kind)
    if not from_enum or _platform_key(from_enum) == _platform_key(full_name):
        return False
    key = _platform_key(from_enum)
    return _platform_key(platform.name) == key or _platform_key(platform.slug) == key


def _platform_key(name: str) -> str:
    """A loose key for comparing platform names.

    Lowercased, punctuation dropped, and the bit-width suffix removed, so
    "RHEL 8 (64-bit)" and an operator's existing "RHEL 8" are recognised as the
    same platform. Deliberately mild: it will not fold "Windows Server 2019"
    into "Windows Server 2022", because a wrong match is worse than a new row.
    """
    text = re.sub(r"\(?\b(32|64)[- ]?bit\)?", " ", (name or "").lower())
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


def _platform_known(tenant, name: str):
    """The platform somebody made for ``name``, or None. Never a new one."""
    from api.models import Platform

    key = _platform_key(name)
    return next((p for p in Platform.objects.filter(tenant=tenant).only("id", "name", "slug")
                 if key and key in (_platform_key(p.name), _platform_key(p.slug))), None)


def _platform_for(tenant, name: str):
    """The Platform row for ``name`` - an existing one wherever possible.

    Order matters. An exact name or slug hit comes first, then a loose match
    against the platforms the tenant already curates, and only then a new row.
    That way a sync joins the operator's catalog instead of growing a parallel
    one beside it, and renaming a platform keeps it matched.
    """
    from api.models import Platform

    slug = slugify(name)[:128]
    if not slug:
        return None
    plat = Platform.objects.filter(
        Q(name__iexact=name) | Q(slug=slug), tenant=tenant
    ).first()
    if plat is not None:
        return plat

    key = _platform_key(name)
    if key:
        for existing in Platform.objects.filter(tenant=tenant).only(
            "id", "name", "slug"
        ):
            if _platform_key(existing.name) == key or (
                _platform_key(existing.slug) == key
            ):
                return existing
    return Platform.objects.create(tenant=tenant, name=name, slug=slug)


def _apply_host_hardware(dev, hw, source) -> list:
    """Blank-fill a host Device from what vim25 reports. Never overwrites.

    Model and vendor become a DeviceType under a Manufacturer, because that is
    how Danbyte models hardware - the alternative would be free text on the
    Device that nothing else can use. The catalog rows are created on demand,
    the same way the sync already creates a ClusterType and a DeviceRole.
    """
    from api.devicetype_import import _get_or_create_manufacturer
    from api.models import DeviceType, Platform

    changed = []
    serial = (hw.get("serial") or "").strip()
    if serial and not dev.serial_number:
        dev.serial_number = serial[:255]
        changed.append("serial_number")

    model = (hw.get("model") or "").strip()
    if model and dev.device_type_id is None:
        # DeviceType has no slug and its unique key is case-sensitive, so match
        # case-insensitively first or a second sync mints a near-duplicate.
        dt = DeviceType.objects.filter(
            tenant=source.tenant, name__iexact=model
        ).first()
        if dt is None:
            vendor = (hw.get("vendor") or "").strip()
            dt = DeviceType.objects.create(
                tenant=source.tenant, name=model, model=model,
                manufacturer=(
                    _get_or_create_manufacturer(source.tenant, vendor)
                    if vendor else None
                ),
            )
        dev.device_type = dt
        changed.append("device_type")

    platform = (hw.get("platform") or "").strip()
    if platform and dev.platform_id is None:
        slug = slugify(platform)[:128] or "esxi"
        plat = Platform.objects.filter(
            Q(name__iexact=platform) | Q(slug=slug), tenant=source.tenant
        ).first()
        if plat is None:
            plat = Platform.objects.create(
                tenant=source.tenant, name=platform, slug=slug
            )
        dev.platform = plat
        changed.append("platform")

    # The running version (#395). A value an integration filled before
    # follows the host; one a person typed or imported is theirs (#451).
    from api.software_versions import record

    changed += record(dev, hw.get("version"), "virtualization")
    return changed


def _sync_hosts(source, cluster_name: str, hosts, *, placements=None,
                warnings=None) -> int:
    """Create the hypervisor's own nodes/hosts as Devices - opt-in (#34).

    ``hosts`` is ``[{"name": .., "online": bool}]``, normalised by the caller.

    A Device needs only a tenant and a name, so this fills what the hypervisor
    actually reports: name, cluster, status - plus a **site**, when placement
    resolves one from the operator's rules or from a site named after the
    datacenter. It still leaves **device type empty**: nothing on the wire says
    what the hardware is, and guessing would put fiction in the physical
    inventory. Enrich that by hand, or later from Redfish/SNMP.

    Matching is ``name__iexact`` because that is how ``_blank_fill`` already
    finds a host; the uniqueness constraint is case-sensitive, so matching any
    other way would mint a near-duplicate of a host the operator already has.
    Existing Devices are adopted and blank-filled, never overwritten.
    """
    from api.models import Device
    from api.status_registry import resolve_status
    from core.host_reads import report

    hosts = [h for h in hosts if (h.get("name") or "").strip()]
    if not hosts:
        return 0
    # Materialise the cluster here rather than waiting for a VM to land: when
    # an operator has asked for host Devices, the nodes *are* the cluster, and
    # a host with no cluster on the first pass would be needlessly incomplete.
    cluster = _cluster_for(source, cluster_name)
    made = 0
    role = None
    for h in hosts:
        name = (h.get("name") or "").strip()
        if not name:
            continue
        dev = Device.objects.filter(
            tenant=source.tenant, name__iexact=name
        ).first()
        place = (placements or {}).get(name)
        if dev is None:
            if role is None:
                role = _hypervisor_role(source)
            dev = Device.objects.create(
                tenant=source.tenant, name=name, role=role, cluster=cluster,
                status=resolve_status(
                    source.tenant, "active" if h.get("online") else "offline",
                    "device",
                ),
                description=f"Synced from «{source.name}»",
            )
            made += 1
            logger.info("created host device %r", h.get("name"))
        # Adopted or fresh: blank-fill the cluster link and the resolved site.
        # A Device the operator already models is theirs - nothing is restyled.
        changed = []
        if dev.cluster_id is None:
            dev.cluster = cluster
            changed.append("cluster")
        _apply_placement(dev, place, changed)
        if h.get("hardware"):
            changed += _apply_host_hardware(dev, h["hardware"], source)
        if changed:
            dev.save(update_fields=changed)
        if h.get("hardware"):
            report(dev, "virtualization", serial_number=h["hardware"].get("serial"),
                   software_version=h["hardware"].get("version"))
        if place is not None and not place.ok and warnings is not None:
            warnings.append(place.reason)
    return made


def _hypervisor_role(source):
    """The *Hypervisor* device role, created on demand.

    Same shape as ``_cluster_for``'s cluster-type handling - a catalog row the
    product needs to function, not illustrative inventory - but without its
    habit of silently defaulting an unrecognised source kind.
    """
    from api.models import DeviceRole

    name, slug = _HYPERVISOR_ROLE
    # Match on either half of the identity: the slug is unique per tenant, so a
    # role already holding it under a different name would collide on create.
    role = DeviceRole.objects.filter(
        Q(name__iexact=name) | Q(slug=slug), tenant=source.tenant
    ).first()
    if role is not None:
        return role
    return DeviceRole.objects.create(
        tenant=source.tenant, name=name, slug=slug,
        description="Hypervisor hosts imported by a virtualization sync.",
    )


def _sync_interfaces(guest, cfg: dict, warnings=None) -> tuple[int, list]:
    """Proxmox NICs → VMInterface. Returns (count, names the hypervisor has)."""
    from api.models import VMInterface

    if guest.vm is None:
        return 0, []
    n = 0
    seen: list = []
    # With MTU sync off, the hypervisor's MTU is simply not reported (#160).
    # "Not stated" is already the rule everything downstream follows, so this
    # one line turns off the blank-fill AND the drift row - rather than
    # leaving MTU showing as a disagreement nobody may accept.
    # What the hypervisor said, kept on the tracking row for the network
    # plan and cables from VNets: the wire, where the VM interface is intent.
    from .virt_sdn import guest_nics

    nics = guest_nics(cfg)
    if guest.nics != nics:
        guest.nics = nics
        guest.save(update_fields=["nics"])
    keep_mtu = guest.source.sync_vm_interface_mtu
    # The build fields (slot, model, bridge) are kept for an intended VM,
    # whose page and rebuild read them; other VMs behave as before.
    build = _intended(guest.vm)
    rows = _vm_iface_rows(guest.vm)
    claimed: set = set()
    for key, value in (cfg or {}).items():
        km = _NET_KEY.match(str(key))
        if not km:
            continue
        parsed = _parse_net(str(value))
        mtu = parsed["mtu"] if keep_mtu else None
        name = parsed["name"] or key  # LXC names its NIC; QEMU keeps netX
        iface, ok = _match_vm_iface(guest, rows, claimed, name, parsed["mac"],
                                    warnings)
        if not ok:
            continue
        if iface is not None:
            claimed.add(iface.pk)
            _follow_name(guest, iface, name, rows)
        # Report what the hypervisor actually said, so _reconcile_interfaces can
        # diff it. Absent keys mean "not reported" and are never treated as
        # disagreement - see _iface_drift.
        seen.append({"name": iface.name if iface else name,
                     "mac_address": parsed["mac"],
                     "mtu": mtu, "vlan_vid": parsed["tag"],
                     "model": parsed["model"], "bridge": parsed["bridge"],
                     "index": int(km.group(1))})
        slot = int(km.group(1))
        if build and VMInterface.objects.filter(vm=guest.vm, index=slot).exclude(
            pk=iface.pk if iface else None
        ).exists():
            slot = None  # another NIC holds that slot in the intent: drift, not a clash
        if iface is None:
            extra = {}
            if build:
                extra = {"model": parsed["model"], "bridge": parsed["bridge"],
                         "index": slot}
            iface = VMInterface.objects.create(
                vm=guest.vm, name=name, mac_address=parsed["mac"],
                mtu=mtu, created_interface=True, **extra,
            )
            rows.append(iface)
            claimed.add(iface.pk)
            logger.info("created interface %s/%s (%s)", guest.vm.name, name,
                        parsed["mac"] or "no mac")
        else:
            fill = []
            if parsed["mac"] and not iface.mac_address:
                iface.mac_address = parsed["mac"]
                fill.append("mac_address")
            if mtu and iface.mtu is None:
                iface.mtu = mtu
                fill.append("mtu")
            if build:
                for field, val in (("model", parsed["model"]),
                                   ("bridge", parsed["bridge"]), ("index", slot)):
                    if val not in (None, "") and getattr(iface, field) in (None, ""):
                        setattr(iface, field, val)
                        fill.append(field)
            if fill:
                iface.save(update_fields=fill)
        n += 1
    return n, seen


def _sync_ips(source, guest, agent_ifaces, *, nets=None, prefixes=None,
              warnings=None, net_vrfs=None) -> tuple[int, int]:
    """Proxmox guest-agent IPs → the shared attach path (matched by MAC).

    ``nets`` is the same VM config blob the interface/network passes already
    read, so tagging each NIC with the bridge it sits on costs no extra API
    call - ``_parse_net`` hands back mac, bridge and tag in one go.
    """
    net_key_by_mac = {}
    for key, value in (nets or {}).items():
        if not _NET_KEY.match(str(key)):
            continue
        parsed = _parse_net(str(value))
        if not parsed["mac"] or not parsed["bridge"]:
            continue
        tag = parsed["tag"]
        net_key_by_mac[parsed["mac"]] = (
            f"{parsed['bridge']}:{tag}" if tag is not None else parsed["bridge"]
        )
    entries = [
        {
            "mac": str(entry.get("hardware-address") or ""),
            "ips": [str(i.get("ip-address") or "")
                    for i in _dict_rows(entry.get("ip-addresses"))],
            "net_key": net_key_by_mac.get(
                str(entry.get("hardware-address") or "").lower()
            ),
        }
        for entry in _dict_rows(agent_ifaces)
    ]
    return _attach_ips(source, guest, entries, prefixes=prefixes,
                       warnings=warnings, net_vrfs=net_vrfs)


def _network_vrf_map(source) -> dict:
    """``{ext_key: VRF}`` for the source's networks that state a routing context.

    A network's own VRF wins; otherwise its switch's, which is the switch-wide
    default. A key is **absent** when neither states one - that means "no
    opinion, fall through to the source", which is not the same as Global.
    """
    from .models import VirtNetwork

    out = {}
    rows = VirtNetwork.objects.filter(source=source).select_related(
        "vrf", "vswitch", "vswitch__vrf"
    )
    for n in rows:
        vrf = n.vrf if n.vrf_id else (
            n.vswitch.vrf if n.vswitch_id and n.vswitch.vrf_id else None
        )
        if vrf is not None:
            out[n.ext_key] = vrf
    return out


def _attach_ips(source, guest, entries, *, prefixes=None, warnings=None,
                net_vrfs=None) -> tuple[int, int]:
    """Attach discovered IPs to a VM's interfaces (matched by MAC).

    ``entries`` is a hypervisor-agnostic ``[{"mac": .., "ips": [str, ..]}]``.
    An IP is only recorded when a containing Prefix already exists - sync never
    invents address space - and only ever adopts an unassigned IPAM row.

    Which VRF's prefixes count is decided most-specific-first: the NIC's own
    ``VMInterface.vrf``, then the network/switch it attaches to (``net_vrfs``),
    then the source's policy. Every one of those is operator-set - sync only
    ever *reads* them.

    ``prefixes`` is the tenant's prefix list, hoisted by the caller so it isn't
    rebuilt per guest. Returns ``(attached, skipped)``; unplaceable addresses
    are counted and explained in ``warnings`` rather than silently dropped.
    """
    from api.models import IPAddress, VMInterface

    if guest.vm is None or not entries:
        return 0, 0
    if prefixes is None:
        prefixes = vrf_placement.load_prefixes(source.tenant)
    if warnings is None:
        warnings = []
    source_placement = vrf_placement.Placement.from_policy(source)

    by_mac = {
        _norm_mac(i.mac_address): i
        for i in VMInterface.objects.filter(vm=guest.vm)
        if i.mac_address
    }
    # The allow-list guard (issue #61): a containerised guest reports dozens
    # of bridge/overlay addresses nobody wants in IPAM. Out-of-list addresses
    # are dropped SILENTLY - the whole point is no unmatched-prefix warnings.
    allowed = []
    for cidr in source.sync_allowed_networks or []:
        try:
            allowed.append(ipaddress.ip_network(str(cidr), strict=False))
        except ValueError:
            logger.warning("%s: bad allowed network %r ignored",
                           source.name, cidr)
    n = 0
    skipped = 0
    first_v4 = None
    for entry in entries:
        mac = (entry.get("mac") or "").lower()
        iface = by_mac.get(_norm_mac(mac)) if mac else None
        if iface is not None and iface.sync_ignore_ips:
            # Operator said this NIC's guest IPs are noise (Docker bridge).
            continue
        # Most specific statement wins. Each layer is a hard scope: naming a
        # VRF that turns out to hold nothing skips the address rather than
        # quietly filing it in Global.
        placement = source_placement
        net_vrf = (net_vrfs or {}).get(entry.get("net_key"))
        if net_vrf is not None:
            placement = vrf_placement.Placement(preferred=net_vrf)
        if iface is not None and iface.vrf_id:
            placement = vrf_placement.Placement(preferred=iface.vrf)
        for raw in entry.get("ips") or []:
            try:
                addr = ipaddress.ip_address(raw)
            except ValueError:
                continue
            if addr.is_loopback or addr.is_link_local:
                continue
            if allowed and not any(addr in net for net in allowed):
                continue
            row, note = vrf_placement.existing_row(
                source.tenant, str(addr), placement
            )
            if note:
                warnings.append(f"{guest.vm.name}: {note}")
            if row is None:
                placed = vrf_placement.place(
                    source.tenant, str(addr), placement, prefixes=prefixes
                )
                if not placed.ok:
                    # Never invent address space - but say so, rather than
                    # letting the address disappear without a trace.
                    skipped += 1
                    label = f"{guest.vm.name}/{iface.name}" if iface else guest.vm.name
                    warnings.append(f"{label}: {placed.detail}")
                    continue
                try:
                    row = IPAddress.objects.create(
                        tenant=source.tenant, ip_address=str(addr),
                        prefix=placed.prefix,
                        description=f"Synced from «{source.name}»",
                    )
                except IntegrityError:
                    # Same address already recorded in this VRF by a concurrent
                    # pass - nothing to do, and nothing worth failing over.
                    skipped += 1
                    continue
            changed = []
            if row.assigned_vm_id is None and row.assigned_interface_id is None:
                row.assigned_vm = guest.vm
                changed.append("assigned_vm")
                if iface is not None and row.assigned_vm_interface_id is None:
                    row.assigned_vm_interface = iface
                    changed.append("assigned_vm_interface")
            if mac and not row.mac_address:
                row.mac_address = mac
                changed.append("mac_address")
            if changed:
                row.save(update_fields=changed)
            n += 1
            if first_v4 is None and addr.version == 4 and addr.is_private:
                first_v4 = row
    if first_v4 is not None and guest.vm.primary_ip_id is None:
        guest.vm.primary_ip = first_v4
        guest.vm.save(update_fields=["primary_ip"])
    return n, skipped


# ─── VMware vCenter (vSphere Automation REST) ────────────────────────────────

_MOREF_RE = re.compile(r"(\d+)")

def _vc_full_name(identity) -> str:
    """VMware Tools' own OS label, when it reports one.

    ``identity`` is the ``GET /api/vcenter/vm/{vm}/guest/identity`` body. The
    VM detail (``/api/vcenter/vm/{vm}``) carries no OS name at all - reading
    it from there is why this was always empty and every platform came from
    the guest_OS enum. ``full_name`` is sometimes a plain string and
    sometimes a localisable message object, so both shapes are handled.
    """
    if not isinstance(identity, dict):
        return ""
    fn = identity.get("full_name")
    if isinstance(fn, dict):
        fn = fn.get("default_message")
    return fn.strip() if isinstance(fn, str) else ""


_VC_POWER = {"POWERED_ON": "running", "POWERED_OFF": "stopped",
             "SUSPENDED": "suspended"}


def _moref_id(moref: str):
    """``vm-1023`` → ``1023``. vCenter MoRefs are stable per VM lifetime, so the
    integer is a safe key for VirtGuest.vmid (a PositiveIntegerField)."""
    m = _MOREF_RE.search(moref or "")
    return int(m.group(1)) if m else None


def _vcenter_resource(summary: dict, info: dict, vmid: int, node: str,
                      cluster: str = "", datacenter: str = "",
                      folders=None, *, identity=None,
                      folders_known: bool = False) -> dict:
    """Normalise a vCenter VM into the shared resource shape ``_run_pass`` wants.

    ``identity`` is the ``/guest/identity`` body - VMware Tools' view of the
    guest, and the only place its OS name lives. ``folders_known`` says the
    folder walk read every folder, so a VM with no folder really has none.
    """
    folders = list(folders or [])
    # The VM folder → VirtualMachineGroup, named by its whole path so two
    # "Linux" folders under different parents stay two groups.
    group = " / ".join(folders)[:200]
    mem_mib = (info.get("memory") or {}).get("size_MiB") \
        or summary.get("memory_size_MiB") or 0
    cpu = (info.get("cpu") or {}).get("count") or summary.get("cpu_count") or 0
    disk_bytes = sum(
        int((d or {}).get("capacity") or 0)
        for d in (info.get("disks") or {}).values()
    )
    power = summary.get("power_state") or info.get("power_state") or ""
    return {
        "vmid": vmid,
        "kind": "vmware",
        "type": "vmware",
        "name": summary.get("name") or info.get("name") or f"vm-{vmid}",
        "node": node,
        # "" when the guest is on a standalone host - _run_pass falls back to
        # the pass-level cluster name.
        "cluster": cluster,
        # Guest OS, for the optional Platform mapping: Tools' own name when
        # it reports one, else the configured guest_OS enum.
        "os_kind": info.get("guest_OS") or "",
        "os_name": _vc_full_name(identity),
        # Placement inputs; empty for Proxmox, which has neither concept.
        "datacenter": datacenter,
        "folders": folders,
        "group": group,
        "group_kind": "folder" if (group or folders_known) else "",
        "status": _VC_POWER.get(power, power.lower()),
        "maxcpu": cpu,
        "maxmem": int(mem_mib) * 1024 * 1024,
        "maxdisk": disk_bytes,
    }


def sync_vcenter(source) -> dict:
    from .virt_client import VCenterClient

    client = VCenterClient(source).login()
    try:
        vms = client.get("vcenter/vm") or []
        clusters = client.get("vcenter/cluster") or []
        hosts = client.get("vcenter/host") or []
        try:
            datacenters = client.get("vcenter/datacenter") or []
        except VirtAPIError:
            datacenters = []
        # Where everything sits, for placement. Folder walking is skipped
        # unless the source actually has folder rules.
        maps = _vcenter_placement_maps(client, source, datacenters, hosts)
        # Port-group type tells a distributed switch from a standard one.
        net_kinds: dict = {}
        net_names: dict = {}
        if source.sync_networks:
            try:
                for net in client.get("vcenter/network") or []:
                    kind = _VC_PORTGROUP_KIND.get(net.get("type") or "")
                    if kind and net.get("name"):
                        net_kinds[net["name"]] = kind
                    # A distributed port group's NIC backing omits the name
                    # and carries only this MoRef - without the map, switch
                    # rows end up called "dvportgroup-1010" (#46).
                    if net.get("network") and net.get("name"):
                        net_names[net["network"]] = net["name"]
            except VirtAPIError:
                pass  # fall back to the connector default

        # Port-group VLANs exist only in the SOAP API - REST states them
        # nowhere, which is why vCenter VMs never got VLAN links (#46). Best
        # effort: without pyvmomi (or with SOAP unreachable) the mapping still
        # works through the direct links, just without VLANs.
        net_vlans: dict = {}
        host_warnings: list[str] = []
        if source.sync_networks:
            from .vsphere_soap import VSphereSoap

            soap_nets = VSphereSoap(source)
            try:
                soap_nets.connect()
                net_vlans = soap_nets.portgroup_vlans()
            except VirtAPIError as exc:
                host_warnings.append(f"Port-group VLANs unavailable: {exc}")
            finally:
                soap_nets.close()

        # Fallback name for guests that belong to no cluster (standalone hosts).
        cluster_name = (
            clusters[0].get("name") if len(clusters) == 1 else ""
        ) or source.name

        # Map each VM to the cluster it runs on. The VM summary doesn't carry
        # it, but `?clusters=` filters by it - the same trick the host mapping
        # below already uses. Without this every guest on a multi-cluster
        # vCenter landed in one cluster named after the source.
        cluster_of: dict = {}
        host_cluster: dict = {}
        for cl in clusters:
            cm, cn = cl.get("cluster"), cl.get("name") or ""
            if not cm:
                continue
            try:
                for v in client.get(f"vcenter/vm?clusters={cm}") or []:
                    cluster_of[v.get("vm")] = cn
            except VirtAPIError:
                pass
            try:
                for h in client.get(f"vcenter/host?clusters={cm}") or []:
                    host_cluster[h.get("host")] = cn
            except VirtAPIError:
                pass

        # Map each VM to its ESXi host so blank-fill can link the host Device.
        host_of: dict = {}
        for h in hosts:
            hm, hn = h.get("host"), h.get("name") or ""
            if not hm:
                continue
            try:
                on_host = client.get(f"vcenter/vm?hosts={hm}") or []
            except VirtAPIError:
                on_host = []
            for v in on_host:
                host_of[v.get("vm")] = hn

        now = timezone.now()
        counts = {"nodes": len(hosts), "vms": 0, "vms_created": 0, "hosts": 0,
                  "interfaces": 0, "ips": 0, "ips_skipped": 0, "disks": 0,
                  "networks": 0, "pending": 0}

        # Hosts first, so the VM pass can link each guest to its ESXi Device.
        if source.sync_hosts:
            from api.models import Site

            rules = list(
                source.placement_rules.select_related("site", "location").all()
            )
            by_name = {
                st.name.lower(): st
                for st in Site.objects.filter(tenant=source.tenant).only(
                    "id", "name"
                )
            }
            # SOAP first, because it is the only source of a host's management
            # address and an ip-scope rule needs that before placement runs.
            # Still one call: the addresses ride along with the hardware
            # retrieval. Skipped entirely when neither feature is asked for.
            wants_ips = any(r.scope == "ip" for r in rules)
            hw_by_name: dict = {}
            # sync_hosts also wants SOAP now: host pNICs + switch uplinks
            # (issue #55) ride the same single retrieval.
            if source.sync_host_hardware or source.sync_hosts or wants_ips:
                from .vsphere_soap import VSphereSoap

                soap = VSphereSoap(source)
                try:
                    soap.connect()
                    hw_by_name = {h["name"]: h for h in soap.hosts()}
                except VirtAPIError as exc:
                    # An ip rule that cannot see addresses would silently place
                    # nothing, so say which capability was lost.
                    host_warnings.append(
                        f"Host hardware unavailable: {exc}" if source.sync_host_hardware
                        else f"Host addresses unavailable, so ip rules cannot match: {exc}"
                    )
                finally:
                    soap.close()

            places = {}
            for h in hosts:
                hn = h.get("name") or ""
                places[hn] = placement.resolve(
                    placement.PlacementPath(
                        datacenter=maps["dc_of_host"].get(h.get("host"), ""),
                        cluster=host_cluster.get(h.get("host")) or "",
                        host=hn,
                        ips=list((hw_by_name.get(hn) or {}).get("ips") or []),
                    ),
                    rules, site_by_name=by_name,
                )

            counts["hosts"] = _sync_hosts(
                source, cluster_name,
                [{"name": h.get("name") or "",
                  "online": h.get("connection_state") == "CONNECTED",
                  "cluster": host_cluster.get(h.get("host")) or "",
                  "hardware": hw_by_name.get(h.get("name") or "")
                  if source.sync_host_hardware else None}
                 for h in hosts],
                placements=places, warnings=host_warnings,
            )
            if hw_by_name:
                nics, uplinks = _sync_vcenter_host_nics(
                    source, cluster_name, hw_by_name,
                    {h.get("name") or "": host_cluster.get(h.get("host")) or ""
                     for h in hosts},
                )
                counts["host_nics"] = nics
                counts["uplinks"] = uplinks

        resources: list = []
        details: dict = {}
        no_tools_name = 0  # powered-on VMs without a Tools OS name
        for v in vms:
            moref = v.get("vm")
            vmid = _moref_id(moref)
            if vmid is None:
                continue
            try:
                info = client.get(f"vcenter/vm/{moref}") or {}
            except VirtAPIError as exc:
                logger.warning("vcenter vm %s fetch failed: %s", moref, exc)
                info = {}
            guest_nets = []
            identity = None
            if v.get("power_state") == "POWERED_ON":
                try:
                    guest_nets = client.get(
                        f"vcenter/vm/{moref}/guest/networking/interfaces"
                    ) or []
                    tools_up = True
                except VirtAPIError:
                    # VMware Tools absent/starting - IPs stay unknown, and
                    # the identity call below would fail the same way.
                    tools_up = False
                if tools_up:
                    try:
                        identity = client.get(
                            f"vcenter/vm/{moref}/guest/identity"
                        )
                    except VirtAPIError:
                        # 503/404 while Tools is not running: no Tools name,
                        # so the platform falls back to the guest_OS enum.
                        identity = None
                if not _vc_full_name(identity):
                    no_tools_name += 1
            resources.append(
                _vcenter_resource(
                    v, info, vmid, host_of.get(moref, ""),
                    cluster_of.get(moref, ""),
                    maps["dc_of_vm"].get(moref, ""),
                    maps["folders_of_vm"].get(moref) or [],
                    identity=identity,
                    folders_known=maps["folders_read"],
                )
            )
            nics = info.get("nics") or {}
            details[vmid] = {"ifaces": nics, "ips": guest_nets,
                             "disks": info.get("disks"), "nets": nics,
                             "meta": {"notes": info.get("notes")}}
        if no_tools_name:
            # Not a warning: a VM without Tools is normal. Logged so a
            # platform read off the enum can be traced back to why.
            logger.info(
                "vcenter: %d powered-on VM(s) reported no VMware Tools OS "
                "name; their platform falls back to the guest OS setting",
                no_tools_name,
            )
        counts["vms_no_tools_identity"] = no_tools_name

        return _run_pass(source, cluster_name, resources, details, now, counts,
                         _sync_vcenter_interfaces,
                         partial(_sync_vcenter_ips, net_names=net_names),
                         extra_warnings=host_warnings,
                         sync_disks_fn=_sync_vcenter_disks,
                         sync_nets_fn=partial(_sync_networks_vcenter,
                                              net_kinds=net_kinds,
                                              net_names=net_names,
                                              net_vlans=net_vlans),
                         sync_meta_fn=_sync_meta_vcenter, label="vcenter")
    finally:
        client.close()


def _sync_vcenter_disks(guest, disks) -> int:
    """vCenter VM disk devices → VirtualDisk rows."""
    from api.models import VirtualDisk

    if guest.vm is None or not disks:
        return 0
    seen, n = set(), 0
    for key, d in disks.items():
        d = d or {}
        key = str(key)
        cap = int(d.get("capacity") or 0)
        size_gb = int(cap / 1024**3) or (1 if cap > 0 else None)
        backing = d.get("backing") or {}
        storage = ""
        m = re.match(r"\[([^\]]+)\]", backing.get("vmdk_file") or "")
        if m:
            storage = m.group(1)
        seen.add(key)
        n += 1
        _upsert_disk(guest.vm, key, name=d.get("label") or key, size_gb=size_gb,
                     storage=storage, controller=(d.get("type") or "").lower())
    if not _intended(guest.vm):
        VirtualDisk.objects.filter(
            vm=guest.vm, created_disk=True
        ).exclude(key__in=seen).delete()
    return n


# vCenter reports what a port-group is attached to, so the switch kind is a
# fact rather than a guess. Anything else (opaque/NSX backings) stays unset.
_VC_PORTGROUP_KIND = {
    "STANDARD_PORTGROUP": "standard",
    "DISTRIBUTED_PORTGROUP": "distributed",
}


def _sync_networks_vcenter(source, cluster, guest, nics, now,
                           net_kinds=None, net_names=None,
                           net_vlans=None) -> int:
    """vCenter NIC backings → VirtualSwitch + VirtNetwork. VLAN tags live on the
    port-group (not the VM NIC), so a VLAN is only linked when the backing
    exposes one; otherwise the network is recorded without a VLAN."""
    if guest.vm is None or not nics:
        return 0
    n = 0
    for key, nic in nics.items():
        nic = nic or {}
        backing = nic.get("backing") or {}
        # Distributed port groups state only the MoRef here; resolve it to the
        # port group's real name so the switch isn't called "dvportgroup-NNN".
        network = (
            backing.get("network_name")
            or (net_names or {}).get(backing.get("network"))
            or backing.get("network")
            or ""
        )
        if not network:
            continue
        # The backing never actually carries vlan_id (kept as a first look for
        # forward compatibility); the real source is the SOAP port-group read.
        tag = backing.get("vlan_id")
        if tag is None:
            tag = (net_vlans or {}).get(network)
        iface_name = nic.get("label") or f"nic-{key}"
        n += _link_network(
            source, cluster, guest, iface_name, network,
            int(tag) if isinstance(tag, int) else None, network, now,
            kind=(net_kinds or {}).get(network),
            mac=nic.get("mac_address") or "",
        )
    return n


def _sync_vcenter_interfaces(guest, nics, warnings=None) -> tuple[int, list]:
    """vCenter NICs → VMInterface. Returns (count, names the hypervisor has)."""
    from api.models import VMInterface

    if guest.vm is None or not nics:
        return 0, []
    n = 0
    seen: list = []
    rows = _vm_iface_rows(guest.vm)
    claimed: set = set()
    for key, nic in (nics or {}).items():
        nic = nic or {}
        name = nic.get("label") or f"nic-{key}"
        mac = (nic.get("mac_address") or "").lower()
        # vCenter's VM NIC payload carries no MTU and no speed, so those keys
        # stay absent rather than being reported as empty - a field the
        # hypervisor never states must never read as disagreement. The VLAN
        # arrives separately, through the port group in _link_network.
        iface, ok = _match_vm_iface(guest, rows, claimed, name, mac, warnings)
        if not ok:
            continue
        if iface is not None:
            claimed.add(iface.pk)
            _follow_name(guest, iface, name, rows)
        seen.append({"name": iface.name if iface else name, "mac_address": mac})
        if iface is None:
            iface = VMInterface.objects.create(
                vm=guest.vm, name=name, mac_address=mac, created_interface=True
            )
            rows.append(iface)
            claimed.add(iface.pk)
            logger.info("created interface %s/%s (%s)", guest.vm.name, name,
                        mac or "no mac")
        elif mac and not iface.mac_address:
            iface.mac_address = mac
            iface.save(update_fields=["mac_address"])
        n += 1
    return n, seen


def _sync_vcenter_ips(source, guest, guest_nets, *, nets=None, prefixes=None,
                      warnings=None, net_vrfs=None,
                      net_names=None) -> tuple[int, int]:
    """vCenter guest-tools IPs → the shared attach path (matched by MAC).

    ``nets`` is the NIC map the interface/network passes already fetched, so
    the port-group each NIC sits on comes free - matching the ``ext_key``
    ``_link_network`` builds.
    """
    net_key_by_mac = {}
    for nic in (nets or {}).values():
        nic = nic or {}
        mac = (nic.get("mac_address") or "").lower()
        backing = nic.get("backing") or {}
        network = (
            backing.get("network_name")
            or (net_names or {}).get(backing.get("network"))
            or backing.get("network")
            or ""
        )
        if not mac or not network:
            continue
        tag = backing.get("vlan_id")
        net_key_by_mac[mac] = (
            f"{network}:{tag}" if isinstance(tag, int) else network
        )
    entries = [
        {
            "mac": gn.get("mac_address") or "",
            "ips": [a.get("ip_address") or ""
                    for a in ((gn.get("ip") or {}).get("ip_addresses") or [])],
            "net_key": net_key_by_mac.get(
                (gn.get("mac_address") or "").lower()
            ),
        }
        for gn in (guest_nets or [])
    ]
    return _attach_ips(source, guest, entries, prefixes=prefixes,
                       warnings=warnings, net_vrfs=net_vrfs)


# ─── VMware Cloud Director ───────────────────────────────────────────────────

_VCD_POWER = {"POWERED_ON": "running", "POWERED_OFF": "stopped",
              "SUSPENDED": "suspended", "MIXED": "running"}


def _vcloud_ext_id(record: dict) -> str:
    """Identity for one Cloud Director VM.

    The href's last path segment - ``vm-<uuid>`` - is the handle, because a
    real appliance sends ``id: null`` on the query record (confirmed against a
    45-VM sample) and because the urn survives both a rename and a move
    between vApps. ``id`` is only a fallback for an appliance that omits the
    href instead.
    """
    from urllib.parse import urlsplit

    tail = urlsplit(str(record.get("href") or "")).path.rstrip("/").rsplit("/", 1)[-1]
    if tail.startswith("vm-"):
        return tail[:128]
    raw = record.get("id")
    return str(raw).strip()[:128] if isinstance(raw, str) and raw.strip() else ""


def _vcloud_resource(record: dict) -> dict:
    """Normalise a Cloud Director ``vm`` query record into the shared shape."""
    from .vcloud_client import _int

    ext_id = _vcloud_ext_id(record)
    vapp = (record.get("containerName") or "").strip()
    # The Org VDC is the closest thing Cloud Director has to a cluster. An
    # appliance that does not name one leaves guests with nowhere to land
    # (VirtualMachine.cluster is not nullable), so fall back to the vApp and
    # finally to the source itself, which _run_pass supplies.
    vdc = (record.get("vdcName") or "").strip()
    org = (record.get("orgName") or "").strip()
    return {
        "ext_id": ext_id,
        "kind": "vmware",
        "type": "vmware",
        "name": (record.get("name") or "").strip() or f"vm-{ext_id}",
        "node": "",
        "cluster": vdc or vapp,
        # Org → ClusterGroup, vApp → VirtualMachineGroup.
        "cluster_group": org,
        "group": vapp,
        "group_kind": "vapp",
        # Placement inputs. A Cloud Director estate has no hosts to match on,
        # so a rule targets the org, the VDC or the vApp.
        "datacenter": org,
        "folders": [vapp] if vapp else [],
        # The query record's guestOs is already a human label, not an enum.
        "os_kind": "",
        "os_name": (record.get("guestOs") or "").strip(),
        "status": _VCD_POWER.get(
            (record.get("status") or "").upper(),
            (record.get("status") or "").lower(),
        ),
        "maxcpu": _int(record.get("numberOfCpus")),
        "maxmem": _int(record.get("memoryMB")) * 1024 * 1024,
        "maxdisk": _int(record.get("totalStorageAllocatedMb")) * 1024 * 1024,
    }


def _vcloud_nics(detail: dict) -> list:
    """The VM's NICs, out of its ``NetworkConnectionSectionType`` section.

    Cloud Director returns the whole VM representation as a list of typed
    sections; this is the only one that carries addressing.
    """
    from .vcloud_client import _int, _truthy

    section = next(
        (s for s in _dict_rows((detail or {}).get("section"))
         if s.get("_type") == "NetworkConnectionSectionType"),
        {},
    )
    out = []
    for index, raw in enumerate(_dict_rows(section.get("networkConnection"))):
        conn = {k: v if v is None else str(v) for k, v in raw.items()}
        idx = _int(conn.get("networkConnectionIndex"), index)
        out.append({
            "index": idx,
            "name": f"nic{idx}",
            "network": (conn.get("network") or "").strip(),
            "ip": (conn.get("ipAddress") or "").strip(),
            "external_ip": (conn.get("externalIpAddress") or "").strip(),
            "mac": (conn.get("macAddress") or "").strip().lower(),
            "connected": _truthy(conn.get("isConnected")),
        })
    return out


def _sync_vcloud_interfaces(guest, nics, warnings=None) -> tuple[int, list]:
    """Cloud Director NICs → VMInterface. Returns (count, what it reported)."""
    from api.models import VMInterface

    if guest.vm is None or not nics:
        return 0, []
    n = 0
    seen: list = []
    rows = _vm_iface_rows(guest.vm)
    claimed: set = set()
    for nic in nics:
        name = nic.get("name") or f"nic{nic.get('index', 0)}"
        mac = (nic.get("mac") or "").lower()
        # No MTU and no speed in the payload, so those keys stay absent - a
        # field the hypervisor never states must never read as disagreement.
        iface, ok = _match_vm_iface(guest, rows, claimed, name, mac, warnings)
        if not ok:
            continue
        if iface is not None:
            claimed.add(iface.pk)
            _follow_name(guest, iface, name, rows)
        seen.append({"name": iface.name if iface else name, "mac_address": mac})
        if iface is None:
            iface = VMInterface.objects.create(
                vm=guest.vm, name=name, mac_address=mac, created_interface=True
            )
            rows.append(iface)
            claimed.add(iface.pk)
            logger.info("created interface %s/%s (%s)", guest.vm.name, name,
                        mac or "no mac")
        elif mac and not iface.mac_address:
            iface.mac_address = mac
            iface.save(update_fields=["mac_address"])
        n += 1
    return n, seen


def _sync_vcloud_ips(source, guest, nics, *, nets=None, prefixes=None,
                     warnings=None, net_vrfs=None) -> tuple[int, int]:
    """Cloud Director's per-NIC address → the shared attach path."""
    entries = [
        {"mac": nic.get("mac") or "",
         "ips": [nic["ip"]] if nic.get("ip") else [],
         "net_key": nic.get("network") or None}
        for nic in (nics or [])
    ]
    return _attach_ips(source, guest, entries, prefixes=prefixes,
                       warnings=warnings, net_vrfs=net_vrfs)


def _sync_networks_vcloud(source, cluster, guest, nics, now) -> int:
    """Org VDC networks → VirtualSwitch + VirtNetwork, one per named network.

    Cloud Director states no VLAN on a NIC - the tag lives on the backing
    network pool, which an org-scoped account cannot read - so the network is
    linked by name and the VLAN stays the operator's to set.
    """
    n = 0
    for nic in (nics or []):
        network = (nic.get("network") or "").strip()
        if not network:
            continue
        n += _link_network(
            source, cluster, guest, nic.get("name") or "", network, None,
            network, now, kind="standard", mac=nic.get("mac") or "",
        )
    return n


def _sync_meta_vcloud(guest, meta) -> None:
    _apply_notes(guest.vm, (meta or {}).get("notes"))


def _vcloud_ip_row(source, addr: str, *, prefixes, warnings):
    """Find or create the IPAM row for an address the sync did not get from a
    guest - today, a NAT rule's outside address.

    Same rule as everywhere else: an address is only recorded when a prefix
    already contains it. Sync never invents address space.
    """
    from api.models import IPAddress

    try:
        parsed = ipaddress.ip_address(addr)
    except ValueError:
        return None
    placement = vrf_placement.Placement.from_policy(source)
    row, note = vrf_placement.existing_row(source.tenant, str(parsed), placement)
    if note and warnings is not None:
        warnings.append(note)
    if row is not None:
        return row
    placed = vrf_placement.place(
        source.tenant, str(parsed), placement, prefixes=prefixes
    )
    if not placed.ok:
        if warnings is not None:
            warnings.append(f"{parsed}: {placed.detail}")
        return None
    try:
        return IPAddress.objects.create(
            tenant=source.tenant, ip_address=str(parsed), prefix=placed.prefix,
            description=f"Synced from «{source.name}»",
        )
    except IntegrityError:
        return None


def _sync_vcloud_nat(source, resources, details, now, warnings) -> int:
    """External addresses → :class:`api.NATRule`, one per translated NIC.

    Opt-in (``sync_nat``): a NAT rule is operator-facing policy, so an estate
    that documents its edge by hand does not want the sync inventing rows.
    ``device`` stays blank - the translation happens on the Org VDC edge
    gateway, which an org-scoped account cannot see and which Danbyte would
    otherwise have to invent a Device for.
    """
    from api.models import NATRule

    from .models import VirtNatLink

    prefixes = vrf_placement.load_prefixes(source.tenant)
    # The same allow-list the address sync honours. An operator who excluded
    # a guest's network does not want it back as the inside of a NAT rule.
    allowed = []
    for cidr in source.sync_allowed_networks or []:
        try:
            allowed.append(ipaddress.ip_network(str(cidr), strict=False))
        except ValueError:
            continue
    made = 0
    for r in resources:
        for nic in (details.get(r["ext_id"]) or {}).get("ifaces") or []:
            outside, inside = nic.get("external_ip"), nic.get("ip")
            if not outside or not inside:
                continue
            if allowed:
                try:
                    addr = ipaddress.ip_address(inside)
                except ValueError:
                    continue
                if not any(addr in net for net in allowed):
                    continue
            ext_key = f"{r['ext_id']}:{nic.get('index', 0)}"
            external = _vcloud_ip_row(
                source, outside, prefixes=prefixes, warnings=warnings
            )
            # The inside address has already been through _attach_ips, which
            # reported it if it could not be placed - do not say it twice.
            internal = _vcloud_ip_row(
                source, inside, prefixes=prefixes, warnings=None
            )
            if external is None or internal is None:
                continue
            link = VirtNatLink.objects.filter(
                source=source, ext_key=ext_key
            ).first()
            name = f"{r['name']} ({nic.get('name') or 'nic'})"[:128]
            if link is None:
                rule = NATRule.objects.create(
                    tenant=source.tenant, name=name, kind="static",
                    protocol="any", external_ip=external, internal_ip=internal,
                    description=f"Synced from «{source.name}»",
                )
                VirtNatLink.objects.create(
                    source=source, ext_key=ext_key, rule=rule,
                    created_rule=True, last_seen_at=now,
                )
                made += 1
                logger.info("created NAT rule %r (%s → %s)", name,
                            external.ip_address, internal.ip_address)
                continue
            rule = link.rule
            changed = []
            # Only a rule the sync minted follows the hypervisor; one an
            # operator edited into place is theirs.
            if link.created_rule:
                for field, value in (("external_ip", external),
                                     ("internal_ip", internal)):
                    if getattr(rule, f"{field}_id") != value.id:
                        setattr(rule, field, value)
                        changed.append(field)
                if changed:
                    rule.save(update_fields=changed)
            link.last_seen_at = now
            link.save(update_fields=["last_seen_at"])
    # Translations the hypervisor stopped reporting. Only rows the sync
    # created are deleted; an adopted rule just loses its link. Deleting the
    # rule cascades the link, so the two cases are handled separately rather
    # than deleting the queryset out from under itself.
    stale = list(
        VirtNatLink.objects.filter(source=source)
        .exclude(last_seen_at=now)
        .select_related("rule")
    )
    for link in stale:
        if link.created_rule and link.rule_id:
            link.rule.delete()
        else:
            link.delete()
    if stale:
        logger.info("pruned %d stale NAT link(s)", len(stale))
    return made


_VCD_UUID = re.compile(
    r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})$"
)

#: After this many vApp reads in a row fail with none succeeding, stop trying
#: the batched path for the rest of the pass - an account that cannot read a
#: vApp should not pay a failed request per vApp before every per-VM fetch.
_VCD_VAPP_GIVE_UP = 3


def _vcloud_container_href(record: dict) -> str:
    """The vApp (or vApp template) that holds a ``vm`` query record, as an
    ``/api/...`` path ``get_href`` accepts - or "" when the record does not say.

    The query record's ``container`` is documented as the containing vApp's
    id; appliances send the href, but a bare urn is accepted too. Only a
    well-formed uuid is ever turned into a path.
    """
    from urllib.parse import urlsplit

    raw = str(record.get("container") or "").strip()
    if not raw:
        return ""
    path = urlsplit(raw).path
    if path.startswith("/api/"):
        return raw
    m = _VCD_UUID.search(raw)
    if not m:
        return ""
    lowered = raw.lower()
    if "vapptemplate" in lowered:
        return f"/api/vAppTemplate/vappTemplate-{m.group(1)}"
    return f"/api/vApp/vapp-{m.group(1)}"


def _vcloud_fetch_details(client, wanted: list) -> tuple[dict, dict]:
    """NICs and description for every VM in ``wanted`` (``[(ext_id, record)]``).

    Cloud Director's query service has no record type for a VM's network
    cards - ``vm`` carries only the primary NIC's network and address, and
    API 36.0-38.1 define no NIC query - so a VM's NICs come from a VM
    representation. A **vApp** representation embeds every child VM in full
    (``children.vm[]``, each with its ``NetworkConnectionSection``), so the
    batched path reads each vApp once instead of each VM once. A VM whose
    record names no container, whose vApp cannot be read, or which its vApp
    does not list falls back to its own detail fetch.

    Returns ``({ext_id: {"nics", "description"}}, stats)``.
    """
    out: dict = {}
    by_vapp: dict = {}
    loose: list = []
    for ext_id, rec in wanted:
        href = _vcloud_container_href(rec)
        if href:
            by_vapp.setdefault(href, []).append((ext_id, rec))
        else:
            loose.append((ext_id, rec))

    stats = {"vapps": 0, "batched": 0, "per_vm": 0, "vapp_failures": 0}
    failed_in_a_row = 0
    for href, members in by_vapp.items():
        if stats["vapps"] == 0 and failed_in_a_row >= _VCD_VAPP_GIVE_UP:
            loose.extend(members)
            continue
        try:
            vapp = client.get_href(href)
        except VirtAPIError as exc:
            logger.info("cloud director vApp %s unreadable, falling back to "
                        "per-VM reads: %s", href, exc)
            stats["vapp_failures"] += 1
            failed_in_a_row += 1
            loose.extend(members)
            continue
        failed_in_a_row = 0
        stats["vapps"] += 1
        children = (vapp or {}).get("children")
        listed = {}
        # A single child can arrive unwrapped; _dict_rows takes both.
        for child in _dict_rows(children.get("vm") if isinstance(children, dict) else None):
            cid = _vcloud_ext_id(child)
            if cid:
                listed[cid] = child
        for ext_id, rec in members:
            child = listed.get(ext_id)
            if child is None:
                loose.append((ext_id, rec))
                continue
            out[ext_id] = {
                "nics": _vcloud_nics(child),
                "description": child.get("description")
                if child.get("description") is not None
                else rec.get("description"),
            }
            stats["batched"] += 1

    for ext_id, rec in loose:
        try:
            detail = client.get_href(rec.get("href") or "")
        except VirtAPIError as exc:
            # One unreadable VM must not cost the whole pass.
            logger.warning("cloud director vm %r fetch failed: %s",
                           rec.get("name"), exc)
            detail = {}
        out[ext_id] = {
            "nics": _vcloud_nics(detail),
            "description": (detail or {}).get("description")
            if (detail or {}).get("description") is not None
            else rec.get("description"),
        }
        stats["per_vm"] += 1
    return out, stats


def sync_vcloud(source) -> dict:
    from .vcloud_client import VCloudClient, _truthy, format_version

    now = timezone.now()
    counts = {"nodes": 0, "vms": 0, "vms_created": 0, "hosts": 0,
              "interfaces": 0, "ips": 0, "ips_skipped": 0, "disks": 0,
              "networks": 0, "vm_groups": 0, "nat_rules": 0, "pending": 0}
    client = VCloudClient(source).login()
    try:
        spoken = format_version(client.version)
        if source.api_version_used != spoken:
            source.api_version_used = spoken
            source.save(update_fields=["api_version_used"])
        warnings = [client.version_note] if client.version_note else []

        records = client.query("vm")
        resources: list = []
        wanted: list = []
        seen_ids: set = set()
        templates = 0
        for rec in records:
            if _truthy(rec.get("isVAppTemplate")) and not source.sync_templates:
                templates += 1
                continue
            r = _vcloud_resource(rec)
            if not r["ext_id"]:
                logger.warning("skipping a Cloud Director VM with no usable id")
                continue
            if r["ext_id"] in seen_ids:
                # Two records for one urn cannot both be real. Taking the
                # second would overwrite the first's detail silently, which
                # is worse than importing one machine and saying so.
                logger.warning(
                    "Cloud Director reported %r twice under the same id",
                    r["name"],
                )
                continue
            seen_ids.add(r["ext_id"])
            resources.append(r)
            wanted.append((r["ext_id"], rec))
        if templates:
            logger.info("skipped %d vApp template(s)", templates)

        fetched, stats = _vcloud_fetch_details(client, wanted)
        path = (
            "per-VM" if not stats["batched"]
            else "per-vApp" if not stats["per_vm"] else "per-vApp + per-VM"
        )
        logger.info(
            "Cloud Director NICs: %s path - %d VM(s) from %d vApp read(s), "
            "%d per-VM read(s), %d unreadable vApp(s)",
            path, stats["batched"], stats["vapps"], stats["per_vm"],
            stats["vapp_failures"],
        )
        counts["nic_reads"] = stats["vapps"] + stats["per_vm"]
        details: dict = {}
        for r in resources:
            got = fetched.get(r["ext_id"]) or {}
            nics = got.get("nics") or []
            details[r["ext_id"]] = {
                "ifaces": nics, "ips": nics, "nets": nics, "disks": None,
                "meta": {"notes": got.get("description")},
            }

        result = _run_pass(
            source, source.name, resources, details, now, counts,
            _sync_vcloud_interfaces, _sync_vcloud_ips,
            sync_nets_fn=_sync_networks_vcloud,
            sync_meta_fn=_sync_meta_vcloud,
            extra_warnings=warnings,
            label="vcloud",
        )
        if source.sync_nat:
            nat_warnings: list = []
            result["nat_rules"] = _sync_vcloud_nat(
                source, resources, details, now, nat_warnings
            )
            if nat_warnings:
                # _run_pass has already written its own skipped list, so add
                # to it rather than replacing it.
                source.record_skipped(
                    list(source.last_sync_skipped or []) + nat_warnings
                )
                source.save(update_fields=["last_sync_skipped"])
        return result
    finally:
        client.close()


def record_virt_failure(source, exc: Exception) -> None:
    source.last_sync_at = timezone.now()
    source.last_sync_status = "failed"
    source.last_sync_error = str(exc)[:2000]
    source.save(update_fields=["last_sync_at", "last_sync_status",
                               "last_sync_error"])


# ─── Review inbox: accept / ignore a pending change ───────────────────────────


def apply_change(change) -> None:
    """Apply one pending :class:`VirtChange` to the inventory, then clear it.

    Interface/IP enrichment for a newly-created VM lands on the next sync pass
    (it needs the guest's live config), so accepting a ``new_guest`` creates
    the VM shell and links it - the specs and NICs fill in on the next detect.
    """
    from api.models import VirtualMachine

    guest = change.guest
    if change.kind == "removed_guest":
        # An intended VM is never deleted by sync, even through a removal
        # queued before it was marked intended.
        if guest.vm_id and guest.created_vm and not _intended(guest.vm):
            guest.vm.delete()
        guest.delete()  # cascades the change row
        return

    if change.kind == "new_guest":
        detail = change.detail or {}
        cluster = _cluster_for(guest.source, detail.get("cluster") or guest.source.name)
        specs = {k: detail.get(k) for k in ("vcpus", "memory_mb", "disk_gb")}
        vm = VirtualMachine.objects.create(
            tenant=guest.source.tenant,
            name=detail.get("name") or f"vm-{guest.key()}",
            cluster=cluster,
            **{k: v for k, v in specs.items() if v is not None},
        )
        guest.vm = vm
        guest.created_vm = True
        guest.save(update_fields=["vm", "created_vm"])
        _blank_fill(vm, {}, guest.source, guest)  # node → device
    elif change.kind == "spec_change":
        vm = guest.vm
        if vm is not None:
            fields = []
            for field, pair in (change.detail or {}).items():
                wanted = pair.get("hypervisor")
                # The name may have been taken since the change was queued;
                # applying it would fail the whole accept on a constraint.
                if field == "name" and (
                    not wanted or _name_taken(guest.source, wanted, vm)
                ):
                    logger.warning(
                        "not renaming %r to %r: the name is taken",
                        vm.name, wanted,
                    )
                    continue
                if field == "vmid" and wanted is not None and VirtualMachine.objects.filter(
                    cluster_id=vm.cluster_id, vmid=wanted
                ).exclude(pk=vm.pk).exists():
                    logger.warning("not setting VMID %s on %r: it is taken", wanted, vm.name)
                    continue
                setattr(vm, field, wanted)
                fields.append(field)
            if fields:
                vm.save(update_fields=fields)
    elif change.kind == "iface_change":
        _accept_iface_change(guest, change.detail or {})
    elif change.kind == "iface_extra":
        _accept_iface_extra(guest, change.detail or {})
    change.delete()


def _accept_iface_extra(guest, detail: dict) -> None:
    """Take the hypervisor's word that these interfaces are gone.

    Only operator-created rows reach this change kind - ones the sync itself
    created are removed without asking - so accepting deletes records a human
    entered. Named rows only: an interface added since the change was queued
    isn't in ``names`` and survives.
    """
    from api.models import VMInterface

    names = (detail or {}).get("names") or []
    if guest.vm is None or not names:
        return
    VMInterface.objects.filter(vm=guest.vm, name__in=names).delete()


def _accept_iface_change(guest, detail: dict) -> None:
    """Take the hypervisor's values for the interfaces in this change.

    VLAN is reported as a plain tag number, and turning one into a VLAN row is
    ``_link_network``'s job (it owns the site/group scoping and the
    created_vlan bookkeeping). Accepting here re-points the interface at a VLAN
    the tenant already has with that vid, and leaves it alone otherwise rather
    than minting a half-specified one.
    """
    from api.models import VMInterface
    from api.vlan_scope import resolve_vid

    if guest.vm is None:
        return
    by_name = {i.name: i for i in VMInterface.objects.filter(vm=guest.vm)}
    for name, diff in (detail.get("interfaces") or {}).items():
        iface = by_name.get(name)
        if iface is None:
            continue
        fields = []
        for field, pair in (diff or {}).items():
            value = pair.get("hypervisor")
            if field == "vlan_vid":
                # Same site scoping as the vswitch path (#159): a bare VID off
                # a hypervisor is not enough to name a VLAN any more.
                vlan, _why = resolve_vid(
                    guest.source.tenant, value,
                    site=guest.vm.site, cluster=guest.vm.cluster,
                )
                if vlan is None:
                    continue
                iface.vlan = vlan
                fields.append("vlan")
            else:
                setattr(iface, field, value)
                fields.append(field)
        if fields:
            iface.save(update_fields=fields)


def ignore_change(change) -> None:
    """Dismiss a change: kept so detection won't re-raise it, hidden from the
    default inbox until it's accepted or the guest disappears."""
    change.ignored = True
    change.save(update_fields=["ignored"])
