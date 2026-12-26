---
icon: lucide/lock
---

# VPN tunnels

A tunnel connects two or more of your devices or VMs: IPsec, GRE, IP-in-IP or WireGuard. Find them under **VPN → Tunnels**. Layer 2 services such as
VXLAN are [L2VPNs](l2vpn.md).

## Add a tunnel {#add-a-tunnel}

1. For IPsec, first add an [IPSec profile](#add-an-ipsec-profile).
2. Open **VPN → Tunnels** and press **Add tunnel**.
3. Type a **Name** and pick the **Encapsulation**. For IPsec, pick the profile.
4. Save.
5. On the **Terminations** tab, press **Add termination** for each end. Pick the role and the interface of the device or VM.

You need *add* on tunnels. A name can be used once.

| Field | Worth knowing |
|---|---|
| **Status** | *Planned*, *Active* or *Disabled* |
| **Capacity** | How fast the path is, such as `500M` or `1G`. A number alone is kbps. Danbyte doesn't work it out. The [site map](../reference/api/site-map.md#link-speed) shows it {: #capacity } |
| **Group** | Keeps tunnels together, for example for one customer. Add groups under **VPN → Tunnel groups** |

A group or profile with tunnels can't be deleted.

### The ends {#terminate-a-tunnel}

| Field | Worth knowing |
|---|---|
| **Role** | *Peer* talks to all other ends. *Hub* talks to all spokes and hubs. *Spoke* talks only to hubs |
| **Outside IP** | The address the tunnel runs over. The addresses inside the tunnel are on its interface, as usual |

The interface shows a mark with a link to the tunnel wherever it is listed.

## See it as a map {#tunnel-map}

The **Map** tab draws the ends and the tunnel between them. Hubs are at the top and spokes below. Click a card to open the device. **Export** saves it as
PNG, SVG, PDF or draw.io.

## WireGuard {#wireguard}

A WireGuard tunnel has more fields on each end:

| Field | Meaning |
|---|---|
| **Listen port** | The UDP port of this end |
| **Endpoint port** | The port that others connect to, if NAT makes it another one |
| **Public key** | 44 characters. Can be used on one end only |
| **Private key reference** | Where the private key is: a file on the router (`/etc/wireguard/private.key`), or `<keychain:NAME>` for a [keychain](routing/policies.md#keychains) |
| **Allowed IPs** | The networks **behind this end**. The other ends send traffic for them here |
| **Keepalive** | Seconds. Empty or 0 is off |

!!! warning
    Don't paste the private key into Danbyte. It is refused. The router makes its own key, and your tool writes back only the public one.

## Add an IPSec profile {#add-an-ipsec-profile}

A profile has the encryption settings of one or more tunnels. A change of the profile counts for all of them. They are on its **Tunnels** tab.

1. Open **VPN → IPSec profiles** and press **Add IPSec profile**.
2. Type a **Name** and pick the **IKE version**.
3. Pick **Encryption**, **Authentication**, **DH group** and **PFS group**.
4. Open **IPsec** if phase 2 uses other settings. *Same as IKE* takes the ones above.
5. Type the **Pre-shared key** if there is one.
6. Save.

### DH groups {#the-groups}

| Groups | |
|---|---|
| 14–21, 26–34 | |
| 35, 36, 37 (ML-KEM) | *Post-quantum*. IKEv2 only |
| 1, 2, 5, 22–25 | *Weak*. They can be saved, because the profile must show what the devices use |

A number that doesn't exist is refused.

### Keys {#the-pre-shared-key}

- Keys are in the [secret store](../reference/app-settings.md#security-secrets). Without one, a key can't be saved. The other fields can.
- On a profile that has a key, leave the field empty to keep it.
- The eye shows the key. You need *reveal* on IPSec profiles, and must [confirm it's you](../access/prove-its-you.md). It is written to the change log.
- Keys are never exported or imported. Deleting the profile deletes them.

### Protection against quantum computers {#post-quantum-settings}

Someone can record your traffic today and read it later, when a computer can break the key exchange. IKEv2 has two additions against this. Open
**Post-quantum** in the profile.

| Setting | What it is |
|---|---|
| **Additional key exchange** | One or more ML-KEM exchanges after the DH group (RFC 9370). At most three |
| **PPK** | A second shared key (RFC 8784). Set the **PPK ID** and the **Key**. Use a random one of at least 256 bits. Danbyte doesn't check it |

*Required* means that there is no tunnel without it. *Optional* means that the ends may connect without it. Turning **PPK** off deletes its key.

### Is a tunnel quantum-safe? {#the-key-exchange-label}

The **Key exchange** column of the tunnels says so:

| | The profile has |
|---|---|
| **Quantum-safe** | ML-KEM or a PPK that is required, or an ML-KEM group as DH group |
| **May fall back** | ML-KEM or a PPK that is optional |
| **Classical** | Neither. Also when only the PFS group is ML-KEM |
| **Unknown** | No profile, or settings that don't fit together. Always for WireGuard |

Tick **Not quantum-safe** in the filters to find the others.

It shows what you wrote down, not what the devices do. It is only about the key exchange, and not about how the ends sign in or how the traffic is
encrypted.

Use the API: [VPN API](../reference/api/vpn.md). How it works inside: [VPN: how it works](../architecture/vpn.md).
