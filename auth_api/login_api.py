"""Session login + MFA (email OTP / TOTP authenticator) for the React SPA.

Two-step login. The SPA POSTs credentials to ``/api/auth/login/``; if the
account has ``require_mfa`` set, or the user has confirmed an authenticator of
their own, we stash the **pending** user in the session and answer
``{mfa_required, methods}`` instead of logging in. The SPA then POSTs the code to ``/api/auth/mfa/verify/`` which
finalises the session. TOTP enrolment (``/api/auth/mfa/totp/...``) is for an
already-signed-in user from the preferences page.

Sessions are server-side (DB-backed), so the email OTP and the pending-user
marker live safely in ``request.session`` - the client only holds the signed
cookie, never the code. ``/admin/login/`` hands off to this sign-in too
(``auth_api.admin_login``), so it is the only way in with a password.
"""
from __future__ import annotations

import json
import os
import secrets as pysecrets
import time
from datetime import UTC, datetime

from django.conf import settings
from django.contrib.auth import (
    authenticate,
)
from django.contrib.auth import (
    login as auth_login,
)
from django.contrib.auth import (
    logout as auth_logout,
)
from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import transaction
from django.http import HttpResponseBadRequest, JsonResponse
from django.views.decorators.http import require_POST

from . import prove
from .models import UserProfile

EMAIL_CODE_TTL = 600  # seconds an emailed code stays valid
MFA_PENDING_TTL = 600  # seconds the half-finished login survives
SESSION_KEY = "mfa_pending"

# ── Anti-brute-force tunables ────────────────────────────────────────────────
# Password login: failure counters in the cache, then lock out (see _login_keys).
LOGIN_MAX_FAILURES = 10
LOGIN_WINDOW = 900  # seconds the failure counter + lockout live
#: Failures for one account from every address together before that account
#: is locked. Higher than the per-client limit: it exists so rotating source
#: addresses cannot brute-force one account, not to catch a mistyped password.
LOGIN_MAX_ACCOUNT_FAILURES = 30
# MFA: cap wrong codes per pending login (the 6-digit OTP is otherwise brute-
# forceable within its TTL), and rate-limit email resends.
MAX_MFA_ATTEMPTS = 5
# Per-ACCOUNT MFA lockout - survives across pending-login blobs, so an attacker
# who holds the password can't reset the per-pending cap by re-authenticating.
MFA_MAX_ACCOUNT_FAILURES = 15
MFA_WINDOW = 900


def _reserve_mfa_attempt(user) -> bool:
    """Count one code (or password) guess against the account's MFA limit
    before it is checked; False means the limit is used up, answer 429.

    Counting first, atomically, is what keeps parallel guesses under the
    limit (#449): reading the counter and adding to it after the check let
    every request in flight pass. A right guess clears the counter.
    """
    return _count_attempt(f"mfa-fail:{user.pk}", MFA_WINDOW) <= MFA_MAX_ACCOUNT_FAILURES


def _clear_mfa_failures(user) -> None:
    cache.delete(f"mfa-fail:{user.pk}")
RESEND_COOLDOWN = 30  # seconds between email-OTP resends


def _client_ip(request) -> str:
    """Client IP for rate-limiting, taken from a TRUSTED position in the
    X-Forwarded-For chain - NOT the leftmost hop (which the client controls and
    could spoof to dodge the lockout). nginx appends the real peer to the right,
    so we take the entry ``DANBYTE_TRUSTED_PROXY_DEPTH`` from the right (default
    1 = just nginx; set 2 if a cloud LB also fronts it). Falls back to
    REMOTE_ADDR."""
    xff = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if xff:
        parts = [p.strip() for p in xff.split(",") if p.strip()]
        if parts:
            try:
                depth = max(1, int(os.getenv("DANBYTE_TRUSTED_PROXY_DEPTH", "1")))
            except ValueError:
                depth = 1
            return parts[max(0, len(parts) - depth)]
    return request.META.get("REMOTE_ADDR") or "unknown"


def _login_keys(request, username: str) -> tuple[str, str]:
    """The two counters a login attempt feeds.

    One per client *and* account: a wrong password from one person never
    locks out another. That used to be per client address alone, and behind a
    second proxy every user shares the proxy's address, so ten wrong
    passwords from anyone locked everyone out (#226). The other is per
    account across all addresses, so rotating source addresses - or a proxy
    depth set too high, which lets a client choose its own address - still
    cannot brute-force one account.
    """
    user = (username or "").strip().lower()[:150]
    return (f"login-fail:{_client_ip(request)}:{user}", f"login-fail-user:{user}")


def _count_attempt(key: str, window: int) -> int:
    """Atomically add one attempt to ``key`` and return the new count.

    ``add`` only creates the key when it is missing and ``incr`` is atomic
    (both single Redis commands with django-redis), so parallel requests
    each get their own number and none is lost (#449). The key can expire
    between the two calls; ``incr`` then raises and we start it again.
    """
    for _ in range(3):
        cache.add(key, 0, window)
        try:
            return cache.incr(key)
        except ValueError:
            continue
    # The cache keeps losing the key: fail closed rather than check a password
    # uncounted.
    return LOGIN_MAX_ACCOUNT_FAILURES + LOGIN_MAX_FAILURES + 1


def _uncount_attempt(key: str) -> None:
    try:
        cache.decr(key)
    except ValueError:
        pass  # expired meanwhile - nothing left to give back


def _reserve_login_attempt(request, username: str) -> bool:
    """Count this attempt against both limits before the password is checked.

    False means a limit is already used up: answer 429 without checking. The
    count comes first so parallel requests cannot all read "under the limit"
    before any of them records a failure (#449): exactly LOGIN_MAX_FAILURES
    passwords are checked per client and account in the window, then refused.
    A refused attempt does not count against the account-wide limit, and an
    attempt the account limit refuses gives its client slot back.
    """
    pair, account = _login_keys(request, username)
    if _count_attempt(pair, LOGIN_WINDOW) > LOGIN_MAX_FAILURES:
        return False
    if _count_attempt(account, LOGIN_WINDOW) > LOGIN_MAX_ACCOUNT_FAILURES:
        _uncount_attempt(pair)
        return False
    return True


def _release_login_attempt(request, username: str) -> None:
    """Give back both slots of an attempt whose password was right."""
    for key in _login_keys(request, username):
        _uncount_attempt(key)


def _clear_login_failures(request, username: str) -> None:
    # A good password clears this client's count for the account, not the
    # account-wide one: success from one place must not reset a spray from
    # everywhere else.
    cache.delete(_login_keys(request, username)[0])


# ─── helpers ─────────────────────────────────────────────────────────────────
def _json(request):
    """The JSON object body, or None when it is not valid JSON or not an
    object (a string or list body used to crash the callers, #373)."""
    try:
        data = json.loads(request.body or b"{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _profile(user) -> UserProfile:
    prof, _ = UserProfile.objects.get_or_create(user=user)
    return prof


def _methods(profile: UserProfile, user) -> list[str]:
    """Which second factors this user can actually use, in offer order."""
    methods: list[str] = []
    if profile.mfa_totp_confirmed and (profile.secrets or {}).get("totp"):
        methods.append("totp")
    if profile.mfa_email and user.email:
        methods.append("email")
    return methods


def _mask_email(email: str) -> str:
    name, _, domain = email.partition("@")
    if not domain:
        return email
    head = name[0] if name else ""
    return f"{head}{'•' * max(len(name) - 1, 1)}@{domain}"


def _gen_code() -> str:
    return f"{pysecrets.randbelow(1_000_000):06d}"


# One step either side of now, as before; a code is good for ~90 s at most.
TOTP_WINDOW = 1


def _totp_consume(profile: UserProfile, secret: str, code: str) -> bool:
    """Check ``code`` against ``secret`` and burn its time step.

    A code is accepted once: a step at or before the last accepted one is
    refused, so a code seen over a shoulder or kept in a log can't be replayed
    inside its window (#320). The profile row is locked for the check so two
    concurrent attempts with the same code can't both pass.
    """
    import pyotp
    from pyotp.utils import strings_equal

    if not secret or not code:
        return False
    totp = pyotp.TOTP(secret)
    now = datetime.now(UTC)
    base = totp.timecode(now)
    with transaction.atomic():
        row = UserProfile.objects.select_for_update().get(pk=profile.pk)
        last = row.totp_last_used_step
        for offset in range(-TOTP_WINDOW, TOTP_WINDOW + 1):
            step = base + offset
            if last is not None and step <= last:
                continue
            if strings_equal(code, totp.at(now, offset)):
                row.totp_last_used_step = step
                row.save(update_fields=["totp_last_used_step"])
                profile.totp_last_used_step = step
                return True
    return False


def _enrolling_user(request):
    """Who may enrol an authenticator right now: the signed-in user, or the
    account behind a pending login that requires enrolment (#320). Returns
    ``(user, pending)`` - ``pending`` is None for a signed-in user - or
    ``(None, None)`` when nobody may."""
    if request.user.is_authenticated:
        return request.user, None
    pending = request.session.get(SESSION_KEY)
    if not pending or not pending.get("enrol") or pending.get("exp", 0) < time.time():
        return None, None
    user = User.objects.filter(id=pending["user_id"], is_active=True).first()
    if user is None:
        return None, None
    return user, pending


# Django backends that deliver nothing: with one of these and no deployment
# SMTP host there is no deployment relay to send through.
_NON_DELIVERING_BACKENDS = frozenset({
    "django.core.mail.backends.console.EmailBackend",
    "django.core.mail.backends.dummy.EmailBackend",
    "django.core.mail.backends.filebased.EmailBackend",
    "django.core.mail.backends.locmem.EmailBackend",
})


def deployment_relay_configured() -> bool:
    """Whether the deployment can send mail itself: an SMTP host in the
    deployment email settings, or a delivering ``EMAIL_BACKEND``."""
    from core.models import DeploymentSettings

    if DeploymentSettings.load().smtp_host:
        return True
    return settings.EMAIL_BACKEND not in _NON_DELIVERING_BACKENDS


def mail_tenant_for(user, tenant):
    """The tenant whose own mail relay may carry a sign-in secret for
    ``user`` - an invite or reset link, a sign-in code - else ``None``, the
    deployment relay.

    A tenant's admin runs that tenant's relay and can read what passes
    through it. So only an account that works in that tenant alone, and is
    no deployment admin, gets its links and codes that way; anyone else's
    go through the deployment relay, so a tenant admin cannot take the
    account over from the relay's log. When the deployment has no relay of
    its own, ``tenant``'s relay carries them anyway, so an install that only
    set up tenant mail keeps delivering.
    ``tenant`` may be a Tenant or its id; the same kind comes back.
    """
    if tenant is None or user is None:
        return None
    if _tenant_local(user, tenant):
        return tenant
    return None if deployment_relay_configured() else tenant


def _tenant_local(user, tenant) -> bool:
    """``user`` works in ``tenant`` alone and is no deployment admin."""
    if user.is_superuser:
        return False
    from .permissions import can_grant_superuser, can_manage_deployment, user_tenants

    if can_manage_deployment(user) or can_grant_superuser(user):
        return False
    tid = getattr(tenant, "pk", tenant)
    reach = set(user_tenants(user).values_list("pk", flat=True))
    return reach == {tid}


def _send_email_code(user, code: str) -> None:
    from core import email as ek

    # No active tenant at login time - best-effort: the user's last tenant's
    # SMTP override when that tenant is all the account reaches or the
    # deployment has no relay, else the deployment relay (mail_tenant_for).
    profile = getattr(user, "profile", None)
    ek.send_mail(code_mail(code), [user.email], tenant=mail_tenant_for(
        user, profile.current_tenant_id if profile else None))


def code_mail(code: str, *, name: str = ""):
    """The mail with a sign-in code. No link: nobody should get used to one."""
    from core import email as ek

    name = name or _deployment_name()
    return ek.compose(
        f"{name} sign-in code: {code}", "Enter this code to finish signing in:",
        ek.Part(ek.code_line(code), code),
        ek.small(f"It works for {EMAIL_CODE_TTL // 60} minutes. If you didn't try to sign in, "
                 "somebody knows your password: change it."),
        title="Your sign-in code", kicker="Sign-in", name=name,
        why="Somebody signed in to your account with the right password.")


def _begin_email_challenge(request, user) -> None:
    pending = request.session.get(SESSION_KEY) or {}
    pending["email_code"] = _gen_code()
    pending["email_exp"] = time.time() + EMAIL_CODE_TTL
    pending["email_sent_at"] = time.time()
    request.session[SESSION_KEY] = pending
    request.session.modified = True
    _send_email_code(user, pending["email_code"])


# ─── login / verify / logout ─────────────────────────────────────────────────
@require_POST
def login_api(request):
    if request.user.is_authenticated:
        return JsonResponse({"ok": True})
    data = _json(request)
    if data is None:
        return HttpResponseBadRequest("invalid JSON")
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    # Lockout after repeated password failures (brute-force guard), per
    # client and account - see _login_keys.
    # The attempt is counted before the password is checked, so parallel
    # requests cannot slip past the limit; a failure keeps its count.
    if not _reserve_login_attempt(request, username):
        return JsonResponse(
            {"detail": "Too many failed attempts. Try again later."}, status=429
        )
    user = authenticate(request, username=username, password=password)
    if user is None:
        return JsonResponse(
            {"detail": "Invalid username or password."}, status=400
        )
    # The right password is not a failure: give its slots back.
    _release_login_attempt(request, username)
    if not user.is_active:
        return JsonResponse({"detail": "This account is disabled."}, status=400)

    _clear_login_failures(request, username)
    profile = _profile(user)
    methods = _methods(profile, user)
    # A confirmed authenticator is always asked for, whether an admin requires
    # two-factor sign-in or the user enrolled it themselves.
    if profile.require_mfa or profile.mfa_totp_confirmed:
        request.session[SESSION_KEY] = {
            "user_id": user.id,
            "exp": time.time() + MFA_PENDING_TTL,
            "methods": methods,
            # No usable factor (no email, no authenticator yet): the password
            # is accepted but the session is only finalised once an
            # authenticator is enrolled - never a plain sign-in (#320).
            "enrol": not methods,
            # Remember which backend authenticated so the post-MFA login() can
            # name it - required once >1 AUTHENTICATION_BACKENDS exist (LDAP).
            "backend": getattr(user, "backend", None),
        }
        request.session.modified = True
        if "email" in methods:
            _begin_email_challenge(request, user)
        return JsonResponse(
            {
                "mfa_required": True,
                "methods": methods,
                "enrol_required": not methods,
                "email_hint": _mask_email(user.email)
                if "email" in methods
                else None,
            }
        )

    auth_login(request, user)
    return JsonResponse({"ok": True})


@require_POST
def mfa_verify_api(request):
    pending = request.session.get(SESSION_KEY)
    if not pending or pending.get("exp", 0) < time.time():
        request.session.pop(SESSION_KEY, None)
        return JsonResponse(
            {"detail": "Your sign-in session expired - start again."}, status=400
        )
    data = _json(request) or {}
    method = data.get("method")
    code = (data.get("code") or "").strip()
    if method not in pending.get("methods", []):
        return JsonResponse(
            {"detail": "Unsupported verification method."}, status=400
        )
    user = User.objects.filter(id=pending["user_id"]).first()
    if user is None or not user.is_active:
        request.session.pop(SESSION_KEY, None)
        return JsonResponse({"detail": "Account not available."}, status=400)

    # Per-account lockout - independent of the pending blob, so re-authing with
    # the (known) password doesn't hand out a fresh batch of guesses.
    if not _reserve_mfa_attempt(user):
        request.session.pop(SESSION_KEY, None)
        return JsonResponse(
            {"detail": "Too many incorrect codes - try again later."}, status=429
        )

    ok = False
    if method == "email":
        ok = bool(
            code
            and code == pending.get("email_code")
            and pending.get("email_exp", 0) >= time.time()
        )
    elif method == "totp":
        profile = _profile(user)
        ok = _totp_consume(profile, (profile.secrets or {}).get("totp"), code)

    if not ok:
        # Cap guesses per pending login so the 6-digit OTP / TOTP window can't be
        # brute-forced by someone who already has the password. Burn the pending
        # blob on lockout - they must restart (and re-enter the password).
        attempts = pending.get("attempts", 0) + 1
        if attempts >= MAX_MFA_ATTEMPTS:
            request.session.pop(SESSION_KEY, None)
            return JsonResponse(
                {"detail": "Too many incorrect codes - please sign in again."},
                status=429,
            )
        pending["attempts"] = attempts
        request.session[SESSION_KEY] = pending
        request.session.modified = True
        return JsonResponse({"detail": "Incorrect or expired code."}, status=400)

    _clear_mfa_failures(user)
    backend = pending.get("backend") or "django.contrib.auth.backends.ModelBackend"
    request.session.pop(SESSION_KEY, None)
    auth_login(request, user, backend=backend)
    if method == "totp":
        prove.signed_in_with_totp(request, user)
    return JsonResponse({"ok": True})


@require_POST
def mfa_resend_api(request):
    pending = request.session.get(SESSION_KEY)
    if (
        not pending
        or pending.get("exp", 0) < time.time()
        or "email" not in pending.get("methods", [])
    ):
        return JsonResponse({"detail": "Nothing to resend."}, status=400)
    # Cooldown so the resend endpoint can't be used to email-bomb the user.
    waited = time.time() - pending.get("email_sent_at", 0)
    if waited < RESEND_COOLDOWN:
        return JsonResponse(
            {"detail": f"Please wait {int(RESEND_COOLDOWN - waited)}s before "
                       "requesting another code."},
            status=429,
        )
    user = User.objects.filter(id=pending["user_id"]).first()
    if user is None:
        return JsonResponse({"detail": "Account not found."}, status=400)
    _begin_email_challenge(request, user)
    return JsonResponse({"ok": True})


@require_POST
def logout_api(request):
    auth_logout(request)
    return JsonResponse({"ok": True})


# ─── Invite / set-your-own-password (GDPR-friendly account creation) ──────────
class NoAddress(ValueError):
    """A link can't be mailed: Danbyte doesn't know its own address, and what
    the request says it is can't be trusted."""

    def __init__(self):
        super().__init__(
            "Danbyte doesn't know its own address, so it can't mail a link. An "
            "administrator sets it under Settings, Email.")


def link_base(request) -> str:
    """The address a mailed link starts with: the install's own, else the one
    the administrator's browser uses, only when its host is named in
    ALLOWED_HOSTS. Never any other Host header: the link carries a token, and
    would lead it wherever the header says."""
    from core.public_url import public_url, request_origin

    base = public_url() or request_origin(request)
    if not base:
        raise NoAddress()
    return base


def build_set_password_url(request, user) -> str:
    """A one-time set-password link for ``user``. The token is Django's signed
    password-reset token (tied to the current password hash + last_login), so it
    self-invalidates once the password is set."""
    from django.contrib.auth.tokens import default_token_generator
    from django.utils.encoding import force_bytes
    from django.utils.http import urlsafe_base64_encode

    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    return f"{link_base(request)}/set-password?uid={uid}&token={token}"


def invite_mail(username: str, url: str, *, known: bool = False, name: str = ""):
    """The mail with the one-time link. ``known``: the account was used before,
    so it is a new password and not an invitation."""
    from django.conf import settings

    from core import email as ek

    name = name or _deployment_name()
    days = max(1, settings.PASSWORD_RESET_TIMEOUT // 86400)
    works = (f"The link works once, for {days} day{'s' if days != 1 else ''}. If you weren't "
             "expecting this, you can ignore this email.")
    if known:
        subject = f"Choose a new password for {name}"
        lead = (f"An administrator sent you this link to choose a new password for your {name} "
                "account. Your password stays as it is until you do.")
        why, kicker = "An administrator asked for a new password for your account.", "Password"
    else:
        subject = f"You've been invited to {name}"
        lead = f"An administrator created a {name} account for you. Choose a password to use it."
        why, kicker = "An account was created with this address.", "Invitation"
    # The link starts with the base the caller chose, so the button is whole.
    base, _slash, path = url.partition("/set-password")
    return ek.compose(
        subject, lead, ek.facts([("Username", username), ("Danbyte", base)]),
        path=f"/set-password{path}", action="Choose your password", base=base,
        after=(ek.small(works),), why=why, kicker=kicker, name=name)


def _deployment_name() -> str:
    from core.models import DeploymentSettings

    return DeploymentSettings.load().deployment_name or "Danbyte"


def send_invite_email(request, user) -> None:
    """Email a new user a link to choose their own password. The admin never
    sets or sees a credential - the account stays login-disabled until the user
    follows the link. :class:`NoAddress` when no link can be made."""
    # The inviting admin acts inside a tenant - use its SMTP override for an
    # account that works in that tenant alone, or when the deployment has no
    # relay of its own (mail_tenant_for).
    from api.views import _get_active_tenant
    from core import email as ek

    mail = invite_mail(user.get_username(), build_set_password_url(request, user),
                       known=user.last_login is not None or user.has_usable_password())
    ek.send_mail(mail, [user.email], tenant=mail_tenant_for(user, _get_active_tenant(request)))
    from audit import access

    access.note(access.USER, user, "link_to_choose_a_password", "sent")


@require_POST
def set_password_api(request):
    """Finish an invite (or a reset): validate the signed token and set the
    user's chosen password. Not authenticated - the token *is* the auth."""
    from django.contrib.auth.password_validation import validate_password
    from django.contrib.auth.tokens import default_token_generator
    from django.core.exceptions import ValidationError
    from django.utils.encoding import force_str
    from django.utils.http import urlsafe_base64_decode

    data = _json(request) or {}
    uidb64 = data.get("uid") or ""
    token = data.get("token") or ""
    password = data.get("password") or ""

    try:
        uid = force_str(urlsafe_base64_decode(uidb64))
        user = User.objects.get(pk=uid)
    except (ValueError, TypeError, User.DoesNotExist):
        user = None
    if user is None or not default_token_generator.check_token(user, token):
        return JsonResponse(
            {"detail": "This link is invalid or has expired."}, status=400
        )
    # The token hash doesn't cover is_active, so a link sent before an admin
    # disabled the account is still valid. It must not sign the account back
    # on, and setting a password never changes the active flag (#322).
    if not user.is_active:
        return JsonResponse({"detail": "This account is disabled."}, status=400)
    try:
        validate_password(password, user)
    except ValidationError as exc:
        return JsonResponse({"detail": " ".join(exc.messages)}, status=400)

    user.set_password(password)
    from audit.context import by_the_owner

    with by_the_owner(user, "Password set through an emailed link"):
        user.save(update_fields=["password"])
    return JsonResponse({"ok": True, "username": user.get_username()})


# ─── TOTP enrolment (preferences page, or a pending login that requires it) ──
@require_POST
def totp_setup_api(request):
    user, _ = _enrolling_user(request)
    if user is None:
        return JsonResponse({"detail": "Authentication required."}, status=401)
    import pyotp

    from core.models import DeploymentSettings

    profile = _profile(user)
    secret = pyotp.random_base32()
    sec = dict(profile.secrets or {})
    sec["totp_pending"] = secret
    profile.secrets = sec
    profile.save(update_fields=["secrets"])

    issuer = DeploymentSettings.load().deployment_name or "Danbyte"
    label = user.email or user.get_username()
    uri = pyotp.TOTP(secret).provisioning_uri(name=label, issuer_name=issuer)
    return JsonResponse({"secret": secret, "otpauth_uri": uri})


@require_POST
def totp_confirm_api(request):
    user, pending_login = _enrolling_user(request)
    if user is None:
        return JsonResponse({"detail": "Authentication required."}, status=401)
    data = _json(request) or {}
    code = (data.get("code") or "").strip()
    profile = _profile(user)
    pending = (profile.secrets or {}).get("totp_pending")
    if not pending:
        return JsonResponse({"detail": "Start TOTP setup first."}, status=400)
    if not _reserve_mfa_attempt(user):
        request.session.pop(SESSION_KEY, None)
        return JsonResponse(
            {"detail": "Too many incorrect codes - try again later."}, status=429
        )
    # The confirming code is consumed too, so it can't be replayed at the
    # sign-in that follows.
    if not _totp_consume(profile, pending, code):
        if pending_login is not None:
            # Same guess cap as the verify step: the pending login is burnt
            # when it's reached.
            attempts = pending_login.get("attempts", 0) + 1
            if attempts >= MAX_MFA_ATTEMPTS:
                request.session.pop(SESSION_KEY, None)
                return JsonResponse(
                    {"detail": "Too many incorrect codes - please sign in again."},
                    status=429,
                )
            pending_login["attempts"] = attempts
            request.session[SESSION_KEY] = pending_login
            request.session.modified = True
        return JsonResponse(
            {"detail": "Incorrect code - check your authenticator."}, status=400
        )
    sec = dict(profile.secrets or {})
    sec["totp"] = pending
    sec.pop("totp_pending", None)
    profile.secrets = sec
    profile.mfa_totp_confirmed = True
    profile.save(update_fields=["secrets", "mfa_totp_confirmed"])
    _clear_mfa_failures(user)
    if pending_login is not None:
        backend = pending_login.get("backend") or "django.contrib.auth.backends.ModelBackend"
        request.session.pop(SESSION_KEY, None)
        auth_login(request, user, backend=backend)
        prove.signed_in_with_totp(request, user)
    return JsonResponse({"ok": True})


@require_POST
def totp_disable_api(request):
    """Remove the authenticator. Needs the account password or a current code
    - holding a signed-in session is not enough (#320) - and never removes
    the only second factor of an account that requires one."""
    if not request.user.is_authenticated:
        return JsonResponse({"detail": "Authentication required."}, status=401)
    user = request.user
    profile = _profile(user)
    data = _json(request) or {}
    password = data.get("password") or ""
    code = (data.get("code") or "").strip()

    if (
        profile.require_mfa
        and profile.mfa_totp_confirmed
        and "email" not in _methods(profile, user)
    ):
        return JsonResponse(
            {"detail": "Two-factor sign-in is required on this account and the "
                       "authenticator is its only second factor. Add an email "
                       "address first, or ask an administrator."},
            status=400,
        )
    if not _reserve_mfa_attempt(user):
        return JsonResponse(
            {"detail": "Too many incorrect attempts - try again later."}, status=429
        )

    ok = bool(code) and _totp_consume(profile, (profile.secrets or {}).get("totp"), code)
    if not ok and password:
        who = authenticate(request, username=user.get_username(), password=password)
        ok = who is not None and who.pk == user.pk
    if not ok:
        return JsonResponse(
            {"detail": "Enter your password or a current authenticator code."},
            status=400,
        )
    _clear_mfa_failures(user)

    sec = dict(profile.secrets or {})
    sec.pop("totp", None)
    sec.pop("totp_pending", None)
    profile.secrets = sec
    profile.mfa_totp_confirmed = False
    profile.save(update_fields=["secrets", "mfa_totp_confirmed"])
    return JsonResponse({"ok": True})
