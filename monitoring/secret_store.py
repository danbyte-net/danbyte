"""A named key/value secret store for issuance keys (CSR / ACME private keys).

This is distinct from :class:`monitoring.secrets.EncryptedJSONField`, which
encrypts a *model field in place*. Here the app stores private-key material under
an opaque ``ref`` and holds only that reference - the secret bytes live in a
backend an operator chooses:

* ``local`` - an encrypted table (:class:`monitoring.models.StoredSecret`),
  reusing the same Fernet-at-rest machinery as every other credential. Works out
  of the box, airgap-friendly, no external dependency.
* ``vault`` - an external HashiCorp Vault / OpenBao (added by the Vault backend).
* ``azure`` - an external Azure Key Vault (added by the Key Vault backend).
* anything a plugin registers with :func:`register_secret_store`.

It is **opt-in and deployment-tier**: choosing where the org's private keys live
is a deployment-admin decision (like the SSRF allowlist), never a tenant one.
Until a provider is enabled, :func:`secret_store_enabled` is ``False`` and every
key-bearing feature (CSR, ACME) must stay **fail-closed** - call
:func:`require_secret_store`, which raises :class:`SecretStoreDisabled`.
"""
from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol
from urllib.parse import unquote


class SecretStoreError(RuntimeError):
    """A secret store operation failed (backend unreachable, auth, etc.)."""


class SecretStoreDisabled(SecretStoreError):
    """No secret store is enabled - a key-bearing feature refused to proceed."""


class SecretPathError(SecretStoreError):
    """A ref or external path was refused before it reached the backend: it is
    malformed, could escape the tenant's folder, or names a managed secret."""


# ─── path hygiene ────────────────────────────────────────────────────────────
# Every ref and every operator path goes through here before a store builds a
# URL or a name from it. The Vault client (urllib3) collapses ``..`` before
# sending, so a ref like ``../<other tenant>/…`` under tenant B's folder lands
# in tenant A's (#315). Checked at the store boundary rather than only in the
# serializer, so a row whose path was written before the check, or by hand, is
# refused on read instead of resolving somewhere else.

#: Folders Danbyte files its own secrets under (``<prefix><row id>``), per
#: tenant. An external path may never name one of these on the local store,
#: where tenant folders are a database column rather than part of the path.
MANAGED_REF_PREFIXES = (
    "device-credentials/",
    "shared-credentials/",
    "personal-logins/",
    "wireless-lans/",
    "ipsec-profiles/",
    "ipsec-ppks/",
    "routing-keychains/",
    "routing-rpki-caches/",
    "fhrp-groups/",
    "csr/",
    "issuer/",
)


def _decoded(path: str) -> str:
    """``path`` with percent-escapes removed, repeatedly, so a doubly-encoded
    ``..`` is seen for what it is."""
    for _ in range(4):
        out = unquote(path)
        if out == path:
            return out
        path = out
    return path


def clean_secret_path(path: str, *, label: str = "Secret path") -> str:
    """Refuse a ref or path that could change where a store looks.

    Returns ``path`` unchanged when it is clean - relative, slash-separated,
    no ``.``/``..``/empty segments, no backslashes, control characters,
    ``?`` or ``#``, checked after percent-decoding. Raises
    :class:`SecretPathError` with a message a user can act on.
    """
    if not isinstance(path, str) or not path:
        raise SecretPathError(f"{label} is required.")
    decoded = _decoded(path)
    if any(ord(c) < 32 or ord(c) == 127 for c in decoded):
        raise SecretPathError(f"{label} must not contain control characters.")
    if "\\" in decoded:
        raise SecretPathError(f"{label} must use forward slashes.")
    if "?" in decoded or "#" in decoded:
        raise SecretPathError(f"{label} must not contain '?' or '#'.")
    if decoded.startswith("/"):
        raise SecretPathError(f"{label} must be relative, not start with '/'.")
    segments = decoded.split("/")
    if any(not seg.strip() for seg in segments):
        raise SecretPathError(f"{label} must not contain empty segments.")
    if any(seg in (".", "..") for seg in segments):
        raise SecretPathError(f"{label} must not contain '.' or '..' segments.")
    return path


def secret_path_segments(path: str) -> list[str]:
    """The decoded ``/``-split form a store compares against its own layout."""
    return _decoded(path).split("/")


def looks_like_tenant_id(segment: str) -> bool:
    """Tenant folders are UUIDs, so a UUID-shaped segment under the store's
    mount is a tenant's managed namespace - whichever tenant, past or present."""
    try:
        uuid.UUID(segment)
    except (ValueError, AttributeError, TypeError):
        return False
    return True


def validate_external_path(store: SecretStore | None, path: str) -> None:
    """The full check for an operator-chosen external path: generic hygiene,
    then the store's own layout rule when a store is active (a plugin store
    without one gets the generic check only)."""
    clean_secret_path(path)
    check = getattr(store, "validate_external_path", None)
    if check is not None:
        check(path)


class SecretStore(Protocol):
    """A tenant-scoped named secret store. Values are JSON-able dicts (e.g.
    ``{"private_key": "-----BEGIN…"}``)."""

    def put(self, tenant_id, ref: str, value: dict) -> None: ...

    def get(self, tenant_id, ref: str) -> dict | None: ...

    def delete(self, tenant_id, ref: str) -> None: ...

    def get_at_path(self, tenant_id, path: str) -> dict | None:
        """Read an operator-chosen *external* path - a secret authored outside
        Danbyte's ``{tenant}/{ref}`` namespace. ``tenant_id`` scopes the lookup
        for stores that keep secrets in Danbyte's own DB (the local provider);
        external stores (Vault) address the operator's path directly. Used by
        device credentials,
        which store only the reference to a secret an operator manages
        elsewhere. Returns the value dict, or ``None`` if nothing is there.
        Must call :meth:`validate_external_path` first."""
        ...

    def validate_external_path(self, path: str) -> None:
        """Raise :class:`SecretPathError` when ``path`` is malformed or lies
        inside the store's own managed namespace - of **any** tenant, compared
        after normalisation. External paths are read with the deployment's
        one token, so this, not the backend's policy, is what keeps one
        tenant's reference out of another tenant's folder."""
        ...


class LocalFernetSecretStore:
    """The ``local`` provider - secrets in the encrypted ``StoredSecret`` table.

    Reuses ``EncryptedJSONField`` on the row, so the value is Fernet-encrypted at
    rest under the deployment's ``MONITORING_SECRET_KEY`` exactly like every
    other stored credential.
    """

    #: Writes join the caller's database transaction, so a delete can happen
    #: at once and still come back with a rollback (``secret_refs``).
    transactional = True

    def put(self, tenant_id, ref: str, value: dict) -> None:
        from .models import StoredSecret

        clean_secret_path(ref)
        StoredSecret.objects.update_or_create(
            tenant_id=tenant_id, ref=ref, defaults={"value": value or {}}
        )

    def get(self, tenant_id, ref: str) -> dict | None:
        from .models import StoredSecret

        clean_secret_path(ref)
        row = StoredSecret.objects.filter(tenant_id=tenant_id, ref=ref).first()
        return row.value if row is not None else None

    def delete(self, tenant_id, ref: str) -> None:
        from .models import StoredSecret

        clean_secret_path(ref)
        StoredSecret.objects.filter(tenant_id=tenant_id, ref=ref).delete()

    def validate_external_path(self, path: str) -> None:
        clean_secret_path(path)
        if path.startswith(MANAGED_REF_PREFIXES):
            raise SecretPathError(
                f"'{path}' is inside Danbyte's managed namespace; an external "
                "credential cannot reference a secret Danbyte manages."
            )

    def managed_refs(self, tenant_id=None) -> list[tuple[str, str]]:
        """``(tenant id, ref)`` of every secret under a managed folder, for
        the orphan sweep. Never the values."""
        from django.db.models import Q

        from .models import StoredSecret

        under = Q()
        for prefix in MANAGED_REF_PREFIXES:
            under |= Q(ref__startswith=prefix)
        qs = StoredSecret.objects.filter(under)
        if tenant_id is not None:
            qs = qs.filter(tenant_id=tenant_id)
        return [(str(t), r) for t, r in qs.values_list("tenant_id", "ref")]

    def get_at_path(self, tenant_id, path: str) -> dict | None:
        """A ``StoredSecret`` whose ``ref`` equals ``path`` **within this
        tenant** - for the local provider an operator seeds a secret by creating
        a ``StoredSecret`` with that ref. Tenant-scoped so one tenant's path can
        never resolve another tenant's secret, and never a managed ref, so it
        cannot read a credential filed by Danbyte either. ``None`` when nothing
        matches."""
        from .models import StoredSecret

        self.validate_external_path(path)
        row = StoredSecret.objects.filter(tenant_id=tenant_id, ref=path).first()
        return row.value if row is not None else None


# ─── provider registry ──────────────────────────────────────────────────────
# Providers register a kind, a factory (returns a ready store, or ``None`` when
# the deployment hasn't configured it fully - fail closed), and the settings
# fields the Security card renders for it. Plugins add stores the same way from
# ``danbyte_plugin.py``. Field ``type`` is text | password | checkbox; a
# password field is write-only and ``set_flag`` names the boolean that says
# whether one is stored.


@dataclass(frozen=True)
class SecretStoreProvider:
    kind: str
    label: str
    factory: Callable[[], SecretStore | None]
    description: str = ""
    fields: tuple[dict, ...] = field(default_factory=tuple)

    def payload(self) -> dict:
        return {
            "kind": self.kind,
            "label": self.label,
            "description": self.description,
            "fields": [dict(f) for f in self.fields],
        }


_REGISTRY: dict[str, SecretStoreProvider] = {}


def register_secret_store(
    kind: str,
    label: str,
    factory: Callable[[], SecretStore | None],
    *,
    description: str = "",
    fields: tuple[dict, ...] | list[dict] = (),
) -> SecretStoreProvider:
    """Make ``kind`` selectable under Settings → Security → Secret store."""
    kind = (kind or "").strip()
    if not kind:
        raise ValueError("secret store kind must be non-empty")
    prov = SecretStoreProvider(
        kind=kind, label=label, factory=factory, description=description,
        fields=tuple(dict(f) for f in fields),
    )
    _REGISTRY[kind] = prov
    return prov


def secret_store_providers() -> list[SecretStoreProvider]:
    """Registered providers, in registration order (built-ins first)."""
    return list(_REGISTRY.values())


def secret_store_kinds() -> set[str]:
    return set(_REGISTRY)


def _azure_factory() -> SecretStore | None:
    # Imported lazily so the local path stays dependency-free.
    try:
        from .secret_store_azure import AzureKeyVaultSecretStore
    except ImportError:  # pragma: no cover - backend not present
        return None
    return AzureKeyVaultSecretStore.from_deployment()


def _vault_factory() -> SecretStore | None:
    # Imported lazily so the local path stays dependency-free.
    try:
        from .secret_store_vault import VaultSecretStore
    except ImportError:  # pragma: no cover - backend not present
        return None
    return VaultSecretStore.from_deployment()


register_secret_store(
    "local",
    "Local",
    LocalFernetSecretStore,
    description="Encrypted at rest in Danbyte's own database under MONITORING_SECRET_KEY.",
)
register_secret_store(
    "vault",
    "HashiCorp Vault / OpenBao",
    _vault_factory,
    description="An external Vault / OpenBao KV v2 mount; Danbyte holds only a reference.",
    fields=(
        {
            "name": "vault_addr",
            "label": "Vault address",
            "type": "text",
            "placeholder": "https://vault.danbyte.lan:8200",
            # http:// also needs "Allow plain HTTP" below (#569).
            "warn_http": "Plain HTTP: the token and secrets are not encrypted in transit.",
        },
        {
            "name": "vault_mount",
            "label": "KV v2 mount",
            "type": "text",
            "placeholder": "danbyte",
            "default": "danbyte",
        },
        {
            "name": "vault_token",
            "label": "Vault token",
            "type": "password",
            "placeholder": "hvs.…",
            "set_flag": "vault_token_set",
        },
        {
            "name": "vault_allow_http",
            "label": "Allow plain HTTP",
            "type": "checkbox",
            "default": False,
            "hint": "The token and secrets cross the network unencrypted.",
        },
        {
            "name": "vault_verify_tls",
            "label": "Verify TLS certificate",
            "type": "checkbox",
            "default": True,
            "hint": "Turn off only for a Vault with a self-signed cert on a trusted network.",
        },
    ),
)
register_secret_store(
    "azure",
    "Azure Key Vault",
    _azure_factory,
    description="An external Azure Key Vault, reached with an app registration; "
    "Danbyte holds only a reference.",
    fields=(
        {
            "name": "azure_vault_url",
            "label": "Key Vault URL",
            "type": "text",
            "placeholder": "https://kv-danbyte.vault.azure.net",
        },
        {
            "name": "azure_directory_id",
            "label": "Directory (tenant) ID",
            "type": "text",
            "placeholder": "00000000-0000-0000-0000-000000000000",
        },
        {
            "name": "azure_client_id",
            "label": "Application (client) ID",
            "type": "text",
            "placeholder": "00000000-0000-0000-0000-000000000000",
        },
        {
            "name": "azure_client_secret",
            "label": "Client secret",
            "type": "password",
            "set_flag": "azure_client_secret_set",
        },
        {
            "name": "azure_authority",
            "label": "Sign-in endpoint",
            "type": "text",
            "placeholder": "https://login.microsoftonline.com",
            "hint": "Blank is the public cloud. Set it for Azure Government.",
        },
    ),
)


def _provider() -> str:
    from core.models import DeploymentSettings

    return (DeploymentSettings.load().secrets_provider or "").strip()


def secret_store_enabled() -> bool:
    """True when a usable secret store is configured - the gate CSR/ACME check
    before touching a private key. A provider that is selected but unconfigured
    (e.g. ``vault`` with no address/token) counts as disabled: fail closed."""
    return active_secret_store() is not None


def active_secret_store() -> SecretStore | None:
    """The configured store, or ``None`` when disabled, unconfigured, or the
    selected kind is no longer registered (a removed plugin fails closed)."""
    prov = _REGISTRY.get(_provider())
    return prov.factory() if prov is not None else None


def store_for(kind: str) -> SecretStore | None:
    """The store for provider ``kind`` when it is registered and configured,
    whether or not it is the active one; otherwise ``None``."""
    prov = _REGISTRY.get((kind or "").strip())
    return prov.factory() if prov is not None else None


def configured_stores() -> list[tuple[str, SecretStore]]:
    """Every configured store as ``(kind, store)``, the active one first."""
    active = _provider()
    kinds = sorted(_REGISTRY, key=lambda k: k != active)
    out = []
    for kind in kinds:
        store = store_for(kind)
        if store is not None:
            out.append((kind, store))
    return out


def stores_to_discard(provider: str) -> list[tuple[str, SecretStore]]:
    """Where to delete a managed secret stamped ``provider`` from: that store
    when it is configured, and the active one; every configured store when
    nothing was stamped. Deleting never needs the store to be active - a
    removed record's secret should go wherever it is."""
    stamped = (provider or "").strip()
    if not stamped:
        return configured_stores()
    out = []
    for kind in dict.fromkeys((stamped, _provider())):
        store = store_for(kind) if kind else None
        if store is not None:
            out.append((kind, store))
    return out


def provider_label(kind: str) -> str:
    prov = _REGISTRY.get((kind or "").strip())
    return prov.label if prov is not None else (kind or "unknown")


#: As a form says it: "In …".
_KEPT_IN = {"local": "Danbyte's encrypted store", "vault": "Vault", "azure": "Azure Key Vault"}


def kept_in(kind: str) -> str:
    return _KEPT_IN.get(kind) or provider_label(kind)


def where_kept() -> dict:
    """For the forms that take a secret: ``in`` names the store in use, "" when
    none is set up; ``stores`` names all, for a secret written to another."""
    return {"in": kept_in(_provider()) if secret_store_enabled() else "",
            "stores": {kind: kept_in(kind) for kind in sorted(_REGISTRY)}}


# ─── reading from the store a secret was written to (#511) ─────────────────
# Every managed secret is stamped with the provider that took it. Switching
# the active store moves nothing, so a secret is read from its stamped store
# while that is still configured, and the active store is the fallback (a
# secret copied over by hand). Unstamped secrets (written before stamps) are
# looked for in the active store first, then every other configured one.
# With no active store at all everything stays off: Disabled means disabled.


def _stores_to_read(provider: str) -> list[tuple[str, SecretStore]]:
    active_kind = _provider()
    active = store_for(active_kind)
    if active is None:
        require_secret_store()  # raises SecretStoreDisabled
    stamped = (provider or "").strip()
    if not stamped:
        return [(active_kind, active)] + [
            (k, s) for k, s in configured_stores() if k != active_kind
        ]
    if stamped == active_kind:
        return [(active_kind, active)]
    own = store_for(stamped)
    return ([(stamped, own)] if own is not None else []) + [(active_kind, active)]


def _not_found_error(provider: str) -> SecretStoreError | None:
    stamped = (provider or "").strip()
    if stamped and stamped != _provider() and store_for(stamped) is None:
        return SecretStoreError(
            f"This secret is in the {provider_label(stamped)} store, which is no "
            "longer configured. Configure it again under Settings → Security → "
            "Secret store, or move the secrets with manage.py migrate_secret_store."
        )
    return None


def read_managed(provider: str, tenant_id, ref: str) -> dict | None:
    """A managed secret, from the store stamped ``provider`` when that is
    configured, else the active one. ``None`` when no store has it; raises
    :class:`SecretStoreDisabled` with no active store, and a clear
    :class:`SecretStoreError` when its stamped store is no longer configured
    and the active one does not have it either."""
    error: SecretStoreError | None = None
    for _kind, store in _stores_to_read(provider):
        try:
            value = store.get(tenant_id, ref)
        except SecretPathError:
            raise
        except SecretStoreError as exc:
            error = error or exc
            continue
        if value is not None:
            return value
    if error is not None:
        raise error
    missing = _not_found_error(provider)
    if missing is not None:
        raise missing
    return None


def read_external(provider: str, tenant_id, path: str) -> dict | None:
    """An operator-authored secret at ``path``: from the active store first
    (where it has always been read), then the store stamped on the record.
    Each store checks the path against its own managed namespaces before it
    is read; a path every store refuses raises that refusal."""
    candidates = _stores_to_read(provider)
    # Active first: the stamp on an external credential was the picker's
    # choice, not where Danbyte wrote anything.
    candidates.sort(key=lambda ks: ks[0] != _provider())
    if not (provider or "").strip():
        candidates = candidates[:1]
    refused: SecretPathError | None = None
    error: SecretStoreError | None = None
    for _kind, store in candidates:
        try:
            validate_external_path(store, path)
        except SecretPathError as exc:
            refused = refused or exc
            continue
        try:
            value = store.get_at_path(tenant_id, path)
        except SecretPathError as exc:
            refused = refused or exc
            continue
        except SecretStoreError as exc:
            error = error or exc
            continue
        if value is not None:
            return value
    if error is not None:
        raise error
    if refused is not None:
        raise refused
    return None


def write_managed(previous_provider: str, tenant_id, ref: str, value: dict) -> str:
    """Write a managed secret to the active store and return the provider to
    stamp. A copy left in the store the record was stamped with before goes
    (local now, any other store after the commit), so a rewrite after a
    switch does not leave the old value behind."""
    from .secret_refs import discard_copy

    store = require_secret_store()
    kind = _provider()
    store.put(tenant_id, ref, value)
    previous = (previous_provider or "").strip()
    if previous and previous != kind:
        discard_copy(previous, tenant_id, ref)
    return kind


def require_secret_store() -> SecretStore:
    """The active store, or raise :class:`SecretStoreDisabled` (fail closed)."""
    store = active_secret_store()
    if store is None:
        raise SecretStoreDisabled(
            "No secret store is enabled. An administrator must enable one under "
            "Settings → Security → Secret store before certificates can be "
            "requested or issued."
        )
    return store
