"""The .NET and the antivirus of a Windows host: the second script and its parser, the
way both run in one login, and what is stored.

The answers below are written by hand in the shape the script prints, for each release
with and without administrator rights. None came from a live host."""
from __future__ import annotations

import asyncio
import base64
import json
import re
from datetime import UTC, datetime, timedelta
from unittest import mock

from django.test import SimpleTestCase

from danbyte_checks import inventory as inv
from danbyte_checks import inventory_windows as win
from danbyte_checks import windows_facts as wf

from . import host_antivirus, packages, winrm
from .models import HostAntivirus, HostOsFact, HostPackage
from .tests_discovery import ApiBase
from .tests_inventory import _Conn
from .tests_windows import DENIED, packages_page, standard_account

NOW = datetime.now(UTC)
YESTERDAY = NOW - timedelta(days=1)
ISO = YESTERDAY.strftime("%Y-%m-%dT%H:%M:%S.1234567Z")
FILETIME = str(int((YESTERDAY.timestamp() + 11_644_473_600) * 10**7))
OK = {k: "ok" for k in ("framework", "dotnet", "center", "status", "service", "process",
                        "settings", "signatures", "drivers")}
RELEASE = {"Windows 10": 528372, "Windows 11": 533509, "Server 2016": 394802,
           "Server 2019": 461814, "Server 2022": 528449, "Server 2025": 533325}
WD = r"\SystemRoot\system32\drivers\wd\WdFilter.sys|WdFilter"


def answer(system="Windows 11", admin=True, **over):
    """What a host with Defender on and .NET 8 gives."""
    parts = dict(OK)
    if system.startswith("Server"):
        parts["center"] = "server"
    if not admin:
        parts |= {"status": DENIED}
        if parts["center"] == "ok":
            parts["center"] = DENIED
    client = parts["center"] == "ok"
    doc = {
        "schema": 1, "parts": parts | over.pop("parts", {}),
        "framework": [{"release": RELEASE[system], "v35": None}],
        "dotnet": [{"kind": "Microsoft.NETCore.App", "version": "8.0.11", "arch": "AMD64"},
                   {"kind": "Microsoft.NETCore.App", "version": "8.0.11", "arch": "x64"},
                   {"kind": "sdk", "version": "11.0.100", "arch": "AMD64"},
                   {"kind": "sdk", "version": "NuGetFallbackFolder", "arch": "AMD64"},
                   {"kind": "Something.Else", "version": "1.0.0", "arch": "AMD64"}],
        "center": [{"name": "Windows Defender", "state": "397568"}] if client else [],
        "status": [{"mode": "" if system == "Server 2016" else "Normal", "enabled": True,
                    "live": True, "signatures": ISO}] if admin else [],
        "service": [True], "process": [True], "settings": [{"passive": None, "off": False}],
        "signatures": [FILETIME], "drivers": [WD]}
    return doc | over


def read(*a, **over):
    return wf.parse(json.dumps(answer(*a, **over)))


def one(facts):
    return [(a["name"], a["state"]) for a in facts.antivirus]


class ScriptTests(SimpleTestCase):
    def test_the_command_is_constant_and_only_reads(self):
        self.assertTrue(re.fullmatch(r"[A-Za-z0-9+/= -]+", wf.COMMAND))
        self.assertLess(len(wf.COMMAND), 8000)
        self.assertEqual(base64.b64decode(wf.ENCODED).decode("utf-16-le"), wf.SCRIPT)
        for forbidden in ("Invoke-", "iex ", "Start-Process", "Set-", "New-", "Remove-",
                          "SetValue", "CreateSubKey", "Delete", "$true", "Add-", "Out-File",
                          "CreateDirectory", "Write", "Stop-"):
            self.assertNotIn(forbidden, wf.SCRIPT)
        # We have no Windows to parse it with: at least what opens closes.
        for a, b in ("{}", "()", "[]"):
            self.assertEqual(wf.SCRIPT.count(a), wf.SCRIPT.count(b))
        self.assertEqual(wf.SCRIPT.count("'") % 2, 0)


class ParserTests(SimpleTestCase):
    def test_every_release_with_and_without_administrator_rights(self):
        want = {"Windows 10": "4.8", "Windows 11": "4.8.1", "Server 2016": "4.6.2",
                "Server 2019": "4.7.2", "Server 2022": "4.8", "Server 2025": "4.8.1"}
        for system, framework in want.items():
            for admin in (True, False):
                with self.subTest(system=system, admin=admin):
                    f = read(system, admin)
                    self.assertEqual([(d["name"], d["version"], d["arch"]) for d in f.dotnet], [
                        (f".NET Framework {framework}", framework, ""),
                        (".NET Runtime 8.0.11", "8.0.11", "x64"),
                        (".NET SDK 11.0.100", "11.0.100", "x64")])
                    self.assertEqual(one(f), [(wf.DEFENDER, "on")])
                    row = f.antivirus[0]
                    self.assertEqual(row["sources"], {
                        "name": "registry", "state": "cim" if admin else "process",
                        "signatures": "cim" if admin else "registry"})
                    self.assertEqual(row["signatures_at"][:19], YESTERDAY.isoformat()[:19])
                    server = system.startswith("Server")
                    self.assertEqual(f.parts["antivirus"]["state"], "not_applicable" if server
                                     else "read" if admin else "refused")
                    self.assertEqual(f.parts["defender"]["state"], "read")
                    self.assertEqual(wf.summary(f.antivirus, f.parts), "found")

    def test_found_none_and_could_not_look(self):
        def answers(*a, **over):
            f = read(*a, **over)
            return wf.summary(f.antivirus, f.parts)

        off = {"status": [{"mode": "Not running", "enabled": False, "live": False}]}
        no_list = {"center": [{"name": "Windows Defender", "state": "393472"}]}
        self.assertEqual(answers(**off, **no_list), "none")
        # The same host, for an account that may not see the list.
        self.assertEqual(answers(admin=False, process=[False]), "unknown")
        self.assertEqual(answers("Server 2022", **off), "unknown")
        self.assertEqual(answers("Server 2022", service=[False], parts={"status": "x|NotFound"},
                                 status=[]), "unknown")
        # The list is empty, but a Defender nobody can judge may be on.
        self.assertEqual(answers(center=[], status=[], process=[], parts={
            "status": DENIED, "process": "x|NotSpecified"}), "unknown")
        self.assertEqual(wf.summary([], {}), "")

    def test_the_key_of_defender_is_not_on(self):
        for over in ({"parts": {"process": "x|NotSpecified"}, "process": []},
                     {"parts": {"settings": "SecurityException|NotSpecified"}, "settings": []},
                     {"settings": [{"passive": 1, "off": False}]},
                     {"drivers": [r"System32\drivers\gzflt.sys|gzflt"]},
                     {"parts": {"drivers": "SecurityException|NotSpecified"}, "drivers": []}):
            with self.subTest(over=over):
                f = read(admin=False, **over)
                self.assertEqual((f.antivirus[0]["name"], f.antivirus[0]["state"]),
                                 (wf.DEFENDER, ""))
                self.assertTrue(f.antivirus[0]["builtin"])
        self.assertEqual(one(read(admin=False, process=[False])), [(wf.DEFENDER, "off")])
        self.assertEqual(one(read(admin=False, settings=[{"passive": None, "off": True}])),
                         [(wf.DEFENDER, "off")])

    def test_modes(self):
        for mode, enabled, live, want in (
                ("Normal", True, True, "on"), ("Normal", True, False, "off"),
                ("Passive Mode", True, False, "passive"), ("SxS Passive Mode", True, True, "passive"),
                ("EDR Block Mode", True, True, "passive"), ("Not running", False, False, "off"),
                ("", True, True, "on"), ("", None, None, "")):
            self.assertEqual(wf._status_state({"mode": mode, "enabled": enabled, "live": live}),
                             want, mode)

    def test_another_antivirus(self):
        center = [{"name": "Windows Defender", "state": "393472"},
                  {"name": "Bitdefender Endpoint Security Tools", "state": "266240"},
                  {"name": "Bitdefender Endpoint Security Tools", "state": "262144"}]
        f = read(center=center, status=[{"mode": "Not running", "enabled": False, "live": False}])
        self.assertEqual(one(f), [(wf.DEFENDER, "off"),
                                  ("Bitdefender Endpoint Security Tools", "on")])
        # Snoozed, expired: not known, never on.
        self.assertEqual(wf._center_state("270336"), "")
        self.assertEqual(wf._center_state("x"), "")
        # From its driver: there, and no word on whether it is on.
        f = read("Server 2019", False, service=[False], drivers=[
            r"\??\C:\Windows\system32\drivers\CrowdStrike\csagent.sys|CSAgent",
            r"system32\drivers\easyanticheat.sys|EasyAntiCheat", WD])
        self.assertEqual(one(f), [("CrowdStrike", "")])
        self.assertEqual(f.antivirus[0]["sources"], {"name": "services"})
        self.assertEqual(wf.summary(f.antivirus, f.parts), "found")

    def test_the_list_without_a_name_is_not_none(self):
        f = read(center=[{"name": "", "state": "0"}], service=[False], status=[],
                 parts={"status": DENIED})
        self.assertEqual(f.parts["antivirus"]["state"], "failed")
        self.assertEqual(wf.summary(f.antivirus, f.parts), "unknown")

    def test_an_answer_that_is_none(self):
        for text in ("", "x", "[]", "{}", '{"schema": 2}'):
            f = wf.parse(text)
            self.assertEqual({p["state"] for p in f.parts.values()}, {"failed"})
            self.assertEqual(wf.summary(f.antivirus, f.parts), "unknown")
        f = wf.parse(json.dumps({"schema": 1, "center": ["x"], "drivers": [5], "dotnet": "x",
                                 "framework": "x", "parts": OK}))
        self.assertEqual((f.dotnet, f.antivirus), ([], []))

    def test_dates_that_are_none(self):
        soon = str(int((NOW.timestamp() + 9 * 86_400 + 11_644_473_600) * 10**7))
        for bad in ("", "0", "x", None, "9" * 40, soon):
            f = read(admin=False, signatures=[bad])
            self.assertEqual(f.antivirus[0]["signatures_at"], "", bad)

    def test_framework(self):
        def names(release, v35=None):
            return [d["name"] for d in read(framework=[{"release": release, "v35": v35}],
                                            dotnet=[]).dotnet]

        self.assertEqual(names(533320, 1), [".NET Framework 3.5", ".NET Framework 4.8.1"])
        self.assertEqual(names(999999), [".NET Framework 4.8.1"])
        self.assertEqual(names(378388), [])
        self.assertEqual(names(None), [])


class ProgramNameTests(SimpleTestCase):
    def test_the_version_is_the_one_in_the_name(self):
        for name, want in (
                ("Microsoft .NET SDK 11.0.100 (x64) from Visual Studio", "11.0.100"),
                ("Microsoft .NET SDK 11.0.100-preview.1 (x64)", "11.0.100-preview.1"),
                ("Microsoft .NET Runtime - 8.0.11 (x64)", "8.0.11"),
                ("Microsoft .NET Core SDK 3.1.426 (x64)", "3.1.426"),
                ("Microsoft ASP.NET Core 8.0.11 - Shared Framework (x64)", "8.0.11"),
                ("Microsoft Windows Desktop Runtime - 8.0.11 (x86)", "8.0.11"),
                ("Microsoft .NET 8.0 Templates 8.0.404 (x64)", "8.0.404"),
                ("Microsoft .NET Framework 4.8.1 SDK", ""), ("Microsoft Edge", ""),
                ("Paint.NET 5.0.13", "")):
            self.assertEqual(wf.version_in_name(name), want, name)

    def result(self, facts):
        doc = standard_account(programs=[
            {"name": "Microsoft .NET SDK 11.0.100 (x64) from Visual Studio",
             "version": "44.11.32122", "publisher": "Microsoft Corporation", "arch": "x86"},
            {"name": "Microsoft .NET SDK 9.0.306 (x64)", "version": "36.6.1", "arch": "x86"},
            {"name": "Microsoft Edge", "version": "159.0.4402.78", "arch": "x86"}])
        return inv.windows_result(json.dumps(doc), facts)

    def test_nothing_is_listed_twice(self):
        got = {p.name: p.version for p in self.result(read()).packages}
        self.assertEqual(got, {
            ".NET Framework 4.8.1": "4.8.1", ".NET Runtime 8.0.11": "8.0.11",
            ".NET SDK 11.0.100": "11.0.100", "Microsoft Edge": "159.0.4402.78",
            # Not in its folder: kept, with its own version.
            "Microsoft .NET SDK 9.0.306 (x64)": "9.0.306"})

    def test_without_the_folders_the_program_stays(self):
        got = {p.name: p.version for p in self.result(wf.failed("Timeout")).packages}
        self.assertEqual(got["Microsoft .NET SDK 11.0.100 (x64) from Visual Studio"], "11.0.100")


class OneLoginTests(SimpleTestCase):
    BANNER = "SSH-2.0-OpenSSH_for_Windows_9.5"

    def ssh(self, more, **kw):
        conn = _Conn({win.COMMANDS["powershell"]: (json.dumps(standard_account()).encode(), 0),
                      win.COMMANDS["facts"]: more}, banner=self.BANNER)
        r = asyncio.run(inv.read_host(conn, 10, **kw))
        self.assertEqual(r.status, inv.OK)
        return conn, r.os["windows"]

    def test_both_scripts_on_one_connection(self):
        conn, got = self.ssh((json.dumps(answer(admin=False)).encode(), 0))
        self.assertEqual(conn.ran, [win.COMMANDS["powershell"], win.COMMANDS["facts"]])
        self.assertEqual(got["antivirus"][0]["state"], "on")
        # The parts of both.
        self.assertEqual((got["parts"]["hotfixes"]["state"], got["parts"]["dotnet"]["state"]),
                         ("read", "read"))

    def test_a_second_script_that_fails_loses_nothing(self):
        for more in ((b"", 1), (b"not json", 0)):
            _conn, got = self.ssh(more)
            self.assertEqual(got["parts"]["antivirus"]["state"], "failed")
            self.assertEqual(got["parts"]["programs"]["state"], "read")
        with mock.patch.object(inv, "_run", side_effect=TimeoutError):
            _conn, got = self.ssh((b"", 0))
        self.assertEqual(got["parts"]["dotnet"], {"state": "failed", "source": "",
                                                  "error": "Timeout"})

    def test_no_time_left(self):
        async def go():
            conn = _Conn({win.COMMANDS["powershell"]: (
                json.dumps(standard_account()).encode(), 0)}, banner=self.BANNER)
            return conn, await inv.read_host(conn, 10, asyncio.get_running_loop().time() + 1)

        conn, r = asyncio.run(go())
        self.assertEqual(conn.ran, [win.COMMANDS["powershell"]])
        self.assertEqual(r.os["windows"]["parts"]["antivirus"]["error"], "Timeout")

    def protocol(self, *more, first=0):
        p = mock.Mock(operation_timeout_sec=60)
        p.get_command_output.return_value = (json.dumps(standard_account()).encode(), b"", first)
        p.get_command_output_raw.side_effect = more
        return p

    def test_winrm_in_the_same_shell(self):
        text = json.dumps(answer()).encode()
        p = self.protocol((text[:50], b"", 0, False), (text[50:], b"", 0, True))
        code, _out, more = winrm._run(p, winrm.time.monotonic() + 60)
        self.assertEqual((code, more.antivirus[0]["state"]), (0, "on"))
        self.assertEqual(p.open_shell.call_count, 1)
        self.assertEqual([c.args[2][-1] for c in p.run_command.call_args_list],
                         [win.ENCODED, wf.ENCODED])

    def test_winrm_keeps_the_programs(self):
        from winrm.exceptions import WinRMOperationTimeoutError, WinRMTransportError

        p = self.protocol(WinRMTransportError("http", 500, "x"))
        _code, out, more = winrm._run(p, winrm.time.monotonic() + 60)
        self.assertTrue(out)
        self.assertEqual(more.parts["antivirus"]["error"], "WinRMTransportError")
        p = self.protocol(*[WinRMOperationTimeoutError()] * 9)
        with mock.patch.object(winrm.time, "monotonic", side_effect=[0, 0, 0, 1, 99, 99]):
            _code, out, more = winrm._run(p, 60)
        self.assertEqual(more.parts["antivirus"]["error"], "Timeout")
        p = self.protocol(first=1)
        self.assertIsNone(winrm._run(p, winrm.time.monotonic() + 60)[2])


class WireTests(SimpleTestCase):
    def sent(self):
        return json.loads(json.dumps(inv.result_as_dict(
            inv.windows_result(json.dumps(standard_account()), read(admin=False)))))

    def test_it_crosses_from_an_outpost(self):
        got = inv.result_from_dict(self.sent())
        self.assertEqual(got.os["windows"]["antivirus"], read(admin=False).antivirus)
        self.assertEqual(got.os["windows"]["parts"]["dotnet"]["source"], "files")
        self.assertIn(".NET Runtime 8.0.11", {p.name for p in got.packages})

    def test_what_an_outpost_may_not_send(self):
        good = read().antivirus[0]
        for bad in ("x", [1], [good | {"state": "maybe"}], [good | {"name": ""}],
                    [good | {"sources": {"state": "x"}}], [good | {"sources": None}],
                    [good | {"builtin": 1}], [good] * 60):
            sent = self.sent()
            sent["os"]["windows"]["antivirus"] = bad
            with self.subTest(bad=bad), self.assertRaises(inv.WireError):
                inv.result_from_dict(sent)
        sent = self.sent()
        sent["os"]["windows"]["antivirus"] = [good | {"signatures_at": "yesterday"}]
        self.assertEqual(inv.result_from_dict(sent).os["windows"]["antivirus"][0][
            "signatures_at"], "")


class StoredTests(ApiBase):
    def store(self, host, facts, **over):
        return packages.store(self.tenant, host, None, inv.windows_result(
            json.dumps(standard_account(**over)), facts))

    def test_what_is_kept(self):
        pc = self.host("pc", "10.0.0.9", site=self.site)
        self.store(pc, read(admin=False))
        fact = HostOsFact.objects.get(device=pc)
        self.assertEqual(fact.antivirus, "found")
        row = HostAntivirus.objects.get(device=pc)
        self.assertEqual((row.name, row.state, row.builtin, row.seen_at),
                         (wf.DEFENDER, "on", True, fact.collected_at))
        got = packages_page(self, pc)["os"]
        self.assertEqual((got["antivirus"], got["antivirus_programs"][0]["sources"]["state"]),
                         ("found", "process"))
        # The next read could not look: nothing of the old one is left as an answer.
        self.store(pc, wf.failed("Timeout"))
        self.assertEqual(HostOsFact.objects.get(device=pc).antivirus, "unknown")
        self.assertFalse(HostAntivirus.objects.filter(device=pc).exists())
        # An Outpost that never asked.
        self.store(pc, None)
        self.assertEqual(HostOsFact.objects.get(device=pc).antivirus, "")

    def test_the_numbers_of_the_roles(self):
        srv = self.host("srv", "10.0.0.10", site=self.site)
        server = {"installation_type": "Server"}
        parts = standard_account()["parts"]

        def stored(**over):
            self.store(srv, None, **server, **over)
            fact = HostOsFact.objects.get(device=srv)
            return fact.features, fact.feature_ids

        self.assertEqual(stored(parts={**parts, "features": "ok"}, features=[
            {"id": 13, "name": "DNS-server"}]), (["DNS-server"], [13]))
        self.assertEqual(stored(parts={**parts, "features": "ok"}), ([], []))
        self.assertEqual(stored(parts={**parts, "features": DENIED}), ([], None))
        self.assertTrue(HostOsFact.objects.filter(device=srv, feature_ids__isnull=True).exists())

    def test_the_number_of_the_installer_is_replaced_for_an_old_outpost(self):
        pc = self.host("pc", "10.0.0.9", site=self.site)
        r = inv.windows_result(json.dumps(standard_account()))
        r.packages = [inv.Package("generic", "Microsoft .NET SDK 11.0.100 (x64)", "44.11.32122",
                                  "x86")]
        packages.store(self.tenant, pc, None, r)
        p = HostPackage.objects.get(device=pc)
        self.assertEqual((p.version, p.match_version), ("11.0.100", "11.0.100"))

    def test_the_run_says_what_it_could_not_read(self):
        parts = inv.windows_result(json.dumps(standard_account(
            installation_type="Server", parts={**standard_account()["parts"],
                                               "features": DENIED})),
            read("Windows 11", False)).os["windows"]["parts"]
        self.assertEqual(
            host_antivirus.not_read(parts),
            "Not allowed to read: roles and features, list of antivirus programs (0x80041003).")
        self.assertEqual(host_antivirus.not_read({}), "")
        self.assertEqual(host_antivirus.not_read(wf.failed("Timeout").parts),
                         "Could not read: .NET Framework, .NET, list of antivirus programs, "
                         "Microsoft Defender (Timeout).")
