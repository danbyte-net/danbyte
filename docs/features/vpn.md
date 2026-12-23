---
icon: lucide/lock
---

# VPN tunnels

VPN tunnels are where you record the **encrypted links between sites or peers** -
the tunnel itself, the groups that organize tunnels, and reusable crypto
profiles you can share across many tunnels.

You build it in three layers: **tunnel groups** (how you organize tunnels),
**IPSec profiles** (reusable crypto settings), and the **tunnels** themselves.

## Add a tunnel group

A group bundles related tunnels together - for example by region, customer, or
purpose.

1. Open **VPN → Tunnel groups** in the sidebar and click **Add group**.
2. Give it a **name** and a **slug** (a short URL-friendly identifier).
3. Optionally add a **description**.
4. Save.

## Add an IPSec profile

An IPSec profile captures a set of crypto settings once so you can reuse it on
every tunnel that shares that policy - no retyping the same parameters.

1. Open **VPN → IPSec profiles** and click **Add IPSec profile**.
2. Give it a **name**.
3. Fill in the crypto parameters:

| Field | What it records |
|---|---|
| **IKE version** | 1 or 2. |
| **Encryption** | the encryption algorithm. |
| **Authentication** | the authentication/hashing algorithm. |
| **DH group** | the group for the IKE key exchange, picked by number and name: `20 - NIST P-384`. See [the groups](#the-groups). |
| **PFS group** | the Perfect Forward Secrecy group of the IPsec (phase 2) rekeys, or *Off*. |
| **SA lifetime** | how long a security association stays valid. |
| **Pre-shared key** | the IKE pre-shared key - stored in the secret store, never in this record (see below). |

4. Open **IPsec** if the devices use other settings for IPsec (phase 2) than
   for IKE (phase 1).
5. Open **Post-quantum** if the tunnel uses an
   [additional key exchange or a PPK](#post-quantum-settings).
6. Save.

### Separate IPsec settings

Encryption, authentication and SA lifetime apply to IKE and to IPsec alike
unless the **IPsec** section says otherwise. Each field there is on its own:
empty, shown as *Same as IKE*, takes the value above it. A profile from
before 0.22 has them all empty, so it means what it always meant.

In the API they are `ipsec_encryption`, `ipsec_authentication` (`""` = same as
IKE) and `ipsec_lifetime` (`null` = same as IKE).

### The groups

The form lists the groups in the IANA registry of IKEv2 key exchange methods:

| Numbers | Groups | Listed as |
|---|---|---|
| 14 - 18 | MODP 2048 to 8192 | |
| 19 - 21 | NIST P-256, P-384, P-521 | |
| 26 - 30 | NIST P-224, Brainpool P224r1 to P512r1 | |
| 31, 32 | Curve25519, Curve448 | |
| 33, 34 | GOST 2012 256-bit and 512-bit | |
| 35, 36, 37 | ML-KEM-512, ML-KEM-768, ML-KEM-1024 | Post-quantum, IKEv2 only |
| 1, 2, 5, 22, 23, 24, 25 | MODP 768, 1024 and 1536, the MODP groups with a subgroup, NIST P-192 | Weak |

*Weak* follows RFC 8247, which says not to use 1, 2, 5, 22, 23 and 24; group
25 is a shorter curve than any it recommends. A weak group still saves: the
profile records what the devices run.

A number that isn't in the registry, such as 999, is refused. A profile that
already had one keeps it and keeps saving; only a new or changed value is
checked. `GET /api/ipsec-profiles/key-exchanges/` returns the list.

### Post-quantum settings

Traffic recorded today can be read later by someone who can break the
Diffie-Hellman exchange its keys came from. Two additions to IKEv2 guard
against that. Both need IKEv2; a profile set to IKEv1 refuses them.

**Additional key exchange** (RFC 9370) runs one or more ML-KEM exchanges after
the DH group, in the order you list them.

- Pick **ML-KEM-512**, **ML-KEM-768** or **ML-KEM-1024**, and **Add another**
  for a second one. The protocol allows seven and none twice, so with three
  methods to choose from three is the most you can list.
- **Use** says what happens when an end can't do it. *Required*: no tunnel.
  *Optional*: the ends may connect without it.

**PPK**, the post-quantum pre-shared key (RFC 8784), is a second shared key
mixed into the tunnel's keys.

- Choose *Required* or *Optional*, then set the **PPK ID** both ends know it by
  and the **Key**. RFC 8784 advises at least 256 random bits; a password or a
  name is not enough. Danbyte doesn't check the strength.
- The key is kept, revealed and removed exactly as
  [the pre-shared key](#the-pre-shared-key), in its own place in the store.
- Turning the PPK off removes the stored key and its ID.

A PPK doesn't replace the key or certificate the ends sign in with.

| API field | Value |
|---|---|
| `additional_key_exchanges` | list in order, such as `["ml-kem-768"]` |
| `kem_policy` | `required` or `optional`; must be sent with the list, there is no default |
| `ppk_policy` | `required`, `optional` or `""` for off |
| `ppk_id` | text |
| `ppk` | write-only: a value stores it, `null` clears it, blank keeps it |
| `ppk_set` | read-only |

`POST /api/ipsec-profiles/<id>/reveal-ppk/` returns the key under the
**reveal** permission to a person who just
[proved it's them](../access/prove-its-you.md), with an entry in the change log.

In a CSV import `additional_key_exchanges` may be written as
`ml-kem-768, ml-kem-1024`. A file without the new columns imports as before.
Keys are never exported or imported.

### The key exchange label

Every tunnel and every profile shows one label for its key exchange, worked
out from the profile each time it is shown:

| Label | The profile says |
|---|---|
| **Quantum-safe** | an ML-KEM exchange or a PPK is **required**, or the DH group itself is ML-KEM (35 - 37). |
| **May fall back** | ML-KEM or a PPK is there but **optional**, so the ends may connect without it. |
| **Classical** | Diffie-Hellman only. |
| **Unknown** | nothing usable: no profile, a group number that isn't in the registry, or post-quantum settings on IKEv1. WireGuard tunnels are always *Unknown*; they aren't assessed. |

On **VPN → Tunnels** the label is the **Key exchange** column and filter. Tick
**Not quantum-safe** for every tunnel with one of the other three labels. In
the API it is `quantum_safety` (`value`, `label`, `reason`) on
`/api/tunnels/` and `/api/ipsec-profiles/`, and the filter is
`/api/tunnels/?quantum_safety=not_quantum_safe`; one or more of
`quantum_safe`, `may_fall_back`, `classical` and `unknown`, separated by
commas, work too.

What the label doesn't say:

- **It is what is documented, not measured.** Danbyte reads the profile, not
  the devices.
- **It is about the key exchange only.** How the ends sign in is a row of its
  own on the tunnel's page, **Sign-in**: *Pre-shared key* when the profile
  stores one, else *Not recorded*. The encryption algorithm isn't judged
  either.
- **A PFS group of ML-KEM alone is Classical.** The tunnel's first keys come
  from the IKE exchange, before the PFS group is used.
- **A PPK doesn't hide the setup.** It protects the keys of the traffic, but
  someone who breaks the DH group can still read the first IKE messages,
  including the identities of the ends (RFC 8784, section 6).

Sources, read on 2026-12-22:
[IANA IKEv2 parameters](https://www.iana.org/assignments/ikev2-parameters/ikev2-parameters.xhtml),
[RFC 8247](https://www.rfc-editor.org/rfc/rfc8247) section 2.4,
[RFC 9370](https://www.rfc-editor.org/rfc/rfc9370),
[RFC 8784](https://www.rfc-editor.org/rfc/rfc8784),
[FIPS 203](https://csrc.nist.gov/pubs/fips/203/final) and
[draft-ietf-ipsecme-ikev2-mlkem-09](https://datatracker.ietf.org/doc/draft-ietf-ipsecme-ikev2-mlkem/).
The last one is approved but not yet an RFC; IANA has already assigned 35 - 37.

### The pre-shared key

A pre-shared key is a credential, so Danbyte treats it exactly as it treats
an SSID's passphrase (see [Wireless](wireless.md#the-pre-shared-key)): the
profile holds only a **reference**, and the key itself is written to the
deployment's [secret store](../architecture/tenant-settings.md).

- Type the key into **Pre-shared key** on the profile form. On an existing
  profile the box is always empty: leaving it blank keeps the stored key, and
  typing a new one rotates it.
- The profile page shows `••••••••` when a key is set, with an **eye** button
  to reveal it. Revealing is a separate request, needs the **reveal**
  permission on IPSec profiles and [proving it's you](../access/prove-its-you.md),
  and is written to the change log.
- Deleting the profile, or clearing the field, removes the key from the store.
- Without a secret store, saving a key is **refused** with a message pointing
  at [**Settings → Security → Secret store**](../reference/app-settings.md#security-secrets); the rest of the profile still
  saves. Danbyte never keeps a key in the database in the clear.

!!! note "Nothing is pre-filled"
    Danbyte ships no sample groups, profiles, or tunnels - you create exactly the
    ones your network uses.

## Add a tunnel

1. Open **VPN → Tunnels** and click **Add tunnel**.
2. Give it a **name** (must be unique).
3. Pick the **encapsulation** - IPSec (tunnel or transport), GRE, IP-in-IP, or
   WireGuard.
4. Set a **status** and, optionally, a **tunnel ID**.
5. Optionally put it in a **group**. For IPSec encapsulations, you can also pick
   an **IPSec profile** - that field only appears when the encapsulation is
   IPSec.
6. Optionally set its **Capacity** - how fast the tunnel's path is.
7. Save.

### Capacity

**Capacity** is typed the way an interface's speed is - `500M`, `1G`,
`2.5G`, with the common speeds offered as you type; a bare number is kbps.
Leave it empty when you don't know. The tunnel's page shows it on its
**Overview** (`500 Mbps`), and the [site map](site-map.md#link-speed-on-the-map)
writes it on the tunnel's line and colors the line by it under **Color by →
Speed**. Every spoke of a hub tunnel shows the hub's figure.

Nothing works the figure out from the tunnel's interfaces or the path under
it: it is only what you set. In the API it is `capacity_kbps` on
`/api/tunnels/`, in kbps, `null` when unknown.

## Terminate a tunnel

A tunnel is inert until its ends are bound. Each **termination** attaches one
end of the tunnel to a **device interface** or a **VM interface** (exactly
one), with:

- a **role** - *peer* (point-to-point), or *hub* / *spoke* for hub-and-spoke
  topologies;
- an optional **outside IP** - the underlay / public address the tunnel rides
  on. The tunnel's *inside* addresses attach to the terminating interface the
  normal way. The API returns `outside_ip` as null to a caller who may not
  view that address (IP view permission, its site scope and row constraints),
  on the tunnel and on `/api/tunnel-terminations/`.

1. Open the tunnel's detail page → **Terminations** tab.
2. **Add termination**, pick the device (or VM) and its interface, set the
   role, and optionally the outside IP.

A point-to-point tunnel has two *peer* terminations; a hub-and-spoke design has
one *hub* and many *spokes*.

### WireGuard

On a tunnel whose encapsulation is **WireGuard**, each termination also
carries what a `wg set` line needs. The fields are refused on any other
encapsulation.

| Field | Meaning |
|---|---|
| **Listen port** | The UDP port this end listens on (1-65535). |
| **Endpoint port** | The port the far end dials to reach *this* end, when NAT or a port forward makes it differ from the listen port. Empty means the listen port. |
| **Public key** | This end's public key: 44 characters of base64 (32 bytes). Unique among the tenant's tunnel ends. |
| **Private key reference** | Where the private key lives, printed verbatim by a template: a `<keychain:NAME>` placeholder naming a [routing keychain](routing.md#keychains) in the tenant, or an absolute path on the box (`/etc/wireguard/private.key`). |
| **Allowed IPs** | The addresses **behind this end**, as CIDRs. |
| **Keepalive** | Persistent keepalive in seconds; empty or 0 is off. |

**Allowed IPs means "behind this end".** That is WireGuard's own meaning:
every *other* end prints this end's list in its `peer` block for this end,
so the list says what the others route to it. A spoke lists its LAN; a hub
lists what sits behind the hub. Hub-and-spoke works without per-pair data.

**The private key never passes through Danbyte.** The router generates its
own key (`wg genkey`), the push tool writes the public key back
(`PATCH /api/tunnel-terminations/<id>/` with `public_key`), and the far ends
re-render. A value pasted into **Private key reference** that decodes as a
32-byte key is refused. A deployment that wants Danbyte to hold the key puts
it in a routing keychain (the secret store, read through the audited
`reveal-psk`) and references it as `<keychain:NAME>`; the push tool replaces
the placeholder as it does for BGP passwords. See
[Secrets in a render](export-templates.md#secrets-in-a-render).

Which ends an end talks to follows its role: a *peer* talks to every other
end, a *hub* to every spoke and other hub, and a *spoke* to the hubs (or to
every other end when the tunnel has no hub). The tunnel's **Terminations**
tab shows the listen port and the public key; a device's **Tunnels** card
shows each far end's outside address and port.

In the API the six fields are `listen_port`, `endpoint_port`, `public_key`,
`private_key_ref`, `allowed_ips` and `persistent_keepalive` on
`/api/tunnel-terminations/`. A termination read on its own (or nested in a
tunnel's detail) also carries a read-only `peers` list - the far ends with
`endpoint` (`host:port`), `public_key` and `allowed_ips` resolved. A CSV
import takes `allowed_ips` as a JSON list or as `0.0.0.0/0, ::/0`.
Templates read the same values from the [`tunnels` block](export-templates.md#tunnels).

## Tunnel map

The tunnel's detail page has a **Map** tab: the tunnel drawn from its
terminations the way the [Topology](topology.md) Diagram draws a map,
Detailed with Elbow lines.

- Each end is a **card**. A device's card is the one the Topology page
  draws: its role's color and its [card lines](topology/diagram.md#card-lines). A
  VM's is a neutral card that says *Virtual machine*. The end's role -
  **Hub**, **Spoke** or **Peer** - is the pill in the card's corner; while
  a device is down, the monitoring pill takes its place if the card lines
  show it.
- Each link is a **dash-dot line** with the terminating interface's name
  and the end's **outside IP** on the line at each end. Hovering a line
  names the tunnel.
- **Hub-and-spoke** tunnels read top to bottom. The hub's tunnel interface
  is one nub: its line runs to a split point and on to every spoke, the
  way a breakout cable is drawn. With two hubs, each reaches every spoke.
- **Point-to-point / peer** tunnels put two peers side by side. Three or
  more sit on a ring, each linked to every other.

Clicking a card opens its device (or VM). A device you may not view shows
its name only. **Legend** keys the roles, the monitoring pill and the
Tunnel line. **Export** saves the map as PNG, SVG, PDF or draw.io, or
prints it, titled after the tunnel, with every line linking back to it
(see [Export](topology/export.md)). The map fills in as you add
terminations on the **Terminations** tab; until then it says *No
terminations yet.*

## Where tunnels show up on interfaces

An interface that terminates a tunnel is flagged everywhere interfaces are
listed:

- **Interface tables** (the interfaces list, a device's Interfaces tab, the
  whole-stack view) show a small tunnel chip next to the interface name,
  linking to the tunnel.
- The **interface detail** page shows the same chip in its header and lists
  each tunnel with the end's role under **Relationships → Tunnels**.

Behind this, the interface API (`/api/interfaces/`) exposes a read-only
`tunnel_terminations` field - `[{id, role, role_display, tunnel: {id, name}}]`,
scoped to the interface's tenant.

### Tunnel status

| Status | Meaning |
|---|---|
| **Planned** | Designed but not yet built. |
| **Active** | Up and carrying traffic. |
| **Disabled** | Configured but turned off. |

!!! warning "Groups and profiles in use can't be deleted"
    If a group or IPSec profile still has tunnels attached, Danbyte blocks the
    delete. Reassign or remove those tunnels first.

## Tunnel group & IPSec profile pages

Click a **tunnel group** or **IPSec profile** name in its list to open its
detail page - the pencil in the header edits it.

- A **tunnel group** page shows its name, slug and description, with a
  **Tunnels** tab listing every tunnel in the group.
- An **IPSec profile** page puts the crypto parameters - IKE version,
  encryption, authentication, DH and PFS groups, SA lifetime, whether a
  pre-shared key is stored, the post-quantum settings and the IPsec ones - on
  its Overview,
  with a **Tunnels** tab listing every tunnel that inherits them. Read that tab
  before changing a profile: the edit lands on all of them at once.

Both tunnel lists are the same table the main Tunnels page draws, minus the
column that repeats the object you are already looking at. They are powered by
`GET /api/tunnels/?group=<id>` and `?ipsec_profile=<id>`.

Each page also carries **Journal** and **Change log** tabs. Groups and profiles
have been audited all along, so the Change log tab shows every recorded change to
the row, including ones made before the page existed.

## L2VPN overlays

Alongside point-to-point tunnels, Danbyte models **L2VPNs** - layer-2 overlay
services such as EVPN, VXLAN, VPWS, and VPLS. An L2VPN records the overlay
itself; **terminations** attach it to the VLANs and interfaces that carry it.

### Add an L2VPN

1. Open **VPN → L2VPNs** and click **Add L2VPN**.
2. Fill in the form:

| Field | What it records |
|---|---|
| **Name** and **slug** | A label and a URL-friendly identifier (slug unique per tenant). |
| **Type** | The overlay technology - VXLAN, VXLAN-EVPN, MPLS-EVPN, PBB-EVPN, VPWS, VPLS, EPL, EVPL, SPB, or TRILL. |
| **Identifier** | The overlay identifier - a VNI or VC-ID (optional). A VNI is unique per tenant across the VXLAN types. |
| **VRF** | EVPN types only. Set it and this VNI is that VRF's **L3VNI** - see [the overlay](routing.md#overlay-evpn-and-vxlan). |
| **Status** | Your own status catalog, same as elsewhere. |
| **Import / export route targets** | BGP route targets, picked from your existing [route targets](ipam-objects.md). |

3. Save.

### Terminate an L2VPN

Like a tunnel, an L2VPN is inert until it's attached to something. Each
termination binds it to **exactly one** endpoint - a **VLAN**, a **device
interface**, or a **VM interface** - from the L2VPN's detail page.

- An endpoint can terminate **at most one L2VPN** - Danbyte blocks a second.
- Point-to-point types (VPWS, EPL, EVPL) typically get two terminations;
  multipoint types (VPLS, the EVPN family) get as many as the overlay spans.
- A VLAN's page lists the L2VPNs terminating on it under **L2VPNs**.

Which leaves carry a VXLAN VNI is a different question - that is the
**VTEPs** tab, fed by each device's [VTEP](routing.md#overlay-evpn-and-vxlan).

### The L2VPN list

Tick rows on **VPN → L2VPNs** - with the `change` or `delete` grant on L2VPNs -
for the bulk bar:

- **Export** downloads the selected L2VPNs as CSV, Excel or JSON.
- **Edit** sets the **Status**, **VRF**, **Description**, tags and custom fields
  on every selected L2VPN. A VRF only lands on an EVPN type, as in the form: a
  selection holding another type is refused, naming it.
- **Delete** shows a preview first - the terminations and VTEP memberships that
  go with the L2VPNs - then deletes them, each with a change-log entry.

## Tags & custom fields

Need to track something extra - a peer IP, a pre-shared-key reference, a contract
ID? Add a **custom field** for tunnels (or L2VPNs) and it appears on every form.
See [Tags & custom fields](tags-and-custom-fields.md).
