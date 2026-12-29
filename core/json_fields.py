"""JSON serializer fields that know what they hold.

DRF's ``JSONField`` takes any JSON value, and the code behind it then reads a
list with ``.get()``: a server error, or worse, a row that can't be opened
again (#640)."""
from __future__ import annotations

from rest_framework import serializers

NOT_AN_OBJECT = "Expected a JSON object."


class JSONObjectField(serializers.JSONField):
    """A JSON object. ``texts``: each of its values is text."""

    def __init__(self, *args, texts: bool = False, **kwargs):
        self.texts = texts
        super().__init__(*args, **kwargs)

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        if not isinstance(value, dict):
            raise serializers.ValidationError(NOT_AN_OBJECT)
        if self.texts:
            for key, one in value.items():
                if one is not None and not isinstance(one, str):
                    raise serializers.ValidationError(f"{key}: expected text.")
        return value
