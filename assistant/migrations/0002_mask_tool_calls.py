"""Mask passwords and keys in the tool calls stored with a conversation.

The call log has masked its arguments since agents 0002, but the conversation
kept its own copy as the model sent it. This masks the arguments of every
stored tool call, and the same values where its error or its card quotes them.
What a person or the model wrote as text is not touched.

Idempotent and self-contained: the rules are the ones ``agents.redact`` had
when this was written. A masked value can't be restored, so there is no way
back.
"""
import json
import re

from django.db import migrations

MASK = "•••"
BATCH = 500
_WORDS = ("password", "passphrase", "secret", "token", "key", "psk", "ppk",
          "credential", "additional_headers")
_CREDENTIAL = re.compile(
    r"password|passwd|passphrase|secret|token|psk|ppk|credential|additional_headers"
    r"|(private|auth|api|shared|access|encryption)_?key", re.IGNORECASE)
# Secret on the type without saying so in the name.
_BY_TYPE = {
    "notificationchannel": {"config"}, "deviceconfigversion": {"config"},
    "storedsecret": {"value"},
}


def _extra(arguments) -> set:
    raw = re.sub(r"[\s_-]", "", str(arguments.get("type") or "").lower())
    return _BY_TYPE.get(raw) or _BY_TYPE.get(raw.rstrip("s")) or set()


def _as_json(text):
    if text.lstrip()[:1] not in ("{", "["):
        return None
    try:
        parsed = json.loads(text)
    except ValueError:
        return None
    return parsed if isinstance(parsed, (dict, list)) else None


def _mask(value, extra):
    if isinstance(value, dict):
        out = {}
        for key, val in value.items():
            name = str(key).lower()
            if name in extra or any(word in name for word in _WORDS):
                out[key] = MASK if val not in (None, "") else val
            else:
                out[key] = _mask(val, extra)
        return out
    if isinstance(value, list):
        return [_mask(v, extra) for v in value]
    if isinstance(value, str):
        parsed = _as_json(value)
        if parsed is not None:
            masked = _mask(parsed, extra)
            return masked if masked != parsed else value
        if value.lstrip()[:1] in ("{", "[") and _CREDENTIAL.search(value):
            return MASK
    return value


def _values(value, extra, secret, found):
    if isinstance(value, dict):
        for key, val in value.items():
            hit = secret or str(key).lower() in extra or bool(_CREDENTIAL.search(str(key)))
            _values(val, extra, hit, found)
    elif isinstance(value, list):
        for val in value:
            _values(val, extra, secret, found)
    elif isinstance(value, str):
        parsed = _as_json(value)
        if parsed is not None:
            _values(parsed, extra, secret, found)
        if secret and len(value) >= 4:
            found.add(value)
    elif secret and value is not None and not isinstance(value, bool) and len(str(value)) >= 4:
        found.add(str(value))


def _replace(value, secrets):
    if isinstance(value, dict):
        return {k: _replace(v, secrets) for k, v in value.items()}
    if isinstance(value, list):
        return [_replace(v, secrets) for v in value]
    if isinstance(value, str):
        for secret in secrets:
            value = value.replace(secret, MASK)
    return value


def _clean(tool):
    arguments = tool.get("arguments")
    if not isinstance(arguments, dict):
        return tool
    extra = _extra(arguments)
    found = set()
    _values(arguments, extra, False, found)
    secrets = sorted(found, key=len, reverse=True)
    out = {**tool, "arguments": _mask(arguments, extra)}
    for name in ("error", "card"):
        if out.get(name) and secrets:
            out[name] = _replace(out[name], secrets)
    return out


def scrub(apps, schema_editor) -> int:
    Message = apps.get_model("assistant", "Message")
    changed = 0
    held = []
    rows = Message.objects.filter(role="tool").only("id", "tool").order_by("pk")
    for row in rows.iterator(chunk_size=BATCH):
        if not isinstance(row.tool, dict):
            continue
        cleaned = _clean(row.tool)
        if cleaned != row.tool:
            row.tool = cleaned
            held.append(row)
        if len(held) >= BATCH:
            Message.objects.bulk_update(held, ["tool"])
            changed += len(held)
            held = []
    if held:
        Message.objects.bulk_update(held, ["tool"])
        changed += len(held)
    return changed


class Migration(migrations.Migration):
    dependencies = [("assistant", "0001_initial")]

    operations = [migrations.RunPython(scrub, migrations.RunPython.noop)]
