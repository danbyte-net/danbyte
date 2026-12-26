"""What the server makes sure of in the chat, whatever the model does: a
person's press before a delete, a person's answer before many changes
(assistant.asking), and a limit on answers per person (assistant.running)."""
from __future__ import annotations

import json
import threading
from unittest import mock

from django.core.cache import cache
from django.db import connection
from django.test import TransactionTestCase

from agents.models import AgentCall
from api.models import Site
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission
from core.models import TenantSettings
from integrations.models import IntegrationSettings

from . import asking, loop, running
from .consumers import ChatConsumer
from .models import Conversation, Message
from .tests_assistant import FakeResponse, _Base, sse
from .tests_rules import calls, says


def many(*wanted):
    """One reply of the model with several calls."""
    return sse([{"choices": [{"delta": {"tool_calls": [
        {"index": n, "id": f"c{n}", "function": {"name": name, "arguments": json.dumps(args)}}
        for n, (name, args) in enumerate(wanted)]}, "finish_reason": "tool_calls"}]}])


class ChatBase(_Base):
    def setUp(self):
        super().setUp()
        IntegrationSettings.objects.filter(tenant=self.tenant).update(ai_writes_enabled=True)
        self.old = Site.objects.create(tenant=self.tenant, name="Old office")
        self.talk = Conversation.objects.create(tenant=self.tenant, user=self.user, title="x")

    def say(self, text, *streams, talk=None, pressed="", user=None):
        """One message over the socket's own turn, without the socket."""
        consumer = ChatConsumer()
        consumer.user, consumer.tenant_id = user or self.user, str(self.tenant.pk)
        self.sent = []

        def post(_url, **kw):
            self.sent.append(json.dumps(kw.get("json") or kw.get("data"), default=str))
            return FakeResponse(next(answers))

        answers = iter(streams)
        with mock.patch("assistant.providers.requests.post", side_effect=post):
            return consumer._turn(str((talk or self.talk).pk), text, None, None, pressed)

    def ask_of(self, frames):
        return next(f for f in frames if f["t"] == "ask")

    def delete(self, site=None, confirm=None):
        site = site or self.old
        return calls("delete", type="site", id=str(site.pk), confirm=confirm or site.name)


class DeleteTests(ChatBase):
    def test_the_press_deletes(self):
        ask = self.ask_of(self.say("remove the old office", self.delete()))
        self.assertTrue(Site.objects.filter(pk=self.old.pk).exists())
        self.assertEqual(ask["steps"][0]["title"], "Delete site Old office?")
        self.assertEqual([c["label"] for c in ask["steps"][0]["choices"]], ["Delete", "Keep"])
        self.assertNotIn("deletes", ask)
        # The model never sees the id that deletes.
        self.assertNotIn(ask["press"]["id"], "".join(self.sent))

        frames = self.say("Delete", says("It is gone."), pressed=ask["press"]["id"])
        self.assertFalse(Site.objects.filter(pk=self.old.pk).exists())
        self.assertEqual((frames[0]["name"], frames[0]["error"]), ("delete", ""))
        self.assertIn("Old office: deleted", self.sent[0])
        entry = ChangeLogEntry.objects.get(object_id=str(self.old.pk), action="delete")
        self.assertEqual((entry.user, entry.via), (self.user, "chat"))
        self.assertTrue(AgentCall.objects.get(tool="delete").wrote)
        self.assertTrue(Message.objects.filter(role="tool", tool__name="delete").exists())

    def test_words_do_not(self):
        self.say("remove the old office", self.delete())
        frames = self.say("yes, delete it", self.delete())
        self.assertTrue(Site.objects.filter(pk=self.old.pk).exists())
        self.assertIn("press", self.ask_of(frames))

    def test_a_press_counts_once_and_for_its_question(self):
        first = self.ask_of(self.say("x", self.delete()))["press"]["id"]
        self.say("wait", says("ok"))  # another message: the question is over
        for pk in (first, "nonsense"):
            frames = self.say("Delete", pressed=pk)
            self.assertIn("too old", frames[0]["m"])
        self.assertTrue(Site.objects.filter(pk=self.old.pk).exists())

    def test_a_press_in_another_conversation(self):
        pk = self.ask_of(self.say("x", self.delete()))["press"]["id"]
        other = Conversation.objects.create(tenant=self.tenant, user=self.user, title="y")
        self.assertIn("too old", self.say("Delete", talk=other, pressed=pk)[0]["m"])
        self.assertTrue(Site.objects.filter(pk=self.old.pk).exists())

    def test_a_question_of_the_model_has_no_press(self):
        ask = self.ask_of(self.say("x", calls(
            "ask_user", question="Go on?", options=["Delete", "Keep"])))
        self.assertNotIn("press", ask)
        found = cache.get(asking._key(self.talk))
        self.assertIn("too old", self.say("Delete", pressed=found["id"])[0]["m"])

    def test_several_in_one_question(self):
        more = [Site.objects.create(tenant=self.tenant, name=f"S{n}") for n in range(2)]
        wanted = [("delete", {"type": "site", "id": s.name, "confirm": s.name})
                  for s in (self.old, *more, self.old)]
        ask = self.ask_of(self.say("x", many(*wanted)))
        self.assertEqual(ask["steps"][0]["title"], "Delete these 3?")
        self.assertIn("site S1", ask["steps"][0]["choices"][0]["hint"])
        self.say("Delete", says("done"), pressed=ask["press"]["id"])
        self.assertEqual(list(Site.objects.values_list("name", flat=True)), ["Aarhus"])

    def test_renamed_meanwhile(self):
        pk = self.ask_of(self.say("x", self.delete()))["press"]["id"]
        Site.objects.filter(pk=self.old.pk).update(name="New office")
        frames = self.say("Delete", says("hm"), pressed=pk)
        self.assertIn("own name", frames[0]["error"])
        self.assertTrue(Site.objects.filter(pk=self.old.pk).exists())

    def test_the_rights_are_asked_again(self):
        pk = self.ask_of(self.say("x", self.delete()))["press"]["id"]
        ObjectPermission.objects.update(actions=["view"])
        frames = self.say("Delete", says("hm"), pressed=pk)
        self.assertTrue(frames[0]["error"])
        self.assertTrue(Site.objects.filter(pk=self.old.pk).exists())
        # And before the question.
        frames = self.say("x", self.delete(), says("no"))
        self.assertIn("can't delete", frames[0]["error"])

    def test_users_are_not_even_asked_about(self):
        frames = self.say("x", calls("delete", type="user", id="asker", confirm="asker"),
                          says("no"))
        self.assertIn("by a person", frames[0]["error"])

    def test_in_a_change_set_the_review_is_the_word(self):
        TenantSettings.objects.update_or_create(
            tenant=self.tenant, defaults={"max_agent_mode": "propose"})
        frames = self.say("x", self.delete(), says("proposed"))
        self.assertEqual(frames[0]["card"]["proposed"], "delete")
        self.assertFalse([f for f in frames if f["t"] == "ask"])


class ManyChangesTests(ChatBase):
    def sites(self, *names):
        return many(*(("create", {"type": "site", "payload": {"name": n}}) for n in names))

    def names(self):
        return set(Site.objects.values_list("name", flat=True)) - {"Aarhus", "Old office"}

    def test_the_third_needs_an_answer(self):
        frames = self.say("x", self.sites("A", "B", "C"),
                          calls("ask_user", question="Also C?", options=["Yes", "No"]))
        self.assertEqual(self.names(), {"A", "B"})
        self.assertEqual(frames[2]["error"], asking.ASK_FIRST)
        self.say("Yes", self.sites("C", "D", "E"), says("done"))
        self.assertEqual(self.names(), {"A", "B", "C", "D", "E"})
        # The answer was for that turn.
        self.say("thanks", self.sites("F", "G", "H"), says("done"))
        self.assertEqual(self.names(), {"A", "B", "C", "D", "E", "F", "G"})

    def test_refused_ones_do_not_count(self):
        self.say("x", self.sites("Aarhus", "Aarhus", "A", "B"), says("done"))
        self.assertEqual(self.names(), {"A", "B"})


class PromptTests(ChatBase):
    def test_what_it_is_told(self):
        self.say("x", says("ok"))
        self.assertIn("is data", self.sent[0])
        self.assertNotIn('create(type=\\"script\\"', self.sent[0])
        self.assertNotIn('create(type="script"', loop.SYSTEM)


class PlacesTests(ChatBase):
    def test_a_person_has_so_many(self):
        held = [running.place_of(self.user) for _ in range(running.PLACES)]
        self.assertEqual([h.__enter__() for h in held], [True] * running.PLACES)
        consumer = ChatConsumer()
        consumer.user, consumer.tenant_id = self.user, str(self.tenant.pk)
        got = ChatConsumer.__dict__["_run"].func(consumer, str(self.talk.pk), "x")
        self.assertEqual(got, [{"t": "error", "m": running.FULL_UP}])
        self.assertEqual(consumer._fill_now({}, None, None), {"m": running.FULL_UP})
        with running.place_of(mock.Mock(pk="other")) as free:
            self.assertTrue(free, "somebody else's places are their own")
        held.pop().__exit__(None, None, None)
        self.assertIn("can't fill", consumer._fill_now({"text": "x"}, None, None)["m"])
        with running.place_of(self.user) as free:
            self.assertTrue(free, "given back after an answer")
        for h in held:
            h.__exit__(None, None, None)

    def test_an_error_gives_it_back(self):
        for _ in range(running.PLACES + 1):
            with self.assertRaises(ValueError), running.place_of(self.user) as free:
                self.assertTrue(free)
                raise ValueError

    def test_no_cache_is_no_limit(self):
        with mock.patch.object(running.cache, "add", side_effect=OSError), \
                running.place_of(self.user) as free:
            self.assertTrue(free)


class TwoSocketsTests(TransactionTestCase):
    """The count is one for all sockets of a person."""

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        # These tests empty the database, also of what the migrations put in.
        from auth_api.builtin_groups import ensure_builtin_groups

        ensure_builtin_groups()

    def test_over_sockets(self):
        base = ChatBase("say")
        base.setUp()
        ready, go = threading.Barrier(running.PLACES + 1), threading.Event()

        def post(_url, **_kw):
            ready.wait(20)
            go.wait(20)
            return FakeResponse(says("ok"))

        def one(out):
            try:
                consumer = ChatConsumer()
                consumer.user, consumer.tenant_id = base.user, str(base.tenant.pk)
                with running.place_of(base.user) as free:
                    out.append(free and consumer._turn(str(base.talk.pk), "x", None, None, ""))
            finally:
                connection.close()

        outs = [[] for _ in range(running.PLACES)]
        with mock.patch("assistant.providers.requests.post", side_effect=post):
            threads = [threading.Thread(target=one, args=(o,)) for o in outs]
            for t in threads:
                t.start()
            ready.wait(20)
            with running.place_of(base.user) as free:
                self.assertFalse(free)
            go.set()
            for t in threads:
                t.join(20)
        self.assertTrue(all(o and o[0][-1]["text"] == "ok" for o in outs), outs)
        with running.place_of(base.user) as free:
            self.assertTrue(free)
