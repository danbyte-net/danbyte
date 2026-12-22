"""IPsec key exchange: the named groups, what a profile may combine, and the
label a tunnel wears for it (#583).

This file is the one list. Adding a method is one line in ``METHODS``; the
form, the API, the checks and the label all read it from here.

Sources, read 2026-12-22:

* Numbers and names: the IANA registry "Transform Type 4 - Key Exchange Method
  Transform IDs" (iana.org/assignments/ikev2-parameters).
* Weak: RFC 8247 section 2.4 says MUST NOT or SHOULD NOT for 1, 2, 5, 22, 23
  and 24. Group 25 is a 192-bit curve, weaker than the group 14 it requires.
* ML-KEM as 35-37: draft-ietf-ipsecme-ikev2-mlkem-09; the algorithm: FIPS 203.
* Additional key exchanges, up to seven, none twice, IKEv2 only: RFC 9370.
* Post-quantum pre-shared key (PPK), required or optional, IKEv2 only: RFC 8784.
"""
from __future__ import annotations

from dataclasses import dataclass

WEAK, FINE, POST_QUANTUM = "weak", "fine", "quantum_safe"


@dataclass(frozen=True)
class Method:
    number: int
    name: str
    judgement: str = FINE
    #: How ``additional_key_exchanges`` names it; "" when it can't go there.
    key: str = ""

    @property
    def label(self) -> str:
        return f"{self.number} - {self.name}"


METHODS: tuple[Method, ...] = (
    Method(1, "MODP 768", WEAK),
    Method(2, "MODP 1024", WEAK),
    Method(5, "MODP 1536", WEAK),
    Method(14, "MODP 2048"),
    Method(15, "MODP 3072"),
    Method(16, "MODP 4096"),
    Method(17, "MODP 6144"),
    Method(18, "MODP 8192"),
    Method(19, "NIST P-256"),
    Method(20, "NIST P-384"),
    Method(21, "NIST P-521"),
    Method(22, "MODP 1024, 160-bit subgroup", WEAK),
    Method(23, "MODP 2048, 224-bit subgroup", WEAK),
    Method(24, "MODP 2048, 256-bit subgroup", WEAK),
    Method(25, "NIST P-192", WEAK),
    Method(26, "NIST P-224"),
    Method(27, "Brainpool P224r1"),
    Method(28, "Brainpool P256r1"),
    Method(29, "Brainpool P384r1"),
    Method(30, "Brainpool P512r1"),
    Method(31, "Curve25519"),
    Method(32, "Curve448"),
    Method(33, "GOST 2012 256-bit"),
    Method(34, "GOST 2012 512-bit"),
    Method(35, "ML-KEM-512", POST_QUANTUM, "ml-kem-512"),
    Method(36, "ML-KEM-768", POST_QUANTUM, "ml-kem-768"),
    Method(37, "ML-KEM-1024", POST_QUANTUM, "ml-kem-1024"),
)

BY_NUMBER = {m.number: m for m in METHODS}
BY_KEY = {m.key: m for m in METHODS if m.key}
#: ADDKE1 to ADDKE7, transform types 6-12 (RFC 9370).
MAX_ADDITIONAL = 7

REQUIRED = "required"


def group_label(number) -> str:
    """``20`` → ``"20 - NIST P-384"``; a number not on the list stays bare."""
    if number is None:
        return ""
    method = BY_NUMBER.get(number)
    return method.label if method else str(number)


def group_judgement(number) -> str:
    """``weak``, ``fine``, ``quantum_safe``, or "" for a number not on the list."""
    method = BY_NUMBER.get(number)
    return method.judgement if method else ""


def _is_ml_kem(number) -> bool:
    return group_judgement(number) == POST_QUANTUM


# ─── What a profile may combine ──────────────────────────────────────────────

_NEEDS_IKEV2 = "needs IKEv2. Set the IKE version to IKEv2 or leave this out."


def normalise(profile, before=None) -> None:
    """Drop what only means something with a setting that was switched off:
    the policy when the last additional exchange is removed, the key ID when
    the PPK is turned off. One sent on its own is left for :func:`problems`
    to refuse rather than dropped without a word."""
    if before is None:
        return
    if not profile.additional_key_exchanges and profile.kem_policy == before.kem_policy:
        profile.kem_policy = ""
    if not profile.ppk_policy and profile.ppk_id == before.ppk_id:
        profile.ppk_id = ""


def problems(profile, before=None) -> dict[str, str]:
    """Field → what is wrong with ``profile``; empty when it fits. ``before``
    is the stored profile on an edit: a group number, or a group and IKE
    version pair, it already had keeps saving, whatever it is."""
    errors: dict[str, str] = {}
    ikev1 = profile.ike_version == 1
    version_changed = before is None or before.ike_version != profile.ike_version

    for field in ("dh_group", "pfs_group"):
        number = getattr(profile, field)
        if number is None:
            continue
        changed = before is None or getattr(before, field) != number
        if changed and number not in BY_NUMBER:
            errors[field] = (
                f"{number} isn't a known key exchange group. "
                "Use a number from the list, such as 14, 19 or 20."
            )
        elif ikev1 and _is_ml_kem(number) and (changed or version_changed):
            errors[field] = f"{BY_NUMBER[number].name} {_NEEDS_IKEV2}"

    error = _additional_problem(profile.additional_key_exchanges)
    if error is None and profile.additional_key_exchanges and ikev1:
        error = f"An additional key exchange {_NEEDS_IKEV2}"
    if error:
        errors["additional_key_exchanges"] = error
    elif profile.additional_key_exchanges and not profile.kem_policy:
        errors["kem_policy"] = "Say whether the additional key exchange is required or optional."
    elif profile.kem_policy and not profile.additional_key_exchanges:
        errors["kem_policy"] = "Add an additional key exchange first, or leave this empty."

    if profile.ppk_policy and ikev1:
        errors["ppk_policy"] = f"A post-quantum pre-shared key {_NEEDS_IKEV2}"
    if profile.ppk_id and not profile.ppk_policy:
        errors["ppk_id"] = "Set the post-quantum pre-shared key to required or optional first."
    return errors


def _additional_problem(value) -> str | None:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        return 'Must be a list, such as ["ml-kem-768"].'
    unknown = [v for v in value if v not in BY_KEY]
    if unknown:
        return (
            f"Unknown key exchange: {', '.join(v[:40] for v in unknown[:3])}. "
            f"Use {', '.join(BY_KEY)}."
        )
    if len(value) > MAX_ADDITIONAL:
        return f"At most {MAX_ADDITIONAL} additional key exchanges."
    if len(set(value)) != len(value):
        return "Each key exchange can be used only once."
    return None


# ─── The label ───────────────────────────────────────────────────────────────

SAFE, FALLBACK, CLASSICAL, UNKNOWN = "quantum_safe", "may_fall_back", "classical", "unknown"
LABELS = {
    SAFE: "Quantum-safe",
    FALLBACK: "May fall back",
    CLASSICAL: "Classical",
    UNKNOWN: "Unknown",
}
#: The filter value for "everything that isn't quantum-safe".
NOT_SAFE = "not_quantum_safe"


def _assessment(value: str, reason: str) -> dict:
    return {"value": value, "label": LABELS[value], "reason": reason}


def assess_profile(profile) -> dict:
    """``{value, label, reason}`` for the key exchange a profile documents.

    Worked out on every read, never stored. It says what the profile sets,
    not what a device negotiated, and nothing about how the ends sign in.
    One required quantum-safe input is enough: the keys of every later SA
    derive from it (RFC 9370 section 1.2, RFC 8784 section 6). The PFS group
    alone is not: the first Child SA takes its keys from the IKE exchange
    (RFC 9370 section 2.2.5.1).
    """
    if profile is None:
        return _assessment(UNKNOWN, "No IPsec profile is set.")
    has_kem = bool(profile.additional_key_exchanges)
    unknown_group = profile.dh_group not in BY_NUMBER
    if profile.ike_version == 1:
        if has_kem or profile.ppk_policy or _is_ml_kem(profile.dh_group):
            return _assessment(
                UNKNOWN, "The profile says IKEv1, which can't use its post-quantum settings.")
    else:
        if _is_ml_kem(profile.dh_group) or (has_kem and profile.kem_policy == REQUIRED):
            return _assessment(SAFE, "The profile requires ML-KEM in the key exchange.")
        if profile.ppk_policy == REQUIRED:
            return _assessment(SAFE, "The profile requires a post-quantum pre-shared key.")
        if has_kem:
            return _assessment(
                FALLBACK,
                "ML-KEM is optional in the profile, so the ends may connect without it.")
        if profile.ppk_policy:
            return _assessment(
                FALLBACK,
                "The post-quantum pre-shared key is optional in the profile, "
                "so the ends may connect without it.")
        if not unknown_group and _is_ml_kem(profile.pfs_group):
            return _assessment(
                CLASSICAL,
                "Only the PFS group uses ML-KEM. The first keys still come from Diffie-Hellman.")
    if unknown_group:
        return _assessment(UNKNOWN, "The profile's DH group isn't a known group.")
    return _assessment(CLASSICAL, "The profile uses Diffie-Hellman only.")


def assess_tunnel(tunnel) -> dict:
    """The label of a tunnel: its profile's. WireGuard has a key exchange of
    its own that an IPsec profile says nothing about."""
    if tunnel.encapsulation == "wireguard":
        return _assessment(UNKNOWN, "WireGuard tunnels aren't assessed.")
    return assess_profile(tunnel.ipsec_profile)


def filter_tunnels(qs, wanted: set[str], profiles):
    """``qs`` narrowed to the tunnels wearing one of the ``wanted`` labels.
    ``profiles`` are the tenant's; each is judged by the function the page
    shows, so the filter and the label can't disagree."""
    from django.db.models import Q

    if NOT_SAFE in wanted:
        wanted = wanted | {FALLBACK, CLASSICAL, UNKNOWN}
    ids = [p.pk for p in profiles if assess_profile(p)["value"] in wanted]
    match = Q(ipsec_profile__in=ids) & ~Q(encapsulation="wireguard")
    if UNKNOWN in wanted:
        match |= Q(ipsec_profile__isnull=True) | Q(encapsulation="wireguard")
    return qs.filter(match)
