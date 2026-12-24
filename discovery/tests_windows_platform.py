"""The platform of a Windows host (#451): the release it is on, which platform
of the tenant stands for it, and what an accept makes."""
from __future__ import annotations

from types import SimpleNamespace as NS

from django.test import SimpleTestCase, override_settings
from django.utils import timezone

from api.models import Device, Manufacturer, Platform
from compliance.models import EolMapping, EolProduct

from . import os_platform
from .models import HostOsFact
from .tests_discovery import ApiBase
from .tests_package_links import eol_catalog

CLIENT_CYCLES = ("11-26h2-e", "11-26h2-w", "11-24h2-iot-lts", "11-24h2-e-lts", "11-24h2-e",
                 "11-24h2-w", "11-21h2-w", "10-22h2", "10-1809-e-lts", "10-1809-w")
SERVER_CYCLES = ("2025", "23h2-ac", "2022", "2012-r2", "2012")
CATALOG = {"windows": NS(releases=[{"name": c} for c in CLIENT_CYCLES]),
           "windows-server": NS(releases=[{"name": c} for c in SERVER_CYCLES])}


def fact(build, name, release="", edition="", kind="Client", version=""):
    return NS(os_id="windows", build=str(build), ubr=1, pretty_name=name,
              display_version=release, edition=edition, installation_type=kind,
              version_id=version or f"10.0.{build}.1", architecture="x64")


def platform(name, cycle="", product="windows"):
    slug = name.lower().replace(" ", "-").replace(",", "")
    return NS(name=name, slug=slug, eol_mapping=NS(product=product, cycle=cycle)
              if cycle else None)


class TargetTests(SimpleTestCase):
    def check(self, f, name, cycle=""):
        t = os_platform.target(f, CATALOG)
        self.assertEqual((t.name, t.eol_cycle), (name, cycle))
        return t

    def test_clients(self):
        self.check(fact(26300, "Windows 11 Pro 26H2", "26H2", "Professional"),
                   "Windows 11 26H2", "11-26h2-w")
        self.check(fact(26100, "Windows 11 Home 24H2", "24H2", "Core"),
                   "Windows 11 24H2", "11-24h2-w")
        # One day for every edition.
        self.check(fact(19045, "Windows 10 Enterprise 22H2", "22H2", "Enterprise"),
                   "Windows 10 22H2", "10-22h2")

    def test_editions_with_other_support(self):
        self.check(fact(26100, "Windows 11 Enterprise 24H2", "24H2", "Enterprise"),
                   "Windows 11 24H2 Enterprise", "11-24h2-e")
        self.check(fact(26100, "Windows 11 Education 24H2", "24H2", "EducationN"),
                   "Windows 11 24H2 Enterprise", "11-24h2-e")
        self.check(fact(26100, "Windows 11 Enterprise LTSC 24H2", "24H2", "EnterpriseS"),
                   "Windows 11 24H2 Enterprise LTSC", "11-24h2-e-lts")
        self.check(fact(26100, "Windows 11 IoT Enterprise LTSC 24H2", "24H2", "IoTEnterpriseS"),
                   "Windows 11 24H2 IoT Enterprise LTSC", "11-24h2-iot-lts")

    def test_an_edition_nobody_knows_gets_no_dates(self):
        self.check(fact(26100, "Windows 11 Something 24H2", "24H2", "Something"),
                   "Windows 11 24H2", "")

    def test_servers(self):
        self.check(fact(20348, "Microsoft Windows Server 2022 Standard", "21H2",
                        "ServerStandard", "Server"), "Windows Server 2022", "2022")
        self.check(fact(26100, "Windows Server 2025 Datacenter", "24H2", "ServerDatacenter",
                        "Server Core"), "Windows Server 2025", "2025")
        self.check(fact(9600, "Windows Server 2012 R2 Standard", "", "ServerStandard", "Server",
                        "6.3.9600.1"), "Windows Server 2012 R2", "2012-r2")
        self.check(fact(25398, "Windows Server 2022 Datacenter", "23H2", "ServerDatacenter",
                        "Server Core"), "Windows Server 23H2", "23h2-ac")

    def test_builds_that_are_not_in_microsofts_table(self):
        # The release the host names, when nothing speaks against it.
        self.check(fact(22000, "Windows 11 Pro 21H2", "21H2", "Professional"),
                   "Windows 11 21H2", "11-21h2-w")
        # An Insider build that says another release than its build.
        self.check(fact(26300, "Windows 11 Pro 25H2", "25H2", "Professional"), "Windows 11")
        self.check(fact(29000, "Windows 11 Pro", "", "Professional"), "Windows 11")
        self.check(fact(31000, "Windows Server 2028 Standard", "28H2", "ServerStandard",
                        "Server"), "Windows Server 2028")

    def test_no_guess(self):
        for f in (fact(20348, "Windows Server 2019 Standard", "", "ServerStandard", "Server"),
                  fact(20349, "Azure Stack HCI", "", "ServerAzureStackHCICor", "Server Core"),
                  fact(7601, "Windows 7 Professional", "", "Professional"),
                  fact("", "Windows 11 Pro", "24H2", "Professional", version="x")):
            self.assertIsNone(os_platform.target(f, CATALOG), f)

    def test_nothing_is_mapped_without_end_of_life_data(self):
        t = os_platform.target(fact(20348, "Windows Server 2022 Standard", kind="Server"), {})
        self.assertEqual((t.name, t.eol_product, t.eol_cycle), ("Windows Server 2022", "", ""))


class ChoiceTests(SimpleTestCase):
    def setUp(self):
        self.pro = os_platform.target(
            fact(26100, "Windows 11 Pro 24H2", "24H2", "Professional"), CATALOG)
        self.ent = os_platform.target(
            fact(26100, "Windows 11 Enterprise 24H2", "24H2", "Enterprise"), CATALOG)
        self.srv = os_platform.target(
            fact(20348, "Windows Server 2022 Standard", "21H2", kind="Server"), CATALOG)

    def test_the_order(self):
        general, named = platform("Windows 11"), platform("Windows 11 24H2")
        mapped = platform("Client 24H2", "11-24h2-w")
        find = os_platform.find_platform
        self.assertIs(find([general, named, mapped], self.pro), mapped)
        self.assertIs(find([general, named], self.pro), named)
        self.assertIs(find([platform("Windows 10"), general], self.pro), general)
        maker = platform("Microsoft Windows 11")
        self.assertIs(find([maker], self.pro), maker)
        self.assertIsNone(find([platform("Windows 10"), platform("Windows 11 23H2")], self.pro))
        self.assertIs(find([platform("Windows"), g := platform("Windows Server")], self.srv), g)

    def test_enterprise_never_gets_the_dates_of_pro(self):
        plain, dated = platform("Windows 11 24H2"), platform("Windows 11 24H2", "11-24h2-w")
        self.assertIs(os_platform.find_platform([plain], self.ent), plain)
        self.assertIsNone(os_platform.find_platform([dated], self.ent))

    def test_a_platform_that_fits(self):
        fits = os_platform.fits
        for name in ("Windows", "Windows 11", "Windows 11 24H2", "Win11", "win 11",
                     "Microsoft Windows 11 Pro 24H2", "Windows 11 24H2 Enterprise"):
            self.assertTrue(fits(platform(name), self.pro), name)
        for name in ("Windows 10", "Windows 11 23H2", "Windows Server 2022", "Windows Server",
                     "Debian 13", "Linux"):
            self.assertFalse(fits(platform(name), self.pro), name)
        for name in ("Windows", "Windows Server", "Windows Server 2022",
                     "Windows Server 2022 Standard", "Windows Server 2022 21H2"):
            self.assertTrue(fits(platform(name), self.srv), name)
        for name in ("Windows Server 2019", "Windows 11"):
            self.assertFalse(fits(platform(name), self.srv), name)
        # Mapped by hand: any edition of the release, and no other release.
        self.assertTrue(fits(platform("PCs", "11-24h2-e"), self.pro))
        self.assertFalse(fits(platform("Windows 11 24H2", "11-23h2-w"), self.pro))


@override_settings(DISCOVERY_ENABLED=True)
class AcceptTests(ApiBase):
    def setUp(self):
        eol_catalog()
        EolProduct.objects.create(
            source="endoflife_date", name="windows", label="Microsoft Windows",
            releases=[{"name": "11-26h2-w", "eol_date": "2028-10-10"}])
        self.pc = self.host("pc", "10.0.0.7", site=self.site, cred=None, key=False)
        self.fact = HostOsFact.objects.create(
            tenant=self.tenant, device=self.pc, os_id="windows", version_id="10.0.26300.10251",
            pretty_name="Windows 11 Pro 26H2", build="26300", ubr=10251, edition="Professional",
            display_version="26H2", installation_type="Client", architecture="x64",
            collected_at=timezone.now())

    def rows(self):
        return self.client.get("/api/discovery/findings/?kind=platform").data["results"]

    def test_accept_makes_the_platform_with_its_dates(self):
        ms = Manufacturer.objects.create(tenant=self.tenant, name="Microsoft", slug="microsoft")
        self.login(self.su)
        row = self.rows()[0]
        self.assertEqual(row["title"], "Set platform to Windows 11 26H2")
        r = self.client.post("/api/discovery/findings/accept/", {"ids": [row["id"]]},
                             format="json")
        self.assertEqual(r.data["refused"], [])
        p = Device.objects.get(pk=self.pc.pk).platform
        self.assertEqual((p.name, p.manufacturer_id), ("Windows 11 26H2", ms.pk))
        m = EolMapping.objects.get(platform=p)
        self.assertEqual((m.cycle, str(m.eol_date)), ("11-26h2-w", "2028-10-10"))
        self.assertEqual(self.rows(), [])

    def test_no_manufacturer_is_made_for_it(self):
        self.login(self.su)
        self.client.post("/api/discovery/findings/accept/", {"ids": [self.rows()[0]["id"]]},
                         format="json")
        self.assertIsNone(Device.objects.get(pk=self.pc.pk).platform.manufacturer)
        self.assertFalse(Manufacturer.objects.filter(name="Microsoft").exists())

    def test_ignore_outlives_the_monthly_update(self):
        self.login(self.su)
        self.client.post("/api/discovery/findings/ignore/", {"ids": [self.rows()[0]["id"]]},
                         format="json")
        HostOsFact.objects.filter(pk=self.fact.pk).update(ubr=11000,
                                                          version_id="10.0.26300.11000")
        self.assertEqual(self.rows(), [])
        HostOsFact.objects.filter(pk=self.fact.pk).update(
            build="28000", display_version="26H1", version_id="10.0.28000.1")
        self.assertEqual(len(self.rows()), 1)

    def test_a_platform_of_another_site_is_not_offered(self):
        Platform.objects.create(tenant=self.tenant, name="Windows 11 26H2", slug="w11-branch",
                                owning_site=self.branch)
        self.login(self.su)
        self.assertIsNone(self.rows()[0]["proposal"]["platform"])
        mine = Platform.objects.create(tenant=self.tenant, name="Windows 11 26H2",
                                       slug="w11-here", owning_site=self.site)
        self.assertEqual(self.rows()[0]["proposal"]["platform"]["id"], str(mine.pk))
