from django.db.models.signals import post_delete, pre_delete
from django.test import SimpleTestCase

from core.batch_memo import batch_memo


def _for_every_model(signal) -> list:
    return [r[0][0] for r in signal.receivers if r[0][1] == id(None)]


class DeleteReceiverTests(SimpleTestCase):
    """A delete receiver for every model makes Django read each row before it
    deletes it, so none may stay connected."""

    def test_none_outside_a_batch(self):
        self.assertEqual(_for_every_model(pre_delete), [])
        self.assertEqual(_for_every_model(post_delete), [])

    def test_listens_while_any_batch_is_open(self):
        with batch_memo():
            with batch_memo():
                self.assertEqual(_for_every_model(post_delete), ["batch_memo:delete"])
            self.assertEqual(_for_every_model(post_delete), ["batch_memo:delete"])
        self.assertEqual(_for_every_model(post_delete), [])

    def test_stops_after_an_error(self):
        with self.assertRaises(ValueError), batch_memo():
            raise ValueError
        self.assertEqual(_for_every_model(post_delete), [])
