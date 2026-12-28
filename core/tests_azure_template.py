"""The template that installs Danbyte on a VM in Azure (deploy/azure)."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import stat
import subprocess
import tarfile
import tempfile
import time
from pathlib import Path

import yaml
from django.test import SimpleTestCase

HERE = Path(__file__).resolve().parent.parent / "deploy/azure"
SCRIPT = HERE / "first-boot.sh"
KEY = "ssh-ed25519 " + "A" * 68 + " me@example.com"
FQDN = "danbyte-x.denmarkeast.cloudapp.azure.com"
PASSWORD = "Zq7TestOnlyPassw0rd9"
TOKEN = re.compile(r"\s*('(?:[^']|'')*'|\w+|[(),.])")


class Azure:
    """As much of Azure's expressions as the template uses."""

    def __init__(self, template: dict, **given):
        self.t = template
        self.given = given

    def value(self, item):
        if isinstance(item, dict):
            return {k: self.value(v) for k, v in item.items()}
        if isinstance(item, list):
            return [self.value(v) for v in item]
        if not isinstance(item, str) or not item.startswith("["):
            return item
        if item.startswith("[["):
            return item[1:]
        self.left = TOKEN.findall(item[1:-1])
        assert "".join(self.left) == re.sub(r"\s+(?=(?:[^']*'[^']*')*[^']*$)", "", item[1:-1]), item
        outer, tree = self.left, self.parse()
        assert not outer, f"left over: {outer}"
        return self.run(tree)

    def parse(self):
        word = self.left.pop(0)
        if word.startswith("'"):
            return word[1:-1].replace("''", "'")
        assert self.left.pop(0) == "("
        args = []
        while self.left[0] != ")":
            args.append(self.parse())
            if self.left[0] == ",":
                self.left.pop(0)
        self.left.pop(0)
        path = []
        while self.left and self.left[0] == ".":
            path.append(self.left[1])
            del self.left[:2]
        return word, args, path

    def run(self, tree):
        if isinstance(tree, str):
            return tree
        name, args, path = tree
        if name == "if":
            return self.run(args[1] if self.run(args[0]) else args[2])
        a = [self.run(x) for x in args]
        if name == "parameters":
            row = self.t["parameters"][a[0]]
            out = self.given[a[0]] if a[0] in self.given else self.value(row["defaultValue"])
        elif name == "variables":
            out = self.value(self.t["variables"][a[0]])
        else:
            out = {
                "concat": lambda *x: sum(x, []) if isinstance(x[0], list) else "".join(x),
                "empty": lambda x: not x,
                "toLower": lambda x: x.lower(),
                "join": lambda x, by: by.join(x),
                "replace": lambda x, old, new: x.replace(old, new),
                "base64": lambda x: base64.b64encode(x.encode()).decode(),
                "uniqueString": lambda *x: "abcdefghijklm",
                "resourceGroup": lambda: {"id": "/group", "location": "denmarkeast"},
                "resourceId": lambda *x: "/".join(x),
                "reference": lambda *x: {"dnsSettings": {"fqdn": FQDN}},
            }[name](*a)
        for key in path:
            out = out[key]
        return out


INSTALL = f"install --unattended --host {FQDN} --redis-password"


class Template(SimpleTestCase):
    def setUp(self):
        self.text = (HERE / "azuredeploy.json").read_text()
        self.t = json.loads(self.text)

    def made(self, **given):
        """The resources by type, and the outputs."""
        azure = Azure(self.t, sshPublicKey=KEY, **given)
        found = {r["type"].split("/")[1]: azure.value(r) for r in self.t["resources"]}
        return found, azure.value(self.t["outputs"])

    def cloud_config(self, **given) -> dict:
        vm = self.made(**given)[0]["virtualMachines"]
        sent = vm["properties"]["osProfile"]["customData"]
        raw = base64.b64decode(sent)
        # Azure's limit is 64 KB before base64; stay well inside it.
        self.assertLess(len(sent), 48 * 1024)
        self.assertTrue(raw.startswith(b"#cloud-config\n"))
        return yaml.safe_load(raw)

    def files(self, **given) -> dict[str, str]:
        return {f["path"]: base64.b64decode(f["content"]).decode() if f.get("encoding") else f["content"]
                for f in self.cloud_config(**given)["write_files"]}

    def test_every_parameter_and_variable_is_used(self):
        for kind in ("parameters", "variables"):
            for name in self.t[kind]:
                self.assertIn(f"{kind}('{name}')", self.text, name)

    def test_azure_can_make_the_key(self):
        """Its form checks the template before it makes the key, so nothing may
        be asked of the key there."""
        self.assertEqual(set(self.t["parameters"]["sshPublicKey"]), {"type", "metadata"})

    def test_ssh_is_closed_unless_an_address_is_given(self):
        def rules(**given):
            rows = self.made(**given)[0]["networkSecurityGroups"]["properties"]["securityRules"]
            return {r["properties"]["destinationPortRange"]: r["properties"]["sourceAddressPrefix"]
                    for r in rows}
        self.assertEqual(rules(), {"443": "*", "80": "*"})
        self.assertEqual(rules(allowSshFrom="203.0.113.5"), {"443": "*", "80": "*", "22": "203.0.113.5"})
        self.assertIn("closed", self.made()[1]["ssh"]["value"])

    def test_there_is_no_sign_in_with_a_password(self):
        profile = self.made()[0]["virtualMachines"]["properties"]["osProfile"]
        self.assertIs(profile["linuxConfiguration"]["disablePasswordAuthentication"], True)
        self.assertNotIn("adminPassword", profile)

    def test_the_name_is_never_an_address(self):
        for given, name in (({}, FQDN), ({"yourOwnDomain": "danbyte.example.com"}, "danbyte.example.com")):
            self.assertIn(f"HOST={name}\n", self.files(**given)["/etc/danbyte-first-boot.conf"])
            self.assertEqual(self.made(**given)[1]["site"]["value"], f"https://{name}/")

    def test_nothing_secret_is_in_the_template(self):
        for row in self.t["parameters"].values():
            self.assertEqual(row["type"], "string")
        out = self.made(allowSshFrom="203.0.113.5")[1]
        self.assertEqual({k: v["value"] for k, v in out.items()},
                         {"site": f"https://{FQDN}/", "ssh": f"ssh azureuser@{FQDN}"})
        # All that differs between two VMs is the name.
        conf = self.files()["/etc/danbyte-first-boot.conf"]
        self.assertEqual(re.findall(r"^\w+", conf, re.M), ["HOST", "VERSION", "SHA256"])
        self.assertNotIn('"tags"', self.text)

    def test_one_fixed_release(self):
        found = self.t["variables"]
        self.assertRegex(found["danbyteVersion"], r"^\d+\.\d+\.\d+$")
        self.assertRegex(found["danbyteSha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(self.text.count(found["danbyteVersion"]), 1)
        self.assertNotIn("latest/download", self.text)

    def test_it_carries_the_script_as_it_is(self):
        # After a change to it: python3 deploy/azure/embed.py
        self.assertEqual(self.files()["/usr/local/sbin/danbyte-first-boot"], SCRIPT.read_text())
        self.assertTrue(SCRIPT.read_text().isascii())


STUBS = {
    "id": '[ "$*" = "-u" ] && { echo 0; exit; }; [ -e "$W/user" ] && echo 990',
    "sleep": "exit 0",
    "sync": "exit 0",
    "dpkg": "exit 0",
    "systemctl": 'echo "systemctl $*" >>"$W/calls"; case "$*" in is-active*) exit 3;; esac',
    "systemd-run": 'echo "systemd-run $*" >>"$W/calls"',
    "runuser": 'while [ "$1" != -- ]; do shift; done; shift; exec "$@"',
    "curl": '''
out=""; for a in "$@"; do [ "$last" = -o ] && out=$a; last=$a; done
case "$last" in */api/health/) exit 0;; esac
echo "curl $last" >>"$W/calls"
n=$(cat "$W/broken" 2>/dev/null || echo 0)
[ "$n" -gt 0 ] && { echo $((n - 1)) >"$W/broken"; echo half >"$out"; exit "$(cat "$W/curl_rc")"; }
cp "$W/bundle.tar.gz" "$out"''',
}
INSTALLER = r'''#!/usr/bin/env bash
set -eu
echo "install $*" >>"$W/calls"
umask >"$W/umask"
app="$DANBYTE_HOST_ROOT/opt/danbyte/danbyte"
[ ! -e "$app/manage.py" ] || { echo "would upgrade" >>"$W/calls"; exit 1; }
touch "$W/user"; mkdir -p "$app"; touch "$app/manage.py"
[ -e "$app/.env" ] || printf 'DB_PASSWORD=db%s\nDJANGO_SUPERUSER_PASSWORD=%s\n' "$RANDOM" "$PW" >"$app/.env"
chmod 600 "$app/.env"
n=$(cat "$W/bad" 2>/dev/null || echo 0)
[ "$n" -le 0 ] || { echo $((n - 1)) >"$W/bad"; echo "it broke" >&2; exit 1; }
[ ! -e "$W/reboot" ] || { s=$(cat "$W/reboot"); rm "$W/reboot"; kill "-$s" "$PPID"; exit 1; }
mkdir -p "$DANBYTE_HOST_ROOT/etc/danbyte"; echo '{}' >"$DANBYTE_HOST_ROOT/etc/danbyte/host-sync.json"
printf '\n  Admin:    admin\n  Password: %s\n' "$PW"
'''
HARDEN = '''#!/bin/sh
echo "harden $*" >>"$W/calls"
m="$DANBYTE_HOST_ROOT/var/lib/danbyte-harden/before/manifest.json"
[ "$1" != revert ] || { rm -f "$m"; exit 0; }
[ ! -e "$m" ] && [ ! -e "$W/no_firewall" ]
'''


class FirstBoot(SimpleTestCase):
    """The script on a scratch root, with stand-ins for what it calls."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.w = Path(d.name)
        self.root = self.w / "root"
        for folder in ("etc", "proc", "var/lib", "usr/local/libexec/danbyte"):
            (self.root / folder).mkdir(parents=True)
        (self.w / "bin").mkdir()
        for name, text in STUBS.items():
            self.program(self.w / "bin" / name, "#!/bin/bash\n" + text + "\n")
        self.program(self.root / "usr/local/libexec/danbyte/danbyte-harden", HARDEN)
        name = "danbyte-9.9.9-linux-x86_64"
        self.program(self.w / name / "install.sh", INSTALLER)
        with tarfile.open(self.w / "bundle.tar.gz", "w:gz") as tar:
            tar.add(self.w / name, name)
        digest = hashlib.sha256((self.w / "bundle.tar.gz").read_bytes()).hexdigest()
        self.conf = self.root / "etc/danbyte-first-boot.conf"
        self.conf.write_text(f"HOST={FQDN}\nVERSION=9.9.9\nSHA256={digest}\n")
        (self.root / "proc/meminfo").write_text("MemTotal:        4012345 kB\n")
        (self.w / "curl_rc").write_text("22")
        self.base = self.root / "var/lib/danbyte-first-boot"
        self.said = ""

    def program(self, path: Path, text: str):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        path.chmod(0o755)

    def do(self, command: str = "run") -> subprocess.CompletedProcess:
        env = {"PATH": f"{self.w}/bin:/usr/bin:/bin", "W": str(self.w), "PW": PASSWORD,
               "DANBYTE_HOST_ROOT": str(self.root), "HOME": str(self.w), "LC_ALL": "C"}
        done = subprocess.run(["bash", SCRIPT, command], env=env, capture_output=True, text=True,
                              timeout=60, check=False, stdin=subprocess.DEVNULL, umask=0o022)
        if command != "password":
            self.said += done.stdout + done.stderr
        return done

    def state(self) -> str:
        return (self.base / "state").read_text()

    def calls(self, word: str) -> list[str]:
        path = self.w / "calls"
        return [c for c in path.read_text().splitlines() if c.startswith(word)] if path.exists() else []

    def holding_the_password(self) -> set[str]:
        return {str(p.relative_to(self.root)) for p in self.root.rglob("*")
                if p.is_file() and PASSWORD in p.read_text(errors="replace")}

    def assertPrivate(self):
        self.assertNotIn(PASSWORD, self.said)
        folder = self.base / "private"
        self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700)
        for path in folder.rglob("*"):
            if path.is_file():
                self.assertEqual(stat.S_IMODE(path.stat().st_mode) & 0o077, 0, path)

    def test_it_installs(self):
        self.assertEqual(self.do().returncode, 0)
        self.assertRegex(self.state(), rf"^done: .*https://{FQDN}/\n$")
        self.assertEqual(stat.S_IMODE((self.base / "state").stat().st_mode), 0o644)
        self.assertEqual(self.calls("install"), [INSTALL])
        self.assertEqual((self.w / "umask").read_text().strip(), "0022")
        self.assertEqual(self.calls("harden"),
                         ["harden --allow any --allow-ssh any --proxy no --keep-open none -y"])
        self.assertIn("systemctl disable danbyte-first-boot.service", self.calls("systemctl"))
        self.assertEqual(list(self.base.rglob("*.tar.gz")), [])

    def test_the_password_is_in_one_file_that_only_root_reads(self):
        self.do()
        self.assertFalse((self.root / "etc/tmpfiles.d/danbyte-first-password.conf").exists())
        self.assertIn("first password with", self.do("motd").stdout)
        self.assertPrivate()
        self.assertEqual(self.holding_the_password(),
                         {"var/lib/danbyte-first-boot/private/first-password"})
        self.assertIn("DB_PASSWORD=", (self.root / "opt/danbyte/danbyte/.env").read_text())
        self.assertNotIn(PASSWORD, self.do("status").stdout + self.do("motd").stdout)

    def test_the_password_is_shown_for_an_hour(self):
        self.assertEqual(self.do("password").returncode, 1)
        self.do()
        for _ in range(2):
            self.assertIn(f"Password: {PASSWORD}\n", self.do("password").stdout)
        self.assertIn("--on-active=3600 rm -f", self.calls("systemd-run")[0])
        # A restart loses that timer, so the next start deletes it. Not before
        # it was shown: a restart must not take a password nobody has seen.
        rule = self.root / "etc/tmpfiles.d/danbyte-first-password.conf"
        self.assertEqual(rule.read_text(), f"r! {self.base}/private/first-password\n")
        self.assertNotIn("password", self.do("motd").stdout)
        an_hour_ago = time.time() - 3700
        os.utime(self.base / "private/password-shown", (an_hour_ago, an_hour_ago))
        done = self.do("password")
        self.assertEqual(done.returncode, 1)
        self.assertNotIn(PASSWORD, done.stdout)
        self.assertEqual(self.holding_the_password(), set())

    def test_a_download_that_fails_is_tried_again(self):
        (self.w / "broken").write_text("3")
        self.do()
        self.assertTrue(self.state().startswith("done"))
        self.assertEqual(len(self.calls("curl")), 4)

    def test_a_download_that_never_works_ends(self):
        (self.w / "broken").write_text("99")
        self.assertEqual(self.do().returncode, 1)
        self.assertRegex(self.state(), r"^failed: .*install\.log")
        self.assertEqual(len(self.calls("curl")), 6)

    def test_another_file_than_the_release_is_never_run(self):
        (self.w / "broken").write_text("99")
        (self.w / "curl_rc").write_text("0")
        self.do()
        self.assertTrue(self.state().startswith("failed"))
        self.assertEqual(self.calls("install"), [])

    def test_an_installer_that_fails(self):
        (self.w / "bad").write_text("99")
        self.assertEqual(self.do().returncode, 1)
        self.assertRegex(self.state(), r"^failed: .*install\.log")
        self.assertEqual(len(self.calls("install")), 4)
        self.assertEqual(self.calls("would upgrade"), [])
        self.assertPrivate()
        (self.w / "bad").unlink()
        self.do("retry")
        self.assertIn("systemctl start --no-block danbyte-first-boot.service", self.calls("systemctl"))
        self.do()
        self.assertTrue(self.state().startswith("done"))

    def test_a_restart_half_way(self):
        self.restart("KILL")

    def test_a_shutdown_half_way_is_no_failure(self):
        self.restart("TERM")

    def restart(self, signal: str):
        (self.w / "reboot").write_text(signal)
        self.do()
        self.assertTrue(self.state().startswith("running"))
        self.assertEqual(self.calls("systemctl disable"), [])
        env = self.root / "opt/danbyte/danbyte/.env"
        before = env.read_text().splitlines()[0]
        self.do()
        self.assertTrue(self.state().startswith("done"))
        self.assertEqual(self.calls("install"), [INSTALL, INSTALL])
        self.assertEqual(self.calls("would upgrade"), [])
        # The database may have been made with it.
        self.assertEqual(env.read_text().splitlines()[0], before)
        self.assertPrivate()

    def test_a_restart_while_the_firewall_is_set_up(self):
        half = self.root / "var/lib/danbyte-harden/before/manifest.json"
        half.parent.mkdir(parents=True)
        half.touch()
        self.do()
        self.assertEqual(self.calls("harden")[0], "harden revert")
        self.assertTrue(self.state().startswith("done"))

    def test_a_working_install_is_never_installed_again(self):
        self.do()
        self.do()
        (self.base / "state").write_text("running: stopped here\n")
        self.do()
        self.assertTrue(self.state().startswith("done"))
        self.assertEqual(len(self.calls("install")), 1)
        self.assertIn(PASSWORD, self.do("password").stdout)

    def test_a_firewall_that_fails_is_said(self):
        (self.w / "no_firewall").touch()
        self.assertEqual(self.do().returncode, 1)
        self.assertRegex(self.state(), "^failed: Danbyte is installed and runs, but the firewall")
        self.assertIn(PASSWORD, self.do("password").stdout)

    def test_what_can_not_work_stops_before_the_download(self):
        (self.root / "proc/meminfo").write_text("MemTotal:         812345 kB\n")
        self.do()
        self.assertIn("less than 4 GB", self.state())
        (self.root / "proc/meminfo").write_text("MemTotal:        4012345 kB\n")
        (self.w / "user").touch()
        self.do()
        self.assertIn("user name danbyte", self.state())
        (self.w / "user").unlink()
        self.conf.write_text(self.conf.read_text().replace(FQDN, "a.example.com;reboot"))
        self.do()
        self.assertIn("is not a name", self.state())
        self.assertEqual(self.calls("curl") + self.calls("install"), [])
