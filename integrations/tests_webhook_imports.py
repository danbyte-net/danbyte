"""Webhooks and imports: one message for a whole file, and none lost when a
worker dies between saving its rows and queueing their messages (#578)."""
import uuid
from datetime import timedelta
from unittest import mock

from django.utils import timezone

from api.tests_import_runs import RunCase
from integrations import webhooks
from integrations.models import Webhook
from jobs import runs
from jobs.models import RunOutbox


class ImportWebhookTests(RunCase):
    def hook(self, **kw):
        kw = {"on_create": False, "on_update": False, "object_types": ["site"], **kw}
        return Webhook.objects.create(
            tenant=self.t1, name=uuid.uuid4().hex, payload_url="https://hooks.example/x", **kw)

    def sent(self, work):
        """What is queued while ``work`` runs, the commits included."""
        with mock.patch.object(webhooks, "_enqueue") as queue, \
                self.captureOnCommitCallbacks(execute=True):
            work()
        for c in queue.call_args_list:
            self.assertEqual(str(c.args[5]), str(self.t1.pk))
        return [c.args[:5] for c in queue.call_args_list]

    def test_one_message_for_a_run(self):
        hook = self.hook(on_import=True)
        self.hook(on_import=True, object_types=["device"])
        run_id = self.start([*self.names(120), {"name": ""}])
        (hooks, event, slug, object_id, data), = self.sent(lambda: runs.work(run_id))
        self.assertEqual((hooks, event, slug, object_id),
                         ([str(hook.pk)], "import_finished", "site", run_id))
        self.assertEqual({k: data[k] for k in ("state", "file", "total", "created", "failed")},
                         {"state": "done", "file": "f.csv", "total": 121, "created": 120,
                          "failed": 1})

    def test_a_direct_import_too_but_no_check(self):
        self.hook(on_import=True)
        (_, event, _, object_id, data), = self.sent(lambda: self.send(self.names(2)))
        self.assertEqual((event, object_id, data["created"]), ("import_finished", "", 2))
        self.assertEqual(self.sent(lambda: self.send(self.names(2), dry_run=True)), [])
        run_id = self.start(self.names(5), dry_run=True)
        self.assertEqual(self.sent(lambda: runs.work(run_id)), [])

    def test_a_refused_file_says_nothing_was_imported(self):
        self.hook(on_import=True)
        run_id = self.start([*self.names(4), {"name": ""}], only_if_valid=True)
        (*_, data), = self.sent(lambda: runs.work(run_id))
        self.assertEqual((data["state"], data["created"], data["failed"]), ("failed", 0, 1))

    def test_a_cancelled_run_that_did_nothing_is_silent(self):
        self.hook(on_import=True)
        run_id = self.start(self.names(5))
        self.assertEqual(self.sent(lambda: runs.cancel(run_id)), [])

    def test_per_object_messages_are_as_before(self):
        self.hook(on_create=True)
        run_id = self.start(self.names(5))
        self.assertEqual([a[1] for a in self.sent(lambda: runs.work(run_id))], ["created"] * 5)
        self.assertFalse(RunOutbox.objects.exists())

    def test_messages_of_a_worker_that_died_are_sent_by_the_sweep(self):
        self.hook(on_create=True)
        run_id = self.start([*self.names(5), {"name": ""}])
        # Its rows are in, and then it is gone: the row in the outbox stays.
        with mock.patch.object(RunOutbox, "delete"):
            runs.work(run_id)
        left = RunOutbox.objects.first()
        self.assertEqual(len(left.calls), 5)
        with mock.patch.object(webhooks, "_enqueue") as queue:
            runs.sweep()
            queue.assert_not_called()  # it may still be on its way
            RunOutbox.objects.update(created_at=timezone.now() - timedelta(minutes=3))
            with mock.patch.object(runs, "queue_up", return_value=False):
                runs.sweep()
            queue.assert_not_called()
            runs.sweep()
        self.assertIn("created", {c.args[1] for c in queue.call_args_list})
        self.assertEqual(queue.call_args_list[0].args[4]["name"], "s001")
        self.assertFalse(RunOutbox.objects.exists())
