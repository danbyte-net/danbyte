"""JSON serializer fields that know what they hold.

DRF's ``JSONField`` takes any JSON value, and the code behind it then reads a
list with ``.get()``: a server error, or worse, a row that can't be opened
again (#640)."""
from __future__ import annotations

from functools import cache

from django.apps import apps
from django.db import models
from rest_framework import serializers

NOT_AN_OBJECT = "Expected a JSON object."
NOT_A_LIST = "Expected a list."
NOT_TEXTS = "Expected a list of texts."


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


class JSONObjectsField(serializers.JSONField):
    """A JSON object, or a list of them."""

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        if not all(isinstance(v, dict) for v in (value if isinstance(value, list) else [value])):
            raise serializers.ValidationError("Expected a JSON object or a list of them.")
        return value


def text_list(value) -> list[str]:
    """``value`` as a list of texts. A number in it becomes its text: a list
    that was saved with numbers can be saved again."""
    if isinstance(value, list):
        out = [str(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v
               for v in value]
        if all(isinstance(v, str) for v in out):
            return out
    raise serializers.ValidationError(NOT_TEXTS)


class JSONTextsField(serializers.JSONField):
    """A list of texts."""

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        return [] if value == "" else text_list(value)


@cache
def _shape(model, name: str):
    """``dict`` or ``list``: what the column of a model of Danbyte starts as."""
    from plugins.base import DanbytePluginConfig

    if isinstance(apps.get_app_config(model._meta.app_label), DanbytePluginConfig):
        return None
    column = next((f for f in model._meta.concrete_fields if f.name == name), None)
    if not isinstance(column, models.JSONField) or not callable(column.default):
        return None
    start = column.default()
    return next((t for t in (dict, list) if isinstance(start, t)), None)


class ModelJSONField(serializers.JSONField):
    """What every model serializer uses for a model's JSON column
    (:func:`install`): a column that starts as an object takes an object, one
    that starts as a list takes a list (#643). The serializer names its lists of
    texts in ``json_texts``, and in ``json_unchecked`` the columns it checks
    itself. A column without such a default takes any value: its serializer
    checks it. A plugin's columns stay as they were."""

    #: dict, list or None.
    shape = None
    texts = False

    def bind(self, field_name, parent):
        super().bind(field_name, parent)
        self.texts = field_name in getattr(parent, "json_texts", ())
        model = getattr(getattr(parent, "Meta", None), "model", None)
        if model is not None and field_name not in getattr(parent, "json_unchecked", ()):
            self.shape = _shape(model, self.source)

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        if self.shape is None:
            return value
        if value == "":  # what a cleared form field sends
            return self.shape()
        if self.texts:
            return text_list(value)
        if not isinstance(value, self.shape):
            raise serializers.ValidationError(
                NOT_AN_OBJECT if self.shape is dict else NOT_A_LIST)
        return value


def install() -> None:
    """Give every model serializer the checked field."""
    serializers.ModelSerializer.serializer_field_mapping[models.JSONField] = ModelJSONField
