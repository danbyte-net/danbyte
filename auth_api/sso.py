"""Single sign-on - OpenID Connect login + JIT provisioning.

OIDC providers are DB-driven (:class:`auth_api.models.IdentityProvider`). We
discover endpoints from the issuer's ``/.well-known/openid-configuration``, run
the standard authorization-code flow with ``state``, ``nonce`` and PKCE (S256),
validate the ID
token against the IdP's JWKS, then match - or, when ``jit_provisioning`` is on,
create - the Danbyte user and re-sync their group membership from the asserted
groups via :class:`SsoGroupMapping`. Only *mapped* IdP groups grant anything.

The IdP is operator-configured (same trust tier as LDAP / the Vault address), so
HTTP to it is direct with TLS verification - not through the tenant SSRF guard.
An IdP URL that resolves to a private or loopback address is still allowed (an
internal IdP is normal) but logged as a warning on discovery.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import secrets
import time
from urllib.parse import urlencode

import jwt
import requests

from core.ssrf import warn_if_private

log = logging.getLogger("danbyte.sso")

HTTP_TIMEOUT = 10
_DISCOVERY_TTL = 3600
_discovery_cache: dict[str, tuple[float, dict]] = {}


class SsoError(RuntimeError):
    """An SSO login could not be completed (config, network, or validation)."""


def discover(issuer: str) -> dict:
    """The IdP's OpenID configuration document, cached for an hour."""
    issuer = (issuer or "").rstrip("/")
    if not issuer:
        raise SsoError("This provider has no issuer URL configured.")
    now = time.time()
    hit = _discovery_cache.get(issuer)
    if hit and hit[0] > now:
        return hit[1]
    warn_if_private(issuer, "OIDC issuer", log)
    try:
        r = requests.get(
            f"{issuer}/.well-known/openid-configuration", timeout=HTTP_TIMEOUT
        )
    except requests.RequestException as exc:
        raise SsoError(f"Could not reach the identity provider: {exc}") from exc
    if r.status_code != 200:
        raise SsoError(f"OIDC discovery failed ({r.status_code}).")
    doc = r.json()
    # The endpoints the login then calls come from the document, not the
    # admin; checked here so the warning comes once per discovery, not per login.
    for key in ("token_endpoint", "jwks_uri", "userinfo_endpoint"):
        if isinstance(doc.get(key), str):
            warn_if_private(doc[key], f"OIDC {key}", log)
    _discovery_cache[issuer] = (now + _DISCOVERY_TTL, doc)
    return doc


def new_pkce_pair() -> tuple[str, str]:
    """A PKCE code verifier and its S256 challenge (RFC 7636)."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def build_authorize_url(provider, redirect_uri, state, nonce, code_challenge, *,
                        fresh: bool = False) -> str:
    """The IdP authorization URL to redirect the browser to. ``fresh`` asks for
    a sign-in now, and for its time in the ID token (auth_api.prove)."""
    doc = discover(provider.oidc_issuer)
    params = {
        "response_type": "code",
        "client_id": provider.oidc_client_id,
        "redirect_uri": redirect_uri,
        "scope": provider.oidc_scopes or "openid email profile",
        "state": state,
        "nonce": nonce,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    if fresh:
        params |= {"prompt": "login", "max_age": "0"}
        if doc.get("claims_parameter_supported") is True:
            params["claims"] = '{"id_token":{"auth_time":{"essential":true}}}'
    return f"{doc['authorization_endpoint']}?{urlencode(params)}"


def exchange_code(provider, code, redirect_uri, nonce, code_verifier) -> dict:
    """Exchange the authorization code for tokens and return the validated ID-
    token claims (merged with userinfo when groups aren't in the ID token)."""
    doc = discover(provider.oidc_issuer)
    try:
        resp = requests.post(
            doc["token_endpoint"],
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "client_id": provider.oidc_client_id,
                "client_secret": provider.client_secret,
                "code_verifier": code_verifier,
            },
            headers={"Accept": "application/json"},
            timeout=HTTP_TIMEOUT,
        )
    except requests.RequestException as exc:
        raise SsoError(f"Token exchange failed: {exc}") from exc
    if resp.status_code != 200:
        raise SsoError(f"Token exchange failed ({resp.status_code}).")
    data = resp.json()
    id_token = data.get("id_token")
    if not id_token:
        raise SsoError("The identity provider returned no ID token.")
    claims = _validate_id_token(id_token, provider, doc, nonce)
    # Groups often aren't in the ID token - pull userinfo if the mapped claim
    # is absent and the provider exposes a userinfo endpoint.
    if provider.claim_groups and provider.claim_groups not in claims:
        info = _userinfo(doc, data.get("access_token"))
        if info:
            claims = {**info, **claims}
    return claims


#: The signing algorithms an ID token may use: asymmetric only, so neither
#: ``none`` nor an HMAC keyed with a public key is ever accepted.
ID_TOKEN_ALGORITHMS = (
    "RS256", "RS384", "RS512", "PS256", "PS384", "PS512",
    "ES256", "ES384", "ES512", "EdDSA",
)
#: Seconds of clock skew allowed on exp / iat / nbf.
ID_TOKEN_LEEWAY = 60


def _key_type(alg) -> str | None:
    """The JWK ``kty`` an algorithm signs with."""
    alg = str(alg or "")
    if alg.startswith(("RS", "PS")):
        return "RSA"
    if alg.startswith("ES"):
        return "EC"
    return "OKP" if alg == "EdDSA" else None


def _signing_key(jwks, header: dict):
    """The JWKS key that signed the token: by ``kid``, or the only signing
    key of the token's type when the token names none. A key of another type
    than the token's algorithm is never a match, whatever its ``kid``."""
    if not isinstance(jwks, dict):
        raise SsoError("The provider's JWKS is not a JSON object.")
    kty = _key_type(header.get("alg"))
    keys = [
        k for k in jwt.PyJWKSet.from_dict(jwks).keys
        if k.public_key_use in (None, "sig") and k.key_type == kty
    ]
    kid = header.get("kid")
    if kid:
        keys = [k for k in keys if k.key_id == kid]
    if len(keys) != 1:
        raise SsoError("ID token signing key not found in the provider's JWKS.")
    return keys[0]


def _validate_id_token(id_token, provider, doc, nonce) -> dict:
    jwks_uri = doc.get("jwks_uri")
    if not jwks_uri:
        raise SsoError("OIDC discovery document has no jwks_uri.")
    try:
        header = jwt.get_unverified_header(id_token)
        alg = header.get("alg")
        if alg not in ID_TOKEN_ALGORITHMS:
            raise SsoError(f"ID token signed with an unsupported algorithm ({alg}).")
        jwks = requests.get(jwks_uri, timeout=HTTP_TIMEOUT).json()
        key = _signing_key(jwks, header)
        # iss / aud / azp / nonce are checked below, against the discovery
        # document and the provider.
        claims = jwt.decode(
            id_token,
            key.key,
            algorithms=[alg],
            leeway=ID_TOKEN_LEEWAY,
            options={"verify_aud": False, "verify_iss": False, "require": ["exp", "iat"]},
        )
    except (requests.RequestException, jwt.PyJWTError, ValueError, KeyError,
            TypeError, AttributeError) as exc:
        # TypeError / AttributeError: a provider answer of the wrong shape
        # (PyJWT raises them for a key or JWKS it cannot use) is a failed
        # login, not a server error (#539).
        raise SsoError(f"ID token validation failed: {exc}") from exc

    if claims.get("iss") != doc.get("issuer"):
        raise SsoError("ID token issuer mismatch.")
    aud = claims.get("aud")
    auds = aud if isinstance(aud, list) else [aud]
    if provider.oidc_client_id not in auds:
        raise SsoError("ID token audience mismatch.")
    # With multiple audiences the token MUST name the authorized party, and it
    # must be us - otherwise a token minted for another client could be replayed.
    if len(auds) > 1:
        if claims.get("azp") != provider.oidc_client_id:
            raise SsoError("ID token azp mismatch.")
    if nonce and claims.get("nonce") != nonce:
        raise SsoError("ID token nonce mismatch - possible replay.")
    return claims


def _userinfo(doc, access_token) -> dict:
    endpoint = doc.get("userinfo_endpoint")
    if not endpoint or not access_token:
        return {}
    try:
        r = requests.get(
            endpoint,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=HTTP_TIMEOUT,
        )
        return r.json() if r.status_code == 200 else {}
    except (requests.RequestException, ValueError):
        return {}


# ── Provisioning ─────────────────────────────────────────────────────────────

def _subject(claims) -> str:
    """The IdP's stable, immutable identifier for the user - OIDC ``sub`` or SAML
    ``NameID``. This, not a mutable email, is what an account is bound to."""
    return (str(claims.get("sub") or claims.get("nameid") or "")).strip()


def _email_verified(claims) -> bool:
    v = claims.get("email_verified")
    return v is True or str(v).strip().lower() == "true"


def _is_privileged(user) -> bool:
    """Deployment-wide power: superuser, Django staff, or the Admin role (which
    ignores tenant membership and sees every tenant)."""
    if user.is_superuser or user.is_staff:
        return True
    prof = getattr(user, "profile", None)
    return prof is not None and prof.role == "admin"


def _account_of_tenant(user, tenant) -> bool:
    """Is this existing account a plain member of ``tenant`` and nothing more?

    The ownership rule a tenant-scoped provider links by - its operators sit
    outside the deployment admin's control, so it may only adopt an account
    whose whole reach is that one tenant: profile tenants exactly {tenant},
    every group and direct grant narrowed to it, and not owned by a directory
    (LDAP accounts belong to their directory, see ``auth_api/ldap.py``)."""
    from .ldap import group_is_tenant_safe

    prof = getattr(user, "profile", None)
    if prof is None:
        return False
    if prof.auth_source == "ldap" or prof.ldap_source_tenant_id:
        return False
    if set(prof.tenants.values_list("pk", flat=True)) != {tenant.pk}:
        return False
    if not all(group_is_tenant_safe(g, tenant) for g in user.groups.all()):
        return False
    for perm in user.object_permissions.filter(enabled=True).prefetch_related("tenants"):
        scoped = list(perm.tenants.all())
        if not scoped or any(t.pk != tenant.pk for t in scoped):
            return False
    return True


def _guard_sign_in(user, provider) -> None:
    """Applies to every SSO sign-in, bound or freshly linked: superuser, staff
    and Admin-role accounts are global, so a tenant-scoped provider never signs
    one in - the same rule that keeps it from granting superuser."""
    if provider.tenant_id and _is_privileged(user):
        raise SsoError(
            "This account can't sign in through this provider. Ask an administrator."
        )


def _guard_safe_link(user, provider, subject) -> None:
    """Refuse to attach this SSO identity to an existing account when doing so
    could hijack it - the core defence against an IdP asserting someone else's
    email/username to seize their Danbyte account. Fails closed."""
    from .superuser_guard import is_holder

    prof = getattr(user, "profile", None)
    if prof is not None and prof.sso_subject:
        # Already bound to an SSO identity. Matching (provider, subject) never
        # reaches here, so this is another provider's or another subject's
        # account. A binding left by a deleted provider may only be re-linked
        # by a deployment-wide provider (replacing a provider), never by a
        # tenant-scoped one.
        orphaned = prof.sso_provider_id is None
        if not orphaned or provider.tenant_id:
            raise SsoError("This account is linked to a different SSO identity.")
    # A usable password means it's a local login already in use; never let an
    # IdP assertion silently take it over. An admin must link it deliberately.
    if user.has_usable_password():
        raise SsoError(
            "An account with this name already exists. Ask an administrator to "
            "link it to SSO."
        )
    # Superusers, staff, Admin-role accounts and whoever can make superusers
    # are never linked by a name or email match, whatever the provider: a
    # colliding username at any IdP would otherwise hand out the deployment.
    if _is_privileged(user) or is_holder(user):
        raise SsoError(
            "This account can't be linked to SSO automatically. Ask an administrator."
        )
    if provider.tenant_id and not _account_of_tenant(user, provider.tenant):
        raise SsoError(
            "An account with this name already exists. Ask an administrator to "
            "link it to SSO."
        )


def resolve_user(provider, claims):
    """Match or (JIT) create the Danbyte user for these claims, sync names,
    groups, and tenant. Raises :class:`SsoError` when JIT is off and the user is
    unknown, or the claims carry no usable identity.

    Matching is by the IdP's stable **subject** first; an existing local account
    is only linked when it is safe to (:func:`_guard_safe_link`), and an
    unverified email never links an account. A tenant-scoped provider never
    signs in a superuser, staff or Admin-role account (:func:`_guard_sign_in`)."""
    from django.contrib.auth.models import User

    from .models import UserProfile

    subject = _subject(claims)
    email = (claims.get(provider.claim_email) or "").strip()
    username = (claims.get(provider.claim_username) or email).strip()
    if not username and not subject:
        raise SsoError("The identity provider returned no usable identity.")

    user = None
    # 1. Fast, hijack-proof path: an account already bound to this exact subject.
    if subject:
        prof = (
            UserProfile.objects
            .filter(sso_provider=provider, sso_subject=subject)
            .select_related("user").first()
        )
        if prof is not None:
            user = prof.user
            _guard_sign_in(user, provider)

    # 2. First login for this subject: link an existing account, but only safely.
    if user is None:
        candidate = None
        if username:
            candidate = User.objects.filter(username__iexact=username).first()
        if candidate is None and email and _email_verified(claims):
            candidate = User.objects.filter(email__iexact=email).first()
        if candidate is not None:
            _guard_safe_link(candidate, provider, subject)
            user = candidate

    # 3. Nothing to link → JIT create, or refuse when JIT is off.
    if user is None:
        if not provider.jit_provisioning:
            raise SsoError(
                "This account isn't provisioned in Danbyte. Ask an administrator "
                "to create it first."
            )
        with _signing_in(provider):
            user = User(username=User.normalize_username(username or subject),
                        email=User.objects.normalize_email(email))
            user.set_unusable_password()
            user.save()

    with _signing_in(provider):
        _sync_names(user, provider, claims)
        _apply_profile_and_groups(provider, user, claims, subject)
    return user


def _signing_in(provider):
    """What the provider says about somebody who signs in is nobody's edit."""
    from audit.context import by_the_system

    return by_the_system(f"Sign-in through {provider.name}")


def _sync_names(user, provider, claims) -> None:
    email = (claims.get(provider.claim_email) or "").strip()
    fn = (claims.get(provider.claim_first_name) or "").strip()
    ln = (claims.get(provider.claim_last_name) or "").strip()
    changed = []
    if email and user.email != email:
        user.email = email
        changed.append("email")
    if fn and user.first_name != fn:
        user.first_name = fn
        changed.append("first_name")
    if ln and user.last_name != ln:
        user.last_name = ln
        changed.append("last_name")
    if changed:
        user.save(update_fields=changed)


def _apply_profile_and_groups(provider, user, claims, subject="") -> None:
    from .ldap import group_is_tenant_safe
    from .models import SsoGroupMapping, UserProfile

    prof, _ = UserProfile.objects.get_or_create(user=user)
    changed = []
    if prof.auth_source != "sso":
        prof.auth_source = "sso"
        changed.append("auth_source")
    # Bind the stable IdP subject so future logins match by it, not by email.
    if subject and (prof.sso_subject != subject or prof.sso_provider_id != provider.id):
        prof.sso_subject = subject
        prof.sso_provider = provider
        changed += ["sso_subject", "sso_provider"]
    if changed:
        prof.save(update_fields=changed)

    # Asserted groups → mapped Danbyte groups. Values compared case-insensitively.
    raw = claims.get(provider.claim_groups) or []
    if isinstance(raw, str):
        raw = [raw]
    wanted = {str(g).strip().lower() for g in raw if str(g).strip()}
    tenant = provider.tenant  # tenant-scoped provider guards mapped groups
    groups = []
    grant_superuser = False
    for m in SsoGroupMapping.objects.filter(provider=provider).select_related("group"):
        if m.idp_group.strip().lower() not in wanted:
            continue
        if tenant is not None and not group_is_tenant_safe(m.group, tenant):
            log.warning(
                "SSO: skipping mapping %r for %s - group %r not narrowed to tenant",
                m.idp_group, provider.slug, m.group.name,
            )
            continue
        if m.grants_superuser:
            if tenant is None:
                grant_superuser = True
            else:
                # Superuser is global; a tenant-scoped provider must not be
                # able to mint one.
                log.warning(
                    "SSO: ignoring grants_superuser on mapping %r for "
                    "tenant-scoped provider %s",
                    m.idp_group, provider.slug,
                )
        groups.append(m.group)
    # A baseline group (if configured) so a new SSO user always has some access,
    # not just whatever the mappings grant - but a tenant-scoped provider may not
    # hand out a group that isn't narrowed to its tenant (same guard as mappings).
    if provider.default_group_id:
        dg = provider.default_group
        if tenant is None or group_is_tenant_safe(dg, tenant):
            groups.append(dg)
        else:
            log.warning(
                "SSO: skipping default group %r for %s - not narrowed to tenant",
                dg.name, provider.slug,
            )
    user.groups.set(groups)

    # Grant-only by design: an IdP momentarily omitting the groups claim must
    # never silently de-admin the estate. Revocation stays a manual act on
    # the user record.
    if grant_superuser and not user.is_superuser:
        user.is_superuser = True
        user.save(update_fields=["is_superuser"])
        log.info(
            "SSO: %s granted superuser via mapped group (provider %s)",
            user.get_username(), provider.slug,
        )

    prov_tenant = provider.provisioning_tenant()
    if prov_tenant is not None:
        prof.tenants.add(prov_tenant)
        if prof.current_tenant_id is None:
            prof.current_tenant = prov_tenant
            prof.save(update_fields=["current_tenant"])
    # The mapped groups' tenant-scoped grants are tenant access too - put them
    # on the profile so the account has a home tenant and shows up in the
    # tenant's user list without a manual edit.
    from .permissions import adopt_granted_tenants

    adopt_granted_tenants(user)
