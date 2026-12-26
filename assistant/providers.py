"""Talking to a model.

Four connection kinds behind one interface, each a couple of streaming
POSTs rather than an SDK - an airgapped installer should not have to carry
two vendor packages to answer questions about your own data.

* ``anthropic`` - the Messages API.
* ``openai`` - Chat Completions, which OpenAI, Groq, OpenRouter and most
  gateways all speak.
* ``azure`` - Chat Completions on Azure OpenAI's v1 path, signed in with
  Entra ID or an API key. The model is the name of a deployment.
* ``local`` - the same Chat Completions shape pointed at Ollama or LM
  Studio on your own network, so nothing leaves the building.

Outbound safety: a public provider goes through the SSRF guard unchanged. So
does Azure, but a name in one of Azure's own domains may have an internal
address, which is what a private endpoint has.
A local endpoint is loopback or RFC1918, which that guard blocks by
design, so the local kind connects directly - it is deployment-admin
configuration, exactly like the Vault backend (``core/models.py:427``),
and a tenant admin can never point it anywhere.
"""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import requests

from core import entra
from core.ssrf import SSRFError, safe_post

logger = logging.getLogger(__name__)

CONNECT_TIMEOUT = 15
READ_TIMEOUT = 300
MAX_TOKENS = 2048
# Anthropic models that think count it against max_tokens, so they get room.
ANTHROPIC_MAX_TOKENS = 16000
# So do OpenAI's, against max_completion_tokens.
OPENAI_MAX_TOKENS = 16000

PROVIDERS = ("anthropic", "openai", "azure", "local")

DEFAULT_MODELS = {
    "anthropic": "claude-sonnet-5-5",
    "openai": "gpt-6-luna",
    "azure": "",  # the administrator named it
    "local": "llama3.1",
}

DEFAULT_BASE_URLS = {
    "anthropic": "https://api.anthropic.com",
    "openai": "https://api.openai.com",
    "azure": "",
    "local": "http://127.0.0.1:11434",
}


#: Azure's own names for a resource; only these may have an internal address.
#: https://learn.microsoft.com/en-us/azure/private-link/private-endpoint-dns
AZURE_DOMAINS = ("openai.azure.com", "services.ai.azure.com", "cognitiveservices.azure.com")
AZURE_SCOPE = "https://ai.azure.com/.default"
AZURE_EXAMPLE = "https://name.openai.azure.com"


class ProviderError(RuntimeError):
    """Something the operator can act on: a bad key, an unreachable host."""


@dataclass
class Event:
    """One thing that happened while the model was answering."""

    kind: str          # "text" | "tool" | "usage" | "turn"
    text: str = ""
    tool_id: str = ""
    tool_name: str = ""
    tool_input: dict | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    #: For "turn": the assistant's content blocks in order, thinking included,
    #: so a tool round can be sent back exactly as the model wrote it.
    content: list | None = None


@dataclass
class Connection:
    provider: str
    model: str
    base_url: str
    api_key: str = field(default="", repr=False)
    verify_tls: bool = True
    #: Signs in to Azure; without it Azure gets the API key.
    app: entra.App | None = None

    @property
    def is_local(self) -> bool:
        return self.provider == "local"

    def describe(self) -> str:
        return f"{self.provider}:{self.model}"


def azure_address(value: str, example: str = AZURE_EXAMPLE) -> str:
    """``https://host`` out of whatever Azure's portal shows: the endpoint, the
    same with ``/openai/v1``, or the whole target URL of a deployment. Raises
    ``ValueError`` with what to do about it."""
    value = (value or "").strip()
    if not value:
        raise ValueError(f"Enter the address, such as {example}.")
    wrong = ValueError(f"This isn't an address. It should look like {example}.")
    if any(c in "\\@" or c.isspace() or ord(c) < 32 for c in value):
        raise wrong
    if "://" not in value:
        value = f"https://{value}"
    try:
        parts = urlsplit(value)
        host, port = (parts.hostname or "").rstrip("."), parts.port
    except ValueError:
        raise wrong from None
    if parts.scheme.lower() != "https":
        raise ValueError("The address must start with https://.")
    if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", host):
        raise wrong
    if port not in (None, 443):
        raise ValueError("Leave out the port. Azure uses 443.")
    return f"https://{host}"


def _azure_connection(dep) -> Connection:
    secrets = dep.secrets or {}
    try:
        base = azure_address(dep.ai_base_url)
    except ValueError as exc:
        raise ProviderError(str(exc)) from exc
    if not (dep.ai_model or "").strip():
        raise ProviderError("No deployment is configured for Azure OpenAI.")
    key, app = "", None
    if dep.ai_auth == "key":
        key = secrets.get("ai_api_key", "")
        if not key:
            raise ProviderError("No API key is configured for Azure OpenAI.")
    else:
        secret = secrets.get("ai_client_secret", "")
        if not (dep.ai_directory_id and dep.ai_client_id and secret):
            raise ProviderError("The sign-in for Azure OpenAI isn't complete.")
        app = entra.App(
            directory_id=dep.ai_directory_id, client_id=dep.ai_client_id, client_secret=secret,
            scope=AZURE_SCOPE, service="Azure OpenAI", authority=dep.ai_authority,
        )
    return Connection(provider="azure", model=dep.ai_model.strip(), base_url=base,
                      api_key=key, app=app)


def connection_from(dep) -> Connection:
    """Build a connection from the deployment settings row."""
    provider = (dep.ai_provider or "").strip()
    if provider not in PROVIDERS:
        raise ProviderError(
            "No model is configured. A deployment admin sets one under "
            "Settings → Integrations → Assistant → Assistant model."
        )
    if provider == "azure":
        return _azure_connection(dep)
    base = (dep.ai_base_url or "").strip() or DEFAULT_BASE_URLS[provider]
    key = (dep.secrets or {}).get("ai_api_key", "")
    if provider != "local" and not key:
        raise ProviderError(f"No API key is configured for {provider}.")
    return Connection(
        provider=provider,
        model=(dep.ai_model or "").strip() or DEFAULT_MODELS[provider],
        base_url=base.rstrip("/"),
        api_key=key,
        verify_tls=bool(getattr(dep, "ai_verify_tls", True)),
    )


# ─── the wire ───────────────────────────────────────────────────────────────

def _post(conn: Connection, path: str, body: dict, headers: dict) -> Any:
    """One streaming POST, guarded for public hosts and direct for local."""
    if conn.provider == "azure":
        return _post_azure(conn, path, body)
    url = f"{conn.base_url}{path}"
    kwargs = {
        "json": body,
        "headers": headers,
        "stream": True,
        "timeout": (CONNECT_TIMEOUT, READ_TIMEOUT),
    }
    try:
        if conn.is_local:
            # Deployment-configured and deliberately internal; the tenant
            # SSRF guard would reject it for being RFC1918, which is the
            # whole point of the local option.
            return requests.post(url, verify=conn.verify_tls, **kwargs)
        # Guarded, pinned to the validated address, redirects refused - a
        # provider URL that passes the check cannot bounce the request inward.
        return safe_post(url, verify=conn.verify_tls, **kwargs)
    except SSRFError as exc:
        raise ProviderError(
            f"{conn.base_url} is not a public address. Use the local provider "
            f"for a model on your own network. ({exc})"
        ) from exc
    except requests.RequestException as exc:
        raise ProviderError(f"Could not reach {conn.base_url}: {exc}") from exc


def _post_azure(conn: Connection, path: str, body: dict) -> Any:
    """:func:`_post` for Azure: signed in, and once again when Azure no longer
    takes the cached token."""
    renew = False
    while True:
        headers = {"content-type": "application/json"}
        if conn.app is None:
            headers["api-key"] = conn.api_key
        else:
            try:
                headers["authorization"] = f"Bearer {conn.app.token(renew=renew)}"
            except entra.EntraError as exc:
                raise ProviderError(
                    f"The sign-in at Entra ID failed. {exc.reason or exc}") from exc
        try:
            response = safe_post(
                f"{conn.base_url}/openai{path}", json=body, headers=headers, stream=True,
                timeout=(CONNECT_TIMEOUT, READ_TIMEOUT), private_under=AZURE_DOMAINS,
            )
        except (SSRFError, requests.RequestException) as exc:
            raise ProviderError(
                _clean(conn, f"Could not reach {conn.base_url}: {exc}")) from exc
        if response.status_code != 401 or conn.app is None or renew:
            return response
        response.close()
        renew = True


def _clean(conn: Connection, text: str) -> str:
    """``text`` without what this connection signs in with."""
    return entra.scrub(text, conn.api_key, conn.app.client_secret if conn.app else "")


#: Nothing a model provider's API sends (#584).
NOT_A_PROVIDER = "The server's answer isn't from a model provider's API. Check the base URL."


def _check(response) -> None:
    if 300 <= response.status_code < 400:
        # The public transport never follows a redirect (#321); an unread 3xx
        # would otherwise end the stream silently.
        raise ProviderError(
            f"The model provider answered with a redirect ({response.status_code}). "
            "Danbyte does not follow redirects; set the base URL to the final address."
        )
    if response.status_code < 400:
        return
    body = response.text[:400]
    if response.status_code in (401, 403):
        raise ProviderError(f"The model provider refused the API key ({response.status_code}).")
    if response.status_code == 404:
        raise ProviderError(
            f"The provider has no such endpoint or model ({response.status_code}). {body}"
        )
    if response.status_code == 429:
        raise ProviderError("The model provider is rate-limiting this key. Try again shortly.")
    raise ProviderError(f"The model provider answered {response.status_code}: {body}"
                        if body else f"The model provider answered {response.status_code}.")


FILTERED = ("Azure's content filter stopped this answer. Ask in another way, or change the "
            "filter of the deployment in Azure.")
#: https://learn.microsoft.com/en-us/azure/foundry/openai/how-to/reasoning
NEEDS_RESPONSES = ("This model can't look anything up for Danbyte: OpenAI offers tools for it only "
                   "in another API. Choose another model, such as gpt-6-luna or gpt-6.1-terra.")


def _filtered(error) -> bool:
    return isinstance(error, dict) and error.get("code") == "content_filter"


def _check_azure(conn: Connection, response) -> None:
    status = response.status_code
    if status < 300:
        return
    if status < 400:
        raise ProviderError(f"Azure answered with a redirect ({status}). Danbyte does not follow "
                            "redirects. Check the address.")
    try:
        body = json.loads(response.text)
    except ValueError:
        body = None
    error = body.get("error") if isinstance(body, dict) else None
    said = error.get("message") if isinstance(error, dict) else ""
    said = _clean(conn, said if isinstance(said, str) and said else response.text)[:400].strip()
    if _filtered(error):
        raise ProviderError(FILTERED)
    if status in (401, 403) and conn.app is None:
        raise ProviderError(f"Azure refused the API key ({status}). {said}".strip())
    if status == 403 or (status == 401 and "PermissionDenied" in response.text):
        raise ProviderError(
            f"The application has no access to this resource ({status}). Give it the role \"Cognitive "
            "Services OpenAI User\" there. This can take 5 minutes. "
            f"Azure says: {said}")
    if status == 401:
        raise ProviderError(
            "Azure refused the sign-in (401). Use the address with the name of your resource, "
            f"such as {AZURE_EXAMPLE}, and not the address of a region. Azure says: {said}")
    if status == 404:
        raise ProviderError(f"There is no deployment named {conn.model} at this address (404).")
    if status == 429:
        raise ProviderError("Azure has no room for this deployment right now (429). Try again "
                            "shortly, or give the deployment more tokens per minute.")
    raise ProviderError(f"Azure answered {status}: {said}" if said else f"Azure answered {status}.")


def _sse_lines(response) -> Iterator[dict]:
    """Yield the JSON payload of each `data:` line in an SSE body."""
    for raw in response.iter_lines(decode_unicode=True):
        if not raw or not raw.startswith("data:"):
            continue
        chunk = raw[5:].strip()
        if not chunk or chunk == "[DONE]":
            continue
        try:
            event = json.loads(chunk)
        except ValueError:
            event = None
        if isinstance(event, dict):
            yield event
        else:
            logger.debug("unparsable stream chunk: %s", chunk[:120])


# ─── Anthropic ──────────────────────────────────────────────────────────────

def _anthropic_tools(tools: list[dict]) -> list[dict]:
    return [
        {"name": t["name"], "description": t["description"],
         "input_schema": t["inputSchema"]}
        for t in tools
    ]


def _stream_anthropic(conn: Connection, system: str, messages: list[dict],
                      tools: list[dict]) -> Iterator[Event]:
    body = {
        "model": conn.model,
        "max_tokens": ANTHROPIC_MAX_TOKENS,
        "system": system,
        "messages": messages,
        "stream": True,
    }
    if tools:
        body["tools"] = _anthropic_tools(tools)
    headers = {
        "x-api-key": conn.api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    response = _post(conn, "/v1/messages", body, headers)
    with response:
        _check(response)
        content: list[dict] = []
        block: dict | None = None
        partial = ""
        for event in _sse_lines(response):
            kind = event.get("type")
            if kind == "content_block_start":
                block = dict(event.get("content_block") or {})
                partial = ""
            elif kind == "content_block_delta" and block is not None:
                delta = event.get("delta") or {}
                dtype = delta.get("type")
                if dtype == "text_delta":
                    block["text"] = block.get("text", "") + delta.get("text", "")
                    yield Event("text", text=delta.get("text", ""))
                elif dtype == "input_json_delta":
                    partial += delta.get("partial_json", "")
                elif dtype == "thinking_delta":
                    block["thinking"] = block.get("thinking", "") + delta.get("thinking", "")
                elif dtype == "signature_delta":
                    block["signature"] = block.get("signature", "") + delta.get("signature", "")
            elif kind == "content_block_stop" and block is not None:
                if block.get("type") == "tool_use":
                    try:
                        arguments = json.loads(partial) if partial.strip() else {}
                    except ValueError:
                        arguments = {}
                    block["input"] = arguments
                    yield Event("tool", tool_id=block.get("id", ""),
                                tool_name=block.get("name", ""), tool_input=arguments)
                # Thinking blocks go back unchanged on the next request of a
                # tool round; other kinds the loop has no use for are kept too.
                if not (block.get("type") == "text" and not block.get("text")):
                    content.append(block)
                block = None
            elif kind == "message_delta":
                usage = event.get("usage") or {}
                yield Event("usage", tokens_out=int(usage.get("output_tokens") or 0))
            elif kind == "message_start":
                usage = (event.get("message") or {}).get("usage") or {}
                yield Event("usage", tokens_in=int(usage.get("input_tokens") or 0))
            elif kind == "error":
                raise ProviderError(str((event.get("error") or {}).get("message") or event))
        yield Event("turn", content=content)


# ─── OpenAI-compatible (also the local kind) ────────────────────────────────

def _openai_tools(tools: list[dict]) -> list[dict]:
    return [
        {"type": "function",
         "function": {"name": t["name"], "description": t["description"],
                      "parameters": t["inputSchema"]}}
        for t in tools
    ]


def _is_openai(conn: Connection) -> bool:
    """OpenAI's own service, or Azure's copy of it. They deprecated
    ``max_tokens``, and their reasoning models refuse it. Gateways and local
    models may know nothing else."""
    return conn.provider == "azure" or (
        conn.provider == "openai" and urlsplit(conn.base_url).hostname == "api.openai.com")


#: Models that only take tools without reasoning, by address and name. Learned
#: from the refusal: a deployment's name in Azure doesn't say what model it is.
_WITHOUT_REASONING: set[tuple[str, str]] = set()


def _ask_openai(conn: Connection, body: dict, headers: dict) -> Any:
    """Send ``body``. The GPT-6 models refuse tools here while they reason, and
    some can't do without: ask once more the other way before giving up."""
    path = "/v1/chat/completions"
    if not (_is_openai(conn) and body.get("tools")):
        return _post(conn, path, body, headers)
    model = (conn.base_url, conn.model)
    for _attempt in range(2):
        extra = {"reasoning_effort": "none"} if model in _WITHOUT_REASONING else {}
        response = _post(conn, path, body | extra, headers)
        if response.status_code != 400 or "reasoning_effort" not in response.text:
            return response
        response.close()
        if extra:
            _WITHOUT_REASONING.discard(model)
        else:
            _WITHOUT_REASONING.add(model)
    _WITHOUT_REASONING.discard(model)
    raise ProviderError(NEEDS_RESPONSES)


def _stream_openai(conn: Connection, system: str, messages: list[dict],
                   tools: list[dict]) -> Iterator[Event]:
    body = {
        "model": conn.model,
        "messages": [{"role": "system", "content": system}, *messages],
        "stream": True,
    }
    if _is_openai(conn):
        body["max_completion_tokens"] = OPENAI_MAX_TOKENS
    else:
        body["max_tokens"] = MAX_TOKENS
    azure = conn.provider == "azure"
    if azure:
        body["stream_options"] = {"include_usage": True}
    if tools:
        body["tools"] = _openai_tools(tools)
    headers = {"content-type": "application/json"}
    if conn.api_key:
        headers["authorization"] = f"Bearer {conn.api_key}"
    response = _ask_openai(conn, body, headers)
    with response:
        if azure:
            _check_azure(conn, response)
            response.encoding = "utf-8"  # an event stream always is
        else:
            _check(response)
        # Tool calls arrive in fragments keyed by index.
        calls: dict[int, dict] = {}
        for event in _sse_lines(response):
            if event.get("error"):
                err = event["error"]
                if azure and _filtered(err):
                    raise ProviderError(FILTERED)
                raise ProviderError(_clean(
                    conn, str((isinstance(err, dict) and err.get("message")) or err)))
            for choice in event.get("choices") or []:
                delta = choice.get("delta") or {}
                if isinstance(delta.get("content"), str) and delta["content"]:
                    yield Event("text", text=delta["content"])
                for fragment in delta.get("tool_calls") or []:
                    slot = calls.setdefault(
                        fragment.get("index", 0), {"id": "", "name": "", "args": ""}
                    )
                    if fragment.get("id"):
                        slot["id"] = fragment["id"]
                    fn = fragment.get("function") or {}
                    if fn.get("name"):
                        slot["name"] = fn["name"]
                    if fn.get("arguments"):
                        slot["args"] += fn["arguments"]
                if azure and choice.get("finish_reason") == "content_filter":
                    raise ProviderError(FILTERED)
                if choice.get("finish_reason") == "tool_calls":
                    for slot in calls.values():
                        try:
                            arguments = json.loads(slot["args"]) if slot["args"].strip() else {}
                        except ValueError:
                            arguments = {}
                        yield Event("tool", tool_id=slot["id"], tool_name=slot["name"],
                                    tool_input=arguments)
                    calls = {}
            usage = event.get("usage") or {}
            if usage:
                yield Event("usage", tokens_in=int(usage.get("prompt_tokens") or 0),
                            tokens_out=int(usage.get("completion_tokens") or 0))


def stream(conn: Connection, system: str, messages: list[dict],
           tools: list[dict]) -> Iterator[Event]:
    """Ask the model, yielding events as they arrive."""
    read = _stream_anthropic if conn.provider == "anthropic" else _stream_openai
    try:
        yield from read(conn, system, messages, tools)
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        # An event whose parts have other types than the API documents.
        logger.warning("unexpected stream event", exc_info=True)
        raise ProviderError(NOT_A_PROVIDER) from exc


#: What Azure is tested with: anything can be deployed there, and the
#: assistant is of no use with a model that can't call a tool.
_READY = {"name": "ready", "description": "Say that you are ready.",
          "inputSchema": {"type": "object", "properties": {}}}


def probe(conn: Connection) -> dict:
    """A cheap round trip, for the Test button on the settings page."""
    if conn.provider == "azure":
        events = list(stream(conn, "Call the tool `ready` once. Write nothing else.",
                             [{"role": "user", "content": "Are you ready?"}], [_READY]))
        if any(e.kind == "tool" for e in events):
            return {"ok": True, "model": conn.model, "reply": "ready"}
        if not any(e.kind in ("text", "usage") for e in events):
            raise ProviderError(NOT_A_PROVIDER)
        raise ProviderError("The model answered, but it didn't call a tool. The assistant needs a "
                            "model that can: choose another one.")
    events = list(stream(conn, "Reply with the single word: ready.",
                         [{"role": "user", "content": "ready?"}], []))
    if not any(e.kind in ("text", "tool", "usage") for e in events):
        raise ProviderError(NOT_A_PROVIDER)
    text = "".join(e.text for e in events if e.kind == "text")
    return {"ok": True, "model": conn.model, "reply": text.strip()[:120]}
