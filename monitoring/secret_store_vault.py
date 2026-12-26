"""The ``vault`` secret-store provider - HashiCorp Vault / OpenBao KV v2.

Secrets live under ``{mount}/{tenant_id}/{ref}`` in a KV-v2 mount, so Danbyte
holds only the reference and the key material never touches the database. The
Vault address is **deployment-admin-configured** - the same trust tier as the
SSRF allowlist - and a Vault agent commonly listens on loopback/RFC1918, so this
talks to it directly (TLS-verified, redirects disabled, short timeout) rather
than through the tenant-facing SSRF guard, exactly as the Redfish collector
reaches admin-configured BMCs.
"""
from __future__ import annotations

import logging
from urllib.parse import urlsplit

import requests

from .secret_store import (
    SecretPathError,
    SecretStoreError,
    clean_secret_path,
    looks_like_tenant_id,
    secret_path_segments,
)

logger = logging.getLogger(__name__)


def vault_addr_problem(value: str, *, allow_http: bool) -> str:
    """Why ``value`` may not be the Vault address, or ``""`` when it may.

    https always; http only with the explicit opt-in, because the token and
    every secret value travel to it (#569)."""
    parts = urlsplit((value or "").strip())
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https") or not parts.hostname:
        return "Vault address must be an https:// URL."
    if scheme == "http" and not allow_http:
        return ("Vault address must be https://. Turn on Allow plain HTTP to "
                "use an http:// Vault.")
    return ""


#: JSON or a page from something else than Vault (#584).
NOT_VAULT = "The server's answer isn't from Vault. Check the Vault address."


def _data(r) -> dict:
    """The ``data`` of a Vault answer, ``{}`` when it carries none."""
    try:
        body = r.json()
    except ValueError as exc:
        raise SecretStoreError(NOT_VAULT) from exc
    if not isinstance(body, dict) or not isinstance(body.get("data"), dict | None):
        raise SecretStoreError(NOT_VAULT)
    return body.get("data") or {}


class VaultSecretStore:
    """A :class:`monitoring.secret_store.SecretStore` backed by Vault KV v2."""

    def __init__(self, addr, token, *, mount="danbyte", verify_tls=True, timeout=8):
        self.addr = addr.rstrip("/")
        self.token = token
        self.mount = mount.strip("/")
        self.verify_tls = verify_tls
        self.timeout = timeout

    @classmethod
    def from_deployment(cls):
        """Build from the deployment settings, or ``None`` if unconfigured
        (missing address or token) - the caller then treats it as disabled."""
        from core.models import DeploymentSettings

        dep = DeploymentSettings.load()
        addr = (dep.vault_addr or "").strip()
        token = (dep.secrets or {}).get("vault_token", "")
        if not addr or not token:
            return None
        problem = vault_addr_problem(addr, allow_http=bool(dep.vault_allow_http))
        if problem:
            # Fail closed: never send the token to an address the settings
            # would refuse today (#569).
            logger.warning("Vault store disabled: %s", problem)
            return None
        return cls(
            addr,
            token,
            mount=(dep.vault_mount or "danbyte"),
            verify_tls=bool(dep.vault_verify_tls),
        )

    def _url(self, kind: str, tenant_id, ref: str) -> str:
        # kind is "data" (values) or "metadata" (for a permanent delete). The
        # ref is checked first: urllib3 collapses ``..`` before sending, so an
        # unchecked ``../<other tenant>/…`` would leave this tenant's folder
        # (#315).
        clean_secret_path(ref, label="Secret ref")
        return f"{self.addr}/v1/{self.mount}/{kind}/{tenant_id}/{ref}"

    def _req(self, method: str, url: str, **kw):
        try:
            return requests.request(
                method,
                url,
                headers={"X-Vault-Token": self.token},
                timeout=self.timeout,
                verify=self.verify_tls,
                allow_redirects=False,
                **kw,
            )
        except requests.RequestException as exc:
            raise SecretStoreError(f"Vault unreachable: {exc}") from exc

    def _said(self, r) -> str:
        """The start of an answer, for an error people read. Something in
        between that echoes the request must not hand out the token."""
        return (r.text or "").replace(self.token, "•••")[:200]

    def put(self, tenant_id, ref: str, value: dict) -> None:
        r = self._req(
            "POST", self._url("data", tenant_id, ref), json={"data": value or {}}
        )
        if r.status_code not in (200, 204):
            raise SecretStoreError(f"Vault write failed ({r.status_code}): {self._said(r)}")

    def get(self, tenant_id, ref: str) -> dict | None:
        r = self._req("GET", self._url("data", tenant_id, ref))
        if r.status_code == 404:
            return None
        if r.status_code != 200:
            raise SecretStoreError(f"Vault read failed ({r.status_code}): {self._said(r)}")
        # KV v2 nests the value under data.data.
        value = _data(r).get("data")
        if value is not None and not isinstance(value, dict):
            raise SecretStoreError(NOT_VAULT)
        return value

    def validate_external_path(self, path: str) -> None:
        """An external path may not be a tenant folder on Danbyte's mount -
        ``{mount}/<kind>/<tenant uuid>/…`` in any KV v2 form (``data``,
        ``metadata``, ``subkeys``, …) or a bare ``{mount}/<tenant uuid>/…``.
        Every tenant shares the deployment's token, so Vault policy cannot
        tell them apart; this check is what does (#315). Any other path on
        the same mount, or any other mount, is the operator's to point at."""
        clean_secret_path(path)
        mount = self.mount.split("/")
        segments = secret_path_segments(path)
        if segments[: len(mount)] != mount:
            return
        rest = segments[len(mount):]
        if any(looks_like_tenant_id(seg) for seg in rest[:2]):
            raise SecretPathError(
                f"'{path}' is inside Danbyte's managed namespace "
                f"({self.mount}/data/<tenant>/…); an external credential cannot "
                "reference a secret Danbyte manages."
            )

    def get_at_path(self, tenant_id, path: str) -> dict | None:
        """Read an operator-chosen KV path directly, outside Danbyte's
        ``{mount}/{tenant}/{ref}`` namespace - the caller supplies the full
        logical path after ``/v1/`` (e.g. ``kv/data/team/ssh`` for a KV-v2
        mount). ``tenant_id`` is unused here: Vault addresses the operator's
        external path directly; :meth:`validate_external_path` keeps it out of
        every tenant's managed folder. KV v2 nests the value under
        ``data.data``; KV v1 returns it flat under ``data`` - both are
        unwrapped. Missing path → ``None``."""
        self.validate_external_path(path)
        r = self._req("GET", f"{self.addr}/v1/{path}")
        if r.status_code == 404:
            return None
        if r.status_code != 200:
            raise SecretStoreError(f"Vault read failed ({r.status_code}): {self._said(r)}")
        data = _data(r)
        inner = data.get("data")
        # KV v2 → {"data": {...}, "metadata": {...}}; KV v1 → the values flat.
        return inner if isinstance(inner, dict) else data

    def _list(self, path: str) -> list[str]:
        """The keys directly under ``path`` on the mount's metadata tree
        (a trailing ``/`` marks a folder). Missing → ``[]``."""
        r = self._req("LIST", f"{self.addr}/v1/{self.mount}/metadata/{path}")
        if r.status_code == 404:
            return []
        if r.status_code != 200:
            raise SecretStoreError(f"Vault list failed ({r.status_code}): {self._said(r)}")
        keys = _data(r).get("keys")
        if not isinstance(keys, list):
            raise SecretStoreError(NOT_VAULT)
        return [k for k in keys if isinstance(k, str)]

    def managed_refs(self, tenant_id=None) -> list[tuple[str, str]]:
        """``(tenant id, ref)`` of every secret under a managed folder of a
        tenant folder on the mount - one tenant, or every UUID-named folder
        (a deleted tenant's too). Never the values."""
        from .secret_refs import MANAGED_SECRETS

        if tenant_id is not None:
            tenants = [str(tenant_id)]
        else:
            tenants = [k.rstrip("/") for k in self._list("")
                       if k.endswith("/") and looks_like_tenant_id(k.rstrip("/"))]
        out = []
        for tenant in tenants:
            folders = set(self._list(f"{tenant}/"))
            for spec in MANAGED_SECRETS:
                if f"{spec.folder}/" not in folders:
                    continue
                for key in self._list(f"{tenant}/{spec.folder}/"):
                    if not key.endswith("/"):
                        out.append((tenant, f"{spec.folder}/{key}"))
                        continue
                    # issuer/<id>/account
                    for leaf in self._list(f"{tenant}/{spec.folder}/{key}"):
                        if not leaf.endswith("/"):
                            out.append((tenant, f"{spec.folder}/{key}{leaf}"))
        return out

    def delete(self, tenant_id, ref: str) -> None:
        # metadata delete removes all versions permanently - the request's key is
        # gone for good, which is what deleting the request should mean.
        r = self._req("DELETE", self._url("metadata", tenant_id, ref))
        if r.status_code not in (200, 204, 404):
            raise SecretStoreError(f"Vault delete failed ({r.status_code}): {self._said(r)}")
