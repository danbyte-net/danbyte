"""A Zabbix connection that points at something else (#584).

The address is wrong, or a proxy or gateway answers in Zabbix's place - with
perfectly good JSON. Test says so and records it; a pass changes nothing.
"""
from __future__ import annotations

import json
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase
from rest_framework.test import APITestCase

from core.models import Organization, Tenant
from integrations.models import IntegrationSettings

from .client import NOT_ZABBIX, ZabbixClient, ZabbixError
from .models import ZabbixConnection

#: JSON that is no JSON-RPC answer.
NOT_JSON_RPC = ([], [1], ["7.0.0"], "hello", "", 5, 0, None, True, {}, {"status": "ok"})


def answers(version="7.0.0", hosts="12", raw=None):
    """``safe_post`` of a server that gives these results, or ``raw`` to all."""

    def post(url, data=None, **kw):
        method = json.loads(data)["method"]
        resp = mock.Mock(status_code=200, text="")
        resp.json.return_value = raw if raw is not None else {
            "jsonrpc": "2.0", "id": 1,
            "result": version if method == "apiinfo.version" else hosts,
        }
        return resp

    return mock.patch("zabbix.client.safe_post", side_effect=post)


class TestAgainstAnotherServer(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        IntegrationSettings.objects.update_or_create(
            tenant=self.tenant, defaults={"zabbix_enabled": True}
        )
        self.conn = ZabbixConnection.objects.create(
            tenant=self.tenant, name="z", url="https://zabbix.example.com",
            credentials={"token": "tok"},
        )
        self.client.force_login(
            get_user_model().objects.create_superuser("root", "r@x.io", "pw")
        )
        self.client.post(f"/api/tenants/{self.tenant.id}/switch/")

    def press(self):
        return self.client.post(f"/api/zabbix/connections/{self.conn.pk}/test/")

    def assertSaysSo(self, res):
        self.assertEqual(res.status_code, 502, res.content)
        self.assertEqual(res.json()["detail"], NOT_ZABBIX)
        self.conn.refresh_from_db()
        self.assertEqual(self.conn.last_error, NOT_ZABBIX)
        self.assertIsNotNone(self.conn.last_checked_at)
        self.conn.last_error, self.conn.last_checked_at = "", None
        self.conn.save()

    def test_a_zabbix(self):
        with answers():
            res = self.press()
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(
            res.json()["detail"], "Connected to Zabbix 7.0.0 - 12 hosts visible to this token."
        )

    def test_a_web_page(self):
        page = mock.Mock(status_code=200, text="<html>")
        page.json.side_effect = ValueError("no JSON")
        with mock.patch("zabbix.client.safe_post", return_value=page):
            self.assertSaysSo(self.press())

    def test_json_that_is_no_json_rpc(self):
        for body in NOT_JSON_RPC:
            with self.subTest(body=body):
                resp = mock.Mock(status_code=200, text="")
                resp.json.return_value = body
                with mock.patch("zabbix.client.safe_post", return_value=resp):
                    self.assertSaysSo(self.press())

    def test_a_version_that_is_no_version(self):
        for version in ([], ["7.0.0"], {}, 7, 7.0, True, None, "", "hello"):
            with self.subTest(version=version), answers(version=version):
                self.assertSaysSo(self.press())

    def test_a_host_count_that_is_no_number(self):
        for hosts in ("many", "", "-1", "1.5", [], [3], {}, None, True, 1.5):
            with self.subTest(hosts=hosts), answers(hosts=hosts):
                self.assertSaysSo(self.press())

    def test_an_error_in_another_shape_is_still_shown(self):
        for err, shown in (
            ("No.", "No."), ({"message": "Denied"}, "Denied"), ({"data": ["x"]}, "['x']"),
            ([1], "[1]"),
        ):
            with self.subTest(err=err), answers(raw={"error": err}):
                self.assertEqual(self.press().json()["detail"], shown)

    def test_the_rule_form_gets_a_reason_not_a_crash(self):
        for body in NOT_JSON_RPC:
            with self.subTest(body=body):
                resp = mock.Mock(status_code=200, text="")
                resp.json.return_value = body
                with mock.patch("zabbix.client.safe_post", return_value=resp):
                    res = self.client.get(f"/api/zabbix/connections/{self.conn.pk}/templates/")
                self.assertEqual(res.json()["error"], NOT_ZABBIX)


class ReadTests(SimpleTestCase):
    """Every read refuses a wrong shape instead of taking it for "nothing"."""

    READS = {
        "all_hosts": (), "hosts_by_ip": (["10.0.0.1"],), "hosts_by_id": (["1"],),
        "problems_by_host": (["1"],), "group_ids": (["A"],), "group_id": ("A",),
        "host_groups": ("1",), "template_ids": (["T"],), "all_templates": (),
        "host_templates": ("1",), "host_interfaces": ("1",), "host_macro_names": ("1",),
        "all_proxies": (), "proxy_id": ("P",), "maintenances": (["1"],),
        "maintenances_by_name": (["M"],),
    }

    def call(self, name, args, result):
        with mock.patch.object(ZabbixClient, "call", return_value=result):
            return getattr(ZabbixClient("https://z"), name)(*args)

    def test_an_answer_that_is_no_list_of_objects(self):
        for name, args in self.READS.items():
            for result in (None, "x", 5, True, {}, {"a": 1}, [1], ["x"], [None], [[]]):
                with self.subTest(read=name, result=result), self.assertRaises(ZabbixError):
                    self.call(name, args, result)

    def test_an_id_that_did_not_come_back(self):
        for result in (None, "x", 5, [], {}, {"hostids": []}, {"hostids": "x"}, {"hostids": 1}):
            with self.subTest(result=result), self.assertRaises(ZabbixError):
                self.call("create_host", ({},), result)

    def test_odd_values_inside_a_host_do_not_reach_the_pass(self):
        host = self.call("all_hosts", (), [{
            "hostid": 7, "name": ["x"], "host": None, "interfaces": ["x", {"ip": 5}],
            "inventory": [], "hostgroups": {}, "parentTemplates": "t",
        }])[0]
        self.assertEqual(host, {
            "hostid": "7", "name": "", "host": None, "interfaces": [{"ip": "5"}],
            "inventory": {}, "hostgroups": [], "parentTemplates": [],
        })
