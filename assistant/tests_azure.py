"""Azure OpenAI as a provider (#626), against a fake Azure: the requests are
caught where they would go on the wire, behind the outbound guard."""
from __future__ import annotations

import io
import json
import socket
from unittest import mock
from urllib.parse import parse_qs

import requests
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase
from requests.adapters import HTTPAdapter
from rest_framework.test import APITestCase

from core import entra
from core.models import DeploymentSettings
from core.ssrf import host_under

from . import loop, providers

URL = "/api/assistant/connection/"
SECRET = "client-s3cret"
HOST = "acme.openai.azure.com"
ENTRA = {"ai_provider": "azure", "ai_model": "chat", "ai_base_url": f"https://{HOST}",
         "ai_auth": "entra", "ai_directory_id": "11111111-2222-3333-4444-555555555555",
         "ai_client_id": "66666666-7777-8888-9999-000000000000", "ai_client_secret": SECRET}
KEY = {"ai_provider": "azure", "ai_model": "chat", "ai_base_url": f"https://{HOST}",
       "ai_auth": "key", "ai_api_key": "azure-k3y"}

#: Azure's first chunk is about its filter and has no choices.
FIRST = {"choices": [], "prompt_filter_results": [{"prompt_index": 0}], "usage": None}


def chunk(finish=None, **delta):
    return {"choices": [{"index": 0, "delta": delta, "finish_reason": finish}], "usage": None}


TOOL = [FIRST,
        chunk(tool_calls=[{"index": 0, "id": "c1", "function": {"name": "ready",
                                                                "arguments": ""}}]),
        chunk(tool_calls=[{"index": 0, "function": {"arguments": "{}"}}]),
        chunk("tool_calls"),
        {"choices": [], "usage": {"prompt_tokens": 7, "completion_tokens": 3}}]
TEXT = [FIRST, chunk(role="assistant"), chunk(content="Århus"), chunk("stop")]


def error(status, message="no", **more):
    return status, {"error": {"message": message, **more}}


class FakeAzure:
    """Entra ID and one resource. ``answers`` are the resource's, in order: a
    list of events, or ``(status, body)``."""

    def __init__(self, *answers, address="20.1.2.3", sign_in=(200, None)):
        self.answers = list(answers)
        self.address = address
        self.sign_in = sign_in
        self.signed_in: list[dict] = []
        self.asked: list[tuple[requests.PreparedRequest, dict, dict]] = []

    def _send(self, request, **kw):
        host = request.headers["Host"]
        r = requests.Response()
        r.request, r.url = request, request.url
        if host.startswith("login."):
            self.signed_in.append({k: v[0] for k, v in parse_qs(request.body).items()})
            status, body = self.sign_in
            body = body or {"access_token": f"token-{len(self.signed_in)}", "expires_in": 3600}
        else:
            self.asked.append((request, json.loads(request.body), kw))
            answer = self.answers.pop(0)
            if isinstance(answer, list):
                r.status_code = 200
                r.headers["Content-Type"] = "text/event-stream"
                r.encoding = "ISO-8859-1"  # what requests makes of that
                r.raw = io.BytesIO("".join(
                    f"data: {json.dumps(e, ensure_ascii=False)}\n\n" for e in answer
                ).encode() + b"data: [DONE]\n\n")
                return r
            status, body = answer
        r.status_code = status
        r.raw = io.BytesIO(
            body.encode() if isinstance(body, str) else json.dumps(body).encode())
        if 300 <= status < 400:
            r.headers["Location"] = "https://evil.example/"
        return r

    def _resolve(self, host, port, **kw):
        address = "20.9.9.9" if host.startswith("login.") else self.address
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))]

    def __enter__(self):
        entra.clear_token_cache()
        self._patches = [
            mock.patch.object(HTTPAdapter, "send",
                              lambda adapter, request, **kw: self._send(request, **kw)),
            mock.patch("core.ssrf.socket.getaddrinfo", side_effect=self._resolve)]
        for p in self._patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in self._patches:
            p.stop()
        entra.clear_token_cache()
        providers._WITHOUT_REASONING.clear()


class AddressTests(SimpleTestCase):
    def test_any_form_of_the_address(self):
        for given in (HOST, f"https://{HOST}", f" https://{HOST}/ ", f"https://{HOST}:443",
                      "HTTPS://ACME.openai.azure.com/openai/v1/",
                      f"https://{HOST}/openai/deployments/chat/chat/completions?api-version=1"):
            with self.subTest(given):
                self.assertEqual(providers.azure_address(given), f"https://{HOST}")

    def test_what_is_no_address(self):
        for given in ("", "acme", f"http://{HOST}", f"https://{HOST}@evil.example",
                      f"https://evil.example\\@{HOST}", f"https://{HOST}:8443", "https://[::1]",
                      "ftp://x.y", f"https://{HOST}:x", f"https://a b.{HOST}"):
            with self.subTest(given), self.assertRaises(ValueError):
                providers.azure_address(given)

    def test_only_azures_own_names(self):
        for host in (HOST, "a.services.ai.azure.com", "a.cognitiveservices.azure.com",
                     "A.OpenAI.Azure.com."):
            self.assertTrue(host_under(host, providers.AZURE_DOMAINS), host)
        for host in ("openai.azure.com", ".openai.azure.com", "evilopenai.azure.com",
                     "evil-openai.azure.com", "a.openai.azure.com.evil.example",
                     "openai.azure.com.evil.example", "a.openai.azure.co", "azure.com",
                     "a.azure.com", ""):
            self.assertFalse(host_under(host, providers.AZURE_DOMAINS), host)


class _Azure(APITestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser("root", "r@e.com", "x"))

    def put(self, status=200, **body):
        r = self.client.put(URL, body, format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def conn(self):
        return providers.connection_from(DeploymentSettings.load())

    def ask(self, *answers, tools=(), **kw):
        with FakeAzure(*answers, **kw) as azure:
            events = list(providers.stream(
                self.conn(), "s", [{"role": "user", "content": "q"}], list(tools)))
        return azure, events

    def fails(self, *answers, tools=(), **kw):
        with FakeAzure(*answers, **kw), self.assertRaises(providers.ProviderError) as caught:
            list(providers.stream(self.conn(), "s", [{"role": "user", "content": "q"}],
                                  list(tools)))
        message = str(caught.exception)
        for secret in (SECRET, "azure-k3y", "token-1", "token-2"):
            self.assertNotIn(secret, message)
        return message


class RequestTests(_Azure):
    def test_with_entra_id(self):
        self.put(**ENTRA)
        azure, events = self.ask(TEXT)
        self.assertEqual("".join(e.text for e in events if e.kind == "text"), "Århus")
        self.assertEqual(azure.signed_in[0]["scope"], "https://ai.azure.com/.default")
        self.assertEqual(azure.signed_in[0]["client_secret"], SECRET)
        request, body, kw = azure.asked[0]
        self.assertEqual(request.url, "https://20.1.2.3/openai/v1/chat/completions")
        self.assertEqual(request.headers["Host"], HOST)
        self.assertEqual(request.headers["authorization"], "Bearer token-1")
        self.assertNotIn("api-key", request.headers)
        self.assertIs(kw["verify"], True)
        self.assertEqual((body["model"], body["max_completion_tokens"]), ("chat", 16000))
        self.assertNotIn("max_tokens", body)

    def test_with_a_key(self):
        self.put(**KEY)
        azure, _ = self.ask(TEXT)
        headers = azure.asked[0][0].headers
        self.assertEqual(headers["api-key"], "azure-k3y")
        self.assertNotIn("authorization", headers)
        self.assertEqual(azure.signed_in, [])

    def test_a_tool_call_and_the_tokens(self):
        self.put(**ENTRA)
        _, events = self.ask(TOOL, tools=[providers._READY])
        self.assertEqual([(e.tool_id, e.tool_name) for e in events if e.kind == "tool"],
                         [("c1", "ready")])
        usage = [e for e in events if e.kind == "usage"]
        self.assertEqual([(e.tokens_in, e.tokens_out) for e in usage], [(7, 3)])

    def test_a_tool_round_goes_back_the_openai_way(self):
        transcript = loop.Transcript(provider="azure")
        transcript.tool_round([{"id": "c", "name": "n", "arguments": {}, "result": "r",
                                "error": ""}])
        self.assertEqual([m["role"] for m in transcript.messages], ["assistant", "tool"])

    def test_one_sign_in_for_several_questions(self):
        self.put(**ENTRA)
        with FakeAzure(TEXT, TEXT) as azure:
            for _ in range(2):
                list(providers.stream(self.conn(), "s", [], []))
            self.assertEqual(len(azure.signed_in), 1)

    def test_a_refused_token_is_renewed_once(self):
        self.put(**ENTRA)
        azure, _ = self.ask(error(401), TEXT)
        self.assertEqual([r.headers["authorization"] for r, _b, _k in azure.asked],
                         ["Bearer token-1", "Bearer token-2"])
        self.assertIn("name of your resource", self.fails(error(401), error(401)))

    def test_the_certificate_is_always_checked(self):
        dep = DeploymentSettings.load()
        dep.ai_verify_tls = False  # left over from a local model
        dep.save()
        self.put(**KEY)
        self.assertIs(self.ask(TEXT)[0].asked[0][2]["verify"], True)


class ReasoningTests(_Azure):
    """GPT-6 on Chat Completions: tools only without reasoning, or not at all."""

    REFUSED = error(400, "Function tools with reasoning_effort are not supported for x in "
                         "/v1/chat/completions. To use function tools, use /v1/responses or set "
                         "reasoning_effort to 'none'.")
    NOT_NONE = error(400, "Unsupported value: 'reasoning_effort' does not support 'none' with "
                          "this model.")

    def efforts(self, azure):
        return [b.get("reasoning_effort") for _r, b, _k in azure.asked]

    def test_asked_again_without_and_remembered(self):
        self.put(**KEY)
        with FakeAzure(self.REFUSED, TOOL, TOOL, self.NOT_NONE, TOOL) as azure:
            for _ in range(3):  # before the third, somebody deploys another model
                events = list(providers.stream(self.conn(), "s", [], [providers._READY]))
                self.assertTrue(any(e.kind == "tool" for e in events))
        self.assertEqual(self.efforts(azure), [None, "none", "none", "none", None])

    def test_a_model_that_can_do_neither(self):
        self.put(**KEY)
        self.assertIn("Choose another model", self.fails(
            self.REFUSED, self.NOT_NONE, tools=[providers._READY]))
        self.assertEqual(providers._WITHOUT_REASONING, set())

    def test_openai_itself_too_but_no_gateway(self):
        def ask(url):
            conn = providers.Connection("openai", "m", url, "key-1")
            with FakeAzure(self.REFUSED, TOOL) as azure:
                list(providers.stream(conn, "s", [], [providers._READY]))
            return [b for _r, b, _k in azure.asked]

        first, second = ask("https://api.openai.com")
        self.assertEqual((first["max_completion_tokens"], second["reasoning_effort"]),
                         (16000, "none"))
        self.assertNotIn("max_tokens", first)
        self.assertNotIn("stream_options", first)
        with self.assertRaises(providers.ProviderError):
            ask("https://api.openai.com.gateway.example")
        conn = providers.Connection("openai", "m", "https://gateway.example", "key-1")
        with FakeAzure(TEXT) as azure:
            list(providers.stream(conn, "s", [], [providers._READY]))
        body = azure.asked[0][1]
        self.assertEqual(body["max_tokens"], 2048)
        self.assertNotIn("max_completion_tokens", body)


class ErrorTests(_Azure):
    def test_the_sign_in(self):
        self.put(**ENTRA)
        for code, words in entra.REASONS.items():
            said = self.fails(sign_in=(401, f"AADSTS{code}: {SECRET}"))
            self.assertIn(words, said)
        self.assertIn("AADSTS5", self.fails(sign_in=(400, f"AADSTS5: {SECRET}")))
        self.assertIn("302", self.fails(sign_in=(302, "moved")))

    def test_the_resource(self):
        self.put(**ENTRA)
        echo = f"{SECRET} token-1"
        for answer, words in (
            (error(403, echo), "Cognitive Services OpenAI User"),
            (error(404, echo, code="DeploymentNotFound"), "no deployment named chat"),
            (error(429, echo), "tokens per minute"),
            (error(400, "x", code="content_filter"), "content filter"),
            (error(400, f"odd {echo}"), "Azure answered 400: odd"),
            ((500, echo), "Azure answered 500"),
            ((302, ""), "redirect"),
        ):
            with self.subTest(words):
                self.assertIn(words, self.fails(answer))
        denied = error(401, "Principal does not have access", code="PermissionDenied")
        self.assertIn("Cognitive Services OpenAI User", self.fails(denied, denied))

    def test_a_wrong_key(self):
        self.put(**KEY)
        self.assertIn("refused the API key", self.fails(error(401, "bad azure-k3y")))

    def test_the_filter_in_the_middle(self):
        self.put(**KEY)
        for last in (chunk("content_filter"),
                     {"error": {"code": "content_filter", "message": "x"}}):
            self.assertIn("content filter", self.fails([FIRST, chunk(content="So"), last]))
        self.assertNotIn("azure-k3y", self.fails([{"error": {"message": "azure-k3y"}}]))


class GuardTests(_Azure):
    def test_a_private_endpoint_of_azure(self):
        for host in (HOST, "a.services.ai.azure.com", "a.cognitiveservices.azure.com"):
            self.put(**{**KEY, "ai_base_url": host})
            for address in ("10.1.2.3", "172.16.0.9", "192.168.4.4", "100.64.0.1"):
                with self.subTest(host=host, address=address):
                    self.assertEqual(len(self.ask(TEXT, address=address)[0].asked), 1)

    def test_nothing_else_inside(self):
        for host, address in (
            (HOST, "127.0.0.1"), (HOST, "169.254.169.254"), (HOST, "0.0.0.0"),
            (HOST, "::ffff:10.1.2.3"), (HOST, "fd00::1"), (HOST, "::1"),
            ("evil-openai.azure.com", "10.1.2.3"), ("acme.azure.com", "10.1.2.3"),
            ("a.openai.azure.com.evil.example", "10.1.2.3"), ("gateway.example", "10.1.2.3"),
            ("10.1.2.3", "10.1.2.3"),
        ):
            with self.subTest(host=host, address=address):
                self.put(**{**KEY, "ai_base_url": host})
                self.assertIn("non-public address", self.fails(address=address))

    def test_a_public_gateway_works(self):
        self.put(**{**KEY, "ai_base_url": "https://gateway.example"})
        self.assertEqual(len(self.ask(TEXT)[0].asked), 1)

    def test_the_sign_in_endpoint_is_never_inside(self):
        self.put(**{**ENTRA, "ai_authority": f"https://{HOST}"})
        self.assertIn("non-public address", self.fails(address="10.1.2.3"))


class SettingsTests(_Azure):
    def secrets(self):
        return DeploymentSettings.load().secrets or {}

    def test_saved_and_never_shown(self):
        body = self.put(**{**ENTRA, "ai_base_url": f"https://{HOST}/openai/v1"})
        self.assertEqual(body["ai_base_url"], f"https://{HOST}")
        self.assertTrue(body["ai_client_secret_set"])
        self.assertNotIn(SECRET, json.dumps(body))
        self.assertNotIn(SECRET, self.client.get(URL).content.decode())
        self.assertEqual(self.secrets(), {"ai_client_secret": SECRET})
        self.assertNotIn(SECRET, repr(self.conn()))
        self.put(ai_model="other", ai_client_secret="")
        self.assertEqual(self.secrets(), {"ai_client_secret": SECRET})

    def test_only_for_administrators(self):
        self.client.force_login(get_user_model().objects.create_user("u", "u@e.com", "x"))
        self.put(status=403, **ENTRA)

    def test_what_is_missing_is_said_at_the_field(self):
        self.assertEqual(set(self.put(400, ai_provider="azure")),
                         {"ai_base_url", "ai_model", "ai_directory_id", "ai_client_id"})
        self.assertEqual(set(self.put(400, **{**ENTRA, "ai_client_secret": ""})),
                         {"ai_client_secret"})
        self.assertEqual(set(self.put(400, **{**KEY, "ai_api_key": ""})), {"ai_api_key"})
        for field, bad in (("ai_base_url", f"http://{HOST}"), ("ai_authority", "http://login.x.y"),
                           ("ai_directory_id", "../common"), ("ai_client_id", "a b"),
                           ("ai_auth", "none")):
            with self.subTest(field):
                self.assertEqual(set(self.put(400, **{**ENTRA, field: bad})), {field})

    def test_the_client_secret_is_asked_again(self):
        self.put(**{**ENTRA, "ai_authority": "https://login.example"})
        for change in ({"ai_base_url": "other.openai.azure.com"},
                       {"ai_authority": "https://login.microsoftonline.us"}, {"ai_authority": ""},
                       {"ai_directory_id": "other.example"}, {"ai_client_id": "other"}):
            with self.subTest(change):
                self.assertIn("Enter it again", self.put(400, **change)["ai_client_secret"])
                self.assertEqual(self.secrets(), {"ai_client_secret": SECRET})
        self.put(ai_client_id="other", ai_client_secret="new")
        self.assertEqual(self.secrets(), {"ai_client_secret": "new"})

    def test_the_same_place_written_differently(self):
        self.put(**ENTRA)
        self.put(ai_base_url=f"https://{HOST.upper()}/openai/v1",
                 ai_authority="https://login.microsoftonline.com/",
                 ai_client_id=ENTRA["ai_client_id"].upper())

    def test_a_secret_goes_when_it_is_no_longer_used(self):
        self.put(**ENTRA)
        self.put(**KEY)
        self.assertEqual(self.secrets(), {"ai_api_key": "azure-k3y"})
        self.assertIn("Enter it again", self.put(400, ai_provider="openai")["ai_api_key"])
        self.put(**ENTRA)
        self.assertEqual(self.secrets(), {"ai_client_secret": SECRET})
        self.put(ai_provider="openai", ai_api_key="sk")
        self.assertEqual(self.secrets(), {"ai_api_key": "sk"})
        self.put(**ENTRA)
        self.put(ai_provider="")
        self.assertEqual(self.secrets(), {})

    def test_another_services_secret_stays(self):
        dep = DeploymentSettings.load()
        dep.secrets = {"azure_client_secret": "kv"}
        dep.save()
        self.put(**ENTRA)
        self.put(ai_provider="local")
        self.assertEqual(self.secrets(), {"azure_client_secret": "kv"})

    def test_the_test_button_tries_a_tool(self):
        self.put(**ENTRA)
        for answer, status, words in ((TOOL, 200, "ready"), (TEXT, 400, "didn't call a tool"),
                                      (error(404), 400, "no deployment"),
                                      ([], 400, "isn't from a model provider")):
            with self.subTest(words), FakeAzure(answer) as azure:
                r = self.client.post(f"{URL}test/")
                self.assertEqual(r.status_code, status, r.content)
                self.assertIn(words, r.content.decode())
                self.assertEqual(azure.asked[0][1]["tools"][0]["function"]["name"], "ready")
