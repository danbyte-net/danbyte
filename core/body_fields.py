"""Unknown fields in a write's body.

DRF drops a body field the serializer doesn't have without a word, so a
client that sent ``ml_kem: true`` got a 201 and a profile without it (#583).
A viewset with :class:`NamesUnknownFieldsMixin` says which it ignored, the way
a list names unknown query parameters (``core.query_params``):

* ``X-Danbyte-Unknown-Fields: ml_kem`` and a ``Warning`` header on the answer.
  The write itself is unchanged, so no script breaks.
* With ``?strict=1`` or ``X-Danbyte-Strict: 1`` on the request, a 400 naming
  each field, before anything is written.

The ``API_STRICT_QUERY_PARAMS`` setting is about lists and doesn't count here:
it is on by default, and existing scripts may send fields nobody read.
Read-only fields are known: a client may send back what it read.
"""
from __future__ import annotations

from rest_framework.exceptions import ValidationError

from .query_params import _TRUE, STRICT_HEADER, _header_value, hint_for

UNKNOWN_FIELDS_HEADER = "X-Danbyte-Unknown-Fields"
_WRITES = ("create", "update", "partial_update")


def _asked_strict(request) -> bool:
    raw = request.query_params.get("strict", request.META.get(STRICT_HEADER, ""))
    return str(raw).strip().lower() in _TRUE


class NamesUnknownFieldsMixin:
    """Put before the viewset base."""

    _unknown_fields: tuple[str, ...] = ()

    def initial(self, request, *args, **kwargs):
        # After super(): authentication and permissions answer first.
        super().initial(request, *args, **kwargs)
        if getattr(self, "action", None) not in _WRITES or not hasattr(request.data, "keys"):
            return
        known = set(self.get_serializer().fields)
        unknown = [str(k) for k in request.data if k not in known]
        if unknown and _asked_strict(request):
            errors = {}
            for name in unknown:
                hint = hint_for(name, known)
                errors[name] = ["Unknown field." + (f" Did you mean {hint}?" if hint else "")]
            raise ValidationError(errors)
        self._unknown_fields = tuple(unknown)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        if self._unknown_fields and response.status_code < 300:
            value = _header_value(self._unknown_fields)
            response[UNKNOWN_FIELDS_HEADER] = value
            response["Warning"] = f'299 - "Unknown fields ignored: {value}"'
        return response
