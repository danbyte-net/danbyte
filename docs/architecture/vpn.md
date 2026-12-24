---
icon: lucide/lock
---

# VPN: how it works

How the [IPSec profile](../features/vpn.md#add-an-ipsec-profile) judges a key exchange, and how WireGuard ends are kept. For developers of Danbyte.

## Key exchange

`api/key_exchange.py` has the groups of the IANA registry for IKEv2 and works out the label of a profile each time it is shown. Nothing is stored, so the label can't be out of date.

- *Weak* follows RFC 8247, which says not to use 1, 2, 5, 22, 23 and 24. Group 25 is a shorter curve than any it recommends.
- A number outside the registry is refused only when it is new or changed. An old profile that has one can still be saved.
- The protocol allows seven additional exchanges, each once. With three methods, three is the most.
- **A PFS group of ML-KEM alone is *Classical*.** The first keys come from the IKE exchange, before the PFS group is used.
- **A PPK protects the keys of the traffic only.** Who breaks the DH group can still read the first IKE messages, with the identities of the ends (RFC 8784, section 6).
- `ipsec_*` is empty when it is the same as IKE. Profiles from before 0.22 are all empty and mean what they always did.

Sources: [IANA IKEv2 parameters](https://www.iana.org/assignments/ikev2-parameters/ikev2-parameters.xhtml), [RFC 8247](https://www.rfc-editor.org/rfc/rfc8247) section 2.4, [RFC 9370](https://www.rfc-editor.org/rfc/rfc9370), [RFC 8784](https://www.rfc-editor.org/rfc/rfc8784), [FIPS 203](https://csrc.nist.gov/pubs/fips/203/final) and [draft-ietf-ipsecme-ikev2-mlkem](https://datatracker.ietf.org/doc/draft-ietf-ipsecme-ikev2-mlkem/), for which IANA has assigned 35 to 37. Read on 2026-12-22.

## WireGuard

**Allowed IPs** means *behind this end*, as in WireGuard itself. Every other end prints the list in its `peer` block for this one. A hub with many spokes then needs no data for each pair.

The private key never passes through Danbyte. A value that decodes to 32 bytes in **Private key reference** is refused, because it is then the key itself (`api/wireguard.py`).

## Keys

A profile holds only a reference (`SecretBackedPSK`). The key is in the secret store, and there is no way to keep it in the database without one.

Tests: `tests_ipsec_psk`, `tests_ipsec_post_quantum` and `tests_wireguard` in `api/`.
