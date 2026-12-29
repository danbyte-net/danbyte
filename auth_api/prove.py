"""Prove it's you: a fresh sign of life before a stored secret is shown.

A signed-in browser is not enough to read a password: somebody may have sat
down at it, or hold a copy of its cookie. So every endpoint that shows a
stored secret calls :func:`require_proof`, which passes only in the five
minutes (or what the install says) after the person proved it in this same
browser session:

* with a code, when this session signed in with an authenticator;
* else with the password, checked wherever the account's password lives (here
  or in the directory);
* else, for an account of an identity provider, with a fresh sign-in there.

Wrong tries feed the sign-in's own counters. A proof belongs to a session of
the browser: an API token, the assistant, a script and a scheduled job have
none and can get none, whoever they act for. One way is left open for push
tools, and has to be opened per token: :func:`require_reader`.

The authenticator counts only when this session signed in with it. Enrolling
one takes no more than the session itself, so a stranger at the keyboard could
otherwise enrol their own and prove it's them.

An install can ask less often, or not at all (:func:`needed`). That changes what a
person is asked and nothing else: rights, a token's switch, accepted host keys, whose
a login is and the change log are looked at in other places and stay.
"""
from __future__ import annotations

import hashlib
import logging
import secrets
import time

from django.conf import settings
from django.contrib.auth import authenticate
from django.http import HttpResponseRedirect, JsonResponse
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import PermissionDenied, Throttled, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.json_body import text_or_empty

from .token_auth import ApiTokenAuthentication

log = logging.getLogger(__name__)

#: How long a sign-in started at the identity provider may take, and the longest
#: a proof counts for one's own account and for this setting itself. Elsewhere it
#: is what the install says (:func:`lasts`).
SECONDS = 300
#: How long the same proof lets somebody use a login of their own.
LATELY = 12 * 3600
#: And how long one lets somebody accept further host keys, once it was used for
#: one: adding machines is work for a morning, not for five minutes.
KEYS_SECONDS = 30 * 60
KEYS_KEY = "proved_for_keys"
#: The proof in the session: ``{"user", "at"}``.
KEY = "proved"
#: Which authenticator this session signed in with (a fingerprint).
TOTP_KEY = "signed_in_with_totp"
#: A sign-in at the identity provider that was started as a proof.
SSO_KEY = "prove_sso"
#: The browser that started it. The session alone doesn't tell: whoever copied its
#: cookie can start one and have the person themselves finish it.
SSO_COOKIE = "danbyte_prove"
#: Why the last one failed, for the page that asked.
SAID_KEY = "prove_said"
#: Clock difference allowed between here and the identity provider.
SKEW = 60

BROWSER_ONLY = "This works only in a browser, after you confirm it's you."
TOKEN_MAY_NOT = (
    "This API token may not read saved passwords and keys. A user who may reveal them can allow it "
    "under Preferences, API tokens."
)


# ─── when it asks ────────────────────────────────────────────────────────────
# The one place that decides (Settings → Security → Confirm it's you). What asks says
# what for; nothing else reads the setting (monitoring.tests_prove_choices).

#: A stored secret is shown, or sent somewhere new.
SECRET = "secret"
#: Somebody uses a login of their own at a machine they agreed to before.
LOGIN = "login"
#: The person's own authenticator, and this setting. Asks whatever is chosen.
ACCOUNT = "account"

_ASKS = {"always": {SECRET, LOGIN, ACCOUNT}, "secrets": {SECRET, ACCOUNT}, "off": {ACCOUNT}}


def _rules():
    from core.models import DeploymentSettings

    return DeploymentSettings.load()


def needed(what: str = SECRET) -> bool:
    return what in _ASKS.get(_rules().prove_ask, _ASKS["always"])


def lasts(what: str = SECRET) -> int:
    """Seconds one proof counts for ``what``."""
    if what == LOGIN:
        return LATELY
    seconds = 60 * min(max(_rules().prove_minutes, 1), 60)
    return min(seconds, SECONDS) if what == ACCOUNT else seconds


def passes(session, user_id, what: str = SECRET) -> bool:
    """Whether ``user_id`` may go on with ``what`` in this browser session."""
    return not needed(what) or bool(proved_within(session, user_id, lasts(what)))


def counts(what: str = SECRET, keys: bool = False) -> str:
    """How long the next proof counts, for the question."""
    n = lasts(what) // 60
    said = "five minutes" if n == 5 else "a minute" if n == 1 else f"{n} minutes"
    more = f", and for {KEYS_SECONDS // 60} for more host keys," \
        if keys and lasts(what) < KEYS_SECONDS else ","
    return f"It counts for {said}{more} in this browser only."


# ─── the check ───────────────────────────────────────────────────────────────


def in_browser(request) -> bool:
    """Whether a person is asking from a signed-in browser. ``via`` tells the
    assistant's in-process calls apart, which act for a person too."""
    from audit.context import current_via

    return (
        isinstance(getattr(request, "successful_authenticator", None), SessionAuthentication)
        and request.auth is None
        and current_via() in ("", "ui")
        and not request.META.get("HTTP_AUTHORIZATION")
    )


def keep_for_this(request) -> None:
    """Whoever sent ``request`` passed :func:`require_reader` for all of what it
    is about to do: the rest of it doesn't ask again. For work made of many
    writes (an import), and in a background run for what was asked when it was
    started. Never set from anything a client sends."""
    request._request.asked_already = True


def asked_already(request) -> bool:
    return getattr(getattr(request, "_request", request), "asked_already", False) is True


def wants_proof(exc) -> bool:
    """Whether ``exc`` is the refusal a person can answer. What reports errors
    row by row has to let it through, or nobody ever asks."""
    return isinstance(exc, PermissionDenied) and isinstance(exc.detail, dict) \
        and exc.detail.get("code") == "proof_required"


def require_browser(request) -> None:
    if not in_browser(request):
        raise PermissionDenied({"detail": BROWSER_ONLY, "code": "browser_only"})


def proved_within(session, user_id, seconds: int) -> int:
    """How many of ``seconds`` are left since ``user_id`` proved it in this
    browser session; 0 when over, or never."""
    proof = session.get(KEY) if session is not None else None
    if not isinstance(proof, dict) or proof.get("user") != user_id:
        return 0
    age = time.time() - float(proof.get("at") or 0)
    return int(seconds - age) if 0 <= age < seconds else 0


def seconds_left(request) -> int:
    return proved_within(request.session, request.user.pk, lasts())


def asks(to: str = "", what: str = SECRET, keys: bool = False) -> PermissionDenied:
    """The refusal the browser answers with its dialog. ``to`` ends the line
    that says what it is for ("To …")."""
    return PermissionDenied({
        "detail": "Confirm it's you first.", "code": "proof_required", "to": to,
        "counts": counts(what, keys)})


def require_proof(request, to: str = "", what: str = SECRET) -> None:
    """Pass, or refuse with a code the browser answers with its dialog. It takes
    a person in the browser also where nothing is asked."""
    require_browser(request)
    if not passes(request.session, request.user.pk, what):
        raise asks(to, what)


def proved_for_keys(session, user_id) -> bool:
    """Whether the next host key may be accepted without another question: the
    proof is fresh, or one that already served to accept a key is under half an
    hour old. For nothing else (:data:`KEYS_SECONDS`)."""
    if passes(session, user_id):
        return True
    kept = session.get(KEYS_KEY) if session is not None else None
    return isinstance(kept, dict) and kept.get("user") == user_id \
        and 0 <= time.time() - float(kept.get("at") or 0) < KEYS_SECONDS


def used_for_keys(session, user_id) -> None:
    """A key was accepted on the strength of a fresh proof: that one lasts
    longer for the next keys, counted from when it was given."""
    if proved_within(session, user_id, lasts()):
        session[KEYS_KEY] = dict(session[KEY])


def require_reader(request, to: str = "see a stored secret") -> None:
    """:func:`require_proof`, or an API token that was allowed to read stored
    secrets. For the secrets a push tool has to place - a login, a pre-shared
    key, a keychain - and never for a personal login. The endpoint still asks
    whether the token's user may reveal this one."""
    if asked_already(request):
        return
    if isinstance(getattr(request, "successful_authenticator", None), ApiTokenAuthentication):
        if not token_reads_secrets(request.auth):
            raise PermissionDenied({"detail": TOKEN_MAY_NOT, "code": "token_no_secrets"})
        return
    require_proof(request, to)


def token_reads_secrets(token) -> bool:
    """Whether this token reads stored secrets now: allowed to, made by a
    person for a tool (not for a script run), writing live, on an install that
    lets tokens."""
    from core.models import DeploymentSettings

    from . import write_modes

    return bool(token.reads_secrets and token.kind == "user" and token.mode == write_modes.FULL
                and DeploymentSettings.load().tokens_may_read_secrets)


def reader(request) -> dict:
    """For the change log: which token read it, or nothing for a person."""
    if isinstance(getattr(request, "successful_authenticator", None), ApiTokenAuthentication):
        return {"token": f"{request.auth.name} ({request.auth.prefix}…)"}
    return {}


def mark(session, user, at: float | None = None) -> None:
    session[KEY] = {"user": user.pk, "at": at or time.time()}
    session.pop(SAID_KEY, None)


def refusal(request, user):
    """For the plain Django views about one's own account: ``None`` when
    ``user`` proved it in this session, else the answer the browser asks at."""
    if passes(request.session, user.pk, ACCOUNT):
        return None
    return JsonResponse({"detail": "Confirm it's you to change this.", "code": "proof_required",
                         "to": "change your authenticator", "counts": counts(ACCOUNT)},
                        status=403)


# ─── how ─────────────────────────────────────────────────────────────────────


def _totp_print(user, secret: str) -> str:
    return salted_hmac("danbyte.prove.totp", f"{user.pk}:{secret}").hexdigest()


def signed_in_with_totp(request, user) -> None:
    """Called by the sign-in once a code was accepted for this session."""
    from .login_api import _profile

    secret = (_profile(user).secrets or {}).get("totp")
    if secret:
        request.session[TOTP_KEY] = _totp_print(user, secret)


def method(request) -> tuple[str, object | None]:
    """``(how, identity provider)`` this person proves it: ``totp``,
    ``password``, ``sso`` or "" when nothing is left to prove it with."""
    from .login_api import _profile

    user, profile = request.user, _profile(request.user)
    secret = (profile.secrets or {}).get("totp") if profile.mfa_totp_confirmed else ""
    if secret and constant_time_compare(
            str(request.session.get(TOTP_KEY) or ""), _totp_print(user, secret)):
        return "totp", None
    if profile.auth_source == "sso" and profile.sso_subject:
        provider = profile.sso_provider
        return ("sso", provider) if provider is not None and provider.enabled else ("", None)
    if profile.auth_source == "ldap" or user.has_usable_password():
        return "password", None
    return "", None


class ProveView(APIView):
    """``GET``: how to prove it and how long the last proof still counts.
    ``POST {password}`` or ``{code}``: prove it. ``POST {ticket}``: what a SAML
    sign-in brought back to the browser that asked for it."""

    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]

    def _state(self, request):
        how, provider = method(request)
        return {"method": how, "provider": provider.name if provider else "",
                "seconds_left": seconds_left(request),
                "said": "" if seconds_left(request) else SAID.get(
                    request.session.get(SAID_KEY, ""), "")}

    @extend_schema(tags=["auth"], request=None, responses=OpenApiTypes.OBJECT,
                   summary="How the signed-in person proves it's them")
    def get(self, request):
        require_browser(request)
        return Response(self._state(request))

    @extend_schema(tags=["auth"], request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT,
                   summary="Prove it's you, for five minutes in this browser session")
    def post(self, request):
        require_browser(request)
        how, _provider = method(request)
        data = request.data if isinstance(request.data, dict) else {}
        if data.get("ticket"):
            _finish_ticket(request, str(data["ticket"]))
            return Response(self._state(request))
        if how == "password":
            self._password(request, data.get("password"))
        elif how == "totp":
            self._code(request, data.get("code"))
        elif how == "sso":
            raise ValidationError({"detail": "Sign in again at your identity provider."})
        else:
            raise PermissionDenied({
                "detail": "This account has no password or authenticator to confirm it's you. "
                          "Ask an administrator to add one.", "code": "no_method"})
        mark(request.session, request.user)
        return Response(self._state(request))

    @staticmethod
    def _password(request, password) -> None:
        from . import login_api

        name = request.user.get_username()
        password = text_or_empty(password)
        if not password:
            raise ValidationError({"password": ["Type your password."]})
        if not login_api._reserve_login_attempt(request, name):
            raise Throttled(detail="Too many wrong tries. Try again later.")
        who = authenticate(request._request, username=name, password=password)
        if who is None or who.pk != request.user.pk or not who.is_active:
            raise ValidationError({"password": ["That's not your password."]})
        login_api._release_login_attempt(request, name)
        login_api._clear_login_failures(request, name)

    @staticmethod
    def _code(request, code) -> None:
        from . import login_api

        code = text_or_empty(str(code or "")).replace(" ", "")
        if not code:
            raise ValidationError({"code": ["Type the code."]})
        if not login_api._reserve_mfa_attempt(request.user):
            raise Throttled(detail="Too many wrong tries. Try again later.")
        profile = login_api._profile(request.user)
        if not login_api._totp_consume(profile, (profile.secrets or {}).get("totp"), code):
            raise ValidationError({"code": ["That code isn't right, or was used already."]})
        login_api._clear_mfa_failures(request.user)


# ─── a fresh sign-in at the identity provider ────────────────────────────────
# Opened in a window of its own. It never signs anybody in: it only confirms
# that the account this session belongs to signed in there just now.


#: What can go wrong, by the code our page is opened with. The page has the same
#: words (``routes/confirmed.tsx``): it shows none that a link brings along.
SAID = {
    "sign_in": "Sign in to Danbyte first.",
    "not_sso": "This account doesn't sign in through an identity provider.",
    "provider": "The identity provider can't be asked now. Tell an administrator if it stays so.",
    "refused": "The identity provider didn't confirm it.",
    "not_here": "This wasn't started in this browser, or took too long. Try again.",
    "no_auth_time": "The identity provider doesn't say when you signed in, so this can't be "
                    "confirmed. Ask an administrator to add the auth_time claim.",
    "not_fresh": "The identity provider didn't ask you to sign in again.",
    "somebody_else": "You signed in there as another user.",
}
NOT_HERE = SAID["not_here"]


def _done(problem: str = "") -> HttpResponseRedirect:
    """To our page, with one of :data:`SAID` or nothing."""
    return HttpResponseRedirect("/confirmed" + (f"?problem={problem}" if problem else ""))


def _failed(request, problem: str) -> HttpResponseRedirect:
    """The same, and the window that asked hears of it."""
    request.session[SAID_KEY] = problem
    return _done(problem)


def start_sso(request):
    """``GET /api/auth/prove/sso/``: off to the identity provider, asking for
    a sign-in even when it still knows the browser."""
    from .models import IdentityProvider, SamlLoginState
    from .saml import SamlError, build_authn_request_redirect
    from .sso import SsoError, build_authorize_url, new_pkce_pair
    from .sso_api import _acs_uri, _base_url, _callback_uri

    if request.method != "GET" or not request.user.is_authenticated:
        return _done("sign_in")
    how, provider = method(request)
    if how != "sso":
        return _done("not_sso")
    started = {"user": request.user.pk, "provider": str(provider.pk), "at": time.time()}
    try:
        if provider.protocol == IdentityProvider.Protocol.SAML:
            url, request_id = build_authn_request_redirect(
                provider, _acs_uri(request, provider.slug), _base_url(request),
                relay_state=provider.slug, force=True)
            SamlLoginState.objects.create(
                request_id=request_id, provider=provider, proof_user=request.user)
            started["request_id"] = request_id
        else:
            state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
            verifier, challenge = new_pkce_pair()
            started.update(state=state, nonce=nonce, verifier=verifier)
            url = build_authorize_url(
                provider, _callback_uri(request, provider.slug), state, nonce, challenge,
                fresh=True)
    except (SamlError, SsoError) as exc:
        log.warning("prove it's you: %s can't be asked: %s", provider.slug, exc)
        return _failed(request, "provider")
    browser = secrets.token_urlsafe(32)
    started["browser"] = _digest(browser)
    request.session[SSO_KEY] = started
    request.session.pop(SAID_KEY, None)
    answer = HttpResponseRedirect(url)
    answer.set_cookie(SSO_COOKIE, browser, max_age=SECONDS, path="/api/auth/", httponly=True,
                      samesite="Lax", secure=settings.SESSION_COOKIE_SECURE)
    return answer


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _started(request, provider=None) -> dict | None:
    """What this browser, in this session, started for the person it still
    belongs to, not too long ago."""
    kept = request.session.get(SSO_KEY)
    if (not isinstance(kept, dict) or not request.user.is_authenticated
            or kept.get("user") != request.user.pk
            or (provider is not None and kept.get("provider") != str(provider.pk))
            or not kept.get("browser")
            or not constant_time_compare(
                kept["browser"], _digest(request.COOKIES.get(SSO_COOKIE) or ""))
            or time.time() - float(kept.get("at") or 0) > SECONDS):
        return None
    return kept


def is_oidc_answer(request) -> bool:
    kept = request.session.get(SSO_KEY)
    state = request.GET.get("state") or ""
    return bool(isinstance(kept, dict) and kept.get("state") and state
                and constant_time_compare(str(kept["state"]), state))


def finish_oidc(request, provider):
    """The provider's answer to a proof (``sso_callback`` hands it over)."""
    from .sso import SsoError, _subject, exchange_code
    from .sso_api import _callback_uri

    kept = _started(request, provider)
    request.session.pop(SSO_KEY, None)
    if kept is None:
        return _done("not_here")
    if request.GET.get("error"):
        return _failed(request, "refused")
    try:
        claims = exchange_code(provider, request.GET.get("code") or "",
                               _callback_uri(request, provider.slug),
                               kept["nonce"], kept["verifier"])
    except SsoError as exc:
        log.warning("prove it's you: %s: %s", provider.slug, exc)
        return _failed(request, "refused")
    problem = _same_person(request.user, provider, _subject(claims))
    if not problem:
        at = claims.get("auth_time")
        if isinstance(at, bool) or not isinstance(at, int | float):
            problem = "no_auth_time"
        elif not kept["at"] - SKEW <= at <= time.time() + SKEW:
            problem = "not_fresh"
    if problem:
        return _failed(request, problem)
    mark(request.session, request.user)
    return _done()


def _same_person(user, provider, subject: str) -> str:
    profile = user.profile
    if (not subject or not profile.sso_subject or profile.sso_provider_id != provider.pk
            or not constant_time_compare(profile.sso_subject, subject)):
        return "somebody_else"
    return ""


def finish_saml(row, provider, claims: dict, authn_at):
    """The provider's answer to a SAML proof. It arrives without this
    browser's session (a cross-site POST) and could come from any browser, so
    nothing is proved yet: our page hands the ticket in, and only the browser
    and session that asked can (:func:`_finish_ticket`)."""
    from .sso import _subject

    problem = _same_person(row.proof_user, provider, _subject(claims))
    if not problem and (authn_at is None or not (
            row.created_at.timestamp() - SKEW <= authn_at.timestamp() <= time.time() + SKEW)):
        problem = "not_fresh"
    if problem:
        return _done(problem)
    ticket = secrets.token_urlsafe(32)
    row.proof_at, row.proof_ticket = timezone.now(), _digest(ticket)
    row.save(update_fields=["proof_at", "proof_ticket"])
    return HttpResponseRedirect(f"/confirmed?ticket={ticket}")


def _finish_ticket(request, ticket: str) -> None:
    from .models import SamlLoginState

    kept = _started(request)
    row = SamlLoginState.objects.filter(
        request_id=kept["request_id"], proof_user=request.user, proof_at__isnull=False,
        proof_ticket=_digest(ticket)).first() if kept and kept.get("request_id") else None
    if row is None or time.time() - row.proof_at.timestamp() >= SECONDS:
        raise PermissionDenied({"detail": NOT_HERE, "code": "not_here"})
    at = row.proof_at.timestamp()
    # Handed in once.
    if not SamlLoginState.objects.filter(pk=row.pk, proof_ticket=row.proof_ticket).delete()[0]:
        raise PermissionDenied({"detail": NOT_HERE, "code": "not_here"})
    request.session.pop(SSO_KEY, None)
    mark(request.session, request.user, at)
