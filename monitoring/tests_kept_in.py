"""The line under a password field follows the store that is really in use."""
from django.contrib.auth.models import User
from django.test import TestCase

from core.models import DeploymentSettings


class KeptInTests(TestCase):
    def said(self, **settings):
        row = DeploymentSettings.load()
        for field, value in settings.items():
            setattr(row, field, value)
        row.save()
        return self.client.get("/api/me/").json()["secret_store"]

    def test_it_names_the_store_in_use(self):
        self.client.force_login(User.objects.create_user("ann"))
        self.assertEqual(self.said(secrets_provider="")["in"], "")
        self.assertEqual(self.said(secrets_provider="local")["in"], "Danbyte's encrypted store")
        # Picked and not set up is none at all.
        self.assertEqual(self.said(secrets_provider="vault")["in"], "")
        got = self.said(secrets_provider="vault", vault_addr="https://vault.example",
                        secrets={"vault_token": "t"})
        self.assertEqual(got["in"], "Vault")
        self.assertEqual(got["stores"]["azure"], "Azure Key Vault")
        self.assertNotIn("vault.example", str(got))
