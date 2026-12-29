"""Finding lines and blocks in a configuration (#464). All of it is made up."""
from __future__ import annotations

import time

from django.test import SimpleTestCase

from compliance.config_match import (
    BROKEN,
    EMPTY,
    FAILED,
    MAX_SIZE,
    NO_BLOCK,
    NO_BLOCK_WITH,
    NOTHING,
    PASSED,
    PATTERN,
    SHOWN,
    SLOW,
    TOO_LARGE,
    UNKNOWN,
    Asked,
    Marks,
    judge,
    lines_of,
    problems,
)
from core.config_secrets import MASK

CONFIG = """\
! Last change by bob
version 17.9
hostname sw1
!
enable secret 9 $9$2MJBozw/9R3UsU$2lFhcKvpghcyw8deP25GOfyZaagyUOGBymkryvOdfYw
no ip http server
snmp-server community Zq8-example RO
ntp server 192.0.2.1
ntp server 192.0.2.2 prefer
!
interface GigabitEthernet1/0/1
 switchport mode access
 spanning-tree portfast
!
interface GigabitEthernet1/0/2
 switchport mode access
 shutdown
!
interface GigabitEthernet1/0/3
 switchport mode trunk
!
router ospf 1
 address-family ipv4
  passive-interface default
!
line con 0
 transport input none
line vty 0 4
 login local
 transport input ssh
line vty 5 15
 transport input telnet ssh
end
"""


def found(text=CONFIG, **asked):
    return judge(text, Asked(**asked))


def lines(shown):
    return [line.line for line in shown]


class WholeTests(SimpleTestCase):
    def state(self, want, text=CONFIG, **asked):
        answer = found(text, **asked)
        self.assertEqual(answer.state, want, answer)
        return answer

    def test_a_line_that_must_be_there(self):
        self.state(PASSED, has="hostname sw1")
        answer = self.state(FAILED, has="hostname sw1\nntp server 192.0.2.9")
        self.assertEqual(lines(answer.missing), ["ntp server 192.0.2.9"])
        self.assertEqual((answer.missing_count, answer.extra_count), (1, 0))
        self.assertIsNone(answer.missing[0].number)

    def test_the_whole_line_counts(self):
        self.state(FAILED, has="ntp server 192.0.2.2")
        self.state(FAILED, has="ip http server")
        self.state(PASSED, has_not="ip http server")
        self.state(FAILED, has="Hostname sw1")

    def test_spaces_do_not_count(self):
        self.state(PASSED, has="  hostname    sw1  ")
        self.state(PASSED, "hostname \t  sw1", has="hostname sw1")

    def test_a_star(self):
        for line in ("ntp server 192.0.2.2*", "ntp * prefer", "*prefer", "ntp*2.2*",
                     "hostname sw1*", "* * *", "n*t*p server 192.0.2.1"):
            with self.subTest(line):
                self.state(PASSED, has=line)
        for line in ("ntp server 192.0.2.3*", "ntp * preferr", "hostname sw1*1", "*sw1*sw1*"):
            with self.subTest(line):
                self.state(FAILED, has=line)

    def test_a_line_that_must_not_be_there(self):
        answer = self.state(FAILED, has_not="ntp server *")
        self.assertEqual([(x.number, x.line) for x in answer.extra],
                         [(8, "ntp server 192.0.2.1"), (9, "ntp server 192.0.2.2 prefer")])

    def test_what_must_be_there_never_has_to_go(self):
        answer = self.state(FAILED, has="ntp server 192.0.2.1", has_not="ntp server *")
        self.assertEqual(lines(answer.extra), ["ntp server 192.0.2.2 prefer"])
        self.state(PASSED, has="ntp server 192.0.2.1\nntp server 192.0.2.2*",
                   has_not="ntp server *")

    def test_a_line_under_another(self):
        self.state(PASSED, has="line vty 0 4\n transport input ssh")
        answer = self.state(FAILED, has="line vty 5 15\n transport input ssh")
        self.assertEqual(lines(answer.missing), ["transport input ssh"])
        self.assertEqual(answer.missing[0].within, ("line vty 5 15",))
        self.state(FAILED, has="line con 0\n login local")
        self.state(PASSED, has="router ospf 1\n address-family ipv4\n  passive-interface default")
        self.state(FAILED, has="router ospf 1\n passive-interface default")

    def test_a_missing_parent_takes_its_lines_along(self):
        answer = self.state(FAILED, has="line vty 16 31\n login local")
        self.assertEqual(lines(answer.missing), ["line vty 16 31", "login local"])

    def test_the_first_line_may_be_indented(self):
        self.state(PASSED, has="    hostname sw1\n    version 17.9")

    def test_indentation_of_any_width(self):
        for indent in (" ", "  ", "   ", "    ", "\t"):
            for other in (" ", "    ", "\t"):
                self.state(PASSED, f"line vty 0 4\n{indent}login local\nend",
                           has=f"line vty 0 4\n{other}login local")

    def test_without_a_line_above_it_must_be_at_the_top(self):
        """One interface with portfast must not pass for all of them."""
        self.state(FAILED, has="spanning-tree portfast")

    def test_without_a_line_above_it_must_not_be_anywhere(self):
        answer = self.state(FAILED, has_not="transport input telnet*")
        self.assertEqual(answer.extra[0].within, ("line vty 5 15",))
        answer = self.state(FAILED, has_not="line vty 5 15\n transport input telnet*")
        self.assertEqual(lines(answer.extra), ["transport input telnet ssh"])
        self.state(PASSED, has_not="line vty 0 4\n transport input telnet*")

    def test_comments_and_empty_lines(self):
        self.state(PASSED, has="! as agreed\n\n# and\nhostname sw1")
        self.state(FAILED, has_not="*", has="! Last change by bob\nhostname sw1")
        self.state(PASSED, has_not="! Last change*\nx")

    def test_windows_line_ends(self):
        self.state(PASSED, CONFIG.replace("\n", "\r\n"), has="line vty 0 4\r\n login local\r\n")

    def test_numbers_are_those_of_the_text(self):
        answer = self.state(FAILED, "a\fb\x85c\nhostname x\r\nip http server",
                            has_not="ip http server")
        self.assertEqual(answer.extra[0].number, 3)

    def test_many_lines(self):
        text = "".join(f"user u{i}\n" for i in range(60))
        answer = self.state(FAILED, text, has_not="user *",
                            has="\n".join(f"group g{i}" for i in range(50)))
        self.assertEqual((answer.extra_count, answer.missing_count), (60, 50))
        self.assertEqual((len(answer.extra), len(answer.missing)), (SHOWN, SHOWN))

    def test_secrets_are_hidden(self):
        answer = self.state(FAILED, has_not="snmp-server community *\nenable secret *")
        self.assertEqual(lines(answer.extra), [
            f"enable secret 9 {MASK}", f"snmp-server community {MASK} RO"])
        # A secret in a rule, which can't be saved, isn't shown either.
        answer = self.state(FAILED, has="enable secret Other8-example\nenable secret 8 *")
        self.assertEqual(lines(answer.missing), [f"enable secret {MASK}", "enable secret 8 *"])
        answer = self.state(FAILED, "crypto pki certificate chain T\n certificate 01\n  1A2B\n",
                            has_not="1A*")
        self.assertEqual(lines(answer.extra), [MASK])


class NoParentTests(SimpleTestCase):
    """A line with others under it that the device doesn't have."""

    def absent(self, state, **asked):
        answer = found(**asked)
        self.assertEqual(answer.state, state, answer)
        return [(*line.within, line.line) for line in answer.absent]

    def test_it_is_said_whichever_way_it_goes(self):
        rule = "line vty 0 44\n transport input telnet"
        self.assertEqual(self.absent(PASSED, has_not=rule), [("line vty 0 44",)])
        self.assertEqual(self.absent(FAILED, has=rule), [("line vty 0 44",)])
        self.assertEqual(self.absent(FAILED, has=rule, has_not=rule), [("line vty 0 44",)])

    def test_only_the_outermost(self):
        self.assertEqual(self.absent(
            PASSED, has_not="router ospf 2\n address-family ipv4\n  passive-interface x"),
            [("router ospf 2",)])
        self.assertEqual(self.absent(
            PASSED, has_not="router ospf 1\n address-family ipv6\n  passive-interface x"),
            [("router ospf 1", "address-family ipv6")])

    def test_nothing_when_it_is_there(self):
        self.assertEqual(self.absent(PASSED, has_not="line vty 0 4\n transport input telnet"), [])
        self.assertEqual(self.absent(FAILED, has="ntp server 192.0.2.9"), [])


class BannerTests(SimpleTestCase):
    def test_its_text_is_no_configuration(self):
        for start, end in (("banner motd ^C", "^C"), ("banner motd ^CHello", "bye ^C"),
                           ("banner login \x03", "\x03"), ("banner motd #", "#"),
                           ("banner motd", "EOF")):
            with self.subTest(start):
                text = f"hostname x\n{start}\nno ip http server\n{end}\nip http server\n"
                self.assertEqual(found(text, has="no ip http server").state, FAILED)
                answer = found(text, has_not="ip http server")
                self.assertEqual([x.number for x in answer.extra], [5])
                self.assertEqual(found(text, has=start).state, PASSED)

    def test_on_one_line(self):
        for line in ("banner motd ^CHello^C", "banner motd # Hello #", "banner motd Welcome"):
            with self.subTest(line):
                self.assertEqual(found(f"{line}\nip http server", has_not="ip http server").state,
                                 FAILED)

    def test_of_an_asa(self):
        """Each line of it is a line of its own: nothing after it is swallowed."""
        text = "banner motd # Hello\nbanner motd # you\nip http server\nx #"
        self.assertEqual(found("ASA Version 9.18\n" + text, has_not="ip http server").state, FAILED)

    def test_one_without_an_end(self):
        answer = found("hostname x\nbanner motd ^C\nip http server", has_not="ip http server")
        self.assertEqual((answer.state, answer.why), (UNKNOWN, BROKEN))


class BlockTests(SimpleTestCase):
    ports = {"block": "interface GigabitEthernet*"}

    def test_every_block_has_to_pass(self):
        answer = found(has="switchport mode access", **self.ports)
        self.assertEqual((answer.state, answer.blocks, answer.failed_blocks), (FAILED, 3, 1))
        self.assertEqual(answer.missing[0].within, ("interface GigabitEthernet1/0/3",))

    def test_only_blocks_that_have(self):
        asked = {**self.ports, "block_if": "switchport mode access"}
        answer = found(has="spanning-tree portfast", **asked)
        self.assertEqual((answer.blocks, answer.failed_blocks, answer.missing_count), (2, 1, 1))
        self.assertEqual(answer.missing[0].within, ("interface GigabitEthernet1/0/2",))
        self.assertEqual(found(has="switchport*", **asked).state, PASSED)

    def test_what_must_not_be_in_a_block(self):
        answer = found(has_not="shutdown", **self.ports)
        self.assertEqual((answer.state, answer.blocks, answer.failed_blocks), (FAILED, 3, 1))
        self.assertEqual(answer.extra[0].within, ("interface GigabitEthernet1/0/2",))
        # Elsewhere it may be.
        self.assertEqual(found(has_not="login local", **self.ports).state, PASSED)
        self.assertEqual(found(has_not="passive-interface *", block="router ospf *").state, FAILED)

    def test_a_block_without_lines_counts(self):
        answer = found("interface A\ninterface B\n mtu 9000", block="interface *", has="mtu 9000")
        self.assertEqual((answer.blocks, answer.failed_blocks), (2, 1))

    def test_blocks_in_blocks(self):
        text = "a 1\n a 2\n  bad\na 3\n good"
        answer = found(text, block="a *", has_not="bad")
        self.assertEqual((answer.blocks, answer.failed_blocks, answer.extra_count), (3, 2, 1))

    def test_lines_under_lines_in_a_block(self):
        answer = found(block="router *", has="address-family ipv4\n passive-interface default")
        self.assertEqual(answer.state, PASSED)
        answer = found(block="router *", has="address-family ipv4\n network x")
        self.assertEqual(answer.missing[0].within, ("router ospf 1", "address-family ipv4"))

    def test_no_such_block_is_not_known(self):
        answer = found(has_not="shutdown", block="interface Gigabit")
        self.assertEqual((answer.state, answer.why), (UNKNOWN, NO_BLOCK))
        answer = found(has_not="shutdown", block_if="switchport mode acess", **self.ports)
        self.assertEqual((answer.state, answer.why), (UNKNOWN, NO_BLOCK_WITH))


class PatternTests(SimpleTestCase):
    def test_a_pattern_is_for_the_whole_line(self):
        self.assertEqual(found(has=r"ntp server 192\.0\.2\.\d", regex=True).state, PASSED)
        self.assertEqual(found(has=r"ntp server 192\.0\.2", regex=True).state, FAILED)
        self.assertEqual(found(has_not=r"ip http (secure-)?server", regex=True).state, PASSED)
        self.assertEqual(found(has_not=r"(no )?ip http .*", regex=True).state, FAILED)

    def test_the_line_above_is_none(self):
        self.assertEqual(
            found(has="line vty 0 4\n transport input (ssh|none)", regex=True).state, PASSED)

    def test_with_blocks(self):
        answer = found(has=r"switchport mode (access|trunk)", regex=True,
                       block="interface Gigabit*")
        self.assertEqual((answer.state, answer.blocks), (PASSED, 3))

    def test_a_slow_or_broken_one_is_not_known(self):
        text = "a" * 60 + "!\n" + "hostname x"
        for box in ("has", "has_not"):
            answer = found(text, **{box: r"(a|a|aa)+(a+)+x"}, regex=True)
            self.assertEqual((answer.state, answer.why), (UNKNOWN, SLOW))
            answer = found(text, **{box: "(a"}, regex=True)
            self.assertEqual((answer.state, answer.why), (UNKNOWN, PATTERN))


class NotKnownTests(SimpleTestCase):
    def test_never_passed(self):
        for text, why in (("", EMPTY), (" \n\n!\n# x\n", EMPTY), (None, EMPTY),
                          ("x" * (MAX_SIZE + 1), TOO_LARGE), ("é" * (MAX_SIZE // 2 + 1), TOO_LARGE)):
            answer = found(text, has_not="ip http server")
            self.assertEqual((answer.state, answer.why), (UNKNOWN, why))
        for box in ("", "! x\n\n"):
            answer = found(has=box, has_not=box)
            self.assertEqual((answer.state, answer.why), (UNKNOWN, NOTHING))


class TimeTests(SimpleTestCase):
    """2 MB, whatever is in it, against rules made to be slow."""

    texts = {
        "ordinary": "interface GigabitEthernet1/0/{n}\n description port {n}\n"
                    " switchport mode access\n spanning-tree portfast\n",
        "short lines": "a\n",
        "all different": "a{n}\n",
        "one line": "a",
        "repeats": "ab" * 2000 + "\n",
        "deep": None,
        "banners": "banner motd #x\n",
        "eof": "banner motd\n",
    }
    rules = {
        "lines": Asked(has="\n".join(f"a line {i}" for i in range(200))),
        "stars": Asked(has_not="\n".join("*a" * 100 + f"*b{i}" for i in range(200))),
        "stars in front": Asked(has="\n".join(f"*{i}*x" for i in range(200)),
                                has_not="\n".join(f"*{i}*y" for i in range(200))),
        "blocks": Asked(block="*", has="\n".join(f"x{i}" for i in range(200)), has_not="*"),
        "patterns": Asked(regex=True, has_not="\n".join(
            f"(a+)+(b|b)*(a|aa)+{i}" for i in range(200))),
        "quick patterns": Asked(regex=True, has="\n".join(f"zz{i}.*" for i in range(200))),
    }

    def test_every_answer_comes_in_time(self):
        for name, part in self.texts.items():
            if part is None:
                text = "".join(" " * i + "x\n" for i in range(2000))
            elif "{n}" in part:
                text = "".join(part.replace("{n}", str(i)) for i in range(MAX_SIZE // len(part)))
            else:
                text = part * (MAX_SIZE // len(part) + 1)
            text = text[:MAX_SIZE]
            for rule, asked in self.rules.items():
                with self.subTest(text=name, rule=rule):
                    started = time.monotonic()
                    answer = judge(text, asked, limit=0.5)
                    self.assertLess(time.monotonic() - started, 10, answer.why)


class RuleTests(SimpleTestCase):
    def refused(self, box, **asked):
        said = problems(Asked(**asked))
        self.assertIn(box, said)
        return " ".join(said[box])

    def test_a_good_one(self):
        for asked in (
            {"has": "line vty 0 4\n transport input ssh"},
            {"has_not": "snmp-server community public*\nsnmp-server community private*"},
            {"has": "enable secret 9 *", "has_not": "enable password *"},
            {"block": "interface Gigabit*", "block_if": "switchport mode access",
             "has": "spanning-tree portfast"},
            {"has": r"ntp server 192\.0\.2\.\d+", "regex": True},
            {"has": "line vty 0 4\n transport input (ssh|none)", "regex": True},
            {"has": "banner motd *"}, {"block": "key chain *", "has": "key 1"},
        ):
            with self.subTest(asked):
                self.assertEqual(problems(Asked(**asked)), {})

    def test_nothing_asked(self):
        self.refused("has", has="! only this\n", has_not=" ")

    def test_limits(self):
        self.refused("has", has="x\n" * 201)
        self.assertIn("Line 2", self.refused("has_not", has_not="x\n" + "y" * 256))
        self.refused("block", has="x", block="y" * 256)
        self.refused("block", has="x", block="a\nb")

    def test_only_blocks_without_blocks(self):
        self.refused("block_if", has="x", block_if="y")

    def test_a_star_in_a_line_with_others_under_it(self):
        self.assertIn("Each block", self.refused("has", has="interface *\n mtu 9000"))
        self.assertIn("Each block", self.refused(
            "has_not", has_not="line vty .*\n login", regex=True))

    def test_a_secret_is_refused_and_not_repeated(self):
        for box in ("has", "has_not", "block", "block_if"):
            for regex in (False, True):
                asked = {"has": "x", "block": "y", "regex": regex,
                         box: "enable secret Zq8-example"}
                said = self.refused(box, **asked)
                self.assertNotIn("Zq8", said)

    def test_a_bad_pattern(self):
        self.refused("has", has="(a", regex=True)
        self.refused("has", has="(a|a|aa)+(a+)+x", regex=True)
        self.assertIn("Line 1", self.refused("has", has="((a{999}){999}){999}", regex=True))

    def test_the_text_of_a_banner(self):
        self.refused("has", has="banner motd ^C\nKeep out\n^C")

    def test_checking_many_patterns_ends(self):
        started = time.monotonic()
        problems(Asked(has="\n".join(f"(a?){{20}}a{{20}}{i}" for i in range(200)), regex=True))
        self.assertLess(time.monotonic() - started, 10)

    def test_a_line_twice_counts_once(self):
        self.assertEqual(len(lines_of("a\n b\na\n b\n c")), 3)


class MarkTests(SimpleTestCase):
    """The numbers of the lines a rule fails at."""

    TEXT = ("hostname sw1\n"
            "interface Gi1\n switchport mode access\n spanning-tree portfast\n!\n"
            "interface Gi2\n switchport mode access\n!\n"
            "ip http server\n"
            "line vty 0 4\n transport input telnet\n")

    def marks(self, text=TEXT, **asked):
        return judge(text, Asked(**asked)).marks

    def test_lines_that_are_not_allowed(self):
        m = self.marks(has_not="ip http server\nline vty 0 4\n transport input telnet")
        self.assertEqual((m.extra, m.under, m.top), ([9, 11], {}, []))

    def test_a_block(self):
        m = self.marks(has="spanning-tree portfast\nno cdp enable", block="interface *")
        self.assertEqual([(s.within, s.line) for s in m.texts],
                         [((), "no cdp enable"), ((), "spanning-tree portfast")])
        self.assertEqual(m.under, {2: [0], 6: [1, 0]})

    def test_under_a_line_that_is_there(self):
        m = self.marks(has="line vty 0 4\n transport input ssh")
        self.assertEqual((m.under, m.top), ({10: [0]}, []))
        self.assertEqual((m.texts[0].within, m.texts[0].line), ((), "transport input ssh"))

    def test_at_the_top(self):
        m = self.marks(has="ntp server 192.0.2.1\nline con 0\n logging synchronous")
        self.assertEqual((m.under, m.top), ({}, [0, 1, 2]))
        self.assertEqual(m.texts[2].within, ("line con 0",))

    def test_nothing_unless_it_fails(self):
        self.assertEqual(self.marks(has="hostname sw1"), Marks())

    def test_line_ends(self):
        for end in ("\r\n", "\r", "\r\r\n"):
            text = self.TEXT.replace("\n", end)
            n = 9 if end != "\r\r\n" else 17
            self.assertEqual(self.marks(text, has_not="ip http server").extra, [n])

    def test_junos(self):
        braces = ("system {\n    services {\n        ssh;\n        telnet;\n    }\n"
                  "    name-server [ 192.0.2.1\n        192.0.2.2 ];\n}\n"
                  "protocols {\n    lldp {\n        interface all {\n        }\n    }\n}\n")
        for text in (braces, braces.replace("\n", "\r")):
            m = self.marks(text, has="set system host-name x", has_not=(
                "set system services telnet\nset protocols lldp interface all\n"
                "set system name-server *"))
            self.assertEqual((m.extra, m.under, m.top), ([4, 7, 11], {}, [0]))
        m = self.marks("set system services ssh\n\nset system services telnet\n",
                       has_not="set system services telnet")
        self.assertEqual(m.extra, [3])

    def test_a_key_is_hidden_with_every_line_end(self):
        key = "-----BEGIN CERTIFICATE-----\nZq8example\n-----END CERTIFICATE-----\n"
        for end in ("\n", "\r"):
            a = found(key.replace("\n", end), has_not="Zq8*")
            self.assertNotIn("Zq8", str(a.extra))
            self.assertEqual(a.marks.extra, [2])

    def test_a_missing_secret_is_hidden(self):
        m = self.marks(has="enable secret 9 Zq8example")
        self.assertNotIn("Zq8", str(m))

    def test_many(self):
        text = "".join(f"interface Gi{n}\n shutdown\n" for n in range(25_000))
        start = time.monotonic()
        m = self.marks(text, has="no cdp enable", has_not="shutdown", block="interface *")
        self.assertLess(time.monotonic() - start, 5)
        self.assertEqual((len(m.extra), len(m.under), m.more), (1000, 1000, True))
        self.assertEqual((m.extra[:2], list(m.under)[:2]), ([2, 4], [1, 3]))
