"""Post-quantum settings on IPsec profiles and the label per tunnel (#583)."""
from __future__ import annotations

import json

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase
from rest_framework.test import APITestCase

from audit.models import ChangeAction, ChangeLogEntry
from auth_api.models import ObjectPermission, UserProfile
from auth_api.proof_testing import ProvedClient
from core.models import DeploymentSettings, Organization, Tenant

from . import key_exchange as kx
from .models import IPSecProfile, Tunnel

User = get_user_model()
URL = "/api/ipsec-profiles/"
KEM = {"additional_key_exchanges": ["ml-kem-768"], "kem_policy": "required"}


def _label(**fields) -> str:
    return kx.assess_profile(IPSecProfile(**fields))["value"]


class MethodListTests(SimpleTestCase):
    def test_the_numbers_are_the_registry_s(self):
        # IANA, Transform Type 4: 1, 2, 5, 14-37 are assigned; 3-4 reserved.
        self.assertEqual({m.number for m in kx.METHODS}, {1, 2, 5, *range(14, 38)})
        self.assertEqual(kx.group_label(20), "20 - NIST P-384")
        self.assertEqual(kx.group_label(999), "999")
        self.assertEqual(
            {m.number: m.name for m in kx.METHODS if m.judgement == kx.POST_QUANTUM},
            {35: "ML-KEM-512", 36: "ML-KEM-768", 37: "ML-KEM-1024"},
        )
        self.assertEqual(
            {m.number for m in kx.METHODS if m.judgement == kx.WEAK},
            {1, 2, 5, 22, 23, 24, 25},
        )


class LabelTests(SimpleTestCase):
    def test_the_label_per_profile(self):
        kem = ["ml-kem-768"]
        for want, fields in (
            ("classical", {}),
            ("classical", {"ike_version": 1}),
            ("quantum_safe", {"additional_key_exchanges": kem, "kem_policy": "required"}),
            ("may_fall_back", {"additional_key_exchanges": kem, "kem_policy": "optional"}),
            # A row that says neither is never called safe.
            ("may_fall_back", {"additional_key_exchanges": kem}),
            ("quantum_safe", {"ppk_policy": "required"}),
            ("may_fall_back", {"ppk_policy": "optional"}),
            ("quantum_safe", {"additional_key_exchanges": kem, "kem_policy": "optional",
                              "ppk_policy": "required"}),
            ("may_fall_back", {"additional_key_exchanges": kem, "kem_policy": "optional",
                               "ppk_policy": "optional"}),
            # Saved before 0.22 as a plain group number.
            ("quantum_safe", {"dh_group": 36}),
            ("unknown", {"dh_group": 36, "ike_version": 1}),
            ("unknown", {"dh_group": 999}),
            # The first keys come from the IKE exchange, whatever PFS says.
            ("classical", {"pfs_group": 36}),
        ):
            with self.subTest(fields):
                self.assertEqual(_label(**fields), want)

    def test_a_tunnel_takes_its_profile_s_label(self):
        safe = IPSecProfile(**KEM)
        for want, tunnel in (
            ("quantum_safe", Tunnel(ipsec_profile=safe)),
            ("quantum_safe", Tunnel(ipsec_profile=safe, encapsulation="gre")),
            ("unknown", Tunnel()),
            ("unknown", Tunnel(ipsec_profile=safe, encapsulation="wireguard")),
        ):
            self.assertEqual(kx.assess_tunnel(tunnel)["value"], want)


class _Api(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="Acme", slug="acme")
        self.tenant = Tenant.objects.create(org=org, name="Acme", slug="acme")
        self.other = Tenant.objects.create(org=org, name="Other", slug="other")
        self.login(User.objects.create_superuser("root", "r@a.c", "pw"))
        ds = DeploymentSettings.load()
        ds.secrets_provider = "local"
        ds.save(update_fields=["secrets_provider"])

    def login(self, user):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def create(self, name="p", status=201, **extra):
        r = self.client.post(URL, {"name": name, **extra}, format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def patch(self, pk, status=200, **body):
        r = self.client.patch(f"{URL}{pk}/", body, format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r.json()


class ProfileApiTests(_Api):
    def test_a_post_quantum_profile_saves_and_reads_back(self):
        body = self.create(dh_group=20, ipsec_encryption="aes-256-gcm", **KEM)
        self.assertEqual(body["additional_key_exchanges"], ["ml-kem-768"])
        self.assertEqual(body["additional_key_exchanges_display"], ["ML-KEM-768"])
        self.assertEqual(body["dh_group_display"], "20 - NIST P-384")
        self.assertEqual(body["ipsec_encryption_display"], "AES-256-GCM")
        self.assertEqual(body["quantum_safety"]["value"], "quantum_safe")

    def test_the_order_is_kept(self):
        both = ["ml-kem-1024", "ml-kem-768"]
        pk = self.create(additional_key_exchanges=both, kem_policy="required")["id"]
        self.assertEqual(
            self.client.get(f"{URL}{pk}/").json()["additional_key_exchanges"], both)

    def test_a_plain_profile_means_what_it_meant(self):
        body = self.create()
        self.assertEqual(body["ipsec_encryption"], "")
        self.assertIsNone(body["ipsec_lifetime"])
        self.assertEqual(body["additional_key_exchanges"], [])
        self.assertEqual(body["quantum_safety"]["value"], "classical")

    def test_what_does_not_fit_is_refused_with_its_field(self):
        for field, body in (
            ("dh_group", {"dh_group": 999}),
            ("dh_group", {"dh_group": 3}),
            ("pfs_group", {"pfs_group": 38}),
            ("dh_group", {"dh_group": 36, "ike_version": 1}),
            ("additional_key_exchanges", {**KEM, "ike_version": 1}),
            ("ppk_policy", {"ppk_policy": "required", "ike_version": 1}),
            ("kem_policy", {"additional_key_exchanges": ["ml-kem-768"]}),
            ("kem_policy", {"kem_policy": "required"}),
            ("additional_key_exchanges", {**KEM, "additional_key_exchanges": ["kyber"]}),
            ("additional_key_exchanges", {**KEM, "additional_key_exchanges": "ml-kem-768"}),
            ("additional_key_exchanges", {**KEM, "additional_key_exchanges": [36]}),
            ("additional_key_exchanges", {**KEM, "additional_key_exchanges": None}),
            ("additional_key_exchanges",
             {**KEM, "additional_key_exchanges": ["ml-kem-768", "ml-kem-768"]}),
            ("additional_key_exchanges",
             {**KEM, "additional_key_exchanges": ["ml-kem-768"] * 8}),
            ("ppk_id", {"ppk_id": "hq"}),
            ("ppk", {"ppk": "secret"}),
        ):
            with self.subTest(body):
                self.assertEqual(list(self.create(status=400, **body)), [field])

    def test_an_older_profile_with_an_unknown_group_keeps_saving(self):
        p = IPSecProfile.objects.create(
            tenant=self.tenant, name="old", dh_group=999, pfs_group=998)
        self.assertEqual(self.patch(p.pk, description="x")["dh_group"], 999)
        self.patch(p.pk, dh_group=999, pfs_group=998, name="older")
        self.assertIn("dh_group", self.patch(p.pk, status=400, dh_group=997))
        # ML-KEM on IKEv1, saved when nothing checked it.
        q = IPSecProfile.objects.create(
            tenant=self.tenant, name="v1", dh_group=36, ike_version=1)
        self.patch(q.pk, description="x")

    def test_moving_to_ikev1_names_every_setting_that_needs_ikev2(self):
        pk = self.create(ppk_policy="optional", **KEM)["id"]
        self.assertEqual(
            set(self.patch(pk, status=400, ike_version=1)),
            {"additional_key_exchanges", "ppk_policy"},
        )

    def test_removing_the_exchanges_takes_the_policy_along(self):
        pk = self.create(**KEM)["id"]
        body = self.patch(pk, additional_key_exchanges=[])
        self.assertEqual(body["kem_policy"], "")
        self.assertEqual(body["quantum_safety"]["value"], "classical")

    def test_the_groups_are_listed_for_the_form(self):
        rows = self.client.get(f"{URL}key-exchanges/").json()
        self.assertEqual(len(rows), len(kx.METHODS))
        self.assertIn({"number": 36, "name": "ML-KEM-768", "label": "36 - ML-KEM-768",
                       "judgement": "quantum_safe", "additional": "ml-kem-768"}, rows)

    def test_unknown_fields_are_named_and_refused_when_asked(self):
        r = self.client.post(URL, {"name": "a", "ml_kem": True}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r["X-Danbyte-Unknown-Fields"], "ml_kem")
        self.assertIn("ml_kem", r["Warning"])
        # What a client read may be sent back, read-only fields included.
        r = self.client.put(f"{URL}{r.json()['id']}/", r.json(), format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertNotIn("X-Danbyte-Unknown-Fields", r)
        r = self.client.post(
            URL, {"name": "b", "kem_polcy": "required"}, format="json",
            HTTP_X_DANBYTE_STRICT="1")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json(), {"kem_polcy": ["Unknown field. Did you mean kem_policy?"]})
        self.assertFalse(IPSecProfile.objects.filter(name="b").exists())


class PpkTests(_Api):
    client_class = ProvedClient

    def test_the_key_goes_to_the_store_beside_the_psk(self):
        from monitoring.secret_store import active_secret_store

        body = self.create(psk="login", ppk="horse", ppk_policy="required", ppk_id="hq")
        p = IPSecProfile.objects.get(pk=body["id"])
        self.assertTrue(body["ppk_set"])
        self.assertNotIn("ppk", body)
        self.assertNotIn("horse", str(p.__dict__))
        self.assertEqual(p.ppk_secret_path, f"ipsec-ppks/{p.id}")
        self.assertEqual((p.resolve_psk(), p.resolve_ppk()), ("login", "horse"))
        paths = [p.psk_secret_path, p.ppk_secret_path]
        self.client.delete(f"{URL}{p.id}/")
        for path in paths:
            self.assertIsNone(active_secret_store().get(self.tenant.id, path))

    def test_reveal_is_audited_and_the_change_log_never_holds_the_key(self):
        pk = self.create(ppk="horse", ppk_policy="required")["id"]
        self.patch(pk, ppk="battery")
        r = self.client.post(f"{URL}{pk}/reveal-ppk/")
        self.assertEqual(r.json(), {"ppk": "battery"})
        log = ChangeLogEntry.objects.filter(object_id=str(pk))
        self.assertEqual(log.get(action=ChangeAction.REVEAL).changes, {"revealed": "ppk"})
        text = str(list(log.values()))
        self.assertNotIn("horse", text)
        self.assertNotIn("battery", text)

    def test_blank_keeps_null_clears_and_off_clears(self):
        pk = self.create(ppk="horse", ppk_policy="required", ppk_id="hq")["id"]
        self.assertTrue(self.patch(pk, ppk="")["ppk_set"])
        self.assertFalse(self.patch(pk, ppk=None)["ppk_set"])
        self.assertTrue(self.patch(pk, ppk="again")["ppk_set"])
        body = self.patch(pk, ppk_policy="")
        self.assertEqual((body["ppk_set"], body["ppk_id"]), (False, ""))

    def test_no_store_no_key(self):
        ds = DeploymentSettings.load()
        ds.secrets_provider = ""
        ds.save(update_fields=["secrets_provider"])
        self.assertIn("ppk", self.create(status=400, ppk="horse", ppk_policy="required"))

    def test_viewing_a_profile_does_not_reveal_its_ppk(self):
        pk = self.create(ppk="horse", ppk_policy="required")["id"]
        user = User.objects.create_user("viewer", password="pw")
        UserProfile.objects.get_or_create(user=user)[0].tenants.add(self.tenant)
        perm = ObjectPermission.objects.create(
            name="v", object_types=["ipsecprofile"], actions=["view"])
        perm.users.add(user)
        perm.tenants.add(self.tenant)
        self.login(user)
        self.assertEqual(self.client.get(f"{URL}{pk}/").status_code, 200)
        self.assertEqual(self.client.get(f"{URL}key-exchanges/").status_code, 200)
        self.assertEqual(self.client.post(f"{URL}{pk}/reveal-ppk/").status_code, 403)

    def test_a_key_never_lands_in_a_plan(self):
        from planning.diffing import strip_secrets

        kept = strip_secrets(
            IPSecProfile, {"name": "x", "psk": "a", "ppk": "b", "ppk_id": "hq"})
        self.assertEqual(kept, {"name": "x", "ppk_id": "hq"})


class TunnelLabelTests(_Api):
    def setUp(self):
        super().setUp()

        def profile(name, tenant=self.tenant, **kw):
            return IPSecProfile.objects.create(tenant=tenant, name=name, **kw)

        def tunnel(name, tenant=self.tenant, **kw):
            return Tunnel.objects.create(tenant=tenant, name=name, **kw)

        safe = profile("safe", **KEM)
        tunnel("safe", ipsec_profile=safe)
        tunnel("fallback", ipsec_profile=profile(
            "fallback", additional_key_exchanges=["ml-kem-768"], kem_policy="optional"))
        tunnel("classical", ipsec_profile=profile("classical"))
        tunnel("none")
        tunnel("wg", encapsulation="wireguard", ipsec_profile=safe)
        tunnel("theirs", self.other, ipsec_profile=profile("theirs", self.other))

    def names(self, value):
        r = self.client.get("/api/tunnels/", {"quantum_safety": value})
        self.assertEqual(r.status_code, 200, r.content)
        return {t["name"] for t in r.json()["results"]}

    def test_the_filter_and_the_label_agree(self):
        rows = self.client.get("/api/tunnels/").json()["results"]
        self.assertEqual(len(rows), 5)
        for value in kx.LABELS:
            want = {t["name"] for t in rows if t["quantum_safety"]["value"] == value}
            self.assertTrue(want)
            self.assertEqual(self.names(value), want)
        self.assertEqual(self.names("not_quantum_safe"), {"fallback", "classical", "none", "wg"})
        self.assertEqual(self.names("classical,unknown"), {"classical", "none", "wg"})

    def test_an_unknown_label_is_refused(self):
        r = self.client.get("/api/tunnels/", {"quantum_safety": "safe"})
        self.assertEqual(r.status_code, 400)

    def test_another_tenant_s_profile_can_not_be_used(self):
        theirs = IPSecProfile.objects.get(name="theirs")
        r = self.client.post("/api/tunnels/", {"name": "x", "ipsec_profile_id": str(theirs.pk)},
                             format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.client.get(f"{URL}{theirs.pk}/").status_code, 404)

    def test_the_sign_in_is_its_own_field(self):
        pk = self.create("keyed", psk="login")["id"]
        t = Tunnel.objects.create(tenant=self.tenant, name="keyed", ipsec_profile_id=pk)
        body = self.client.get(f"/api/tunnels/{t.pk}/").json()
        self.assertEqual(body["sign_in"], "Pre-shared key")
        self.assertEqual(body["quantum_safety"]["value"], "classical")


class ImportExportTests(_Api):
    def io(self, rows, dry_run=False):
        r = self.client.post("/api/io/ipsecprofile/import/",
                             {"rows": rows, "dry_run": dry_run}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_a_file_without_the_new_columns_imports(self):
        self.io([{"name": "old", "ike_version": "2", "encryption": "aes-256-cbc",
                  "authentication": "hmac-sha256", "dh_group": "14", "pfs_group": "",
                  "sa_lifetime": "3600", "description": ""}])
        p = IPSecProfile.objects.get(name="old")
        self.assertEqual((p.additional_key_exchanges, p.ppk_policy), ([], ""))

    def test_round_trip_keeps_every_setting_and_no_key(self):
        self.create("pq", dh_group=20, ipsec_encryption="aes-256-gcm", ipsec_lifetime=900,
                    ppk="horse", ppk_policy="optional", ppk_id="hq", **KEM)
        old = IPSecProfile.objects.create(tenant=self.tenant, name="old", dh_group=999)
        r = self.client.get("/api/io/ipsecprofile/export/?fmt=json")
        self.assertEqual(r.status_code, 200)
        text = b"".join(r.streaming_content).decode()
        self.assertNotIn("horse", text)
        self.assertNotIn("secret_path", text)
        out = self.io(json.loads(text))
        self.assertFalse(out.get("errors"), out)
        old.refresh_from_db()
        self.assertEqual(old.dh_group, 999)
        p = IPSecProfile.objects.get(name="pq")
        self.assertTrue(p.ppk_set)
        self.assertEqual(p.additional_key_exchanges, ["ml-kem-768"])

    def test_a_cell_may_be_a_plain_list(self):
        self.io([{"name": "csv", "additional_key_exchanges": "ml-kem-768, ml-kem-1024",
                  "kem_policy": "required"}])
        p = IPSecProfile.objects.get(name="csv")
        self.assertEqual(p.additional_key_exchanges, ["ml-kem-768", "ml-kem-1024"])


class ChangeSetTests(_Api):
    def test_a_change_set_takes_a_profile(self):
        r = self.client.post("/api/change-sets/", {"name": "PQ"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        head = {"HTTP_X_DANBYTE_CHANGE_SET": r.json()["id"]}
        r = self.client.post(URL, {"name": "cs", **KEM}, format="json", **head)
        self.assertEqual(r.status_code, 202, r.content)
        self.assertFalse(IPSecProfile.objects.exists())
        url = f"/api/change-sets/{head['HTTP_X_DANBYTE_CHANGE_SET']}/"
        token = self.client.post(f"{url}review/").json()["review"]["token"]
        r = self.client.post(f"{url}merge/", {"token": token}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(IPSecProfile.objects.get().additional_key_exchanges, ["ml-kem-768"])

    def test_a_change_set_refuses_a_key(self):
        r = self.client.post("/api/change-sets/", {"name": "PQ"}, format="json")
        head = {"HTTP_X_DANBYTE_CHANGE_SET": r.json()["id"]}
        for key in ("psk", "ppk"):
            r = self.client.post(
                URL, {"name": "k", "ppk_policy": "required", key: "horse"}, format="json", **head)
            self.assertEqual(r.status_code, 400, r.content)
            self.assertIn(key, r.json())
