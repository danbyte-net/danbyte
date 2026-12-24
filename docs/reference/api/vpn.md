---
icon: lucide/lock
---

# VPN API

The endpoints behind [VPN tunnels](../../features/vpn.md) and [L2VPN](../../features/l2vpn.md). Every field with its type is in the
[OpenAPI reference](../api.md) on your own Danbyte.

| Call | What it does |
|---|---|
| `/api/tunnels/` | Filters `group`, `ipsec_profile` and `quantum_safety` |
| `/api/tunnel-terminations/` | The ends |
| `/api/ipsec-profiles/` | The profiles |
| `GET /api/ipsec-profiles/key-exchanges/` | The DH groups, with what is weak or post-quantum |
| `POST /api/ipsec-profiles/<id>/reveal-psk/`, `reveal-ppk/` | Reads a key. Needs *reveal* |
| `/api/l2vpns/` | L2VPNs, see also the [routing API](routing.md) |

- `capacity_kbps` is in kbps, `null` when unknown.
- `quantum_safety` has `value`, `label` and `reason`. The filter takes `quantum_safe`, `may_fall_back`, `classical`, `unknown` with commas, or
  `not_quantum_safe`.
- `ipsec_encryption` and `ipsec_authentication` are `""`, and `ipsec_lifetime` is `null`, for the same as IKE.
- `outside_ip` is `null` when you can't view the address.
- An interface has `tunnel_terminations`, which can only be read.

## Post-quantum

| Field | Value |
|---|---|
| `additional_key_exchanges` | A list in order, such as `["ml-kem-768"]`. In CSV `ml-kem-768, ml-kem-1024` |
| `kem_policy` | `required` or `optional`. Must be sent with the list |
| `ppk_policy` | `required`, `optional`, or `""` for off |
| `ppk_id` | Text |
| `ppk` | Can only be written. A value saves it, `null` deletes it, empty keeps it |
| `ppk_set` | Can only be read |

## WireGuard

A termination has `listen_port`, `endpoint_port`, `public_key`, `private_key_ref`, `allowed_ips` and `persistent_keepalive`. They are refused on other
tunnels. Read alone, it also has `peers`: the other ends with `endpoint` (`host:port`), `public_key` and `allowed_ips`.

A CSV import takes `allowed_ips` as a JSON list, or as `0.0.0.0/0, ::/0`. Templates have the same in the
[`tunnels` block](../template-variables.md#tunnels).
