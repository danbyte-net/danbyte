"""Windows inventory (#451 B2-win): the fixed script and its parser, telling
Windows from Linux over SSH, the transport switches and their order, WinRM
over HTTPS with a client certificate only, storage, and that Windows
programs never reach vulnerability matching.

The fixtures in ``testdata/windows2022-*`` were written by hand in the
shape the script prints; none came from a live host."""
from __future__ import annotations

import asyncio
import base64
import json
import re
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase, override_settings

from danbyte_checks import inventory as inv
from danbyte_checks import inventory_windows as win
from monitoring.models import DeviceCredential, SharedCredential

from . import packages, runner, scope
from .models import DiscoverySettings, HostOsFact, HostPackage, InventoryHostResult
from .tests_discovery import SECRET, ApiBase, Base, FakeCollector, result
from .tests_inventory import _Conn

DATA = Path(__file__).resolve().parent / "testdata"
CERT = "-----BEGIN CERTIFICATE-----\nMIIBfake\n-----END CERTIFICATE-----\n"
KEY_PEM = "-----BEGIN PRIVATE KEY-----\nWINRM-KEY-SECRET\n-----END PRIVATE KEY-----\n"


def text(name):
    return (DATA / name).read_text()


class ScriptTests(SimpleTestCase):
    def test_the_command_is_constant_and_inert(self):
        self.assertTrue(win.POWERSHELL.startswith(
            "powershell -NoProfile -NonInteractive -EncodedCommand "))
        # Nothing a cmd.exe or PowerShell shell would expand.
        self.assertTrue(re.fullmatch(r"[A-Za-z0-9+/= -]+", win.POWERSHELL))
        self.assertLess(len(win.POWERSHELL), 8000)  # cmd.exe's command line
        decoded = base64.b64decode(win.ENCODED).decode("utf-16-le")
        self.assertEqual(decoded, win.SCRIPT)
        for needle in ("CurrentVersion", "UBR", "Win32_QuickFixEngineering",
                       "WOW6432Node", "Win32_ServerFeature", "ConvertTo-Json"):
            self.assertIn(needle, win.SCRIPT)
        for forbidden in ("Invoke-", "iex ", "Start-Process", "Set-", "New-", "Remove-",
                          "SetValue", "CreateSubKey", "Delete", "$true)", "Add-", "Out-File"):
            self.assertNotIn(forbidden, win.SCRIPT)
        # We have no Windows to parse it with: at least what opens closes.
        for a, b in ("{}", "()", "[]"):
            self.assertEqual(win.SCRIPT.count(a), win.SCRIPT.count(b))
        self.assertEqual(win.SCRIPT.count("'") % 2, 0)

    def test_ver(self):
        self.assertEqual(win.parse_ver(text("windows2022-ver.txt")), "10.0.20348.2849")
        self.assertIsNone(win.parse_ver("bash: cmd: command not found"))
        self.assertIsNone(win.parse_ver(""))
        for said in (b"Microsoft Windows [version 10.0.26200.7462]",
                     "Microsoft Windows [Versi\u00f3n 10.0.26200.7462]".encode("cp850"),
                     b"Microsoft Windows [Version 10.0.26200.7462]\r\n"):
            with self.subTest(said=said):
                self.assertEqual(win.parse_ver(said.decode("utf-8", errors="replace")),
                                 "10.0.26200.7462")
        self.assertIsNone(win.parse_ver("Microsoft Windows [Version x]"))

    def test_the_ssh_server_says_that_it_is_windows(self):
        for said in ("SSH-2.0-OpenSSH_for_Windows_9.5", b"SSH-2.0-OpenSSH_for_Windows_8.1"):
            self.assertTrue(win.is_windows_ssh(said))
        for said in ("SSH-2.0-OpenSSH_10.2p1 Ubuntu-2ubuntu3.8", "SSH-2.0-Cisco-1.25", "",
                     None, "x SSH-2.0-OpenSSH_for_Windows_9.5"):
            self.assertFalse(win.is_windows_ssh(said))


class ParserTests(SimpleTestCase):
    def test_server_2022(self):
        f = win.parse_inventory(text("windows2022-inventory.json"))
        self.assertEqual((f.build, f.ubr, f.full_build), ("20348", 2849, "10.0.20348.2849"))
        self.assertEqual(f.edition, "ServerStandard")
        self.assertEqual(f.display_version, "21H2")
        self.assertEqual(f.caption, "Microsoft Windows Server 2022 Standard")
        self.assertEqual((f.installation_type, f.architecture), ("Server", "64-bit"))
        self.assertEqual([h["id"] for h in f.hotfixes], ["KB5044024", "KB5012170", "KB5044281"])
        self.assertIn("Windows PowerShell 5.1", f.features)
        names = [(p.name, p.arch) for p in f.programs]
        # Duplicates collapse, empty names and non-objects are dropped,
        # control characters stripped, 32- and 64-bit views kept apart.
        self.assertEqual(names.count(("Google Chrome", "x64")), 1)
        self.assertIn(("OpenSSH Server", "x64"), names)
        self.assertIn(("PRTG Network Monitor", "x86"), names)
        self.assertEqual(len(f.programs), 11)
        prtg = next(p for p in f.programs if p.name == "PRTG Network Monitor")
        self.assertEqual((prtg.version, prtg.publisher), ("24.3.100.1361", "Paessler AG"))

    def test_server_2012_keeps_its_nt_version(self):
        from types import SimpleNamespace

        from vulnerabilities import evaluate
        from vulnerabilities.msrc_products import resolve_fact

        from .os_platform import version_of

        base = {"schema": 1, "current_build": "9600", "ubr": 21620,
                "caption": "Microsoft Windows Server 2012 R2 Standard",
                "edition_id": "ServerStandard", "installation_type": "Server"}
        for version in ("6.3.9600", ""):
            with self.subTest(version=version):
                f = win.parse_inventory(json.dumps({**base, "version": version}))
                self.assertEqual(f.full_build, "6.3.9600.21620")
        f = win.parse_inventory(json.dumps({**base, "current_build": "9200", "ubr": 25000,
                                            "caption": "Microsoft Windows Server 2012"}))
        self.assertEqual(f.full_build, "6.2.9200.25000")
        self.assertEqual(win.nt_version("", "20348"), "10.0")
        self.assertEqual(win.nt_version("", "7601"), "")
        facts = win.os_facts(win.parse_inventory(json.dumps({**base, "version": "6.3.9600"})))
        fact = SimpleNamespace(
            os_id="windows", version_id=facts["version_id"], build="9600", ubr=21620,
            pretty_name=facts["pretty_name"], edition="ServerStandard",
            display_version="", installation_type="Server", architecture="64-bit")
        self.assertEqual(version_of(fact), "6.3.9600.21620")
        # Microsoft's fixed builds for 2012 R2 are on 6.3.9600 (msrc_2025_oct.json).
        hp = resolve_fact(fact)
        self.assertEqual((hp.keys, hp.line, hp.flag), (("windows_server_2012_r2",),
                                                       "6.3.9600", ""))
        msrc = {"2025-Oct": {"products": {"windows_server_2012_r2": {
            "fixed": ["6.3.9600.22824"]}}}}
        self.assertEqual(evaluate.match_msrc(msrc, hp.keys, hp.line, hp.ubr)[0], "range")
        self.assertIsNone(evaluate.match_msrc(msrc, hp.keys, hp.line, 22824)[0])

    def test_the_roles_of_a_danish_server(self):
        doc = json.loads(text("windows2022-inventory.json"))
        doc["schema"] = 2
        doc["parts"] = {"features": "ok"}
        doc["features"] = [{"id": 481, "name": "Fil- og lagertjenester"},
                           {"id": 13, "name": "DNS-server"}, {"id": 13, "name": "DNS-server"},
                           {"id": 2, "name": "Webserver (IIS)"}, {"id": 2222, "name": ""}]
        f = win.parse_inventory(json.dumps(doc))
        self.assertEqual(list(zip(f.features, f.feature_ids, strict=True)), [
            ("#2222", 2222), ("DNS-server", 13), ("Fil- og lagertjenester", 481),
            ("Webserver (IIS)", 2)])
        # Over the wire, and stored in the same order.
        r = inv.result_from_dict(json.loads(json.dumps(inv.result_as_dict(
            inv.windows_result(json.dumps(doc))))))
        self.assertEqual(r.os["windows"]["feature_ids"], [2222, 13, 481, 2])

        def ids(features, state="ok"):
            return win.parse_inventory(json.dumps(
                {**doc, "features": features, "parts": {"features": state}})).feature_ids

        # Read, and none. One alone. Refused, a script from before, one without a number.
        self.assertEqual(ids([]), [])
        self.assertEqual(ids({"id": 13, "name": "DNS-server"}), [13])
        self.assertIsNone(ids([], DENIED))
        self.assertIsNone(ids(["DNS-server"]))
        self.assertIsNone(ids([{"id": 13, "name": "DNS-server"}, {"id": True, "name": "x"}]))
        self.assertIsNone(win.parse_inventory(text("windows2022-inventory.json")).feature_ids)
        sent = inv.result_as_dict(r)
        for bad in ([1], "x", [1, 2, 3, "4"], [1, 2, 3, True]):
            sent["os"]["windows"]["feature_ids"] = bad
            with self.subTest(bad=bad), self.assertRaises(inv.WireError):
                inv.result_from_dict(sent)

    def test_one_program_is_a_bare_object(self):
        doc = {"schema": 1, "current_build": "26100", "ubr": None, "version": "10.0.26100",
               "programs": {"name": "Only", "version": "1", "arch": "x64"},
               "hotfixes": {"id": "KB1234567"}, "features": None}
        f = win.parse_inventory(json.dumps(doc))
        self.assertEqual([p.name for p in f.programs], ["Only"])
        self.assertEqual(f.full_build, "10.0.26100")
        self.assertEqual(f.hotfixes[0]["id"], "KB1234567")

    def test_refuses_what_is_not_the_document(self):
        for bad in ("", "not json", "[]", json.dumps({"schema": 3, "current_build": "1"}),
                    json.dumps({"schema": 1, "current_build": "20348; rm"})):
            with self.subTest(bad=bad), self.assertRaises(win.WindowsParseError):
                win.parse_inventory(bad)

    def test_caps(self):
        doc = {"schema": 1, "current_build": "20348",
               "programs": [{"name": f"p{i}", "arch": "x64"} for i in range(30)]}
        with mock.patch.object(win, "MAX_PROGRAMS", 10):
            f = win.parse_inventory(json.dumps(doc))
        self.assertEqual(len(f.programs), 10)
        self.assertTrue(f.truncated)


#: Out of a standard account's session over SSH: WMI's own words for it.
DENIED = ("HRESULT 0x80041003,Microsoft.Management.Infrastructure.CimCmdlets."
          "GetCimInstanceCommand|PermissionDenied")


def standard_account(**over):
    """What the first real host gave (Windows 11, a standard account, a key), with
    the parts said."""
    return {
        "schema": 2, "product_name": "Windows 10 Pro", "edition_id": "Professional",
        "display_version": "26H2", "release_id": "2009", "current_build": "26300",
        "ubr": 10251, "installation_type": "Client", "caption": "", "version": "",
        "architecture": "", "environment_architecture": "AMD64",
        "parts": {"os": DENIED, "environment": "ok", "hotfixes": DENIED, "packages": "ok",
                  "programs": "ok"},
        "hotfixes": [], "programs": [], "features": [],
        "packages": [
            {"name": "Package_for_RollupFix~31bf3856ad364e35~amd64~~26300.10251.1.4",
             "high": 31220000, "low": -1500000000},
            {"name": "Package_for_KB5072653~31bf3856ad364e35~amd64~~26100.1.2",
             "high": 0, "low": 0},
            {"name": "Package_for_KB5072653~31bf3856ad364e35~x86~~26100.1.2"},
            {"name": "Microsoft-Windows-Foundation-Package~31bf"}, "x", None],
        **over}


def parsed(**over):
    return win.parse_inventory(json.dumps(standard_account(**over)))


class PartsTests(SimpleTestCase):
    def test_a_standard_account(self):
        f = parsed()
        self.assertEqual(win.os_facts(f)["pretty_name"], "Windows 11 Pro 26H2")
        self.assertEqual(f.architecture, "AMD64")
        self.assertEqual(f.parts, {
            "hotfixes": {"state": "read", "source": "registry", "error": "0x80041003"},
            "architecture": {"state": "read", "source": "registry", "error": "0x80041003"},
            "programs": {"state": "read", "source": "registry", "error": ""},
            "features": {"state": "not_applicable", "source": "", "error": ""}})
        rollup, kb = f.hotfixes
        self.assertEqual((rollup["id"], rollup["build"], rollup["description"]),
                         ("", "26300.10251", "Cumulative update"))
        self.assertRegex(rollup["installed_on"], r"^20\d\d-\d\d-\d\d$")
        # One update for two architectures, and a time that is none.
        self.assertEqual(kb, {"id": "KB5072653", "description": "", "installed_on": ""})

    def test_refused_is_never_none(self):
        """Every way a part can end, told from an empty answer."""
        def state(name, **parts):
            said = standard_account()["parts"] | parts
            p = parsed(parts=said, packages=[], environment_architecture="",
                       installation_type="Server").parts[name]
            return p["state"], p["source"], p["error"]

        no = "SecurityException|NotSpecified"
        self.assertEqual(state("hotfixes", packages=no), ("refused", "", "0x80041003"))
        self.assertEqual(state("hotfixes", hotfixes="ok"), ("read", "cim", ""))
        self.assertEqual(state("hotfixes"), ("read", "registry", "0x80041003"))
        gone = "HRESULT 0x80041010,X|MetadataError"
        self.assertEqual(state("hotfixes", hotfixes=gone, packages="NoPackagesKey|OperationStopped"),
                         ("failed", "", "0x80041010"))
        self.assertEqual(state("features", features=DENIED), ("refused", "", "0x80041003"))
        self.assertEqual(state("features", features="ok"), ("read", "cim", ""))
        self.assertEqual(state("architecture", environment=no), ("refused", "", "0x80041003"))
        self.assertEqual(state("programs", programs="|PermissionDenied"),
                         ("refused", "registry", "PermissionDenied"))
        for odd in (None, 5, {}, "\x00", "|"):
            with self.subTest(odd=odd):
                self.assertEqual(state("features", features=odd)[:2], ("failed", ""))
        self.assertEqual(parsed(parts="x").parts["hotfixes"]["state"], "failed")

    def test_cim_goes_first(self):
        f = parsed(caption="Microsoft Windows 11 Pro", architecture="ARM 64-bit Processor",
                   parts={"os": "ok", "environment": "ok", "hotfixes": "ok", "programs": "ok"},
                   hotfixes=[{"id": "KB5044024", "installed_on": "12/09/2026 00:00:00"}],
                   packages=[])
        self.assertEqual(f.architecture, "ARM 64-bit Processor")
        self.assertEqual((f.parts["architecture"]["source"], f.parts["hotfixes"]["source"]),
                         ("cim", "cim"))
        self.assertEqual([h["id"] for h in f.hotfixes], ["KB5044024"])

    def test_the_old_document_says_nothing_of_it(self):
        self.assertEqual(win.parse_inventory(text("windows2022-inventory.json")).parts, {})

    def test_install_times_that_are_none(self):
        self.assertEqual(win._filetime(30000000, 0), "2009-04-22")
        for high, low in ((None, 1), (True, 1), ("1", 1), (0, 0), (2**31 - 1, 0), (-1, -1)):
            self.assertEqual(win._filetime(high, low), "", (high, low))

    def test_names(self):
        def name(said, build, release="", kind="Client", edition=""):
            got = win.product_label(said, build=build, display_version=release,
                                    installation_type=kind, edition=edition)
            again = win.product_label(got, build=build, display_version=release,
                                      installation_type=kind, edition=edition)
            self.assertEqual(got, again)
            return got

        self.assertEqual(name("Windows 10 Pro", "26300", "26H2"), "Windows 11 Pro 26H2")
        self.assertEqual(name("Microsoft Windows 11 Famille", "26100", "24H2"),
                         "Windows 11 Famille 24H2")
        self.assertEqual(name("Windows 10 Pro", "99999"), "Windows 11 Pro")
        self.assertEqual(name("Windows 10 Pro", "22000", "21H2"), "Windows 11 Pro 21H2")
        self.assertEqual(name("Windows 10 Pro", "21999"), "Windows 10 Pro")
        self.assertEqual(name("Windows 10 Enterprise LTSC 2021", "19044", "21H2"),
                         "Windows 10 Enterprise LTSC 2021 21H2")
        self.assertEqual(name("", "26100", "24H2", edition="Core"), "Windows 11 Home 24H2")
        for said, build, kind in (
                ("Windows Server 2025 Datacenter", "26100", "Server"),
                ("Microsoft Windows Server 2022 Standard", "20348", "Server Core"),
                ("Windows Server 2025 Standard", "26100", ""), ("Windows 8.1 Pro", "9600", "Client"),
                ("Something else", "26100", "Client"), ("Windows 10 Pro", "", "Client")):
            self.assertEqual(name(said, build, "24H2", kind), said)

    def test_every_client_release_is_still_placed(self):
        from vulnerabilities.msrc_products import FAMILIES, resolve

        for f in FAMILIES.values():
            if f.server:
                continue
            build = f.line.rsplit(".", 1)[1]
            label = win.product_label("Windows 10 Pro", build=build, display_version=f.release,
                                      installation_type="Client")
            self.assertTrue(label.startswith(f.label.split(" Version")[0]), label)
            got = resolve(os_id="windows", version_id=f"{f.line}.1", build=build, ubr=1,
                          caption=label, display_version=f.release,
                          installation_type="Client", architecture="AMD64")
            self.assertEqual((got.family, got.flag), (f.key, ""), label)

    def test_it_crosses_from_an_outpost(self):
        sent = json.loads(json.dumps(inv.result_as_dict(
            inv.windows_result(json.dumps(standard_account())))))
        got = inv.result_from_dict(sent).os["windows"]
        self.assertEqual((got["parts"], got["hotfixes"]), (parsed().parts, parsed().hotfixes))
        old = json.loads(json.dumps(sent))
        del old["os"]["windows"]["parts"]
        self.assertEqual(inv.result_from_dict(old).os["windows"]["parts"], {})
        for bad in ("x", {"hotfixes": "x"}, {"hotfixes": {"state": "maybe", "source": ""}},
                    {"hotfixes": {"state": "read", "source": "x"}}):
            sent["os"]["windows"]["parts"] = bad
            with self.subTest(bad=bad), self.assertRaises(inv.WireError):
                inv.result_from_dict(sent)


class StoredPartsTests(ApiBase):
    def test_the_page_gets_the_name_and_what_was_refused(self):
        a = self.host("pc", "10.0.0.9", site=self.site)
        result = inv.windows_result(json.dumps(standard_account()))
        # As an Outpost from before it names the host.
        result.os["pretty_name"] = "Windows 10 Pro"
        packages.store(self.tenant, a, None, result)
        fact = HostOsFact.objects.get(device=a)
        self.assertEqual((fact.pretty_name, fact.architecture, fact.edition),
                         ("Windows 11 Pro 26H2", "x64", "Professional"))
        got = packages_page(self, a)["os"]
        self.assertEqual(got["windows_parts"]["features"]["state"], "not_applicable")
        self.assertEqual(got["hotfixes"][0]["build"], "26300.10251")

    def test_what_is_stored_gets_its_name(self):
        from importlib import import_module

        from django.apps import apps
        from django.utils import timezone

        def fact(n, name, build, release, kind="Client"):
            host = self.host(f"h{n}", f"10.0.1.{n}", site=self.site)
            return HostOsFact.objects.create(
                tenant=self.tenant, device=host, os_id="windows", pretty_name=name, build=build,
                display_version=release, installation_type=kind, collected_at=timezone.now())

        rows = [fact(1, "Windows 10 Pro", "26300", "26H2"),
                fact(2, "Microsoft Windows 11 Pro", "26100", "24H2"),
                fact(3, "Windows Server 2025 Standard", "26100", "24H2", "Server"),
                fact(4, "Windows 10 Pro", "19045", "22H2")]
        rename = import_module("discovery.migrations.0016_windows_parts").rename
        for _ in range(2):
            rename(apps, None)
            names = [HostOsFact.objects.get(pk=r.pk).pretty_name for r in rows]
            self.assertEqual(names, ["Windows 11 Pro 26H2", "Windows 11 Pro 24H2",
                                     "Windows Server 2025 Standard", "Windows 10 Pro 22H2"])
        for r in rows:  # and it is what the next read gives
            r.refresh_from_db()
            self.assertEqual(r.pretty_name, win.product_label(
                r.pretty_name, build=r.build, display_version=r.display_version,
                installation_type=r.installation_type))


def packages_page(case, device):
    case.login(case.su)
    r = case.client.get(f"/api/devices/{device.pk}/packages/")
    case.assertEqual(r.status_code, 200, r.content)
    return r.json()


class SshDetectionTests(SimpleTestCase):
    def test_windows_over_ssh(self):
        conn = _Conn({win.COMMANDS["ver"]: (text("windows2022-ver.txt").encode(), 0),
                      win.COMMANDS["powershell"]: (text("windows2022-inventory.json").encode(),
                                                   0)})
        r = asyncio.run(inv.read_host(conn, 10))
        self.assertEqual(r.status, inv.OK)
        self.assertEqual(r.manager, "windows")
        self.assertEqual(r.os["id"], "windows")
        self.assertEqual(r.os["windows"]["build"], "20348")
        self.assertEqual({p.type for p in r.packages}, {"generic"})
        self.assertEqual(conn.ran, [inv.COMMANDS["os_release"],
                                    inv.COMMANDS["os_release_fallback"],
                                    win.COMMANDS["ver"], win.COMMANDS["powershell"],
                                    win.COMMANDS["facts"]])

    def test_windows_by_its_ssh_server(self):
        # Git Bash as the shell: it has an os-release of its own.
        conn = _Conn({inv.COMMANDS["os_release"]: (b"ID=msys2\n", 0),
                      win.COMMANDS["powershell"]: (text("windows2022-inventory.json").encode(),
                                                   0)},
                     banner="SSH-2.0-OpenSSH_for_Windows_9.5")
        r = asyncio.run(inv.read_host(conn, 10))
        self.assertEqual((r.status, r.manager), (inv.OK, "windows"))
        self.assertEqual(conn.ran, [win.COMMANDS["powershell"], win.COMMANDS["facts"]])

    def test_linux_never_gets_the_windows_probe(self):
        conn = _Conn({inv.COMMANDS["os_release"]: (text("debian12-os-release.txt").encode(), 0),
                      inv.COMMANDS["dpkg"]: (text("debian12-dpkg.txt").encode(), 0)})
        asyncio.run(inv.read_host(conn, 10))
        self.assertNotIn(win.COMMANDS["ver"], conn.ran)

    def test_an_answer_that_is_not_windows_runs_no_powershell(self):
        conn = _Conn({win.COMMANDS["ver"]: (b"something\x1b else\n", 0)})
        with self.assertRaises(inv.InventoryError) as caught:
            asyncio.run(inv.read_host(conn, 10))
        self.assertNotIn(win.COMMANDS["powershell"], conn.ran)
        self.assertIn("It ended with 0: something else", str(caught.exception))

    def test_the_answer_counts_not_the_exit_code(self):
        for status in (None, 1):
            conn = _Conn({win.COMMANDS["ver"]: (text("windows2022-ver.txt").encode(), status),
                          win.COMMANDS["powershell"]: (
                              text("windows2022-inventory.json").encode(), 0)})
            self.assertEqual(asyncio.run(inv.read_host(conn, 10)).status, inv.OK)

    def test_a_failed_script_says_why(self):
        xml = (b'#< CLIXML\r\n<Objs><S S="progress">Preparing</S>'
               b'<S S="Error">Access is denied._x000D__x000A_</S></Objs>')
        for errors, said in ((b"", "It ended with 1 and wrote nothing."),
                             (b"not recognized\r\n", "It ended with 1: not recognized"),
                             (xml, "It ended with 1: Access is denied."),
                             (b"x" * 9000, "It ended with 1: " + "x" * inv.MAX_SAID)):
            conn = _Conn({win.COMMANDS["powershell"]: (b"", 1, errors)},
                         banner="SSH-2.0-OpenSSH_for_Windows_9.5")
            r = asyncio.run(inv.read_host(conn, 10))
            self.assertEqual(r.status, inv.FAILED)
            self.assertTrue(r.message.endswith(said), r.message)
            self.assertLessEqual(len(r.message), 300)


class TryNextTests(SimpleTestCase):
    def login(self, kind, fall=False):
        cred = mock.Mock(kind=kind, fall_through=fall)
        from monitoring.credentials import Login

        return Login(cred, "host")

    def test_rules(self):
        key, pw, wr = self.login("ssh_key"), self.login("ssh_password"), \
            self.login("winrm_cert")
        self.assertTrue(runner.try_next(key, "auth_failed", pw))   # no password sent yet
        self.assertFalse(runner.try_next(pw, "auth_failed", wr))   # lockout risk
        self.assertTrue(runner.try_next(self.login("ssh_password", True), "auth_failed", wr))
        self.assertTrue(runner.try_next(pw, "unreachable", wr))    # SSH down -> WinRM
        self.assertFalse(runner.try_next(key, "unreachable", pw))  # same transport, down
        self.assertFalse(runner.try_next(key, "host_key_refused", wr))
        self.assertFalse(runner.try_next(key, "ok", pw))


class FakeWinRM:
    def __init__(self, answer):
        self.answer = answer
        self.calls = []

    async def collect(self, address, **kw):
        self.calls.append((address, kw))
        return self.answer() if callable(self.answer) else self.answer


def winrm_ok():
    return inv.windows_result(text("windows2022-inventory.json"))


def secrets(self):
    if self.kind == "winrm_cert":
        return {"certificate": CERT, "private_key": KEY_PEM}
    return {"password": SECRET}


@mock.patch.object(DeviceCredential, "resolve_secret", secrets)
@mock.patch.object(SharedCredential, "resolve_secret", secrets)
class TransportTests(Base):
    def setUp(self):
        self.a = self.host("a", "10.0.0.1", site=self.site)                 # ssh_password
        self.p = self.profile()
        self.p.sites.add(self.site)
        self.settings_row = DiscoverySettings.for_tenant(self.tenant)

    def go(self, results=None, winrm=None):
        with mock.patch.object(runner, "enqueue"):
            run = runner.start(self.p, user=self.su)
        fake = FakeCollector(results or {})
        fw = winrm or FakeWinRM(winrm_ok)
        runner.execute(str(run.pk), collect=fake.collect, observe=fake.observe,
                       collect_winrm=fw.collect)
        run.refresh_from_db()
        return run, fake, fw

    def test_defaults(self):
        self.assertTrue(self.settings_row.ssh_key_enabled)
        self.assertTrue(self.settings_row.ssh_password_enabled)
        self.assertFalse(self.settings_row.winrm_enabled)

    def test_password_switch_governs_linux_too(self):
        DiscoverySettings.objects.filter(pk=self.settings_row.pk).update(
            ssh_password_enabled=False)
        (t,) = scope.resolve(self.p)
        self.assertEqual(t.skip, "no_credential")
        self.assertIn({"transport": "ssh_password", "outcome": "skipped",
                       "reason": "Switched off"}, t.extra["skipped"])
        run, fake, _ = self.go({"10.0.0.1": result})
        self.assertEqual(fake.calls, [])
        self.assertEqual(run.status, "nothing_read")

    def test_key_before_password_and_the_transport_is_recorded(self):
        DeviceCredential.objects.create(tenant=self.tenant, device=self.a, name="key",
                                        kind="ssh_key", username="k", secret_managed=False,
                                        secret_path="x/k")
        (t,) = scope.resolve(self.p)
        self.assertEqual([x.kind for x in t.logins], ["ssh_key", "ssh_password"])
        run, fake, _ = self.go({"10.0.0.1": result})
        row = InventoryHostResult.objects.get(run=run)
        self.assertEqual(row.transport, "ssh_key")
        self.assertEqual(len(fake.calls), 1)

    def test_winrm_is_off_by_default_and_never_tried(self):
        DeviceCredential.objects.create(tenant=self.tenant, device=self.a, name="cert",
                                        kind="winrm_cert", secret_managed=False,
                                        secret_path="x/c")
        down = inv.InventoryResult(inv.UNREACHABLE, "OSError")
        run, _fake, fw = self.go({"10.0.0.1": down})
        self.assertEqual(fw.calls, [])
        row = InventoryHostResult.objects.get(run=run)
        self.assertIn({"transport": "winrm", "outcome": "skipped", "reason": "Switched off"},
                      row.attempts)

    def test_ssh_down_falls_to_winrm_and_windows_is_stored(self):
        DeviceCredential.objects.create(tenant=self.tenant, device=self.a, name="cert",
                                        kind="winrm_cert", secret_managed=False,
                                        secret_path="x/c")
        DiscoverySettings.objects.filter(pk=self.settings_row.pk).update(winrm_enabled=True)
        down = inv.InventoryResult(inv.UNREACHABLE, "OSError")
        run, fake, fw = self.go({"10.0.0.1": down})
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual(len(fw.calls), 1)
        _address, kw = fw.calls[0]
        self.assertEqual((kw["certificate"], kw["private_key"]), (CERT, KEY_PEM))
        row = InventoryHostResult.objects.get(run=run)
        self.assertEqual((row.status, row.transport), ("ok", "winrm"))
        self.assertEqual([a["transport"] for a in row.attempts if a["outcome"] != "skipped"],
                         ["ssh_password", "winrm"])
        fact = HostOsFact.objects.get(device=self.a)
        self.assertEqual((fact.os_id, fact.build, fact.ubr, fact.transport),
                         ("windows", "20348", 2849, "winrm"))
        self.assertEqual(fact.version_id, "10.0.20348.2849")
        # Stored in the product table's spelling; resolves to Desktop only.
        self.assertEqual((fact.installation_type, fact.architecture), ("Server", "x64"))
        from vulnerabilities.msrc_products import resolve_fact

        self.assertEqual(resolve_fact(fact).keys, ("windows_server_2022",))
        self.assertEqual(len(fact.hotfixes), 3)
        prtg = HostPackage.objects.get(device=self.a, name="PRTG Network Monitor")
        self.assertEqual((prtg.purl_type, prtg.arch, prtg.publisher, prtg.ecosystem),
                         ("generic", "x86", "Paessler AG", ""))
        self.assertTrue(prtg.purl.startswith("pkg:generic/windows/PRTG%20Network%20Monitor@"))
        blob = json.dumps(list(InventoryHostResult.objects.values()), default=str)
        self.assertNotIn("WINRM-KEY-SECRET", blob)
        self.assertNotIn(SECRET, blob)

    def test_winrm_reads_a_host_with_no_accepted_ssh_key(self):
        from monitoring.models import SSHHostKey

        SSHHostKey.objects.filter(device=self.a).delete()
        DeviceCredential.objects.create(tenant=self.tenant, device=self.a, name="cert",
                                        kind="winrm_cert", secret_managed=False,
                                        secret_path="x/c")
        DiscoverySettings.objects.filter(pk=self.settings_row.pk).update(winrm_enabled=True)
        run, fake, fw = self.go({})
        self.assertEqual(fake.calls, [])
        self.assertEqual(len(fw.calls), 1)
        row = InventoryHostResult.objects.get(run=run)
        self.assertIn({"transport": "ssh_password", "outcome": "skipped",
                       "reason": "No accepted SSH host key"}, row.attempts)

    @override_settings(DISCOVERY_WINRM_ALLOWED=False)
    def test_the_deployment_can_forbid_winrm(self):
        DeviceCredential.objects.create(tenant=self.tenant, device=self.a, name="cert",
                                        kind="winrm_cert", secret_managed=False,
                                        secret_path="x/c")
        DiscoverySettings.objects.filter(pk=self.settings_row.pk).update(winrm_enabled=True)
        down = inv.InventoryResult(inv.UNREACHABLE, "OSError")
        _run, _fake, fw = self.go({"10.0.0.1": down})
        self.assertEqual(fw.calls, [])

    @override_settings(CACHES={"default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "discovery-msrc-now"}})
    def test_a_new_windows_release_fetches_microsofts_data_once(self):
        from django.core.cache import cache

        from vulnerabilities import fetch
        from vulnerabilities.models import MsrcMonth, VulnerabilitySettings

        cache.clear()
        self.host("b", "10.0.0.2", site=self.site)
        VulnerabilitySettings.objects.update_or_create(
            pk=1, defaults={"enabled": True, "update_source": "upload", "sync_msrc": True})
        answers = {"10.0.0.1": winrm_ok(), "10.0.0.2": winrm_ok()}
        with mock.patch.object(fetch, "enqueue_products", return_value=True) as q:
            self.go(answers)
        q.assert_not_called()                                  # upload mode: nothing
        VulnerabilitySettings.objects.filter(pk=1).update(update_source="server",
                                                          sync_msrc=False)
        with mock.patch.object(fetch, "enqueue_products", return_value=True) as q:
            self.go(answers)
        q.assert_not_called()                                  # Microsoft's data off
        VulnerabilitySettings.objects.filter(pk=1).update(sync_msrc=True)
        with mock.patch.object(fetch, "enqueue_products", return_value=True) as q:
            run, _fake, _fw = self.go(answers)
        self.assertEqual(run.status, "ok")
        # Two Windows hosts, one release: one job for the run.
        q.assert_called_once_with([("msrc", "", "microsoft", "windows_server_2022")])
        cache.clear()
        MsrcMonth.objects.create(month="2026-Nov", starts_on="2026-11-01",
                                 read_at="2026-11-11T00:00:00Z", via="server",
                                 products=["windows_server_2022"])
        with mock.patch.object(fetch, "enqueue_products", return_value=True) as q:
            self.go(answers)
        q.assert_not_called()                                  # already tracked

    def test_windows_programs_never_reach_matching(self):
        packages.store(self.tenant, self.a, None, winrm_ok())
        self.assertTrue(HostPackage.objects.filter(device=self.a, purl_type="generic").exists())
        self.assertFalse(any(k[2] == "generic" for k in packages.tracked_keys()))
        self.assertEqual(packages.tracked_releases(), {})


class WinRMTests(SimpleTestCase):
    def test_only_https_and_certificate_auth(self):
        from . import winrm

        with winrm._memfiles(CERT.encode(), b"key") as (c, k):
            p = winrm.protocol_for("10.0.0.5", port=5986, server_name="win1.example.net",
                                   cert_path=c, key_path=k, timeout=30)
            t = p.transport
            self.assertEqual(t.endpoint, "https://10.0.0.5:5986/wsman")
            self.assertEqual(t.auth_method, "certificate")
            self.assertEqual(t.server_cert_validation, "validate")
            session = t.build_session()
            self.assertFalse(session.trust_env)
            self.assertEqual(session.max_redirects, 0)
            self.assertTrue(session.verify)
            adapter = session.get_adapter("https://10.0.0.5:5986/wsman")
            self.assertEqual(getattr(adapter, "_sni", None), "win1.example.net")
        source = (Path(winrm.__file__)).read_text()
        for forbidden in ('"ntlm"', '"basic"', '"credssp"', '"plaintext"', '"ignore"',
                          "http://"):
            self.assertNotIn(forbidden, source)

    def test_memfiles_hold_the_key_in_memory_only(self):
        import os

        from . import winrm

        with winrm._memfiles(b"secret-bytes") as (path,):
            self.assertTrue(path.startswith("/proc/self/fd/"))
            with open(path, "rb") as fh:
                self.assertEqual(fh.read(), b"secret-bytes")
            fd = int(path.rsplit("/", 1)[1])
        with self.assertRaises(OSError):
            os.fstat(fd)

    def test_refused_and_untrusted(self):
        import requests
        from winrm import exceptions as wexc

        from . import winrm

        for exc, status in ((wexc.InvalidCredentialsError("401"), inv.AUTH_FAILED),
                            (requests.exceptions.SSLError("bad cert"), winrm.TLS_REFUSED),
                            (requests.exceptions.ConnectionError("down"), inv.UNREACHABLE)):
            with self.subTest(status=status), \
                    mock.patch.object(winrm, "_plain_key", return_value=b"k"), \
                    mock.patch.object(winrm, "_run", side_effect=exc):
                r = winrm.collect_sync("10.0.0.5", certificate=CERT, private_key=KEY_PEM)
            self.assertEqual(r.status, status)
            self.assertNotIn("WINRM-KEY-SECRET", r.message)

    def test_ok(self):
        from . import winrm

        out = text("windows2022-inventory.json").encode()
        with mock.patch.object(winrm, "_plain_key", return_value=b"k"), \
                mock.patch.object(winrm, "_run", return_value=(0, out, None)):
            r = winrm.collect_sync("10.0.0.5", certificate=CERT, private_key=KEY_PEM)
        self.assertEqual(r.status, inv.OK)
        self.assertEqual(r.os["windows"]["ubr"], 2849)

    def test_kerberos_is_not_in_this_build(self):
        from . import winrm

        self.assertFalse(winrm.kerberos_available())


class TransportApiTests(ApiBase):
    URL = "/api/discovery/settings/"

    def test_read_and_switch(self):
        self.login(self.su)
        body = self.client.get(self.URL).json()
        self.assertEqual(body["transports"],
                         {"ssh_key": True, "ssh_password": True, "winrm": False})
        self.assertTrue(body["winrm"]["available"])
        r = self.client.patch(self.URL, {"transports": {"ssh_password": False, "winrm": True}},
                              format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["transports"],
                         {"ssh_key": True, "ssh_password": False, "winrm": True})
        from audit.models import ChangeLogEntry

        self.assertTrue(ChangeLogEntry.objects.filter(
            object_type="discovery.discoverysettings",
            changes__has_key="ssh_password_enabled").exists())

    def test_validation(self):
        self.login(self.su)
        for bad in ({"transports": {"telnet": True}}, {"transports": {"winrm": "yes"}},
                    {"transports": []}):
            self.assertEqual(self.client.patch(self.URL, bad, format="json").status_code, 400)

    @override_settings(DISCOVERY_WINRM_ALLOWED=False)
    def test_forbidden_winrm_cannot_be_switched_on(self):
        self.login(self.su)
        body = self.client.get(self.URL).json()
        self.assertEqual(body["winrm"]["label"], "Forbidden by the deployment")
        r = self.client.patch(self.URL, {"transports": {"winrm": True}}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_only_tenant_admins_change_them(self):
        self.member("viewer", {"inventoryprofile": ["view"]})
        self.assertEqual(self.client.get(self.URL).status_code, 200)
        r = self.client.patch(self.URL, {"transports": {"ssh_password": False}}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_tenant_isolation(self):
        self.login(self.su, self.other)
        self.client.patch(self.URL, {"transports": {"ssh_password": False}}, format="json")
        self.assertTrue(DiscoverySettings.for_tenant(self.tenant).ssh_password_enabled)
        self.assertFalse(DiscoverySettings.for_tenant(self.other).ssh_password_enabled)
