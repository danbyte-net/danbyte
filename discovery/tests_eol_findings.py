"""The end-of-life product of an application discovery found: set when it is
made, proposed when it is there without one, and only when its name is clear."""
from __future__ import annotations

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from api.models import Application, Device, InstalledSoftware
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission
from compliance.models import EolMapping, EolProduct, EolSettings
from integrations.models import IntegrationSettings

from . import automatic, runner
from .models import AcceptedFinding, HostPackage, InventoryFindingDecision, ObservedService
from .tests_accepting import ACCEPT, BACK, LIST, AcceptBase
from .tests_automatic import EVERYTHING, AutomaticBase
from .tests_package_links import eol_catalog

IGNORE = "/api/discovery/findings/ignore/"
SOURCE = "endoflife_date"


def product(name, label="", aliases=(), tenant=None, source=SOURCE, cycles=("1.28",)):
    return EolProduct.objects.create(
        source=source, tenant=tenant, name=name, label=label or name, aliases=list(aliases),
        releases=[{"name": c, "eol_date": "2030-01-01"} for c in cycles])


class EolCase:
    def app(self, name="nginx", slug=None, version="1.28.1", host=None, **kw):
        app = Application.objects.create(tenant=self.tenant, name=name,
                                         slug=slug or name.lower().replace(" ", "-"), **kw)
        if version is not None:
            InstalledSoftware.objects.create(tenant=self.tenant, application=app,
                                             device=host or self.a, version=version)
        return app

    def eol(self, **params):
        return self.found(kind="eol", **params)

    def fid(self, app, name="nginx", source=SOURCE):
        return f"eol:{app.pk}:{source}:{name}"


class NewApplicationTests(EolCase, AcceptBase):
    def setUp(self):
        super().setUp()
        eol_catalog()
        self.web = self.port(self.a, 80, "http", "nginx", "1.28.1")

    def test_an_application_from_a_port_gets_its_product_and_cycle(self):
        out = self.post(ACCEPT, [f"software:{self.web.pk}", f"software:{self.ssh.pk}"])
        app = Application.objects.get(name="nginx")
        self.assertEqual((app.eol_source, app.eol_product), (SOURCE, "nginx"))
        inst = app.installs.get()
        self.assertEqual((inst.cycle, inst.eol_mapping.cycle), ("1.28", "1.28"))
        self.assertEqual(Application.objects.get(name="OpenSSH").eol_product, "")
        self.assertEqual(self.eol(), {})
        # All of it goes again.
        back = self.post(BACK, [c["accepted"] for c in out["created"]])
        self.assertEqual(back["refused"], [])
        self.assertFalse(Application.objects.exists() or EolMapping.objects.exists())

    def test_not_while_the_data_is_off(self):
        EolSettings.objects.update(enabled=False)
        self.post(ACCEPT, [f"software:{self.web.pk}"])
        self.assertEqual(Application.objects.get().eol_product, "")
        self.assertEqual(self.eol(), {})
        # Turned on later, it is a finding.
        EolSettings.objects.update(enabled=True)
        self.assertEqual(len(self.eol()), 1)

    def test_from_packages_the_same(self):
        product("nginx", "nginx", source="custom", tenant=self.tenant)
        now = timezone.now()
        for name in ("nginx", "redis-server"):
            HostPackage.objects.create(
                tenant=self.tenant, device=self.a, purl_type="deb", namespace="debian",
                name=name, version="1", match_name=f"debian/{name}", match_version="1",
                first_seen=now, last_seen=now)
        product("redis", "Redis")
        self.post(ACCEPT, ["application:nginx", "application:redis"])
        self.assertEqual(dict(Application.objects.values_list("name", "eol_product")),
                         {"nginx": "", "Redis": "redis"})


class ProposedTests(EolCase, AcceptBase):
    def setUp(self):
        super().setUp()
        eol_catalog()
        self.nginx = self.app()
        for host, port in ((self.a, 80), (self.a, 443), (self.b, 80)):
            self.port(host, port, "http", "nginx", "1.28.1")

    def test_one_finding_for_an_application(self):
        [(fid, row)] = self.eol().items()
        self.assertEqual(fid, self.fid(self.nginx))
        self.assertEqual(row["title"], "Set the end-of-life product of nginx to nginx")
        self.assertEqual((row["host"], row["can_accept"], row["place"], row["proposal"]), (
            None, True, "software",
            {"application": {"id": str(self.nginx.pk), "name": "nginx"}, "hosts": 2,
             "product": {"source": SOURCE, "name": "nginx", "label": "nginx"}}))
        self.assertEqual(len(row["evidence"]), 3)
        r = self.client.get(LIST).data
        self.assertEqual(r["totals"]["eol"], 1)
        # On the page of a host too, and on none without it.
        self.assertEqual(len(self.eol(device=self.a.pk)), 1)
        c = self.host("c", "10.0.0.3", site=self.site, cred=None, key=False)
        self.assertEqual(self.eol(device=c.pk), {})

    def test_accept_and_take_back(self):
        out = self.post(ACCEPT, list(self.eol()))
        self.assertEqual([(c["kind"], c["name"]) for c in out["created"]], [("eol", "nginx")])
        self.nginx.refresh_from_db()
        self.assertEqual((self.nginx.eol_source, self.nginx.eol_product), (SOURCE, "nginx"))
        self.assertEqual(self.nginx.installs.get().eol_mapping.cycle, "1.28")
        self.assertEqual(self.eol(ignored="true"), {})
        # A change of something else is no reason to keep it.
        self.nginx.description = "The proxy"
        self.nginx.save()
        self.assertEqual(self.post(BACK, [out["created"][0]["accepted"]])["refused"], [])
        self.nginx.refresh_from_db()
        self.assertEqual((self.nginx.eol_product, self.nginx.installs.get().cycle), ("", ""))
        self.assertFalse(EolMapping.objects.exists())
        self.assertEqual(self.eol(), {})
        [row] = self.eol(ignored="true").values()
        self.assertTrue(row["ignored"])

    def test_changed_since_is_left_alone(self):
        product("angie", "Angie")
        out = self.post(ACCEPT, list(self.eol()))
        self.client.put(f"/api/applications/{self.nginx.pk}/eol/", {"product": "angie"},
                        format="json")
        back = self.post(BACK, [out["created"][0]["accepted"]])
        self.assertIn("was changed since", back["refused"][0]["reason"])
        self.nginx.refresh_from_db()
        self.assertEqual(self.nginx.eol_product, "angie")

    def test_accepted_with_the_application_it_goes_with_it(self):
        """What made the application still knows it as untouched, unless
        somebody had changed it by then."""
        for edited in (False, True):
            with self.subTest(edited):
                web = self.port(self.a, 8080 + edited, "http", f"redis{edited}", "1")
                made = self.post(ACCEPT, [f"software:{web.pk}"])["created"]
                app = Application.objects.get(name=f"redis{edited}")
                product(f"redis{edited}")
                if edited:
                    app.description = "Mine"
                    app.save()
                made += self.post(ACCEPT, [self.fid(app, f"redis{edited}")])["created"]
                back = self.post(BACK, [c["accepted"] for c in made])
                self.assertEqual(back["refused"], [])
                self.assertEqual(Application.objects.filter(pk=app.pk).exists(), edited)

    def test_ignore_and_show_again(self):
        fid = self.fid(self.nginx)
        r = self.client.post(IGNORE, {"ids": [fid]}, format="json")
        self.assertEqual(r.data, {"done": [fid], "refused": []})
        self.assertEqual(self.eol(), {})
        # Also when it answers somewhere else.
        self.port(self.b, 8443, "https", "nginx", "1.30")
        self.assertEqual(self.eol(), {})
        self.client.post(IGNORE, {"ids": [fid], "ignore": False}, format="json")
        self.assertEqual(list(self.eol()), [fid])

    def test_removed_on_its_page_is_not_proposed_again(self):
        self.post(ACCEPT, list(self.eol()))
        r = self.client.delete(f"/api/applications/{self.nginx.pk}/eol/")
        self.assertEqual(r.status_code, 204)
        self.assertEqual(self.eol(), {})
        self.assertEqual(len(self.eol(ignored="true")), 1)

    def test_only_a_clear_name(self):
        for name, label in (("apache-http-server", "Apache HTTP Server"),
                            ("api-platform", "API Platform"), ("squid", "Squid")):
            product(name, label)
        product("squid", "Squid", tenant=self.tenant, source="custom")
        for n, name in enumerate(("OpenSSH server", "Danbyte platform", "Squid", "Apache")):
            self.app(name)
            self.port(self.b, 9000 + n, "x", name, "1")
        self.assertEqual({r["proposal"]["application"]["name"]: r["proposal"]["product"]["name"]
                          for r in self.eol().values()},
                         {"nginx": "nginx", "Apache": "apache-http-server"})

    def test_a_product_of_the_tenant(self):
        app = self.app("Acme ERP")
        self.port(self.b, 9000, "x", "Acme ERP", "3")
        product("acme", "Acme ERP", tenant=self.other, source="custom")
        self.assertNotIn("Acme ERP", str(self.eol()))
        product("acme-erp", "Acme ERP", tenant=self.tenant, source="custom")
        fid = self.fid(app, "acme-erp", "custom")
        self.assertIn(fid, self.eol())
        self.post(ACCEPT, [fid])
        app.refresh_from_db()
        self.assertEqual((app.eol_source, app.eol_product), ("custom", "acme-erp"))

    def test_found_through_packages(self):
        """Read as installed, by one who may not see addresses."""
        ObservedService.objects.all().delete()
        self.assertEqual(self.eol(), {})
        self.nginx.installs.update(observed_version="1.28.1")
        self.member("inv", {"installedsoftware": ["view"], "device": ["view"],
                            "application": ["view", "change"]})
        [row] = self.eol().values()
        self.assertEqual((row["proposal"]["hosts"], row["evidence"], row["can_accept"]),
                         (1, [], True))
        self.assertEqual([(p["name"], p["version"]) for p in row["packages"]], [("a", "1.28.1")])
        self.assertEqual(len(self.post(ACCEPT, [row["id"]])["created"]), 1)
        # Not on a host they may not see.
        Application.objects.update(eol_source="", eol_product="")
        self.member("far", {"installedsoftware": ["view"], "device": ["view"]},
                    sites=[self.branch])
        self.assertEqual(self.eol(), {})

    def test_it_needs_the_right_to_change_applications(self):
        self.member("look", {"ipaddress": ["view"], "application": ["view"]})
        [(fid, row)] = self.eol().items()
        self.assertFalse(row["can_accept"])
        self.assertEqual(self.eol(acceptable="true"), {})
        self.assertEqual(self.post(ACCEPT, [fid])["refused"][0]["reason"],
                         "You need permission to change applications.")
        self.assertEqual(self.post(IGNORE, [fid])["done"], [])
        self.nginx.refresh_from_db()
        self.assertEqual(self.nginx.eol_product, "")
        self.member("none", {"device": ["view"]})
        self.assertEqual(self.client.get(LIST).status_code, 403)

    def test_a_right_on_one_application_only(self):
        ed = self.member("one", {"ipaddress": ["view"], "application": ["change"]})
        ObjectPermission.objects.filter(users=ed, object_types=["application"]).update(
            constraints={"name": "other"})
        self.assertEqual(self.post(ACCEPT, [self.fid(self.nginx)])["refused"][0]["reason"],
                         "You need permission to change nginx.")

    def test_another_tenant_sees_and_gets_nothing(self):
        other = IntegrationSettings.objects.get_or_create(tenant=self.other)[0]
        other.discovery_enabled = True
        other.save()
        self.login(self.su, self.other)
        self.assertEqual(self.eol(), {})
        self.assertEqual(self.post(ACCEPT, [self.fid(self.nginx)])["created"], [])
        self.assertEqual(self.post(IGNORE, [self.fid(self.nginx)])["done"], [])

    def test_nonsense_is_not_found(self):
        out = self.post(ACCEPT, ["eol:", "eol:x", "eol:x:y:z", f"eol:{self.nginx.pk}:custom:nginx"])
        self.assertEqual({r["reason"] for r in out["refused"]}, {"Not found."})
        self.assertEqual(len(out["refused"]), 4)

    def test_the_queries_do_not_grow(self):
        def count():
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.client.get(LIST).status_code, 200)
            return len(ctx)

        count()
        before = count()
        for n in range(30):
            product(f"tool{n}")
            app = self.app(f"tool{n}", version="1", host=self.b)
            app.installs.update(observed_version="1")
            for host in (self.a, self.b):
                self.port(host, 10000 + n, "x", f"tool{n}", "1")
        self.assertEqual(count(), before)
        self.assertEqual(self.client.get(f"{LIST}?kind=eol").data["count"], 31)


class ByItselfTests(EolCase, AutomaticBase):
    def setUp(self):
        super().setUp()
        eol_catalog()
        self.nginx = self.app()

    def run_with(self, maps="named", at="high", **kw):
        run = self.scan(at, auto_map=maps, authorised_map=maps, **kw)
        return automatic.accept_run(run.pk), run

    def set(self):
        self.nginx.refresh_from_db()
        return self.nginx.eol_product

    def test_it_is_set_and_taken_back_once(self):
        out, run = self.run_with()
        self.assertEqual((out["eol_mapped"], self.set()), (1, "nginx"))
        self.assertEqual(self.nginx.installs.get().cycle, "1.28")
        self.assertIn("1 end-of-life product set", runner.summary(out))
        entry = ChangeLogEntry.objects.filter(
            object_type="api.application", object_id=str(self.nginx.pk)).latest("timestamp")
        self.assertIn(f"Accepted by discovery profile {run.profile.name}", entry.cause)
        rec = AcceptedFinding.objects.get(kind="eol")
        self.assertEqual((rec.automatic, rec.run, rec.finding),
                         (True, run, self.fid(self.nginx)))
        # Waiting again, for a person only.
        self.post(BACK, [str(rec.pk)], ignore=False)
        self.assertEqual(len(self.eol()), 1)
        self.assertEqual((self.run_with()[0]["eol_mapped"], self.set()), (0, ""))

    def test_off_sets_nothing(self):
        self.run_with("off")
        self.run_with("name", at="off")
        EolSettings.objects.update(enabled=False)
        self.run_with("name")
        self.assertEqual(self.set(), "")

    def test_never_over_a_decision(self):
        product("angie", "Angie")
        url = f"/api/applications/{self.nginx.pk}/eol/"
        self.client.put(url, {"product": "angie"}, format="json")
        self.run_with()
        self.assertEqual(self.set(), "angie")
        # Removed by hand, whichever product it was.
        self.client.delete(url)
        self.run_with()
        self.assertEqual(self.set(), "")
        InventoryFindingDecision.objects.all().delete()
        self.post(IGNORE, [self.fid(self.nginx)])
        self.run_with()
        self.assertEqual(self.set(), "")

    def test_only_on_the_hosts_of_the_run(self):
        c = self.host("c", "10.0.0.3", site=self.site, cred=None, key=False)
        self.nginx.installs.update(device=c)
        self.run_with()
        self.assertEqual(self.set(), "")
        self.run_with(hosts=[Device.objects.get(pk=c.pk)])
        self.assertEqual(self.set(), "nginx")

    def test_it_needs_the_right_to_change_applications(self):
        ed = self.member("ed", EVERYTHING)
        self.run_with(by=ed)
        self.assertEqual(self.set(), "")
        ObjectPermission.objects.filter(name="ed-application").update(
            actions=["view", "add", "change"])
        self.run_with(by=ed)
        self.assertEqual(self.set(), "nginx")
