"""Junos configurations, with braces and as ``set`` lines (#464). All of it is made up."""
from __future__ import annotations

import time

from django.test import SimpleTestCase

from compliance.config_junos import Broken, TooMuch, form_of, from_braces, from_set
from compliance.config_match import (
    BROKEN,
    FAILED,
    GROUPS,
    JUNOS_BLOCKS,
    MAX_SIZE,
    OTHER_FORM,
    PASSED,
    TOO_LARGE,
    UNKNOWN,
    Asked,
    judge,
    problems,
)
from core.config_secrets import MASK

BRACES = """\
## Last commit: 2026-12-01 10:00:00 UTC by bob
version 22.4R3.25;
system {
    host-name r1;
    root-authentication {
        encrypted-password "$6$mERr$hx5rVt7rPNoS4wqbXKX7m0"; ## SECRET-DATA
    }
    services {
        ssh {
            root-login deny;
        }
        inactive: telnet;
        netconf {
            ssh;
        }
    }
    ntp {
        server 192.0.2.1;
        server 192.0.2.2 prefer;
    }
    login {
        message "Keep; out {";
    }
}
/* the
   uplinks */
interfaces {
    ge-0/0/0 {
        description "to core";
        unit 0 {
            family inet {
                address 192.0.2.9/31;
            }
        }
    }
    inactive: ge-0/0/1 {
        disable;
    }
}
snmp {
    community Zq8-example {
        authorization read-only;
    }
}
policy-options {
    community CUST members [ 65000:1 65000:2 ];
}
"""
SET = """\
set version 22.4R3.25
set system host-name r1
set system root-authentication encrypted-password "$6$mERr$hx5rVt7rPNoS4wqbXKX7m0"
set system services ssh root-login deny
set system services telnet
set system services netconf ssh
set system ntp server 192.0.2.1
set system ntp server 192.0.2.2 prefer
set system login message "Keep; out {"
set interfaces ge-0/0/0 description "to core"
set interfaces ge-0/0/0 unit 0 family inet address 192.0.2.9/31
set interfaces ge-0/0/1 disable
set snmp community Zq8-example authorization read-only
set policy-options community CUST members 65000:1
set policy-options community CUST members 65000:2
deactivate system services telnet
deactivate interfaces ge-0/0/1
"""


class FormTests(SimpleTestCase):
    def test_seen_from_the_text(self):
        for text, form in (
            (BRACES, "braces"), (SET, "set"), ("system { host-name x; }", "braces"),
            ("hostname x\ninterface A\n set ip next-hop 192.0.2.1", ""),
            ("config system global\n    set hostname x\n    set timezone 28\nend", ""),
            ("ltm pool P {\n    members {\n        a {\n        }\n    }\n}", ""), ("", ""),
        ):
            with self.subTest(text[:40]):
                self.assertEqual(form_of(text.split("\n")), form)

    def test_both_become_the_same(self):
        braces = {line for _n, line in from_braces(BRACES)[0]}
        lines = {line for _n, line in from_set(SET.split("\n"))[0]
                 if not line.startswith("deactivate")}
        self.assertEqual(braces, lines)
        self.assertNotIn("set system services telnet", braces)

    def test_numbers_and_marks(self):
        found, marked = from_braces(BRACES)
        self.assertEqual(marked, {6})
        self.assertIn((4, "set system host-name r1"), found)
        self.assertIn((29, 'set interfaces ge-0/0/0 description "to core"'), found)

    def test_an_empty_statement_is_there(self):
        self.assertEqual(from_braces("protocols { lldp { interface all { } } }")[0],
                         [(1, "set protocols lldp interface all")])

    def test_one_that_is_not_whole(self):
        for text in ("system {", "system { host-name x }", "}", 'a "b;', "a { b; } }", "{ a; }",
                     "[edit system]\nservices { ssh; }"):
            with self.subTest(text), self.assertRaises(Broken):
                from_braces(text)


class JudgeTests(SimpleTestCase):
    def both(self, want, why="", **asked):
        answers = []
        for text in (BRACES, SET):
            answer = judge(text, Asked(**asked))
            self.assertEqual((answer.state, answer.why), (want, why), answer)
            answers.append(answer)
        self.assertEqual([x.line for x in answers[0].extra], [x.line for x in answers[1].extra])
        return answers[0]

    def test_either_form_finds_either(self):
        for has in ("set system host-name r1", "system { host-name r1; }",
                    "set system ntp server 192.0.2.1\nset system ntp server 192.0.2.2 prefer",
                    "system {\n    ntp {\n        server 192.0.2.1;\n    }\n}",
                    'set system host-name "r1"', "set system ntp server *",
                    "set policy-options community CUST members [ 65000:2 65000:1 ]"):
            with self.subTest(has):
                self.both(PASSED, has=has)
        answer = self.both(FAILED, has="system { host-name r1; ntp { server 192.0.2.7; } }")
        self.assertEqual([x.line for x in answer.missing], ["set system ntp server 192.0.2.7"])

    def test_more_may_follow(self):
        self.both(PASSED, has="set system services ssh")
        self.both(FAILED, has_not="set system services ssh")
        self.both(FAILED, has_not="set system services netconf")
        self.both(FAILED, has_not="set system ntp * 192.0.2.2")
        self.both(FAILED, has="set system services ss")

    def test_what_is_inactive_is_not_there(self):
        self.both(PASSED, has_not="set system services telnet\nset interfaces * disable")
        self.both(FAILED, has="set system services telnet")

    def test_what_must_be_there_never_has_to_go(self):
        answer = self.both(FAILED, has="set system ntp server 192.0.2.1",
                           has_not="set system ntp server *")
        self.assertEqual([x.line for x in answer.extra],
                         ["set system ntp server 192.0.2.2 prefer"])

    def test_patterns(self):
        self.both(PASSED, has=r"set system ntp server 192\.0\.2\.\d( prefer)?", regex=True)
        self.both(FAILED, has_not=r".* root-login .*", regex=True)
        self.both(UNKNOWN, OTHER_FORM, has_not="telnet", regex=True)

    def test_secrets_are_hidden(self):
        answer = self.both(FAILED, has_not="set snmp community *\nset system root-authentication *")
        self.assertEqual([x.line for x in answer.extra], [
            f"set system root-authentication encrypted-password {MASK}",
            f"set snmp community {MASK} authorization read-only"])
        answer = judge("a { odd Zq8-example; ## SECRET-DATA\n b; }", Asked(has_not="set a odd *"))
        self.assertEqual(answer.extra[0].line, f"set a odd {MASK}")

    def test_a_rule_for_something_else_is_not_known(self):
        self.both(UNKNOWN, OTHER_FORM, has_not="ip http server")
        self.both(UNKNOWN, OTHER_FORM, has_not="system {")
        for has_not in ("set system services telnet", "system { services { telnet; } }"):
            answer = judge("hostname x\nip http server", Asked(has_not=has_not))
            self.assertEqual((answer.state, answer.why), (UNKNOWN, OTHER_FORM))

    def test_set_lines_that_are_not_junos(self):
        fortinet = "config system global\n    set admin-telnet enable\nend\n"
        self.assertEqual(judge(fortinet, Asked(has_not="set admin-telnet enable")).state, FAILED)
        self.assertEqual(judge(fortinet, Asked(
            has="config system global\n    set admin-telnet enable")).state, PASSED)

    def test_each_block_waits(self):
        self.both(UNKNOWN, JUNOS_BLOCKS, block="set interfaces *", has="set x")

    def test_one_that_is_not_whole(self):
        answer = judge(BRACES[:-3], Asked(has="set system host-name r1"))
        self.assertEqual((answer.state, answer.why), (UNKNOWN, BROKEN))


class GroupTests(SimpleTestCase):
    text = """\
groups {{
    COMMON {{
        system {{ services {{ telnet; }} }}
        interfaces {{ <ge-*> {{ disable; }} }}
    }}
    OTHER {{ system {{ services {{ ftp; }} }} }}
}}
{apply}
system {{ host-name x; }}
interfaces {{ ge-0/0/0 {{ mtu 9000; }} }}
"""

    def state(self, apply="apply-groups COMMON;", **asked):
        answer = judge(self.text.format(apply=apply), Asked(**asked))
        return answer.state, answer.why

    def test_what_a_group_adds_is_not_overlooked(self):
        self.assertEqual(self.state(has_not="set system services telnet"), (FAILED, ""))
        self.assertEqual(self.state(has_not="set system services ftp"), (PASSED, ""))
        self.assertEqual(self.state("", has_not="set system services telnet"), (PASSED, ""))
        self.assertEqual(self.state("system { apply-groups [ OTHER COMMON ]; }",
                                    has_not="set system services ftp"), (FAILED, ""))

    def test_a_group_with_a_wildcard_is_not_known(self):
        self.assertEqual(self.state(has_not="set interfaces ge-0/0/0 disable"), (UNKNOWN, GROUPS))
        self.assertEqual(self.state(has_not="set snmp"), (PASSED, ""))
        self.assertEqual(self.state(has_not="set interfaces ge-0/0/0 mtu 9000"), (FAILED, ""))

    def test_what_must_be_there_has_to_be_there_itself(self):
        self.assertEqual(self.state(has="set system services telnet"), (FAILED, ""))
        self.assertEqual(self.state(has="set system services telnet",
                                    has_not="set system services *"), (FAILED, ""))
        self.assertEqual(self.state(has="set system host-name x\nset groups COMMON *",
                                    has_not="set system services ftp"), (PASSED, ""))


class HostileTests(SimpleTestCase):
    def test_every_answer_comes_in_time(self):
        texts = {
            "deep": "a{" * (MAX_SIZE // 2),
            "deep and closed": "a{b;" * 90 + "}" * 90,
            "long path": "x" * (MAX_SIZE // 2) + "{" + "a;" * (MAX_SIZE // 4 - 10) + "}",
            "quotes": 'a "\\"' * (MAX_SIZE // 5) + ";\n",
            "comments": "/* " * (MAX_SIZE // 3 - 10) + "\na;\n",
            "list": "a [ " + "b " * (MAX_SIZE // 2 - 10) + "];",
            "short": "a;" * (MAX_SIZE // 2),
            "deactivate": "".join(f"set a{i} b\ndeactivate {'a ' * (i % 90)}\nset c\n"
                                  for i in range(20_000))[:MAX_SIZE],
            "ordinary": "interfaces {\n" + "".join(
                f"    ge-0/0/{i} {{\n        description \"port {i}\";\n        unit 0 {{\n"
                f"            family inet {{\n                address 192.0.2.1/31;\n"
                "            }\n        }\n    }\n" for i in range(13_000)) + "}\n",
        }
        for name, text in texts.items():
            for asked in (Asked(has_not="\n".join(f"set *a*{i}" for i in range(200))),
                          Asked(has="\n".join(f"set {'*a' * 100}{i}" for i in range(200)))):
                with self.subTest(name):
                    started = time.monotonic()
                    answer = judge(text, asked)
                    self.assertLess(time.monotonic() - started, 20, (answer.state, answer.why))
                    if name in ("deep", "long path", "quotes", "comments"):
                        self.assertEqual(answer.state, UNKNOWN)

    def test_a_small_text_for_too_many_lines(self):
        with self.assertRaises(TooMuch):
            from_braces("x" * 100_000 + "{" + "a;" * 1000 + "}")
        answer = judge("x" * 100_000 + "{\n" + "a;\n" * 1000 + "}", Asked(has_not="set b"))
        self.assertEqual((answer.state, answer.why), (UNKNOWN, TOO_LARGE))


class RuleTests(SimpleTestCase):
    def test_braces_that_do_not_match(self):
        self.assertIn("has", problems(Asked(has="system {\n  services {\n    ssh;\n")))
        self.assertIn("has", problems(Asked(has="system { inactive: a; }")))
        self.assertEqual(problems(Asked(has="system {\n  services {\n    ssh;\n  }\n}")), {})
        self.assertEqual(problems(Asked(has="set system services ssh")), {})

    def test_a_secret(self):
        said = problems(Asked(has='system { root-authentication { encrypted-password "abc"; } }'))
        self.assertEqual(len(said["has"]), 1)
        self.assertEqual(problems(Asked(
            has="system {\n  root-authentication {\n    encrypted-password *;\n  }\n}")), {})
