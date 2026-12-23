"""Change-log entries for something that happened but changed no row: a secret
shown, a terminal opened, a host's login added.

``changes`` of such an entry holds plain facts (``{"host": "10.0.0.5"}``)
instead of ``{"old", "new"}`` pairs; :func:`facts` turns them into labelled
text for every reader, also those of entries written before facts existed.
Never pass a secret here.
"""
from __future__ import annotations

from .context import current_cause, current_request_id, current_user, current_via, is_suspended

#: What a fact is called. Anything else reads as its key, in words.
LABELS = {
    "connected": "Session",
    "host": "Host",
    "connected_as": "Connected as",
    "login": "Login",
    "login_secret": "Password or key",
    "personal_login": "Personal login",
    "personal_logins_locked": "Personal logins locked",
    "changed": "Changed",
    "revealed": "Shown",
    "token": "API token",
    "lasted": "Lasted",
    "ended": "Ended",
    "ended_by": "Ended by",
    "picked_up_again": "Picked up again",
    "machines_added": "Given to machines",
    "machines_removed": "Taken from machines",
    "machines": "Machines",
    "event": "Event",
    "target": "Target",
    "run": "Run",
    "retry_of": "Retry of",
}

#: Codes stored as a value, in words.
WORDS = {
    ("connected", "ssh_terminal"): "SSH terminal",
    ("revealed", "secret"): "Password or key",
    ("revealed", "private_key"): "Private key",
    ("revealed", "psk"): "Pre-shared key",
    ("revealed", "ppk"): "Post-quantum pre-shared key",
    ("revealed", "auth_key"): "Authentication key",
    ("revealed", "key"): "Key",
}

#: The facts about a machine's logins. The machine's own readers see that
#: something happened; which login and which user name, only who may see its
#: logins (core.hidden_fields).
LOGIN_FACTS: tuple[str, ...] = ("login", "login_secret", "connected_as")

_PAIR = {"old", "new", "old_hidden", "new_hidden", "changed_keys"}


def is_pair(value) -> bool:
    """Whether a ``changes`` value is a before and after."""
    return isinstance(value, dict) and bool(_PAIR & value.keys())


def _text(key, value) -> str:
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    if isinstance(value, dict):
        return ", ".join(f"{k}: {v}" for k, v in value.items())
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return WORDS.get((key, str(value)), str(value))


def facts(changes: dict | None) -> list[dict]:
    """``[{"key", "label", "value"}]`` for every plain value in ``changes``, in
    the order of :data:`LABELS`: the database keeps none."""
    order = {key: i for i, key in enumerate(LABELS)}
    return [
        {"key": key, "label": LABELS.get(key) or key.replace("_", " ").capitalize(),
         "value": _text(key, value)}
        for key, value in sorted((changes or {}).items(),
                                 key=lambda kv: (order.get(kv[0], len(order)), kv[0]))
        if not is_pair(value) and value not in (None, "")
    ]


def record(obj, action, changes: dict, *, user=None, label: str = "", cause: str = "",
           tenant_id=None, access: bool = False) -> None:
    """Write an entry about ``obj``. ``user`` defaults to who is acting;
    ``tenant_id`` is for an object that has none of its own (an account);
    ``access`` puts it in the log of who may do what (``audit.access``), which
    administrators of that tenant read."""
    from .signals import _actor, _safe_repr
    from .site_capture import entry_site_id

    actor, name = _actor(user if user is not None else current_user())
    write(
        action, changes, cause=cause,
        tenant_id=None if access else tenant_id or getattr(obj, "tenant_id", None),
        user_id=actor.pk if actor else None, user_name=name,
        object_type=obj._meta.label_lower, object_label=label or obj._meta.verbose_name.title(),
        object_id=str(obj.pk), object_repr=_safe_repr(obj), object_site_id=entry_site_id(obj),
        **({"access": True, "about_tenants": [str(tenant_id)], "about": []} if access else {}),
    )


def write(action, changes: dict, *, cause: str = "", via: str = "", **about) -> None:
    """The entry itself, about something that may be gone by now (the end of a
    terminal on a device that was deleted): ``about`` holds the columns."""
    from .models import ChangeLogEntry

    if is_suspended():
        return
    ChangeLogEntry.objects.create(
        action=action, changes={k: v for k, v in changes.items() if v not in (None, "")},
        request_id=current_request_id(), via=current_via() or via or "system",
        cause=(cause or current_cause())[:255], **about)
