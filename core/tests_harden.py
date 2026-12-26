"""scripts/danbyte-harden, run for real with the server's files under a scratch
root (DANBYTE_HOST_ROOT) and a PATH that holds nothing but fakes for ufw,
fail2ban, systemd, sshd and the rest, so no test can reach this machine's own.

What it must get right: no change at all when an answer is missing or wrong;
the way back running before the first change, and putting everything back when
a step fails or the script is killed; a second run that changes nothing; undo
taking away only its own; and root taking nothing from the app's directory but
a list of ports it checked.
"""
from __future__ import annotations

import hashlib
import importlib.machinery
import importlib.util
import json
import os
import pty
import re
import select
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase

REPO = Path(settings.BASE_DIR)
SCRIPT = REPO / "scripts/danbyte-harden"


def load():
    loader = importlib.machinery.SourceFileLoader("danbyte_harden", str(SCRIPT))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    with patch.dict(os.environ), patch.object(sys, "dont_write_bytecode", True):
        loader.exec_module(module)
    return module


harden = load()

# One fake for every command; what the server is like is in $FAKE/state.json.
FAKE = r'''#!@PYTHON@ -I
import fcntl, json, os, re, sys, time
base = os.environ["FAKE"]
root = os.environ["DANBYTE_HOST_ROOT"]
name, args = os.path.basename(sys.argv[0]), sys.argv[1:]
with open(base + "/calls", "a") as f:
    f.write(" ".join([name, *args]) + "\n")
lock = open(base + "/lock", "w")
fcntl.flock(lock, fcntl.LOCK_EX)
s = json.load(open(base + "/state.json"))

def save():
    json.dump(s, open(base + "/state.json", "w"))

def done(text="", code=0):
    save()
    if text:
        print(text)
    sys.exit(code)

if " ".join([name, *args]) in s.get("fails", []):
    print("made to fail", file=sys.stderr)
    done(code=1)
if name == "systemctl":
    verb = next(a for a in args if not a.startswith("-"))
    units = [a if "." in a else a + ".service" for a in args if not a.startswith("-") and a != verb]
    if verb == "is-active":
        done("", 0 if units[0] in s["active"] else 3)
    if verb == "is-enabled":
        done("enabled" if units[0] in s["enabled"] else "disabled")
    if verb == "show" and "User" in args:
        unit = open(root + "/etc/systemd/system/" + args[-1]).read()
        done("User=" + "".join(re.findall(r"^User=(.*)$", unit, re.M)))
    if verb == "show":
        done("Listen=0.0.0.0:22 (Stream)\nListen=[::]:22 (Stream)")
    for u in units:
        if verb == "enable" and u not in s["enabled"]: s["enabled"].append(u)
        if verb == "disable" and u in s["enabled"]: s["enabled"].remove(u)
        if (verb in ("start", "restart") or "--now" in args and verb == "enable") and u not in s["active"]:
            s["active"].append(u)
        if (verb == "stop" or "--now" in args and verb == "disable") and u in s["active"]:
            s["active"].remove(u)
    done()
if name == "ufw":
    conf, rules = root + "/etc/ufw/ufw.conf", root + "/etc/ufw/user.rules"
    text = open(conf).read()
    have = open(rules).read().splitlines()
    if args[0] == "status":
        done("Status: " + ("active" if "ENABLED=yes" in text else "inactive"))
    if args[:2] == ["show", "added"]:
        done("Added user rules:\n" + "\n".join("ufw " + r for r in have))
    if args == ["--force", "enable"]:
        if s.get("hang"):
            open(base + "/hanging", "w").close()
            fcntl.flock(lock, fcntl.LOCK_UN)
            time.sleep(60)
        if s.get("stops_with") in s["active"]: s["active"].remove(s["stops_with"])
        open(conf, "w").write("ENABLED=yes\n"); done()
    if args == ["--force", "disable"]:
        open(conf, "w").write("ENABLED=no\n"); done()
    if args[0] == "allow":
        rule = " ".join(args)
        rule = re.sub(r" comment (\w+)$", r" comment '\1'", rule)
        have = [r for r in have if r.split(" comment ")[0] != rule.split(" comment ")[0]] + [rule]
    if args[:2] == ["--force", "delete"]:
        have = [r for r in have if r.split(" comment ")[0] != " ".join(args[2:])]
    open(rules, "w").write("\n".join(have) + ("\n" if have else "")); done()
if name == "fail2ban-client":
    conf = root + "/etc/fail2ban/jail.d/zz-danbyte.conf"
    jails = re.findall(r"^\[([\w-]+)\]", open(conf).read(), re.M) if os.path.exists(conf) else []
    if args == ["status"]:
        done("Status\n`- Jail list:\t" + ", ".join(jails) if "fail2ban.service" in s["active"] else "")
    if args[0] == "unban": done("1")
    done()
if name == "sshd":
    if args == ["-T"]:
        text = dict(s["sshd"])
        own = root + "/etc/ssh/sshd_config.d/10-danbyte.conf"
        if os.path.exists(own):
            text.update(l.lower().split() for l in open(own) if l[0] != "#")
        done("\n".join(k + " " + v for k, v in text.items()))
    done()
if name == "ss":
    done("\n".join(s["ss_established" if "established" in args else "ss"]))
if name == "dpkg-query":
    done("install ok installed" if args[-1] in s["packages"] else "")
if name == "apt-get":
    if "install" in args:
        s["packages"] += args[args.index("-q") + 1:]
        open(root + "/usr/bin/unattended-upgrade", "w").close()
        s["enabled"].append("apt-daily-upgrade.timer")
    done()
if name == "apt-config":
    done('APT::Periodic::Unattended-Upgrade "1";')
if name == "nft":
    done(json.dumps({"nftables": s.get("nft", [])}))
if name == "nginx" and args == ["-T"]:
    for folder in ("conf.d", "sites-available"):
        for f in sorted(os.listdir(root + "/etc/nginx/" + folder)):
            path = "/etc/nginx/" + folder + "/" + f
            print("# configuration file " + path + ":")
            print(open(root + path).read())
done()
'''
COMMANDS = ("systemctl", "ufw", "fail2ban-client", "sshd", "ss", "dpkg-query", "apt-get",
            "apt-config", "nft", "nginx")


class AddressTests(SimpleTestCase):
    def test_what_is_taken_and_how_it_is_written(self):
        for typed, want in (
            ("10.0.0.5", "10.0.0.5"), ("10.0.0.5/32", "10.0.0.5"), ("192.168.0.0/24", "192.168.0.0/24"),
            ("192.168.0.0/255.255.255.0", "192.168.0.0/24"), (" ANY ", "any"),
            ("FD00:1::/64", "fd00:1::/64"), ("2001:db8:0:0::5", "2001:db8::5"),
            ("::ffff:10.0.0.5", "10.0.0.5"),
        ):
            with self.subTest(typed):
                self.assertEqual(harden.address(typed), want)

    def test_what_is_refused_and_what_was_probably_meant(self):
        for typed, better in (
            ("192.168.0/24", "192.168.0.0/24"), ("10/8", "10.0.0.0/8"),
            ("192.168.0.7/24", "192.168.0.0/24"), ("fd00:1::7/64", "fd00:1::/64"),
            ("0.0.0.0/0", ""), ("::/0", ""), ("0.0.0.0", ""), ("224.0.0.1", ""), ("10.0.0.256", ""),
            ("10.0.0.5-10.0.0.9", ""), ("server.example.com", ""), ("10", ""), ("", ""),
            ("fe80::1%eth0", ""), ("10.0.0.5; reboot", ""), ("x", ""), ("10.0.0.0/33", ""),
        ):
            with self.subTest(typed):
                with self.assertRaises(harden.Bad) as caught:
                    harden.address(typed)
                self.assertEqual(caught.exception.better, better)

    def test_lists(self):
        self.assertEqual(harden.addresses("192.168.0.0/24, 10.0.0.5,10.0.0.5 fd00::1"),
                         ["192.168.0.0/24", "10.0.0.5", "fd00::1"])
        self.assertEqual(harden.addresses("10.0.0.5, any"), ["any"])
        self.assertEqual(harden.addresses("192.168.0/24", lambda text, better: True), ["192.168.0.0/24"])
        with self.assertRaisesMessage(harden.Bad, "Did you mean 10.0.0.5?"):
            harden.addresses("10,0,0,5")
        with self.assertRaises(harden.Bad):
            harden.addresses("192.168.0/24", lambda text, better: False)

    def test_covered(self):
        self.assertTrue(harden.covered("10.0.0.5", ["fd00::/8", "10.0.0.0/8"]))
        self.assertTrue(harden.covered("fd00::5", ["any"]))
        self.assertFalse(harden.covered("10.0.0.5", ["fd00::/8", "192.168.0.0/16"]))


class PortsFileTests(SimpleTestCase):
    """deploy/harden/ports.json is the one list of what Danbyte needs open."""

    #: Units and the nginx template of a development server; never hardened.
    DEV = {"danbyte-backend.service", "danbyte-frontend.service", "danbyte-mockups.service",
           "danbyte-infra.service"}

    def listed(self) -> set[int]:
        return {p["port"] for p in harden.parse_ports((REPO / "deploy/harden/ports.json").read_text())}

    def test_every_port_nginx_listens_on_is_listed(self):
        site = (REPO / "deploy/nginx/danbyte.prod.conf.template").read_text()
        ports = {int(p) for p in re.findall(r"^\s*listen\s+(?:\S*:)?(\d+)", site, re.M)}
        self.assertTrue(ports)
        self.assertEqual(ports - self.listed(), set(),
                         "nginx listens on a port that a hardened server keeps closed: add it to "
                         "deploy/harden/ports.json")
        self.assertEqual(self.listed() - ports, set(), "a listed port is not used any more")

    def test_no_unit_listens_on_the_network_without_being_listed(self):
        """A service binds 127.0.0.1, or its port is in the list."""
        checked = 0
        texts = {p.name: p.read_text() for p in sorted((REPO / "services").glob("*.service"))
                 if p.name not in self.DEV}
        bind = re.search(r'GUNICORN_BIND", "([^"]+)"', (REPO / "deploy/gunicorn.conf.py").read_text())
        texts["gunicorn.conf.py"] = f"ExecStart=x --bind {bind[1]}"
        for name, text in texts.items():
            for line in re.findall(r"^ExecStart(?:Pre|Post)?=(.*)$", text, re.M):
                ports = [int(p) for p in re.findall(
                    r"(?:(?:--port|--bind|--listen|--addr|--dev-addr|-[abpl])[ =]\S*?|\d\.\d+:|\[::\]:)\b(\d{2,5})\b(?![.\d])",
                    line)]
                if not ports:
                    continue
                checked += 1
                with self.subTest(name):
                    if re.search(r"127\.0\.0\.1|localhost|\[?::1\]?[ :]", line):
                        self.assertNotRegex(line, r"0\.0\.0\.0|\[::\]")
                        continue
                    self.assertEqual(set(ports) - self.listed(), set(),
                                     f"{name} listens on the network: bind it to 127.0.0.1, or add "
                                     "its port to deploy/harden/ports.json")
        self.assertGreaterEqual(checked, 4)     # frontend, docs, websockets, gunicorn

    def test_the_watched_sign_in_paths_are_the_ones_nginx_limits(self):
        limited = re.search(r"location ~ \^/api/auth/\(([^)]+)\)/\$",
                            (REPO / "deploy/nginx/danbyte.prod.conf.template").read_text())
        watched = re.search(r"POST /api/auth/\(([^)]+)\)/\$", harden.WATCH_TEXT)
        self.assertEqual(set(limited[1].split("|")), set(watched[1].split("|")))

    def test_the_list_is_read_strictly(self):
        good = json.loads((REPO / "deploy/harden/ports.json").read_text())
        row = good["ports"][0]
        for bad in (
            {**good, "extra": 1}, {**good, "version": 2}, {**good, "ports": []},
            {**good, "ports": [row] * 2}, {**good, "ports": [row] * 21}, [], None, 1,
            *({**good, "ports": [{**row, **change}]} for change in (
                {"port": "443"}, {"port": 0}, {"port": 70000}, {"port": True}, {"port": 443.0},
                {"protocol": "tcp; reboot"}, {"name": "a\x1b[2J"}, {"name": "x" * 61}, {"name": "$(id)"},
                {"who": "any"}, {"since": "soon"}, {"command": "x"})),
        ):
            with self.subTest(str(bad)[:90]), self.assertRaises(harden.Stop):
                harden.parse_ports(json.dumps(bad))
        with self.assertRaises(harden.Stop):
            harden.parse_ports("[" * 100_000)


class Server(SimpleTestCase):
    """A scratch Debian 13 with Danbyte on it."""

    LISTS = ("--allow", "192.168.0.0/24,fd00:1::/64", "--allow-ssh", "10.0.0.5")

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.root = self.tmp / "root"
        self.put("/etc/os-release", 'PRETTY_NAME="Debian GNU/Linux 13"\nID=debian\nVERSION_ID="13"\n')
        self.put("/etc/default/ufw", 'IPV6=yes\nDEFAULT_INPUT_POLICY="DROP"\n')
        self.put("/etc/ufw/ufw.conf", "ENABLED=no\n")
        self.put("/etc/ufw/user.rules", "")
        self.put("/etc/nginx/sites-available/danbyte.conf", "server {\n    listen 443 ssl;\n}\n")
        self.put("/etc/nginx/conf.d/own.conf", "# mine\n")
        self.put("/var/log/nginx/danbyte-watch.log", "")
        self.put("/var/log/fail2ban.log", "")
        self.put("/usr/bin/x", "")
        (self.root / "run/systemd/system").mkdir(parents=True)
        for path in ("net/ipv4/tcp_syncookies", *(
                name.format(link) for name in harden.SYSCTL for link in ("all", "default", "eth0"))):
            self.put(f"/proc/sys/{path}", "1\n" if "rp_filter" not in path else "0\n")
        self.put(f"/proc/sys/{harden.CONNECTIONS}", "7680\n")
        self.app = self.root / "opt/danbyte/danbyte"
        self.put("/opt/danbyte/danbyte/.env", "REDIS_PASSWORD=x\n")
        self.put("/opt/danbyte/danbyte/deploy/harden/ports.json",
                 (REPO / "deploy/harden/ports.json").read_text())
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        for name in COMMANDS:
            (self.bin / name).write_text(FAKE.replace("@PYTHON@", sys.executable))
            (self.bin / name).chmod(0o755)
        (self.bin / "openssl").symlink_to(shutil.which("openssl"))
        # An SSH server that says hello, for the test after a run.
        listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listener.close)
        self.ssh_port = listener.getsockname()[1]

        def greet():
            while True:
                try:
                    link, _ = listener.accept()
                except OSError:
                    return
                with link:
                    link.sendall(b"SSH-2.0-test\r\n")
        threading.Thread(target=greet, daemon=True).start()
        self.state = {
            "active": ["ssh.service", "nginx.service"], "enabled": ["ssh.service"], "packages": [],
            "sshd": {"port": str(self.ssh_port), "permitrootlogin": "yes", "maxauthtries": "6",
                     "x11forwarding": "yes", "passwordauthentication": "yes"},
            "ss": [f'tcp LISTEN 0 128 0.0.0.0:{self.ssh_port} 0.0.0.0:* users:(("sshd",pid=1,fd=3))'],
            "ss_established": [f"0 0 10.0.0.1:{self.ssh_port} 10.0.0.5:50000"],
        }
        self.save_state()
        self.calls = self.tmp / "calls"
        self.calls.write_text("")
        self.env = {"PATH": str(self.bin), "FAKE": str(self.tmp), "DANBYTE_HOST_ROOT": str(self.root),
                    "SSH_CONNECTION": f"10.0.0.5 50000 10.0.0.1 {self.ssh_port}"}

    def put(self, path: str, text: str) -> None:
        target = self.root / path.lstrip("/")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def get(self, path: str) -> str:
        return (self.root / path.lstrip("/")).read_text()

    def there(self, path: str) -> bool:
        return (self.root / path.lstrip("/")).exists()

    def save_state(self) -> None:
        (self.tmp / "state.json").write_text(json.dumps(self.state))

    def now(self) -> dict:
        return json.loads((self.tmp / "state.json").read_text())

    def run_it(self, *args: str, **env) -> subprocess.CompletedProcess:
        # A session of its own: no terminal to ask on.
        return subprocess.run([sys.executable, "-I", str(SCRIPT), *args], env={**self.env, **env},
                              capture_output=True, text=True, timeout=120, start_new_session=True)

    def talk(self, *args: str, answers: list[str], **env) -> tuple[int, str]:
        """Run it on a terminal and answer its questions in order."""
        pid, fd = pty.fork()
        if pid == 0:
            os.execve(sys.executable, [sys.executable, "-I", str(SCRIPT), *args], {**self.env, **env})
        out, seen, until = b"", 0, time.time() + 60
        answers = list(answers)
        while time.time() < until:
            if select.select([fd], [], [], 0.2)[0]:
                try:
                    out += os.read(fd, 65536)
                except OSError:
                    break
            elif answers and re.search(rb"(: |\] )$", out[seen:]):
                seen = len(out)
                os.write(fd, answers.pop(0).encode() + b"\n")
        code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
        os.close(fd)
        self.assertEqual(answers, [], out.decode())
        return code, out.decode().replace("\r", "")

    def tree(self, *skip: str) -> dict[str, str]:
        """Every file of the server with its content, but our own notes."""
        out = {}
        for path in sorted(self.root.rglob("*")):
            name = "/" + str(path.relative_to(self.root))
            if path.is_file() and not name.startswith((
                    "/var/lib/danbyte-harden", "/usr/local", "/usr/bin/unattended-upgrade", *skip)):
                out[name] = hashlib.sha256(path.read_bytes()).hexdigest() + oct(path.stat().st_mode)
        return out

    def rules(self) -> list[str]:
        return self.get("/etc/ufw/user.rules").splitlines()

    def ok(self, done: subprocess.CompletedProcess) -> str:
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout


class OutpostTests(Server):
    """The same script on the machine of an Outpost."""

    UNIT = "/etc/systemd/system/danbyte-outpost.service"

    def setUp(self):
        super().setUp()
        shutil.rmtree(self.root / "opt")
        shutil.rmtree(self.root / "etc/nginx")
        self.put(self.UNIT, "[Service]\nUser=danbyte-outpost\n")
        self.state["active"] = ["ssh.service", "danbyte-outpost.service"]
        self.save_state()

    def ssh(self, *addresses: str) -> list[str]:
        return sorted(f"allow from {a} to any port {self.ssh_port} proto tcp comment 'danbyte'"
                      for a in addresses)

    def test_only_ssh_is_open(self):
        out = self.ok(self.run_it("--outpost", "-y", "--allow-ssh", "10.0.0.0/24"))
        self.assertEqual(sorted(self.rules()), self.ssh("10.0.0.0/24"))
        jails = self.get("/etc/fail2ban/jail.d/zz-danbyte.conf")
        self.assertIn("[sshd]", jails)
        self.assertNotIn("[danbyte-", jails)
        self.assertFalse(self.there("/etc/nginx"))
        self.assertFalse(self.there("/usr/local/libexec/danbyte/harden-ports.json"))
        self.assertNotIn("nginx", out)
        status = json.loads(self.ok(self.run_it("status", "--json")))
        self.assertEqual({p["state"] for p in status["parts"]}, {"on"}, status["parts"])
        self.assertEqual([p["name"] for p in status["ports"]], ["SSH"])
        # Later, without the option: it knows what it is.
        self.assertIn("Nothing to change", self.ok(self.run_it("-y")))
        self.ok(self.run_it("sync"))
        self.ok(self.run_it("allow", "192.0.2.7"))
        self.assertEqual(sorted(self.rules()), self.ssh("10.0.0.0/24", "192.0.2.7"))
        done = self.run_it("update")
        self.assertIn("run the command from Danbyte again", done.stderr)
        self.ok(self.run_it("undo", "-y"))
        self.assertEqual(self.rules(), [])

    def test_the_range_for_ping_is_left_alone(self):
        self.put("/proc/sys/net/ipv4/ping_group_range", "0\t2147483647\n")
        self.ok(self.run_it("--outpost", "-y", "--allow-ssh", "10.0.0.0/24"))
        self.assertEqual(self.get("/proc/sys/net/ipv4/ping_group_range"), "0\t2147483647\n")
        self.assertNotIn("ping_group_range", self.get("/etc/sysctl.d/98-danbyte-harden.conf"))

    def test_danbyte_that_connects_over_ssh_stays_in_the_list(self):
        (self.root / self.UNIT.lstrip("/")).unlink()
        before = self.tree()
        done = self.run_it("--outpost", "-y", "--allow-ssh", "192.0.2.0/24")
        self.assertEqual(done.returncode, 2)
        self.assertIn("--danbyte is missing", done.stderr)
        self.assertEqual(self.tree(), before)
        out = self.ok(self.run_it("--outpost", "-y", "--allow-ssh", "192.0.2.0/24",
                                  "--danbyte", "10.9.0.1"))
        self.assertIn("Danbyte may use that", out)
        # 10.0.0.5 is the session that runs it.
        self.assertEqual(sorted(self.rules()), self.ssh("192.0.2.0/24", "10.0.0.5", "10.9.0.1"))
        self.assertIn(" 10.9.0.1", re.search("ignoreip = (.*)",
                      self.get("/etc/fail2ban/jail.d/zz-danbyte.conf"))[1])
        self.assertNotIn("PermitRootLogin", self.get("/etc/ssh/sshd_config.d/10-danbyte.conf"))
        done = self.run_it("remove", "10.9.0.1")
        self.assertIn("could not reach this Outpost any more", done.stderr)
        self.ok(self.run_it("-y", "--allow-ssh", "192.0.2.0/24"))
        self.assertIn(self.ssh("10.9.0.1")[0], self.rules())

    def test_an_outpost_that_stops_puts_all_back(self):
        self.state["stops_with"] = "danbyte-outpost.service"
        self.save_state()
        before = self.rules()
        done = self.run_it("--outpost", "-y", "--allow-ssh", "10.0.0.0/24")
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("The Outpost does not run any more", done.stdout)
        self.assertEqual(self.rules(), before)

    def test_not_on_the_server_of_danbyte(self):
        self.put("/etc/nginx/sites-available/danbyte.conf", "server {}\n")
        done = self.run_it("--outpost", "-y", "--allow-ssh", "10.0.0.0/24")
        self.assertEqual(done.returncode, 2)
        self.assertIn("Danbyte itself runs on this server", done.stderr)

    def test_the_questions(self):
        code, out = self.talk("--outpost", "--dry-run", answers=["10.0.0.0/24"])
        self.assertEqual(code, 0, out)
        self.assertIn("Who may use SSH to this Outpost?", out)
        for other in ("Who may open Danbyte?", "proxy", "Let's Encrypt"):
            self.assertNotIn(other, out)
        (self.root / self.UNIT.lstrip("/")).unlink()
        code, out = self.talk("--outpost", "--dry-run", answers=["10.9.0.1", "10.0.0.0/24"])
        self.assertEqual(code, 0, out)
        self.assertIn("Which address does Danbyte have?", out)
        self.assertIn("Danbyte (10.9.0.1) is always added.", out)


class NoChangeTests(Server):
    """A missing or wrong answer, or a server it can't do, changes nothing."""

    def refused(self, *args: str, says: str, **env) -> None:
        before = self.tree()
        done = self.run_it(*args, **env)
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn(says, done.stderr)
        self.assertEqual(self.tree(), before)
        self.assertNotRegex(self.calls.read_text(), r"apt-get|ufw (allow|--force|default)|systemctl (enable|start|re)")

    def test_unattended_with_an_answer_missing_or_wrong(self):
        self.refused("-y", says="--allow is missing. Example: --allow 192.168.0.0/24")
        self.refused("-y", "--allow", "192.168.0/24", says="Did you mean 192.168.0.0/24?")
        self.refused("-y", "--allow", "0.0.0.0/0", says="Write any if you mean that")
        self.refused("-y", "--allow", "10.0.0.0/8", says="--allow-ssh is missing", SSH_CONNECTION="")
        self.refused("-y", *self.LISTS, "--proxy", "proxy.example.com", says="--proxy:")
        self.refused("-y", *self.LISTS, "--keep-open", "samba", says="--keep-open")
        self.refused("-y", *self.LISTS, "--ssh-keys-only", says="there is no SSH key for")

    def test_without_a_terminal_it_says_which_options_to_give(self):
        self.refused(says="--allow 192.168.0.0/24 --allow-ssh 192.168.0.0/24 -y")

    def test_other_programs_need_an_answer(self):
        self.state["ss"].append('tcp LISTEN 0 50 *:445 *:* users:(("smbd",pid=9,fd=3))')
        self.save_state()
        self.refused("-y", *self.LISTS, says="--keep-open 445/tcp or --keep-open none")

    def test_a_system_it_does_not_know(self):
        self.put("/etc/os-release", 'PRETTY_NAME="Fedora 43"\nID=fedora\nVERSION_ID=43\n')
        self.refused("-y", *self.LISTS, says="Fedora 43 is not supported")

    def test_another_firewall(self):
        self.state["active"].append("firewalld.service")
        self.save_state()
        self.refused("-y", *self.LISTS, says="already has a firewall: firewalld")
        self.state["active"].remove("firewalld.service")
        chain = {"family": "inet", "table": "mine", "name": "in"}
        self.state["nft"] = [
            {"chain": {**chain, "type": "filter", "hook": "input", "policy": "accept"}},
            {"rule": {"family": "inet", "table": "mine", "chain": "in", "expr": [{"drop": None}]}}]
        self.save_state()
        self.refused("-y", *self.LISTS, says="nftables rules (table mine)")

    def test_a_dry_run(self):
        before = self.tree()
        out = self.ok(self.run_it("-y", *self.LISTS, "--dry-run"))
        self.assertRegex(out, r"443/tcp +Danbyte +192\.168\.0\.0/24, fd00:1::/64")
        self.assertEqual(self.tree(), before)


class HardenTests(Server):
    def test_a_new_server(self):
        self.ok(self.run_it("-y", *self.LISTS))
        self.assertEqual(self.get("/etc/ufw/ufw.conf"), "ENABLED=yes\n")
        ssh = f"allow from 10.0.0.5 to any port {self.ssh_port} proto tcp comment 'danbyte'"
        self.assertEqual(set(self.rules()), {ssh, *(
            f"allow from {a} to any port {p} proto tcp comment 'danbyte'"
            for a in ("192.168.0.0/24", "fd00:1::/64") for p in (80, 443))})
        self.assertEqual(self.get("/etc/ssh/sshd_config.d/10-danbyte.conf").splitlines()[1:],
                         ["PermitRootLogin prohibit-password", "MaxAuthTries 4", "X11Forwarding no"])
        self.assertEqual(self.get("/proc/sys/net/ipv4/conf/eth0/accept_redirects").strip(), "0")
        self.assertEqual(self.get("/proc/sys/net/ipv4/conf/all/rp_filter").strip(), "2")
        self.assertIn("ignoreip = 127.0.0.0/8 ::1 10.0.0.5", self.get("/etc/fail2ban/jail.d/zz-danbyte.conf"))
        # nobody to run `keep`: no way back is left behind
        self.assertFalse(self.there("/etc/systemd/system/danbyte-harden-revert.timer"))
        self.assertFalse(self.there("/var/lib/danbyte-harden/before"))
        self.assertIn("danbyte-harden-check.timer", self.now()["active"])
        state = json.loads(self.get("/var/lib/danbyte-harden/state.json"))
        self.assertTrue(state["hardened"])
        self.assertEqual({p["id"]: p["state"] for p in state["parts"]}, {
            "firewall": "on", "fail2ban": "on", "ssh": "on", "kernel": "on", "updates": "on",
            "checks": "warning"})      # .env can be read by others here
        self.assertEqual((self.root / "etc/danbyte/harden.json").stat().st_mode & 0o777, 0o644)

    def test_everybody_can_read_the_state_after_an_installer_with_a_closed_umask(self):
        old = os.umask(0o077)
        try:
            self.ok(self.run_it("-y", *self.LISTS))
        finally:
            os.umask(old)
        folder = self.root / "var/lib/danbyte-harden"
        self.assertEqual(folder.stat().st_mode & 0o777, 0o755)
        self.assertEqual((folder / "state.json").stat().st_mode & 0o777, 0o644)
        self.assertEqual((folder / "answers.json").stat().st_mode & 0o777, 0o600)

    def test_the_way_back_runs_before_the_first_change(self):
        self.ok(self.run_it("-y", *self.LISTS))
        calls = self.calls.read_text()
        self.assertLess(calls.index("systemctl restart danbyte-harden-revert.timer"),
                        calls.index("ufw allow"))
        self.assertLess(calls.index("ufw allow"), calls.index("ufw --force enable"))

    def test_a_second_run_changes_nothing(self):
        self.ok(self.run_it("-y", *self.LISTS))
        before = self.tree()
        self.calls.write_text("")
        out = self.ok(self.run_it("-y"))
        self.assertIn("Nothing to change", out)
        self.assertEqual(self.tree(), before)
        self.assertNotRegex(self.calls.read_text(), r"ufw (allow|--force)|apt-get|systemctl (enable|start|re)")
        # one address less is one rule less for each port
        self.ok(self.run_it("-y", "--allow", "192.168.0.0/24"))
        self.assertEqual(len(self.rules()), 3)

    def test_undo_takes_away_only_its_own(self):
        self.put("/etc/ufw/user.rules", "allow 8443/tcp\nallow from 10.9.9.9 comment 'mine'\n")
        before = self.tree()
        self.ok(self.run_it("-y", *self.LISTS))
        self.assertEqual(self.run_it("status").returncode, 0)
        self.ok(self.run_it("undo", "-y"))
        self.assertEqual(self.tree(), before)
        self.assertEqual([u for u in self.now()["active"] if "harden" in u or "fail2ban" in u], [])
        self.assertEqual(self.run_it("status").returncode, 1)
        self.assertEqual(self.run_it("undo", "-y").returncode, 2)

    def test_a_firewall_that_was_on_stays_on(self):
        self.put("/etc/ufw/ufw.conf", "ENABLED=yes\n")
        self.put("/etc/ufw/user.rules", f"allow {self.ssh_port}/tcp\nallow 443/tcp comment 'mine'\n")
        self.state["ss"].append('tcp LISTEN 0 50 *:445 *:* users:(("smbd",pid=9,fd=3))')
        self.save_state()
        before = self.tree()
        out = self.ok(self.run_it("-y", *self.LISTS))      # 445 is closed already: no question
        self.assertIn("This one opens more than your list: allow 443/tcp", out)
        self.assertIn("allow 443/tcp comment 'mine'", self.rules())
        self.ok(self.run_it("undo", "-y"))
        self.assertEqual(self.tree(), before)

    def test_a_program_that_stays_open(self):
        self.state["ss"] += ['tcp LISTEN 0 50 *:445 *:* users:(("smbd",pid=9,fd=3))',
                             'tcp LISTEN 0 50 127.0.0.1:5432 *:* users:(("postgres",pid=8,fd=3))',
                             'udp UNCONN 0 0 0.0.0.0:45555 0.0.0.0:* users:(("python3",pid=7,fd=3))']
        self.save_state()
        self.ok(self.run_it("-y", *self.LISTS, "--keep-open", "445"))
        self.assertIn("allow 445/tcp comment 'danbyte'", self.rules())

    def test_without_the_nginx_site_of_danbyte(self):
        (self.root / "etc/nginx/sites-available/danbyte.conf").unlink()
        self.ok(self.run_it("-y", *self.LISTS))
        jail = self.get("/etc/fail2ban/jail.d/zz-danbyte.conf")
        self.assertEqual(re.findall(r"^\[(\S+)\]", jail, re.M), ["sshd", "recidive"])
        self.assertFalse(self.there("/etc/nginx/conf.d/danbyte-watch.conf"))
        out = self.ok(self.run_it("status"))            # says so, and is no fault to repair
        self.assertIn("sign-ins to Danbyte are not watched", out)

    def test_lets_encrypt_opens_only_port_80(self):
        self.ok(self.run_it("-y", *self.LISTS, "--allow-acme"))
        self.assertIn("allow 80/tcp comment 'danbyte'", self.rules())
        self.assertNotIn("allow 443/tcp comment 'danbyte'", self.rules())

    def test_ssh_is_never_made_less_strict(self):
        self.state["sshd"].update(permitrootlogin="no", maxauthtries="3", x11forwarding="no")
        self.save_state()
        self.ok(self.run_it("-y", *self.LISTS))
        self.assertFalse(self.there("/etc/ssh/sshd_config.d/10-danbyte.conf"))

    def test_a_strict_return_path_check_stays_strict(self):
        self.put("/proc/sys/net/ipv4/conf/all/rp_filter", "1\n")
        self.ok(self.run_it("-y", *self.LISTS))
        self.assertEqual(self.get("/proc/sys/net/ipv4/conf/all/rp_filter").strip(), "1")
        self.assertNotIn("rp_filter", self.get("/etc/sysctl.d/98-danbyte-harden.conf"))

    def test_there_is_room_for_the_connections_of_a_sweep(self):
        path, module = f"/proc/sys/{harden.CONNECTIONS}", "/etc/modules-load.d/danbyte-harden.conf"
        self.ok(self.run_it("-y", *self.LISTS))
        self.assertEqual(self.get(path).strip(), "262144")
        self.assertIn("nf_conntrack", self.get(module))
        self.assertIn("nf_conntrack_max = 262144", self.get("/etc/sysctl.d/98-danbyte-harden.conf"))
        self.assertIn("Nothing to change", self.ok(self.run_it("-y", *self.LISTS)))
        self.ok(self.run_it("undo", "-y"))
        self.assertEqual(self.get(path).strip(), "7680")
        self.assertFalse(self.there(module))
        # A server that has more keeps it.
        self.put(path, "1048576\n")
        self.ok(self.run_it("-y", *self.LISTS))
        self.assertEqual(self.get(path).strip(), "1048576")
        self.assertFalse(self.there(module))

    def test_a_server_hardened_before_gets_the_room_too(self):
        path = self.root / "proc/sys" / harden.CONNECTIONS
        path.unlink()
        self.ok(self.run_it("-y", *self.LISTS))
        path.write_text("7680\n")
        self.ok(self.run_it("sync"))
        self.assertEqual(path.read_text().strip(), "262144")
        self.assertIn("Kernel            ok", self.ok(self.run_it("status")))
        self.assertIn("Nothing to change", self.ok(self.run_it("-y", *self.LISTS)))

    def test_behind_a_proxy(self):
        self.ok(self.run_it("-y", *self.LISTS, "--proxy", "10.0.0.9"))
        self.assertIn("set_real_ip_from 10.0.0.9;", self.get("/etc/nginx/conf.d/danbyte-real-ip.conf"))
        self.assertIn("allow from 10.0.0.9 to any port 443 proto tcp comment 'danbyte'", self.rules())
        jail = self.get("/etc/fail2ban/jail.d/zz-danbyte.conf")
        self.assertIn("ignoreip = 127.0.0.0/8 ::1 10.0.0.9 10.0.0.5", jail)
        login = jail[jail.index("[danbyte-login]"):jail.index("[danbyte-probe]")]
        self.assertIn("action = danbyte-nginx[name=danbyte-login]", login)
        self.assertNotIn("nftables", login)

    def test_a_proxy_nginx_knows_already(self):
        own = "set_real_ip_from 10.0.0.9;\nreal_ip_header X-Forwarded-For;\n"
        self.put("/etc/nginx/conf.d/danbyte-real-ip.conf", own)
        self.ok(self.run_it("-y", *self.LISTS))         # it is the default answer
        self.assertEqual(self.get("/etc/nginx/conf.d/danbyte-real-ip.conf"), own)
        self.assertIn("danbyte-nginx[name=danbyte-login]", self.get("/etc/fail2ban/jail.d/zz-danbyte.conf"))
        self.ok(self.run_it("undo", "-y"))
        self.assertEqual(self.get("/etc/nginx/conf.d/danbyte-real-ip.conf"), own)
        # another proxy than nginx trusts: the sign-in jails would ban that proxy
        self.ok(self.run_it("-y", *self.LISTS, "--proxy", "10.0.0.10"))
        self.assertNotIn("danbyte-login", self.get("/etc/fail2ban/jail.d/zz-danbyte.conf"))
        self.assertEqual(self.run_it("status").returncode, 1)

    def test_the_lists_can_change(self):
        self.ok(self.run_it("-y", *self.LISTS))
        self.assertIn("10.1.0.0/16", self.ok(self.run_it("allow", "10.1.0.0/16")))
        self.assertIn("allow from 10.1.0.0/16 to any port 443 proto tcp comment 'danbyte'", self.rules())
        self.ok(self.run_it("remove", "10.1.0.0/16"))
        self.assertNotIn("10.1.0.0", self.get("/etc/ufw/user.rules"))
        # not the address of this session, and not the last one
        self.ok(self.run_it("allow", "--ssh", "10.7.0.1"))
        done = self.run_it("remove", "--ssh", "10.0.0.5")
        self.assertEqual(done.returncode, 2)
        self.assertIn("could not sign in again", done.stderr)
        self.assertIn("10.0.0.5", self.get("/etc/ufw/user.rules"))


class WayBackTests(Server):
    ANSWERS = ["192.168.0/24", "", "", "", "", "y"]

    def test_the_questions_and_keep(self):
        code, out = self.talk(answers=self.ANSWERS)
        self.assertEqual(code, 0, out)
        self.assertIn("Use 192.168.0.0/24? [Y/n]", out)
        self.assertIn("You are signed in from 10.0.0.5. That address is always added.", out)
        self.assertIn(f"allow from 10.0.0.5 to any port {self.ssh_port} proto tcp comment 'danbyte'",
                      self.rules())
        self.assertIn("danbyte-harden-revert.timer", self.now()["enabled"])     # also after a restart
        self.assertIn("NOT KEPT YET", self.run_it("status").stdout)
        for command in (("allow", "10.1.1.1"), ("update",), ("-y",)):
            self.assertIn("Run first: sudo danbyte-harden keep", self.run_it(*command).stderr)
        # the same session proves nothing
        code, out = self.talk("keep", answers=[""])
        self.assertEqual(code, 1, out)
        self.ok(self.run_it("keep", SSH_CONNECTION=f"10.0.0.5 50001 10.0.0.1 {self.ssh_port}"))
        self.assertNotIn("danbyte-harden-revert.timer", self.now()["enabled"])
        self.assertFalse(self.there("/var/lib/danbyte-harden/before"))
        self.ok(self.run_it("revert"))                                          # nothing to put back
        self.assertTrue(self.there("/etc/danbyte/harden.json"))

    def test_nobody_keeps_it(self):
        self.put("/etc/ufw/user.rules", "allow 8443/tcp\n")
        before = self.tree()
        self.assertEqual(self.talk(answers=self.ANSWERS)[0], 0)
        self.assertNotEqual(self.tree(), before)
        self.ok(self.run_it("revert"))
        self.assertEqual(self.tree(), before)
        self.assertEqual([u for u in self.now()["enabled"] if "harden" in u or "fail2ban" in u], [])
        self.assertIn("nobody ran danbyte-harden keep", self.run_it("status").stdout)
        # the answers are the defaults of the next try
        code, out = self.talk("--dry-run", answers=["", "", "", ""])
        self.assertIn("Addresses [192.168.0.0/24]:", out)

    def test_a_change_goes_back_to_the_last_kept_answers(self):
        self.ok(self.run_it("-y", *self.LISTS))
        before = self.tree()
        self.assertEqual(self.talk(answers=["10.8.0.0/16", "", "", "", "y"])[0], 0)
        self.assertIn("10.8.0.0/16", self.get("/etc/danbyte/harden.json"))
        self.ok(self.run_it("revert"))
        self.assertEqual(self.tree(), before)
        self.assertEqual(self.run_it("status").returncode, 0)

    def test_a_step_that_fails(self):
        before = self.tree()
        self.state["fails"] = ["systemctl restart fail2ban.service"]
        self.save_state()
        done = self.run_it("-y", *self.LISTS)
        self.assertEqual(done.returncode, 1)
        self.assertIn("made to fail", done.stdout)
        self.assertIn("The server is as it was.", done.stdout)
        self.assertEqual(self.tree(), before)

    def test_killed_in_the_middle(self):
        before = self.tree()
        self.state["hang"] = True
        self.save_state()
        child = subprocess.Popen([sys.executable, "-I", str(SCRIPT), "-y", *self.LISTS], env=self.env,
                                 stdout=subprocess.DEVNULL, start_new_session=True)
        until = time.time() + 30
        while not (self.tmp / "hanging").exists() and time.time() < until:
            time.sleep(0.05)
        os.killpg(child.pid, signal.SIGKILL)
        child.wait()
        self.assertTrue(self.rules())
        # the timer is there, on its own, for this start and the next
        self.assertIn("danbyte-harden-revert.timer", self.now()["active"])
        self.assertIn("danbyte-harden-revert.timer", self.now()["enabled"])
        unit = self.get("/etc/systemd/system/danbyte-harden-revert.service")
        self.assertIn("ExecStart=/usr/local/libexec/danbyte/danbyte-harden revert", unit)
        self.assertIn("Restart=on-failure", unit)
        self.assertIn("OnActiveSec=5min", self.get("/etc/systemd/system/danbyte-harden-revert.timer"))
        self.ok(self.run_it("revert"))
        self.assertEqual(self.tree(), before)

    def test_a_way_back_that_fails_is_tried_again(self):
        self.assertEqual(self.talk(answers=self.ANSWERS)[0], 0)
        self.state = {**self.now(), "fails": ["systemctl reload ssh.service"]}
        self.save_state()
        self.assertEqual(self.run_it("revert").returncode, 1)
        self.assertIn("danbyte-harden-revert.timer", self.now()["enabled"])
        self.state = {**self.now(), "fails": []}
        self.save_state()
        self.ok(self.run_it("revert"))
        self.assertFalse(self.there("/etc/danbyte/harden.json"))


class AppDirectoryTests(Server):
    """The account danbyte can write there: only a checked list comes from it."""

    def setUp(self):
        super().setUp()
        self.ok(self.run_it("-y", *self.LISTS, "--app", "/opt/danbyte/danbyte"))
        self.list = self.app / "deploy/harden/ports.json"

    def test_update_shows_and_opens_a_new_port(self):
        self.assertIn("Nothing new", self.ok(self.run_it("update", "-y")))
        data = json.loads(self.list.read_text())
        data["ports"].append({"port": 6514, "protocol": "tcp", "name": "Syslog", "who": "allow",
                              "since": "0.24.0"})
        self.list.write_text(json.dumps(data))
        out = self.ok(self.run_it("update", "-y"))
        self.assertIn("Open    6514/tcp  Syslog  for 192.168.0.0/24, fd00:1::/64", out)
        self.assertIn("allow from 192.168.0.0/24 to any port 6514 proto tcp comment 'danbyte'", self.rules())
        self.assertEqual(self.run_it("status").returncode, 0)

    def test_update_takes_nothing_else(self):
        secret = self.tmp / "secret"
        secret.write_text("root-only-secret")
        rules = self.rules()
        for name, make in (
            ("link", lambda: self.list.symlink_to(secret)),
            ("pipe", lambda: os.mkfifo(self.list)),
            ("text", lambda: self.list.write_text("root-only-secret")),
            ("size", lambda: self.list.write_text(" " * 20_000 + "{}")),
        ):
            with self.subTest(name):
                self.list.unlink(missing_ok=True)
                make()
                done = self.run_it("update", "-y")
                self.assertEqual(done.returncode, 2, done.stdout)
                self.assertNotIn("root-only-secret", done.stdout + done.stderr)
                self.assertEqual(self.rules(), rules)

    def test_an_env_that_is_a_link_is_not_read(self):
        env = self.app / ".env"
        env.unlink()
        env.symlink_to("/etc/passwd")
        self.run_it("check")
        state = json.loads(self.get("/var/lib/danbyte-harden/state.json"))
        self.assertNotIn("env", [c["id"] for c in state["checks"]])

    def test_what_was_turned_off_by_hand_is_seen_and_left_off_by_an_upgrade(self):
        self.put("/etc/ufw/ufw.conf", "ENABLED=no\n")
        self.ok(self.run_it("sync"))
        self.assertEqual(self.get("/etc/ufw/ufw.conf"), "ENABLED=no\n")
        done = self.run_it("status")
        self.assertEqual(done.returncode, 1)
        self.assertRegex(done.stdout, r"Firewall +DIFFERS +the firewall is off")


class InstallerOptionTests(SimpleTestCase):
    def test_the_lists_need_harden(self):
        done = subprocess.run(["bash", str(REPO / "scripts/install.sh"), "--allow", "10.0.0.0/8"],
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 2)
        self.assertIn("--allow only works together with --harden", done.stderr)
