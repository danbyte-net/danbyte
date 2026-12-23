"""Logins that belong to one person (:class:`monitoring.models.PersonalLogin`).

What holds, whatever store the values are in:

* **One person's.** :func:`read` opens a value for its owner and for nobody
  else. Being an administrator or a superuser changes nothing; there is no
  permission that would.
* **Sealed per person and row.** The value is encrypted with a key of its own
  before it goes to the store, bound to the tenant, owner, row, place and kind.
  A row or a stored value copied to another owner, tenant or row doesn't open.
  The key is on the row (itself encrypted with the install's key), the value in
  the store: one without the other is nothing.
* **A replaced value is gone.** Every value gets a place and a key of its own.
  The old place is removed from the store with all its versions; where a store
  keeps deleted things for a while (a Key Vault with soft delete, a backup),
  what it keeps no longer opens, because its key is gone.
* **Somebody else's new password locks them.** Who sets another person's
  password could sign in as them. So a password, a username or an identity
  changed by anybody but the person locks their logins until they type them
  again. So does pointing the directory or identity provider elsewhere.
* **Plain words out, details in the log.** A store's own error text may hold
  addresses and more; people read :data:`STORE_AWAY`.

Whoever runs the server, its database and its secret store holds every key
there is, and can read all of it. That is said in the docs, not here only.
"""
from __future__ import annotations

import base64
import json
import logging
import secrets
import uuid
from datetime import timedelta
from functools import partial

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.db import transaction
from django.db.models.signals import pre_save
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from audit import events
from audit.models import ChangeAction

from .models import PersonalLogin
from .secret_store import (
    SecretStoreDisabled,
    SecretStoreError,
    read_managed,
    secret_store_enabled,
    write_managed,
)

log = logging.getLogger(__name__)

FOLDER = "personal-logins"
MAX_PASSWORD = 1024
MAX_KEY = 16 * 1024
MAX_PER_PERSON = 50

STORE_AWAY = "The secret store can't be reached right now. Try again later."
STORE_OFF = "No secret store is switched on, so logins can't be saved."
WONT_OPEN = "This login can't be opened any more. Type its password or key again."


class LoginProblem(Exception):
    """Why a login can't be used, saved or shown, in words for its owner."""


# ─── the install's rules ─────────────────────────────────────────────────────


def rules():
    from core.models import DeploymentSettings

    return DeploymentSettings.load()


def expires_at(login, settings=None):
    settings = settings or rules()
    days = settings.personal_login_max_age_days
    if not days or login.secret_set_at is None:
        return None
    return login.secret_set_at + timedelta(days=days)


def problem(login, settings=None) -> str:
    """"" or why this login can't be used now."""
    settings = settings or rules()
    if settings.personal_logins == "off":
        return "Personal logins are switched off here."
    if settings.personal_logins == "keys" and login.kind != PersonalLogin.Kind.SSH_KEY:
        return "Only SSH keys are allowed here."
    if not login.secret_ref:
        return "No password or key is saved for it."
    if login.locked_at is not None:
        return "Your account's sign-in was changed by somebody else. Type this login again."
    until = expires_at(login, settings)
    if until is not None and until <= timezone.now():
        return "It is too old to be used here. Type its password or key again."
    return ""


# ─── sealing ─────────────────────────────────────────────────────────────────


def _bound_to(login, ref: str) -> bytes:
    return "|".join((
        "danbyte.personal-login.1", str(login.tenant_id), str(login.owner_id), str(login.pk),
        ref, str(login.kind))).encode()


@sensitive_variables()
def _seal(login, ref: str, value: dict) -> tuple[dict, dict]:
    key, nonce = AESGCM.generate_key(bit_length=256), secrets.token_bytes(12)
    sealed = AESGCM(key).encrypt(nonce, json.dumps(value).encode(), _bound_to(login, ref))
    return ({"k": _b64(key)}, {"v": 1, "n": _b64(nonce), "c": _b64(sealed)})


@sensitive_variables()
def _unseal(login, sealed: dict) -> dict:
    try:
        plain = AESGCM(_raw(login.row_key["k"])).decrypt(
            _raw(sealed["n"]), _raw(sealed["c"]), _bound_to(login, login.secret_ref))
        value = json.loads(plain)
    except (InvalidTag, KeyError, TypeError, ValueError) as exc:
        log.warning("personal login %s does not open: %s", login.pk, type(exc).__name__)
        raise LoginProblem(WONT_OPEN) from None
    return _Hidden(value)


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


def _raw(text: str) -> bytes:
    return base64.b64decode(text, validate=True)


# ─── saving and reading ──────────────────────────────────────────────────────


class _Hidden(dict):
    """A value whose print shows nothing, for a dump of a frame it is in."""

    def __repr__(self) -> str:
        return "<secret>"

    __str__ = __repr__


@sensitive_variables()
def checked_value(kind: str, *, password="", private_key="", passphrase="") -> dict:
    """What to keep for ``kind``, or :class:`LoginProblem`. A key is opened
    once, so a wrong paste shows now and not in front of a machine."""
    if kind == PersonalLogin.Kind.SSH_PASSWORD:
        if not password:
            raise LoginProblem("Paste the password.")
        if len(password) > MAX_PASSWORD or "\x00" in password:
            raise LoginProblem("That is too long for a password.")
        return _Hidden(password=password)
    if not private_key.strip():
        raise LoginProblem("Paste the private key.")
    if len(private_key) > MAX_KEY or len(passphrase) > MAX_PASSWORD:
        raise LoginProblem("That is too long for a private key.")
    load_key({"private_key": private_key, "passphrase": passphrase})
    return _Hidden(private_key=private_key, **({"passphrase": passphrase} if passphrase else {}))


@sensitive_variables()
def load_key(value: dict):
    """The SSH key of a login, ready to sign in with."""
    import asyncssh

    try:
        return asyncssh.import_private_key(
            value.get("private_key") or "", passphrase=value.get("passphrase") or None)
    except asyncssh.KeyEncryptionError:
        raise LoginProblem("The passphrase of the key is missing or wrong.") from None
    except (asyncssh.KeyImportError, ValueError, TypeError) as exc:
        if "passphrase" in str(exc).lower():  # none was given
            raise LoginProblem("The passphrase of the key is missing or wrong.") from None
        raise LoginProblem("That isn't a private key Danbyte can read.") from None


@sensitive_variables()
def store(login, value: dict) -> None:
    """Keep ``value`` for ``login`` and take the one before out of the store.
    Call inside a transaction, with the row saved."""
    from .secret_refs import discard_secret

    if not secret_store_enabled():
        raise LoginProblem(STORE_OFF)
    old_ref, old_provider = login.secret_ref, login.secret_provider
    ref = f"{FOLDER}/{uuid.uuid4()}"
    row_key, sealed = _seal(login, ref, value)
    try:
        login.secret_provider = write_managed("", login.tenant_id, ref, sealed)
    except SecretStoreError as exc:
        log.warning("personal login %s could not be stored: %s", login.pk, type(exc).__name__)
        raise LoginProblem(STORE_AWAY) from None
    login.secret_ref, login.row_key = ref, row_key
    login.secret_set_at, login.locked_at = timezone.now(), None
    login.save(update_fields=["secret_ref", "secret_provider", "row_key", "secret_set_at",
                              "locked_at", "updated_at"])
    discard_secret(login.tenant_id, old_ref, old_provider)


@sensitive_variables()
def read(login, user) -> dict:
    """The value, for its owner only. The caller has checked everything else;
    this check is last, so that no way in can forget it."""
    if user is None or not user.is_active or login.owner_id != user.pk:
        raise LoginProblem(WONT_OPEN)
    why = problem(login)
    if why:
        raise LoginProblem(why)
    try:
        sealed = read_managed(login.secret_provider, login.tenant_id, login.secret_ref)
    except SecretStoreDisabled:
        raise LoginProblem(STORE_OFF) from None
    except SecretStoreError as exc:
        log.warning("personal login %s could not be read: %s", login.pk, type(exc).__name__)
        raise LoginProblem(STORE_AWAY) from None
    if sealed is None:
        raise LoginProblem(WONT_OPEN)
    return _unseal(login, sealed)


# ─── the trail ───────────────────────────────────────────────────────────────


def describe(login) -> str:
    """What others read of it. The user name is the person's own business."""
    return f"{login.name} ({login.get_kind_display()})"


def record(login, changes: dict, *, action=ChangeAction.UPDATE, user=None) -> None:
    """On the person's own history, in the login's tenant. Names, no values."""
    events.record(login.owner, action, changes, user=user, label="User",
                  tenant_id=login.tenant_id, access=True)


# ─── somebody else changed who may sign in ───────────────────────────────────


def lock_all(user, why: str) -> int:
    rows = PersonalLogin.objects.filter(owner=user, locked_at=None).exclude(secret_ref="")
    tenants = set(rows.values_list("tenant_id", flat=True))
    n = rows.update(locked_at=timezone.now())
    for tenant_id in tenants:
        events.record(user, ChangeAction.UPDATE, {"personal_logins_locked": why}, label="User",
                      tenant_id=tenant_id, access=True)
    return n


def _before_user(sender, instance, update_fields=None, raw=False, **kwargs) -> None:
    if raw or instance.pk is None or instance._state.adding:
        return
    # ``_password`` is set by set_password() and cleared for a rehash at
    # sign-in, which is the same password.
    fields = None if update_fields is None else set(update_fields)
    new_password = (instance._password is not None
                    and (fields is None or "password" in fields)
                    and not getattr(instance, "own_password_change", False))
    if new_password:
        lock_all(instance, "A new password was set for the account")
    elif fields is None or "username" in fields:
        # A directory knows the person by it.
        if not sender.objects.filter(pk=instance.pk, username=instance.username).exists():
            lock_all(instance, "The account was renamed")


_IDENTITY = ("auth_source", "sso_provider_id", "sso_subject", "ldap_source_tenant_id")


def _before_profile(sender, instance, raw=False, **kwargs) -> None:
    if raw or instance._state.adding:
        return
    old = sender.objects.filter(pk=instance.pk).values(*_IDENTITY).first()
    if old and any(old[f] != getattr(instance, f) for f in _IDENTITY):
        lock_all(instance.user, "Where the account signs in was changed")


#: Who answers "is this Ada?" for the accounts of a directory or a provider.
#: Pointed elsewhere, whoever did it could sign in as any of them.
_DIRECTORY = ("ldap_server_uri", "ldap_start_tls", "ldap_ignore_cert", "ldap_user_search_base",
              "ldap_user_search_filter")
_PROVIDER = ("protocol", "oidc_issuer", "oidc_client_id", "saml_idp_entity_id",
             "saml_idp_sso_url", "saml_idp_x509", "saml_idp_metadata_url")


def _moves(old: dict, new: dict) -> bool:
    """Whether somebody else could answer for the accounts after this: another
    address or search, or a line anybody on the way can speak on. Only stricter
    moves nothing."""
    for field, before in old.items():
        after = new[field]
        if field == "ldap_start_tls":
            # ldaps has encryption of its own and never asks for it.
            plain = not str(new["ldap_server_uri"] or "").lower().startswith("ldaps:")
            if before and not after and plain:
                return True
        elif field == "ldap_ignore_cert":
            if after and not before:
                return True
        elif before != after:
            return True
    return False


def _locked_by(accounts: dict):
    """Whose logins such a change locks."""
    from django.contrib.auth import get_user_model

    owners = PersonalLogin.objects.filter(locked_at=None).values("owner_id")
    return get_user_model().objects.filter(pk__in=owners, **accounts)


def _sources() -> dict:
    from auth_api.models import IdentityProvider
    from core.models import DeploymentSettings, TenantSettings

    return {"deployment": (DeploymentSettings, _DIRECTORY, _directory_accounts),
            "tenant": (TenantSettings, _DIRECTORY, _directory_accounts),
            "provider": (IdentityProvider, _PROVIDER, _provider_accounts)}


def people_locked_by(source: str, instance, given: dict) -> int:
    """How many people's logins saving ``given`` on ``instance`` would lock."""
    _model, fields, accounts = _sources()[source]
    old = {f: getattr(instance, f) for f in fields}
    new = {f: given.get(f, old[f]) for f in fields}
    return _locked_by(accounts(instance)).count() if _moves(old, new) else 0


def _before_source(sender, instance, fields, accounts, raw=False, **kwargs) -> None:
    if raw or instance._state.adding:
        return
    old = sender.objects.filter(pk=instance.pk).values(*fields).first()
    if not old or not _moves(old, {f: getattr(instance, f) for f in fields}):
        return
    for user in _locked_by(accounts(instance)):
        lock_all(user, "Where the account signs in was changed")


def _directory_accounts(settings) -> dict:
    return {"profile__auth_source": "ldap",
            "profile__ldap_source_tenant": getattr(settings, "tenant", None)}


def _provider_accounts(provider) -> dict:
    return {"profile__sso_provider": provider}


def connect() -> None:
    from django.contrib.auth import get_user_model

    from auth_api.models import IdentityProvider, UserProfile
    from core.models import DeploymentSettings, TenantSettings

    for model, fields, accounts in (
            (DeploymentSettings, _DIRECTORY, _directory_accounts),
            (TenantSettings, _DIRECTORY, _directory_accounts),
            (IdentityProvider, _PROVIDER, _provider_accounts)):
        pre_save.connect(partial(_before_source, fields=fields, accounts=accounts),
                         sender=model, weak=False,
                         dispatch_uid=f"personal-logins:{model.__name__}")
    pre_save.connect(_before_user, sender=get_user_model(), dispatch_uid="personal-logins:user")
    pre_save.connect(_before_profile, sender=UserProfile, dispatch_uid="personal-logins:profile")


# ─── finding one ─────────────────────────────────────────────────────────────


def mine(user, tenant):
    """The logins ``user`` keeps in ``tenant``. The only way in: an id is
    always looked up in here, so somebody else's reads as nobody's."""
    if tenant is None or user is None or not user.is_active:
        return PersonalLogin.objects.none()
    return PersonalLogin.objects.filter(owner=user, tenant=tenant)


@transaction.atomic
def locked_row(user, tenant, pk):
    """One of them, held for a change (two tabs saving at once)."""
    return mine(user, tenant).select_for_update().filter(pk=pk).first()
