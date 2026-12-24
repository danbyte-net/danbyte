"""A program can answer on several services: ``services``, and the older
``service`` in step with it."""
from __future__ import annotations

import csv
import io
from importlib import import_module

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext

from audit.models import ChangeLogEntry

from . import software_services
from .models import Device, InstalledSoftware, IPAddress, Prefix, Service, VirtualMachine
from .tests_applications import SW
from .tests_applications import _Base as Base

THROUGH = InstalledSoftware.services.through


class ServicesTests(Base):
    def setUp(self):
        super().setUp()
        self.t1, self.t2 = self.tenant, self.other
        self.http = self.svc("http", 80)
        self.https = self.svc("https", 443)
        self.alt = self.svc("alt", 8443)

    def svc(self, name, port, device=None, **kw):
        return Service.objects.create(tenant=self.t1, name=name, ports=[port],
                                      device=device or self.dev, **kw)

    def post(self, **data):
        return self.client.post(SW, {"application_id": str(self.pg.id), **data}, format="json")

    def make(self, *services, version="1", code=201, **kw):
        r = self.post(device_id=str(self.dev.id), version=version, service_ids=[
            str(s.pk) for s in services], **kw)
        return self.ok(r, code)

    def ids(self, body):
        return [s["name"] for s in body["services"]]

    def test_several_are_written_and_read(self):
        body = self.make(self.https, self.http)
        self.assertEqual(self.ids(body), ["http", "https"])
        self.assertEqual(body["services"][0]["ports"], [80])
        self.assertIn(body["service"]["name"], ("http", "https"))
        inst = InstalledSoftware.objects.get(pk=body["id"])
        self.assertIn(inst.service, (self.http, self.https))
        for s in (self.http, self.https):
            [row] = self.ok(self.client.get(f"{SW}?service={s.id}"))["results"]
            self.assertEqual(row["id"], body["id"])
            got = self.ok(self.client.get(f"/api/services/{s.id}/"))
            self.assertEqual([x["id"] for x in got["software"]], [body["id"]])
        url = f"{SW}{body['id']}/"
        body = self.ok(self.client.patch(url, {"service_ids": [str(self.alt.pk)]}, format="json"))
        self.assertEqual((self.ids(body), body["service"]["name"]), (["alt"], "alt"))
        body = self.ok(self.client.patch(url, {"service_ids": []}, format="json"))
        self.assertEqual((self.ids(body), body["service"]), ([], None))

    def test_the_older_field_goes_on(self):
        body = self.ok(self.post(device_id=str(self.dev.id), version="1",
                                 service_id=str(self.http.id)), 201)
        self.assertEqual((body["service"]["name"], self.ids(body)), ("http", ["http"]))
        url = f"{SW}{body['id']}/"
        self.ok(self.client.patch(url, {"service_ids": [str(self.http.id), str(self.https.id)]},
                                  format="json"))
        # Something else changed: the list stays.
        body = self.ok(self.client.patch(url, {"description": "x"}, format="json"))
        self.assertEqual(self.ids(body), ["http", "https"])
        # Writing one sets exactly that one, null clears.
        body = self.ok(self.client.patch(url, {"service_id": str(self.alt.id)}, format="json"))
        self.assertEqual(self.ids(body), ["alt"])
        body = self.ok(self.client.patch(url, {"service_id": None}, format="json"))
        self.assertEqual((self.ids(body), body["service"]), ([], None))

    def test_both_and_different_is_an_error(self):
        for one, many in ((self.alt, [self.http]), (None, [self.http]), (self.alt, [])):
            r = self.post(device_id=str(self.dev.id), version="1",
                          service_id=None if one is None else str(one.id),
                          service_ids=[str(s.id) for s in many])
            self.assertEqual(r.status_code, 400, r.content)
            self.assertIn("Send one of the two", str(r.json()["service_id"]))
        self.make(self.http, self.https, service_id=str(self.https.id))

    def test_each_is_on_the_same_host_and_in_the_tenant(self):
        other = Device.objects.create(tenant=self.t1, name="elsewhere")
        there = self.svc("there", 80, device=other)
        r = self.post(device_id=str(self.dev.id), version="1",
                      service_ids=[str(self.http.id), str(there.id)])
        self.assertEqual(r.status_code, 400)
        self.assertIn("there", str(r.json()["service_ids"]))
        theirs = Service.objects.create(tenant=self.t2, name="theirs", ports=[80])
        r = self.post(device_id=str(self.dev.id), version="1", service_ids=[str(theirs.id)])
        self.assertEqual(r.status_code, 400)
        # Moving the software away from its services is refused as well.
        body = self.make(self.http)
        r = self.client.patch(f"{SW}{body['id']}/", {"device_id": str(other.id)}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertFalse(VirtualMachine.objects.filter(installed_software__isnull=False).exists())

    def test_the_change_log_names_them(self):
        body = self.make(self.http, self.https)
        entry = ChangeLogEntry.objects.filter(
            object_id=body["id"], changes__has_key="services").latest("timestamp")
        self.assertEqual(entry.changes["services"],
                         {"old": None, "new": ["http (tcp/80)", "https (tcp/443)"]})
        n = ChangeLogEntry.objects.filter(object_id=body["id"]).count()
        self.client.patch(f"{SW}{body['id']}/", {"service_ids": [
            str(self.http.id), str(self.https.id)]}, format="json")
        self.assertEqual(ChangeLogEntry.objects.filter(object_id=body["id"]).count(), n)

    def test_the_column_stays_one_of_them(self):
        inst = InstalledSoftware.objects.get(pk=self.make(self.http, self.https)["id"])
        first = inst.service
        other = self.https if first == self.http else self.http
        first.delete()
        inst.refresh_from_db()
        self.assertEqual((inst.service, list(inst.services.all())), (other, [other]))
        # Code that knows the column only.
        inst.service = self.alt
        inst.save()
        self.assertEqual(list(inst.services.all()), [self.alt])
        inst.description = "x"
        inst.save(update_fields=["description"])
        self.assertEqual(list(inst.services.all()), [self.alt])
        self.alt.software.add(inst)
        other.software.add(inst)
        self.alt.software.remove(inst)
        inst.refresh_from_db()
        self.assertEqual(inst.service, other)
        other.software.clear()
        inst.refresh_from_db()
        self.assertIsNone(inst.service)

    def test_what_an_older_worker_wrote_is_corrected(self):
        a, b, c = (InstalledSoftware.objects.get(pk=self.make(
            self.http, self.https, version=v)["id"]) for v in "123")
        rows = InstalledSoftware.objects
        rows.filter(pk=a.pk).update(service=self.alt)
        rows.filter(pk=b.pk).update(service=None)
        self.assertEqual(software_services.repair(), 2)
        self.assertEqual([sorted(s.name for s in i.services.all()) for i in (a, b, c)],
                         [["alt"], [], ["http", "https"]])
        self.assertEqual(software_services.repair(), 0)

    def test_the_migration_fills_the_list(self):
        inst = InstalledSoftware.objects.get(pk=self.make(self.http)["id"])
        THROUGH.objects.all().delete()
        with connection.cursor() as c:
            c.execute(import_module("api.migrations.0327_software_services").FILL)
        self.assertEqual(list(inst.services.all()), [self.http])

    def test_the_list_costs_the_same_with_more_rows(self):
        def queries():
            with CaptureQueriesContext(connection, ) as ctx:
                self.ok(self.client.get(f"{SW}?page_size=100"))
                self.ok(self.client.get("/api/services/?page_size=100"))
            return len(ctx)

        self.make(self.http, self.https)
        queries()
        few = queries()
        for n in range(8):
            self.make(self.http, self.https, self.alt, version=f"9.{n}")
        self.assertEqual(queries(), few)

    def test_export_and_import_carry_the_list(self):
        self.make(self.http, self.https)
        inst = InstalledSoftware.objects.get()
        handler = import_module("api.io").io_for("installedsoftware")
        row = handler.to_row(inst)
        self.assertEqual(row["services"], "http;https")
        # As it was exported, then with the list changed and the column blank.
        for change, want in (({}, ["http", "https"]),
                             ({"service": "", "services": "alt;http"}, ["alt", "http"])):
            out = io.StringIO()
            w = csv.DictWriter(out, fieldnames=list(row))
            w.writeheader()
            w.writerow({**row, **change})
            r = self.client.post("/api/io/installedsoftware/import/", {
                "file": SimpleUploadedFile("s.csv", out.getvalue().encode())},
                format="multipart")
            self.assertEqual(r.status_code, 200, r.content)
            self.assertEqual(sorted(s.name for s in inst.services.all()), want, r.content)

    def test_a_flow_requirement_counts_every_address(self):
        from . import flow_requirements as fr
        from .models import ApplicationFlowRequirement

        p = Prefix.objects.create(tenant=self.t1, cidr="10.9.0.0/24")
        ips = [IPAddress.objects.create(tenant=self.t1, ip_address=f"10.9.0.{n}", prefix=p,
                                        assigned_device=self.dev) for n in (1, 2)]
        Service.objects.filter(pk=self.http.pk).update(ip_address=ips[0])
        Service.objects.filter(pk=self.https.pk).update(ip_address=ips[1])
        inst = InstalledSoftware.objects.get(pk=self.make(self.http, self.https)["id"])
        req = ApplicationFlowRequirement(
            tenant=self.t1, application=inst.application, name="r", source_kind="any",
            destination_kind="self", destination_address="service", protocol="tcp", ports="443")
        side = fr._expand_hosts(req, "destination", inst.application)
        self.assertEqual({(e.address, e.service_id) for e in side.ends},
                         {("10.9.0.1", str(self.http.pk)), ("10.9.0.2", str(self.https.pk))})
        # Without addresses of their own: the host's, and the service with the port.
        Service.objects.update(ip_address=None)
        self.dev.primary_ip = ips[0]
        self.dev.save()
        [end] = fr._expand_hosts(req, "destination", inst.application).ends
        self.assertEqual((end.address, end.service_id), ("10.9.0.1", str(self.https.pk)))
