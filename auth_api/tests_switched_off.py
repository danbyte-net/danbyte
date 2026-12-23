"""*After an upgrade* names whom a switched-off grant concerns (#613)."""
from __future__ import annotations

from django.contrib.auth.models import Group, User

from core.upgrade_notes import NOTES

from .models import ObjectPermission
from .switched_off import concerned
from .tests_reach_queries import _Base


class SwitchedOffTests(_Base):
    def names(self, pairs):
        return [(u.username, t.name) for u, t in pairs]

    def note(self, id_):
        return next(n for n in NOTES if n.id == id_)

    def test_who_lost_one_and_whose_to_look_at(self):
        a, b, off = self.tenant("A"), self.tenant("B"), self.tenant("Off", is_active=False)
        crew = Group.objects.create(name="crew")
        lost = self.person("lost", groups=[crew])
        kept, fine = self.person("kept", a), self.person("fine")
        self.person("colleague", a)
        left, admin = self.person("left", is_active=False), self.person("adm", role="admin")
        root = self.person("root", is_superuser=True)
        self.assertEqual(concerned(), ([], []))
        self.assertTrue(self.note("0.22.0-switched-off-lost").check())
        self.grant(a, off, users=[kept, fine, left, admin, root], groups=[crew], enabled=False)
        # Nobody else had one there, so it opened nothing before either.
        self.assertEqual(self.names(concerned()[0]), [])
        self.assertEqual(self.names(concerned()[1]), [("kept", "A")])
        self.grant(a, users=[fine])
        self.grant(b, users=[lost], enabled=False)
        got_lost, got_kept = concerned()
        self.assertEqual(self.names(got_lost), [("lost", "A")])
        self.assertEqual(self.names(got_kept), [("kept", "A")])
        for id_, user in (("lost", lost), ("kept", kept)):
            card = self.note(f"0.22.0-switched-off-{id_}")
            self.assertFalse(card.check())
            self.assertEqual(card.as_dict()["links"], [
                {"page": f"/people/{user.pk}?tab=access", "label": f"{user.username}: A"}])
        lost.profile.tenants.add(a)  # somebody decided
        self.assertEqual(self.names(concerned()[0]), [])

    def test_many_are_counted(self):
        a = self.tenant("A")
        people = [self.person(f"u{n:02}", a) for n in range(23)]
        self.grant(a, users=people, enabled=False)
        card = self.note("0.22.0-switched-off-kept").as_dict()
        self.assertEqual((len(card["links"]), card["more"]), (20, 3))
        for few in (2, 23):
            ObjectPermission.objects.get(enabled=False).users.set(people[:few])
            with self.assertNumQueries(11):
                concerned()
        self.assertEqual(User.objects.count(), 23)
