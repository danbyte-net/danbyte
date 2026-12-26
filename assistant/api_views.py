"""Conversations and the model connection.

A conversation is private to the person who had it, so every queryset here
filters on ``user=request.user`` - a tenant admin does not get to read
someone else's transcript.
"""
from __future__ import annotations

from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from agents.views import agent_mode
from auth_api.permissions import can_manage_deployment
from core.entra import PUBLIC_AUTHORITY
from core.models import DeploymentSettings
from core.stored_secret import MOVED, origin, require_again
from integrations.toggles import integration_enabled

from . import providers
from .models import Conversation, Message


class MessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = Message
        fields = ["id", "role", "text", "tool", "tokens_in", "tokens_out", "created_at"]
        read_only_fields = fields


class ConversationSerializer(serializers.ModelSerializer):
    message_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Conversation
        fields = ["id", "title", "model", "message_count", "last_message_at", "created_at"]
        read_only_fields = fields


def _tenant(request):
    from api.views import _get_active_tenant

    return _get_active_tenant(request)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def assistant_status(request):
    """Whether the chat is usable here, and what it is pointed at. Any
    member: the top-bar button needs it."""
    from django.db.models import Count

    tenant = _tenant(request)
    dep = DeploymentSettings.load()
    configured = bool((dep.ai_provider or "").strip())
    model = ""
    if configured:
        try:
            model = providers.connection_from(dep).describe()
        except providers.ProviderError:
            configured = False
    return Response({
        "enabled": integration_enabled(tenant, "ai_chat"),
        "configured": configured,
        "model": model,
        "writes_enabled": agent_mode(tenant) != "read",
        "mode": agent_mode(tenant),
        # The forms it can fill in for this person.
        "forms": _forms(request.user, tenant) if configured else [],
        "conversations": Conversation.objects.filter(
            user=request.user, tenant=tenant
        ).aggregate(n=Count("id"))["n"],
    })


def _forms(user, tenant) -> list[str]:
    from agents.models import AgentSettings

    from . import forms

    if tenant is None or not integration_enabled(tenant, "ai_chat"):
        return []
    settings_row = AgentSettings.objects.filter(tenant=tenant).first()
    return [f for f in forms.FORMS if forms.may_fill(user, tenant, settings_row, f)
            or forms.may_fill(user, tenant, settings_row, f, "any")]


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def rule_draft(request, pk):
    """A rule the assistant drafted in this person's chat, for *Open in the form*:
    ``{kind, id, body, refs}``. Kept for a day."""
    from agents.rule_tools import kept

    tenant = _tenant(request)
    row = kept(request.user, tenant, pk) if tenant is not None else None
    if row is None:
        return Response({"detail": "This draft is gone. Ask the assistant again."}, status=404)
    return Response({k: row[k] for k in ("kind", "id", "body", "refs")})


@api_view(["GET", "DELETE"])
@permission_classes([IsAuthenticated])
def conversations(request):
    """This person's own conversations. DELETE clears every one of them."""
    from django.db.models import Count

    tenant = _tenant(request)
    qs = Conversation.objects.filter(user=request.user, tenant=tenant)
    if request.method == "DELETE":
        removed = qs.count()
        qs.delete()
        return Response({"deleted": removed})
    rows = qs.annotate(message_count=Count("messages"))[:100]
    return Response({"results": ConversationSerializer(rows, many=True).data})


@api_view(["GET", "DELETE", "PATCH"])
@permission_classes([IsAuthenticated])
def conversation(request, pk):
    tenant = _tenant(request)
    row = Conversation.objects.filter(pk=pk, user=request.user, tenant=tenant).first()
    if row is None:
        return Response({"detail": "No such conversation."}, status=404)
    if request.method == "DELETE":
        row.delete()
        return Response(status=204)
    if request.method == "PATCH":
        title = str(request.data.get("title") or "").strip()[:120]
        if title:
            row.title = title
            row.save(update_fields=["title", "updated_at"])
    data = ConversationSerializer(row).data
    data["messages"] = MessageSerializer(row.messages.all(), many=True).data
    return Response(data)


#: A GUID; for the directory one of its domain names works too.
AZURE_ID = r"^[A-Za-z0-9]+([.-][A-Za-z0-9]+)*$"
SECRET_MOVED = "Enter it again: an address or an ID changed."
NOT_AN_ID = {"invalid": "This isn't an ID. Copy it from the application in Azure."}


class ConnectionSerializer(serializers.Serializer):
    ai_provider = serializers.CharField(required=False, allow_blank=True)
    ai_model = serializers.CharField(required=False, allow_blank=True)
    ai_base_url = serializers.CharField(required=False, allow_blank=True)
    ai_verify_tls = serializers.BooleanField(required=False)
    ai_api_key = serializers.CharField(
        required=False, allow_blank=True, write_only=True, trim_whitespace=False
    )
    ai_auth = serializers.ChoiceField(
        choices=DeploymentSettings.AI_AUTH_CHOICES, required=False)
    ai_directory_id = serializers.RegexField(
        AZURE_ID, required=False, allow_blank=True, max_length=64, error_messages=NOT_AN_ID)
    ai_client_id = serializers.RegexField(
        AZURE_ID, required=False, allow_blank=True, max_length=64, error_messages=NOT_AN_ID)
    ai_authority = serializers.CharField(required=False, allow_blank=True, max_length=255)
    ai_client_secret = serializers.CharField(required=False, allow_blank=True, write_only=True)

    def validate_ai_authority(self, value):
        if not value:
            return ""
        try:
            return providers.azure_address(value, PUBLIC_AUTHORITY)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc

    def validate_ai_provider(self, value):
        value = (value or "").strip()
        if value and value not in providers.PROVIDERS:
            raise serializers.ValidationError(
                f"One of: {', '.join(providers.PROVIDERS)}."
            )
        return value


@api_view(["GET", "PUT"])
@permission_classes([IsAuthenticated])
def assistant_connection(request):
    """The model connection. Deployment tier: it decides where the
    conversation is sent and where the key lives."""
    if not can_manage_deployment(request.user):
        return Response({"detail": "Only administrators can do this."}, status=403)
    dep = DeploymentSettings.load()
    if request.method == "PUT":
        ser = ConnectionSerializer(data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        data = dict(ser.validated_data)
        key = data.pop("ai_api_key", None)
        secret = data.pop("ai_client_secret", None)
        entra = _signs_in(dep, data)
        _check_azure_fields(dep, data)
        if entra:
            key = None
            _forget(dep, "ai_api_key")
            _require_secret_again(dep, data, secret)
        else:
            secret = None
            _forget(dep, "ai_client_secret")
            _require_key_again(dep, data, key)
        for name, given in (("ai_api_key", key), ("ai_client_secret", secret)):
            if given:  # blank leaves the stored one alone
                dep.secrets = {**(dep.secrets or {}), name: given}
        for field, value in data.items():
            setattr(dep, field, value)
        dep.save()
        dep = DeploymentSettings.load()
    return Response(_connection_payload(dep))


def _forget(dep, name) -> None:
    dep.secrets = {k: v for k, v in (dep.secrets or {}).items() if k != name}


def _signs_in(dep, data) -> bool:
    """Whether the connection signs in at Entra ID once ``data`` is saved."""
    return (data.get("ai_provider", dep.ai_provider) == "azure"
            and data.get("ai_auth", dep.ai_auth) == "entra")


def _check_azure_fields(dep, data) -> None:
    """Azure has no defaults to fall back on, so what is missing is said here
    and not in the chat. Keeps only the host of the address."""
    if data.get("ai_provider", dep.ai_provider) != "azure":
        return
    errors = {}
    try:
        data["ai_base_url"] = providers.azure_address(data.get("ai_base_url", dep.ai_base_url))
    except ValueError as exc:
        errors["ai_base_url"] = str(exc)
    needed = {"ai_model": "Enter the name of the deployment."}
    if _signs_in(dep, data):
        needed |= {"ai_directory_id": "Enter the directory ID.",
                   "ai_client_id": "Enter the application ID."}
    for name, message in needed.items():
        if not (data.get(name, getattr(dep, name)) or "").strip():
            errors[name] = message
    if errors:
        raise serializers.ValidationError(errors)


def _require_secret_again(dep, data, secret) -> None:
    """The client secret is for the application, the directory and the two
    addresses it was typed for. Whoever changes one brings it again."""
    def place(get):
        return (origin(get("ai_base_url")), origin(get("ai_authority") or PUBLIC_AUTHORITY),
                get("ai_directory_id").lower(), get("ai_client_id").lower())

    if secret:
        return
    if not (dep.secrets or {}).get("ai_client_secret"):
        raise serializers.ValidationError({"ai_client_secret": "Enter the client secret."})
    if place(lambda f: data.get(f, getattr(dep, f))) != place(lambda f: getattr(dep, f)):
        raise serializers.ValidationError({"ai_client_secret": SECRET_MOVED})


def _require_key_again(dep, data, key) -> None:
    """A stored key is for the service it was typed for. Another provider or
    another address needs it again, and so does turning certificate checks off."""
    def address(provider, base):
        return provider, origin((base or "").strip() or providers.DEFAULT_BASE_URLS.get(provider, ""))

    stored = (dep.secrets or {}).get("ai_api_key")
    provider = data.get("ai_provider", dep.ai_provider)
    if provider == "azure" and not (key or stored):
        raise serializers.ValidationError({"ai_api_key": "Enter the API key."})
    if key or not stored:
        return
    now = address(provider, data.get("ai_base_url", dep.ai_base_url))
    if now != address(dep.ai_provider, dep.ai_base_url):
        if provider in ("", "local"):
            # A local model needs no key: forget it instead of asking.
            _forget(dep, "ai_api_key")
            return
        raise serializers.ValidationError({"ai_api_key": MOVED})
    require_again("ai_api_key", dep, data, given=key, stored=stored, checks=("ai_verify_tls",))


def _connection_payload(dep) -> dict:
    return {
        "ai_provider": dep.ai_provider,
        "ai_model": dep.ai_model,
        "ai_base_url": dep.ai_base_url,
        "ai_verify_tls": dep.ai_verify_tls,
        "ai_api_key_set": bool((dep.secrets or {}).get("ai_api_key")),
        "ai_auth": dep.ai_auth,
        "ai_directory_id": dep.ai_directory_id,
        "ai_client_id": dep.ai_client_id,
        "ai_authority": dep.ai_authority,
        "ai_client_secret_set": bool((dep.secrets or {}).get("ai_client_secret")),
        "providers": [
            {"kind": "anthropic", "label": "Anthropic",
             "default_model": providers.DEFAULT_MODELS["anthropic"],
             "default_base_url": providers.DEFAULT_BASE_URLS["anthropic"],
             "needs_key": True,
             "hint": "Your questions and the data the chat reads go to Anthropic."},
            {"kind": "openai", "label": "OpenAI-compatible",
             "default_model": providers.DEFAULT_MODELS["openai"],
             "default_base_url": providers.DEFAULT_BASE_URLS["openai"],
             "needs_key": True,
             "hint": "For OpenAI, Groq, OpenRouter and similar services."},
            {"kind": "azure", "label": "Azure OpenAI",
             "default_model": providers.DEFAULT_MODELS["azure"],
             "default_base_url": providers.DEFAULT_BASE_URLS["azure"],
             "needs_key": True,
             "hint": "Your questions and the data the chat reads go to your Azure subscription."},
            {"kind": "local", "label": "Local model",
             "default_model": providers.DEFAULT_MODELS["local"],
             "default_base_url": providers.DEFAULT_BASE_URLS["local"],
             "needs_key": False,
             "hint": "Ollama or LM Studio on your own server. Your data stays in your network."},
        ],
    }


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def assistant_test(request):
    """Ask the configured model to say one word, so a misconfiguration is
    obvious here rather than in the chat."""
    if not can_manage_deployment(request.user):
        return Response({"detail": "Only administrators can do this."}, status=403)
    try:
        conn = providers.connection_from(DeploymentSettings.load())
        return Response(providers.probe(conn))
    except providers.ProviderError as exc:
        return Response({"ok": False, "detail": str(exc)}, status=400)
