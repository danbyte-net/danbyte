"""What is hidden in the text of a configuration (#464). All secrets are made up."""
from __future__ import annotations

import time

from django.test import SimpleTestCase

from core.config_secrets import MASK, key_lines, mask_line, mask_text, secret_lines

S = "Zq8-example"
HASH5 = "$1$mERr$hx5rVt7rPNoS4wqbXKX7m0"
HASH9 = "$9$2MJBozw/9R3UsU$2lFhcKvpghcyw8deP25GOfyZaagyUOGBymkryvOdfYw"
JUNOS9 = "$9$LbHX-wg4Z.PQFn9pB1Ic"
TYPE7 = "0822455D0A16"
HEX = "9c1185a5c5e9fc54612808977ee8f548b2258d31"

#: ``(line, what is shown)``. The secret of each is one of those above.
HIDDEN = [
    # Arista's TerminAttr (#666)
    (f"   exec /usr/bin/TerminAttr -cvaddr=192.0.2.1:9910 -cvauth=key,{S} -cvvrf=MGMT",
     f"   exec /usr/bin/TerminAttr -cvaddr=192.0.2.1:9910 -cvauth=key,{MASK}"),
    (f"exec /usr/bin/TerminAttr -ingestauth=key,{S}",
     f"exec /usr/bin/TerminAttr -ingestauth=key,{MASK}"),
    (f"exec /usr/bin/TerminAttr -cvauth=token-secure,{S}",
     f"exec /usr/bin/TerminAttr -cvauth=token-secure,{MASK}"),
    # Cisco IOS, NX-OS, EOS
    (f"enable secret 5 {HASH5}", f"enable secret 5 {MASK}"),
    (f"enable secret 9 {HASH9}", f"enable secret 9 {MASK}"),
    (f"enable secret {S}", f"enable secret {MASK}"),
    (f"enable password level 15 7 {TYPE7}", f"enable password level 15 7 {MASK}"),
    (f"username bob privilege 15 secret 5 {HASH5}", f"username bob privilege 15 secret 5 {MASK}"),
    (f"username bob password 0 {S}", f"username bob password 0 {MASK}"),
    (f"username admin password 5 {HASH5} role network-admin",
     f"username admin password 5 {MASK}"),
    (f"username admin secret sha512 {HASH9}", f"username admin secret sha512 {MASK}"),
    (f" password 7 {TYPE7}", f" password 7 {MASK}"),
    (f" password {S} and more words", f" password {MASK}"),
    (f"snmp-server community {S} RO", f"snmp-server community {MASK} RO"),
    (f"snmp-server community {S} RW 10", f"snmp-server community {MASK} RW 10"),
    (f"snmp-server community {S} view {S} RO 10", f"snmp-server community {MASK}"),
    (f"snmp-server community {S} group network-operator", f"snmp-server community {MASK}"),
    ("snmp-server community RO RO", f"snmp-server community {MASK} RO"),
    ("snmp-server community 65000:1 RO", f"snmp-server community {MASK} RO"),
    (f"snmp-server host 192.0.2.1 {S}", f"snmp-server host 192.0.2.1 {MASK}"),
    (f"snmp-server host 192.0.2.1 version 2c {S}  udp-port 162",
     f"snmp-server host 192.0.2.1 version 2c {MASK}"),
    (f"snmp-server host 192.0.2.1 vrf Mgmt-vrf informs version 2c {S}",
     f"snmp-server host 192.0.2.1 vrf Mgmt-vrf informs version 2c {MASK}"),
    (f"snmp-server host nms.example.com traps {S}",
     f"snmp-server host nms.example.com traps {MASK}"),
    (f"snmp-server host inside 192.0.2.1 community {S} version 2c",
     f"snmp-server host inside 192.0.2.1 community {MASK}"),
    (f"snmp-server user bob ops v3 auth sha {S} priv aes 128 {S}",
     f"snmp-server user bob ops v3 auth sha {MASK}"),
    (f"snmp-server user bob ops v3 encrypted auth md5 {S}",
     f"snmp-server user bob ops v3 encrypted {MASK}"),
    (f"snmp-server user bob network-admin auth {S} priv {S} localizedkey",
     f"snmp-server user bob network-admin auth {MASK}"),
    (f"set snmp trap 192.0.2.1 {S}", f"set snmp trap 192.0.2.1 {MASK}"),
    (f"tacacs-server host 192.0.2.1 key 7 {TYPE7}",
     f"tacacs-server host 192.0.2.1 key 7 {MASK}"),
    (f"tacacs-server key {S}", f"tacacs-server key {MASK}"),
    ("tacacs-server key 1234", f"tacacs-server key {MASK}"),
    (f"radius-server host 192.0.2.1 auth-port 1812 acct-port 1813 key {S}",
     f"radius-server host 192.0.2.1 auth-port 1812 acct-port 1813 key {MASK}"),
    (" key 1234", f" key {MASK}"),
    (f" key-string 7 {TYPE7}", f" key-string 7 {MASK}"),
    (f" key-string password {TYPE7}", f" key-string password {MASK}"),
    (f" neighbor 192.0.2.9 password 7 {TYPE7}", f" neighbor 192.0.2.9 password 7 {MASK}"),
    (f" ip ospf message-digest-key 1 md5 7 {TYPE7}",
     f" ip ospf message-digest-key 1 md5 7 {MASK}"),
    (f" ip ospf authentication-key {S}", f" ip ospf authentication-key {MASK}"),
    (f"ntp authentication-key 1 md5 {TYPE7} 7", f"ntp authentication-key 1 md5 {MASK}"),
    (f" standby 1 authentication {S}", f" standby 1 authentication {MASK}"),
    (f" standby 1 authentication md5 key-string {S}",
     f" standby 1 authentication md5 key-string {MASK}"),
    (f" vrrp 1 authentication text {S}", f" vrrp 1 authentication text {MASK}"),
    (f" ip nhrp authentication {S}", f" ip nhrp authentication {MASK}"),
    (f" authentication {S}", f" authentication {MASK}"),
    (f"crypto isakmp key 6 {S} address 192.0.2.1", f"crypto isakmp key 6 {MASK}"),
    (f" pre-shared-key address 0.0.0.0 0.0.0.0 key {S}",
     f" pre-shared-key address 0.0.0.0 0.0.0.0 key {MASK}"),
    (f" pre-shared-key local {S}", f" pre-shared-key local {MASK}"),
    (f" ikev1 pre-shared-key {S}", f" ikev1 pre-shared-key {MASK}"),
    (f"passwd {S} encrypted", f"passwd {MASK}"),
    (f" ppp chap password 0 {S}", f" ppp chap password 0 {MASK}"),
    (f" ppp pap sent-username bob password 0 {S}",
     f" ppp pap sent-username bob password 0 {MASK}"),
    (f"vtp password {S}", f"vtp password {MASK}"),
    (f" wpa-psk ascii 0 {S}", f" wpa-psk ascii 0 {MASK}"),
    (f" security wpa psk set-key ascii 0 {S}", f" security wpa psk set-key ascii 0 {MASK}"),
    (f"key config-key password-encrypt {S}", f"key {MASK}"),
    (f" isis password {S} level-2", f" isis password {MASK}"),
    (f" area 0 authentication ipsec spi 500 sha1 {HEX}",
     f" area 0 authentication {MASK}"),
    ("ip domain-lookup source ftp://bob:" + S + "@192.0.2.1/x",
     f"ip domain-lookup source ftp://{MASK}@192.0.2.1/x"),
    (f" path scp://bob:a/b@{S}@192.0.2.1/$h", f" path scp://{MASK}@192.0.2.1/$h"),
    (f" call-home https://example.com/?token={S}&x=1", f" call-home https://example.com/?token={MASK}"),
    (f" header Authorization Bearer {S}abcdefgh", f" header Authorization Bearer {MASK}"),
    (f" authentication remote pre-share key {S}", f" authentication remote pre-share key {MASK}"),
    (f"  server-key 7 {TYPE7}", f"  server-key 7 {MASK}"),
    (f'set ike gateway G preshare "{S}"', f"set ike gateway G preshare {MASK}"),
    ("  sim pin 4711", f"  sim pin {MASK}"),
    (f"snmp-server mib community-map {S} context x", f"snmp-server mib community-map {MASK}"),
    (f" authentication mode text {S}", f" authentication mode text {MASK}"),
    (f" vrrp vrid 1 authentication-mode simple {S}",
     f" vrrp vrid 1 authentication-mode simple {MASK}"),
    (f" authentication-mode md5 1 cipher {S}", f" authentication-mode md5 1 cipher {MASK}"),
    (f" cts manual sap pmk {S} modes", f" cts manual sap pmk {MASK}"),
    (f" priv {S}", f" priv {MASK}"),
    # Junos
    (f'encrypted-password "{HASH5}"; ## SECRET-DATA', f"encrypted-password {MASK}"),
    (f'set system root-authentication encrypted-password "{HASH5}"',
     f"set system root-authentication encrypted-password {MASK}"),
    (f'set system radius-server 192.0.2.1 secret "{JUNOS9}"',
     f"set system radius-server 192.0.2.1 secret {MASK}"),
    (f'set protocols ospf area 0 interface xe-0/0/0 authentication md5 1 key "{JUNOS9}"',
     f"set protocols ospf area 0 interface xe-0/0/0 authentication md5 1 key {MASK}"),
    (f'set security ike policy P pre-shared-key ascii-text "{JUNOS9}"',
     f"set security ike policy P pre-shared-key ascii-text {MASK}"),
    (f"set snmp community {S} authorization read-only",
     f"set snmp community {MASK} authorization read-only"),
    (f"set snmp trap-group {S} targets 192.0.2.1", f"set snmp trap-group {MASK}"),
    (f"    odd-word {S}; ## SECRET-DATA", f"    odd-word {MASK}"),
    (f"set a b odd-word {S}; ## SECRET-DATA", f"set a b odd-word {MASK}"),
    # Fortinet, Huawei, Comware, MikroTik, PAN-OS, others
    (f"        set password ENC {S}", f"        set password ENC {MASK}"),
    (f"        set psksecret ENC {S}", f"        set psksecret ENC {MASK}"),
    (f"        set auth-pwd ENC {S}", f"        set auth-pwd ENC {MASK}"),
    (f"snmp-agent community read cipher {S}", f"snmp-agent community read cipher {MASK}"),
    (f"snmp-agent target-host trap address udp-domain 192.0.2.1 params securityname {S}",
     f"snmp-agent target-host trap address udp-domain 192.0.2.1 params securityname {MASK}"),
    (f" local-user bob password irreversible-cipher {S}",
     f" local-user bob password irreversible-cipher {MASK}"),
    (f"/ip ipsec identity add peer=x secret={S} my-id=y",
     f"/ip ipsec identity add peer=x secret={MASK}"),
    (f'/interface wireless set wpa2-pre-shared-key="{S} b"',
     f"/interface wireless set wpa2-pre-shared-key={MASK}"),
    (f"  <phash>{HASH5}</phash>", f"  <phash>{MASK}"),
    (f"  <pre-shared-key>{S}</pre-shared-key>", f"  <pre-shared-key>{MASK}"),
    (f'  "password": "{S}",', f'  "password": {MASK}'),
    (f"rocommunity {S} 192.0.2.0/24", f"rocommunity {MASK}"),
    (f'create account admin bob encrypted "{S}"', f"create account admin bob encrypted {MASK}"),
    # No word that says so
    (f" description old {HASH5} here", f" description old {MASK} here"),
    (f"  key-hash x {HEX}", f"  key-hash {MASK}"),
    (f" data {HEX} 7", f" data {MASK} 7"),
    ("  30820330 30820218 A0030201 02020101 300D0609", MASK),
    ("  AAAAB3NzaC1yc2EAAAADAQABAAABAQCexample0123456789", f"  {MASK}"),
    ("x " * 300, MASK),
]

#: One secret in every line. It must be gone, whatever else is.
ANYWHERE = """\
http header Authorization Basic SECRET
header X-Auth Bearer SECRET
header X-Auth-Token SECRET
Authorization: Basic SECRET
Authorization: SECRET
 url-header "Authorization: Bearer SECRET"
alias exec go sshpass -p SECRET ssh bob@192.0.2.1
alias exec go sshpass -pSECRET ssh bob@192.0.2.1
alias exec go sshpass -p 'SECRET' ssh x
 action 1.0 cli command "username bob secret SECRET"
alias exec x "enable password SECRET"
bash curl -u bob:SECRET https://example.com/
bash snmpwalk -v2c -c SECRET 192.0.2.1
username bob algorithm-type scrypt secret SECRET
username bob sshkey SECRET
enable password SECRET encrypted
aaa-server T host 192.0.2.1 key SECRET
 key SECRET
ldap-login-password SECRET
failover key SECRET
crypto isakmp key SECRET hostname x
tunnel-group 192.0.2.1 ipsec-attributes ikev1 pre-shared-key SECRET
snmp-server host 192.0.2.1 informs version 3 priv SECRET
snmp-server host 192.0.2.1 version 2c SECRET
snmp-server host 192.0.2.1 use-vrf management version 2c SECRET
snmp-server community-name SECRET
snmp-server mib community-map SECRET context x
snmp-server v3 user bob auth sha SECRET
snmp-server host outside 192.0.2.1 poll community SECRET
snmp-server 192.0.2.1 community SECRET
ip http client password 7 SECRET
ip ftp password 7 SECRET
wlan passphrase SECRET
 passphrase ascii SECRET
 authentication mode wpa2 SECRET
neighbor 192.0.2.1 ebgp authentication password SECRET
authentication mode md5 SECRET
authentication mode text SECRET
 ospf authentication-mode md5 1 cipher SECRET
 vrrp vrid 1 authentication-mode simple SECRET
 authentication-mode simple cipher SECRET
 bfd authentication keyed-sha1 1 SECRET
 ip rip authentication text SECRET
 ip pim neighbor authentication SECRET
 l2tp tunnel password 7 SECRET
 set snmp-community SECRET
 cts manual sap pmk SECRET modes
 dot1x credentials x password SECRET
mka policy x key SECRET
macsec cak SECRET
 key-octet-string 7 SECRET cryptographic-algorithm AES_128_CMAC
crypto pki trustpoint x password SECRET
 otp SECRET
 enrollment url http://u:SECRET@192.0.2.1
 set auth-password-l1 ENC SECRET
 set wifi-passphrase SECRET
 radius-server secret SECRET
 community SECRET view all
 community "SECRET" hash2 access-permissions r
/snmp community add name=SECRET
/user add name=bob password=SECRET
wireless wpa2 key SECRET
sntp authentication-key 1 md5 SECRET
ntp authentication-key-id 1 cipher SECRET
 eigrp authentication SECRET
 security-association esp auth sha1 SECRET
 ip ospf 1 message-digest-key 1 md5 SECRET
 area 1 virtual-link 192.0.2.1 authentication-key SECRET
 area 1 virtual-link 192.0.2.1 message-digest-key 1 md5 0 SECRET
snmp-agent usm-user v3 bob grp authentication-mode sha SECRET privacy-mode aes128 SECRET
snmp-agent usm-user version v3 bob authentication-mode sha cipher SECRET
 ap-group x wep SECRET
 radius-common-pw SECRET
 passwort SECRET
 aaa authentication x password SECRET
 hsrp 1 authentication SECRET
 authentication SECRET
 preempt authentication text SECRET
 priv SECRET
 auth SECRET
"""

#: Lines that stay as they are, and may be written in a rule.
SHOWN = [
    "service password-encryption", "no ip http server", "ntp server 192.0.2.1 prefer",
    "ntp server 192.0.2.1 key 1", "ntp trusted-key 1 - 5", "ntp authenticate",
    "interface GigabitEthernet1/0/24", "interface HundredGigabitEthernet1/0/24",
    " switchport mode access", " switchport access vlan 10", " spanning-tree portfast",
    " transport input ssh", " login local", " login authentication VTY-IN",
    "aaa authentication login default group tacacs+ local", "aaa new-model",
    "security passwords min-length 10", "no password strength-check", "username bob nopassword",
    "crypto key generate rsa modulus 2048", "ip ssh version 2", "key chain OSPF-KEYS",
    "ip ssh server algorithm hostkey rsa-sha2-512 rsa-sha2-256",
    "ip ssh server algorithm encryption aes256-gcm aes256-ctr",
    "ip ssh server algorithm mac hmac-sha2-256-etm@openssh.com",
    "ssh key rsa 2048", " hash sha256", " encryption aes 256", " authentication pre-share",
    " authentication port-control auto", " dot1x pae authenticator",
    " ip ospf authentication message-digest", " ip ospf authentication key-chain OSPF-KEYS",
    " ip authentication mode eigrp 1 md5", " standby 1 authentication md5 key-chain HSRP",
    " neighbor 192.0.2.9 send-community both", " set community 65000:100 additive",
    " match community 10", "ip community-list standard CUST permit 65000:100",
    "snmp-server group OPS v3 priv read ALL", "snmp-server group OPS v3 priv",
    " authentication mode md5", "aaa authorization exec default local",
    "ip http authentication local", "license boot level network-basic", " level basic rate 1", " authentication-mode aaa", "snmp-server location Hall 2",
    "snmp-server enable traps snmp authentication linkdown linkup",
    "set policy-options community CUST members 65000:100",
    "set system services ssh root-login deny", "set system login password minimum-length 12",
    "logging host 192.0.2.5", "ip route 0.0.0.0 0.0.0.0 192.0.2.254",
    "ipv6 address 2001:db8:1:2:3:4:5:6/64", " mac-address 0011.2233.4455",
    "boot system flash:cat9k_iosxe.17.09.04a.SPA.bin", "hostname sw-monkey",
    "set uuid 6f1e4b9c-1111-2222-3333-444455556666", "",
]


class MaskTests(SimpleTestCase):
    def test_a_secret_is_hidden_wherever_it_stands(self):
        for line, shown in HIDDEN:
            with self.subTest(line=line[:120]):
                self.assertEqual(mask_line(line), shown)
                for secret in (S, HASH5, HASH9, JUNOS9, TYPE7, HEX):
                    self.assertNotIn(secret, mask_line(line))

    def test_one_secret_in_every_line(self):
        lines = [line.replace("SECRET", S) for line in ANYWHERE.splitlines()]
        lines += [line for line, _shown in HIDDEN if S in line]
        self.assertGreater(len(lines), 100)
        for line in lines:
            with self.subTest(line=line):
                self.assertIn(S, line)
                self.assertNotIn(S, mask_line(line))
                self.assertEqual(secret_lines(line), [1])
        # And in a whole text, whichever line comes before.
        self.assertNotIn(S, mask_text("\n".join(lines)))

    def test_ordinary_lines_stay(self):
        for line in SHOWN:
            with self.subTest(line=line):
                self.assertEqual(mask_line(line), line)
                self.assertEqual(secret_lines(line), [])

    def test_twice_is_as_once(self):
        for line, shown in HIDDEN:
            with self.subTest(line=line[:120]):
                self.assertNotIn(S, mask_line(shown))

    def test_a_secret_that_is_an_ordinary_word(self):
        for secret in ("RO", "7", "md5", "key", "encrypted", "traps", "address", "chain"):
            for line in ("enable secret {}", "username bob password 0 {}"):
                with self.subTest(line=line.format(secret)):
                    self.assertTrue(mask_line(line.format(secret)).endswith(MASK))

    def test_the_lines_above_count(self):
        self.assertEqual(mask_line(" key 1", ["key chain OSPF"]), " key 1")
        self.assertEqual(mask_line(" key 1", ["tacacs server T1"]), f" key {MASK}")
        fortinet = ["config system snmp community", "    edit 1"]
        self.assertEqual(mask_line(f'        set name "{S}"', fortinet), f"        set name {MASK}")
        self.assertEqual(mask_line('        set name "x"', ["config system global"]),
                         '        set name "x"')
        self.assertEqual(mask_line("    community 65000:1 {", ["snmp {"]), f"    community {MASK}")

    def test_a_line_the_device_marked(self):
        self.assertEqual(mask_line(f"set a b odd {S}", marked=True), f"set a b odd {MASK}")
        self.assertEqual(mask_line(f"odd {S} {S}", marked=True), f"odd {MASK}")
        self.assertEqual(mask_line(S, marked=True), MASK)


class TextTests(SimpleTestCase):
    def test_a_routeros_community(self):
        """Its lines aren't indented (#666)."""
        text = ("/snmp community\n"
                f"set [ find default=yes ] addresses=192.0.2.0/24 name={S}\n"
                f"add name=\"{S} x\" \\\n    name={S}\n"
                "/interface bridge\nadd name=bridge1\n"
                f"/snmp community add name={S}\n/system identity\nset name=core")
        out = mask_text(text)
        self.assertNotIn(S, out)
        self.assertIn("name=bridge1", out)
        self.assertIn("set name=core", out)
        self.assertIn(f"addresses=192.0.2.0/24 name={MASK}", out)
        self.assertEqual(mask_line(f"add name={S}", ["/snmp community"]), f"add name={MASK}")
        self.assertEqual(secret_lines(f"/snmp community\nset name={S}"), [2])
        self.assertEqual(secret_lines("/snmp community\nset name=*"), [])

    def test_a_key_over_several_lines(self):
        text = "\r\n".join([
            "hostname r1",
            "crypto pki certificate chain T",
            " certificate 01",
            "  30820330 30820218",
            "  1A2B",
            "  quit",
            "config vpn certificate local",
            '    set private-key "-----BEGIN PRIVATE KEY-----',
            "short",
            '-----END PRIVATE KEY-----"',
            "    set status enable",
            '    set passwd "first',
            f'{S}"',
            "ntp server 192.0.2.1",
        ])
        shown = mask_text(text).split("\n")
        self.assertEqual(shown[3:5], [MASK, MASK])
        self.assertEqual(shown[7], f"    set private-key {MASK}")
        self.assertEqual(shown[8:10], [MASK, MASK])
        self.assertEqual(shown[10], "    set status enable")
        self.assertEqual(shown[11:13], [f"    set passwd {MASK}", MASK])
        self.assertEqual(shown[13], "ntp server 192.0.2.1")
        self.assertEqual(key_lines(text), {4, 5, 9, 10, 13})

    def test_the_lines_above_are_followed(self):
        text = "key chain K\n key 1\n  key-string abc\ntacacs server T\n key 1"
        self.assertEqual(
            mask_text(text),
            f"key chain K\n key 1\n  key-string {MASK}\ntacacs server T\n key {MASK}")

    def test_two_megabytes_take_a_bounded_time(self):
        texts = {
            "ordinary": "interface GigabitEthernet1/0/1\n description x\n password 7 0822455D\n",
            "quotes": 'x "a \\"b\n', "algorithms": "md5 sha " * 90 + '"\n',
            "keys": "key=" * 900 + "\n", "slashes": "://a:" * 700 + "\n",
            "one line": "a", "spaces": " " * 3000 + "\n", "hex": "ab " * 190 + "\n",
            "deep": "".join(" " * i + "x\n" for i in range(1900)),
        }
        for name, part in texts.items():
            with self.subTest(name):
                text = (part * (2_000_000 // len(part) + 1))[:2_000_000]
                started = time.monotonic()
                mask_text(text)
                self.assertLess(time.monotonic() - started, 30)


class SecretLinesTests(SimpleTestCase):
    def test_a_secret_in_a_rule_is_found(self):
        for line, _shown in HIDDEN:
            with self.subTest(line=line[:120]):
                if S in line or HASH5 in line or HASH9 in line or TYPE7 in line:
                    self.assertEqual(secret_lines("hostname x\n" + line), [2])

    def test_a_star_in_its_place_is_fine(self):
        for line in (
            "enable secret *", "enable secret 9 *", "username * privilege 15 secret 9 *",
            "username admin password 5 * role network-admin",
            "snmp-server community * RO", "snmp-server community * group network-operator",
            "snmp-server host 192.0.2.1 version 2c * udp-port 162",
            "snmp-server user bob ops v3 auth sha * priv aes 128 *",
            "tacacs-server host 192.0.2.1 key 7 *", "crypto isakmp key * address 192.0.2.1",
            "ip ospf message-digest-key 1 md5 7 *", 'set password ENC *',
            'set system root-authentication encrypted-password "*"',
            "set security authentication-key-chains key-chain K key 1 secret *",
            "encrypted-password *; ## SECRET-DATA", "ftp://bob:*@192.0.2.1/x",
        ):
            with self.subTest(line=line):
                self.assertEqual(secret_lines(line), [])

    def test_part_of_a_secret_is_refused(self):
        for line in ("snmp-server community a* RO", "enable secret *a", "enable secret 5 $1$*",
                     "snmp-server user bob ops v3 auth sha * priv aes 128 abc",
                     f"enable secret {MASK}"):
            with self.subTest(line=line):
                self.assertEqual(secret_lines(line), [1])

    def test_the_passwords_everybody_knows(self):
        for word in ("public", "private", "cisco", "Public"):
            self.assertEqual(secret_lines(f"snmp-server community {word} RO"), [])
            self.assertIn(MASK, mask_line(f"snmp-server community {word} RO"))

    def test_patterns(self):
        for line in (
            r"^snmp-server community \S+ RO$", r"snmp-server\s+community\s+(public|private)( .*)?",
            r"username \S+ (secret|password) [589] .+", r"username \w+ secret (5|8|9) \S+",
            r"enable secret 9 [^ ]+", r"snmp-server community (?!public)\S+",
            r"ntp server 192\.0\.2\.\d+", r"enable secret \d+ .*",
        ):
            with self.subTest(line=line):
                self.assertEqual(secret_lines(line, regex=True), [])
        for line in (r"^enable secret hunter2$", r"snmp-server community (public|abc)",
                     r"enable secret (5|8) abc", r"enable\s+secret\s+abc.*",
                     r"snmp-server community [a]bc"):
            with self.subTest(line=line):
                self.assertEqual(secret_lines(line, regex=True), [1])

    def test_lines_over_it_count(self):
        self.assertEqual(secret_lines("key 1", parents=["key chain K"]), [])
        self.assertEqual(secret_lines("key 1"), [1])
