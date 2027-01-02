"""Hide secrets in the text of a device's configuration (#464).

No configuration line is stored or shown before it went through here:

    mask_text(text)                 # a whole configuration
    mask_line(line, parents=[…])    # one line, with the lines it is under
    secret_lines(text)              # numbers of the lines that hold a secret

A line is hidden from the first word that may be a secret to its end. This is a
safety part: where it can't tell, it hides. Hiding too much costs a reader a
word, showing too much costs a password. What is known to be harmless is listed
here (``service password-encryption``, ``key chain NAME``), not what is
dangerous.

:func:`secret_lines` asks the same of lines a person writes in a rule, where a
secret must not be. There ``*`` in place of the secret is fine.

What nothing here can see: a short secret without a word before it that says so,
such as one somebody wrote in a description.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from functools import lru_cache

from .redaction import REDACTED, redact_secrets

MASK = "•••"
#: A longer line, or one of more words, is hidden whole. Nothing on a device is, but a file on one line may be.
MAX_LINE = 4000
MAX_WORDS = 200
#: Passwords everybody knows. A rule has to be able to forbid them.
WELL_KNOWN = frozenset({"public", "private", "cisco"})

# ─── words ───────────────────────────────────────────────────────────────────

#: Wherever it is in a word, what follows is a secret.
_STRONG = re.compile(
    r"passw|passphrase|passcode|secret|psk|pre-?share|credential|token|phash"
    r"|requirepass")
#: As a part of a word: ``auth-pwd``, ``md5-key``, ``snmp_community``.
_PARTS = frozenset({"key", "keys", "pass", "pwd", "community", "communities", "pin", "otp", "wep",
    "authcode", "pw", "cak", "pmk", "sak"})
#: As the whole word.
_WHOLE = frozenset({
    "md5", "sha", "sha1", "sha224", "sha256", "sha384", "sha512", "encrypted", "cipher",
    "ciphertext", "cleartext", "plaintext", "enc", "securityname", "security-name",
    "trap-group", "ssh-rsa", "ssh-dss", "ssh-dsa", "ssh-ed25519", "ssh-ecdsa",
    "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521",
})
#: Words that look like the above and have no secret after them.
_HARMLESS = frozenset({
    "password-encryption", "password-recovery", "password-authentication",
    "passwordauthentication", "nopassword", "no-password", "password-prompt",
    "key-chain", "keychain", "authentication-key-chain", "authentication-key-chains",
    "pubkey-chain", "key-exchange", "key-server", "key-size", "key-length", "key-lifetime",
    "key-type", "key-usage", "key-encipherment", "key-id", "general-keys", "usage-keys",
    "rekey", "time-rekey", "secret-data",
    "send-community", "send-community-ebgp", "community-list", "community-set",
    "community-map", "large-community", "ext-community", "extcommunity",
    "extended-community", "large-community-list", "extcommunity-list", "extcommunity-set",
})
#: Between the word and the secret: how it is written, not what it is.
_PREFIX = frozenset({
    "0", "5", "6", "7", "8", "9", "10",
    "encrypted", "unencrypted", "cipher", "ciphertext", "cleartext", "clear", "clear-text",
    "plaintext", "plain-text", "plain", "simple", "irreversible-cipher", "hash", "hashed",
    "text", "ascii", "ascii-text", "hex", "hexadecimal", "string", "enc", "set-key",
    "md5", "sha", "sha1", "sha224", "sha256", "sha384", "sha512", "sha-1", "sha-224",
    "sha-256", "sha-384", "sha-512", "hmac-md5", "hmac-sha-1", "hmac-sha-256",
    "des", "des56", "3des", "aes", "aes128", "aes192", "aes256", "aes-128", "aes-192",
    "aes-256", "128", "192", "256",
    "key", "key-string", "password", "secret", "local", "remote", "basic", "bearer", "digest",
})
#: Commands that get a password as an option.
_COMMANDS = {
    "sshpass": ("-p",), "curl": ("-u", "--user", "--proxy-user"),
    "snmpget": ("-c", "-A", "-X"), "snmpwalk": ("-c", "-A", "-X"),
    "snmpbulkwalk": ("-c", "-A", "-X"), "snmpset": ("-c", "-A", "-X"),
    "snmptrap": ("-c", "-A", "-X")}
#: These come with a value of their own: ``level 15``, ``address 192.0.2.1``.
_PAIRS = frozenset({"level", "address", "hostname"})
_COMMUNITY_PREFIX = frozenset({"read", "write", "read-only", "read-write", "name"})
#: Names of algorithms, in parts: ``hmac-sha2-256``, ``aes256-gcm@openssh.com``.
_ALGORITHM = re.compile(
    r"(?:hmac|esp|ah|ssh|rsa|dsa|dss|ecdsa|eddsa|ed25519|ecdh|dh|aes\d{0,3}|des|3des|tdes|md5"
    r"|sha|sha1|sha2|sha3|sha\d{3}|cbc|ctr|gcm|gmac|cmac|umac|chacha20|poly1305|nistp\d{3}"
    r"|curve25519|diffie|hellman)")
_ALGORITHM_REST = frozenset({
    "group", "exchange", "openssh", "com", "libssh", "org", "etm", "modulus", "psk", "v2",
    "v01", "1", "2", "5", "14", "16", "19", "20", "21", "24", "64", "96", "128", "192",
    "256", "384", "512", "1024", "2048", "3072", "4096", "cert", "sk"})
#: Rules about passwords, with numbers and nothing else after them.
_PASSWORD_RULES = frozenset({
    "min-length", "minimum-length", "max-length", "maximum-length", "strength-check",
    "minimum", "length"})
#: What may follow ``authentication`` that is no password.
_AUTHENTICATION = frozenset({
    "login", "ppp", "enable", "dot1x", "exec", "open", "order", "priority", "port-control",
    "periodic", "timer", "host-mode", "event", "violation", "control-direction", "fallback",
    "linksec", "pre-share", "rsa-sig", "rsa-encr", "ecdsa-sig", "message-digest", "null",
    "none", "mode", "key-chain", "keychain", "group", "local", "remote", "aaa", "chap", "pap",
    "ms-chap", "ms-chap-v2", "eap", "restart", "mac-move", "critical", "command", "radius",
    "tacacs+", "certificate", "methods", "required", "optional"})
#: What may follow ``auth`` or ``priv`` in the line of an SNMP group.
_SNMP_GROUP = frozenset({"read", "write", "notify", "context", "access", "match"})
_GATEWAY = frozenset({"standby", "vrrp", "glbp", "hsrp", "nhrp", "vrrp-group", "vrid"})
_HOST_WORDS = frozenset({
    "traps", "trap", "informs", "inform", "version", "1", "2c", "3", "v1", "v2c", "v3",
    "auth", "noauth", "priv", "community"})
_BGP_VALUE = re.compile(
    r"\d{1,10}(?::\d{1,10}){0,2}|no-export|no-advertise|no-peer|local-as|internet|additive"
    r"|none|graceful-shutdown|gshut|blackhole|exact-match|\+")

#: No words of their own.
_BRACES = frozenset("{};[]")
_MARKS = frozenset("{};[]:=,")
_PART = re.compile(r"[-_@.+:,]")
_EDGE = "\"'`<>{}[](),;:=|"
_SPLIT = re.compile(r"[^a-z0-9+]+")
_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*+"|\'(?:[^\'\\]|\\.)*+\'|\S+')

# ─── shapes that are secret wherever they stand ──────────────────────────────

_HASH = re.compile(
    r"\$(?:\d{1,2}|2[abxy]|y|gy|7y|md5|nt|apr1|scrypt|argon2[a-z]*|pbkdf2[a-z0-9-]*"
    r"|sha\d{0,3})\$\S|\{(?:s?sha\d{0,3}|s?md5|crypt|pbkdf2[a-z0-9-]*)\}\S", re.IGNORECASE)
_HEX = re.compile(r"[0-9a-fA-F]{16,}")
_HEX_PAIRS = re.compile(r"(?:[0-9a-fA-F]{2}:){11}")
_LONG = re.compile(r"[A-Za-z0-9+/]{24,}")
_INTERFACE = re.compile(r"[A-Za-z]+\d+(?:/\d+)*")
_HEX_GROUP = re.compile(r"[0-9a-fA-F]{2,8}")

# ─── what a line is under ────────────────────────────────────────────────────

_SNMP, _SNMP_COMMUNITY, _KEYCHAIN, _POLICY, _HSRP = 1, 2, 4, 8, 16


def _flags(line: str) -> int:
    """What the lines under ``line`` have to know."""
    low = line[:MAX_LINE].lower()
    out = 0
    if "snmp" in low:
        out |= _SNMP
        if "community" in low:
            out |= _SNMP_COMMUNITY
    words = low.replace("{", " ").split()
    if "keychain" in words or "key-chain" in words or words[:2] == ["key", "chain"]:
        out |= _KEYCHAIN
    if any(w in _POLICIES for w in words):
        out |= _POLICY
    if any(w in _GATEWAY for w in words):
        out |= _HSRP
    return out


_POLICIES = frozenset({
    "route-map", "route-policy", "policy-options", "policy-statement", "bgp",
    "community-list", "community-set"})


def _section(line: str) -> int:
    """What the lines after RouterOS's ``/snmp community`` have to know. They
    aren't indented, and the next line with a ``/`` ends it."""
    return _SNMP | _SNMP_COMMUNITY if _ROUTEROS_COMMUNITY.match(line) else 0


_ROUTEROS_COMMUNITY = re.compile(r"/snmp[ /]+community\b", re.IGNORECASE)


def _norm(word: str) -> str:
    return word.strip(_EDGE).lower()


def _names_secret(word: str) -> bool:
    """Whether what comes after ``word`` may be a secret."""
    low = _norm(word)
    if not low or low in _HARMLESS:
        return False
    if low in _WHOLE or _STRONG.search(low):
        return True
    return any(part in _PARTS or part.endswith(("key", "community"))
               for part in _SPLIT.split(low))


def _words(line: str, names: bool = False) -> list[tuple[int, int]]:
    """Where each word of ``line`` is. ``password=x`` and ``<key>x`` are two, and so
    is ``-auth=key,x``. ``names``: ``name=x`` too."""
    out = []
    for m in _TOKEN.finditer(line):
        start, end = m.span()
        inside = line[start + 1:end - 1]
        if line[start] in "\"'" and " " in inside and _Line(inside).first() is not None:
            # A command in quotes, such as "enable secret x".
            out += [(start + 1 + a, start + 1 + b) for a, b in _words(inside)]
            continue
        if line[start] not in "\"'" or ":" in line[start:end] or "=" in line[start:end]:
            at = start
            for i in range(start, end):
                if line[i] in "=:>" or line[i] == "," and line[at - 1:at] == "=":
                    if i + 1 < end and (_names_secret(line[at:i]) or names
                                        and line[at:i + 1].lower() == "name="):
                        out.append((start, i + 1))
                        start = i + 1
                    at = i + 1
        out.append((start, end))
    return out


@lru_cache(maxsize=4096)
def _is_algorithm(word: str) -> bool:
    return any(map(_ALGORITHM.fullmatch, _PART.split(word)))


@lru_cache(maxsize=4096)
def _with_algorithm(word: str) -> bool:
    return all(not p or p in _ALGORITHM_REST or _ALGORITHM.fullmatch(p)
               for p in _PART.split(word))


def _only_algorithms(words: list[str]) -> bool:
    """``aes 256``, ``hmac-sha2-256 hmac-sha2-512``: names, and numbers that go with them."""
    return all(map(_with_algorithm, words)) and any(map(_is_algorithm, words))


def _is_address(word: str) -> bool:
    return word.count(".") == 3 and word.replace(".", "").replace("/", "").isdecimal() \
        or word.count(":") > 1


# ─── one line ────────────────────────────────────────────────────────────────


class _Line:
    """One line on its way through. ``fine`` says whether a value may be there, for a
    line a person wrote; None hides every value."""

    def __init__(self, line: str, under: int = 0, fine=None, prefix=None):
        self.line = line
        self.under = under
        self.fine = fine
        self.prefix = prefix
        self.spans = _words(line, bool(under & _SNMP_COMMUNITY))
        self.low = [_norm(line[a:b]) for a, b in self.spans]
        last = len(self.low) - 1
        keep = [i for i in range(last + 1)
                if self.low[i] or self.raw(i) not in (_BRACES if i == last else _MARKS)]
        self.spans = [self.spans[i] for i in keep]
        self.low = [self.low[i] for i in keep]

    def is_prefix(self, i: int) -> bool:
        return self.prefix(self.raw(i)) if self.prefix else self.low[i] in _PREFIX

    def raw(self, i: int) -> str:
        return self.line[slice(*self.spans[i])]

    def first(self) -> tuple[int, int] | None:
        """``(word, value)``: the word that gives the first secret away, and where the
        secret starts. None without one."""
        i, n = 0, len(self.low)
        while i < n:
            value = self._value(i)
            if value is None or value >= n:
                i += 1
            elif self.fine and self.fine(self.raw(value)):
                i = value + 1   # "*" stands there; what follows is judged by itself
            else:
                return i, value
        return None

    def _value(self, i: int) -> int | None:
        """Where the secret is that word ``i`` tells of, or None."""
        low, rest = self.low, self.low[i + 1:]
        word = low[i]
        if not rest:
            return None
        if self.under & _SNMP_COMMUNITY and i == 0 and low[:2] == ["set", "name"]:
            return 2 if len(low) > 2 else None
        if self.under & _SNMP_COMMUNITY and self.raw(i).lower() == "name=":
            return i + 1   # RouterOS: what a community is called is the community
        if word == "host" and i and low[i - 1] in ("snmp-server", "snmp"):
            return self._host(i + 1)
        if word == "trap" and _is_address(rest[0]) and len(rest) > 1 and self._snmp(i):
            return i + 2
        if word in _COMMANDS:
            return self._option(i, _COMMANDS[word])
        if word == "bearer" or word in ("basic", "authorization") and self._header(i):
            return self._after(i + 1)
        if "header" in low[:i] and word.startswith(("x-auth", "auth")):
            return self._after(i + 1)
        if word == "authentication":
            return self._authentication(i)
        if word in ("authentication-mode", "privacy-mode", "auth-mode"):
            return self._mode(i, i + 1)
        if word in ("auth", "priv"):
            user = "user" in low[:i] and self._snmp(i)
            if not user and rest[0] in _SNMP_GROUP:
                return None
            return None if _only_algorithms(rest) else self._after(i + 1)
        if word == "community-map" and self._snmp(i):
            return i + 1
        if not _names_secret(self.raw(i)) or self._harmless(i, word, rest):
            return None
        return self._after(i + 1, "community" in word)

    def _header(self, i: int) -> bool:
        """Whether word ``i`` is in a header of a web request."""
        return self.raw(i).endswith(":") or any(
            "header" in w or "auth" in w for w in self.low[:i])

    def _option(self, i: int, options: tuple[str, ...]) -> int | None:
        """What a command gets a password with: ``sshpass -p X`` or ``-pX``."""
        for j in range(i + 1, len(self.low)):
            raw = self.raw(j).strip("\"'")
            if raw in options:
                return j + 1 if j + 1 < len(self.low) else None
            if raw.startswith(options):
                return j
        return None

    def _snmp(self, i: int) -> bool:
        return bool(self.under & _SNMP) or any("snmp" in w for w in self.low[:i])

    def _after(self, i: int, community: bool = False) -> int:
        """The first word from ``i`` that isn't about how the secret is written. The last
        word is always the secret, whatever it says."""
        low, last = self.low, len(self.low) - 1
        while i < last:
            word = low[i]
            if word in _PAIRS and i + 2 <= last:
                i += 2
                while word == "address" and i < last and _is_address(low[i]):
                    i += 1   # its mask
            elif self.is_prefix(i) or community and word in _COMMUNITY_PREFIX \
                    or word.isdecimal() and len(word) < 4 and low[i + 1] in _NUMBERED:
                i += 1
            else:
                break
        return i

    def _host(self, i: int) -> int | None:
        """``snmp-server host 192.0.2.1 version 2c COMMUNITY``."""
        low, n = self.low, len(self.low)
        i += 1 if i + 1 >= n or not _is_address(low[i + 1]) else 2   # an ASA names an interface
        while i < n:
            if low[i] in ("vrf", "use-vrf"):
                i += 2
            elif low[i] in _HOST_WORDS:
                i += 1
            else:
                return self._after(i)
        return None

    def _authentication(self, i: int) -> int | None:
        low, rest = self.low, self.low[i + 1:]
        if rest[0] == "mode":
            return self._mode(i, i + 2)
        if rest[0] in ("key-chain", "keychain") or "aaa" in low[:i] \
                or "traps" in low[:i] or i and low[i - 1] == "login":
            return None
        if rest[0] == "md5" and rest[1:2] in (["key-chain"], ["keychain"], []):
            return None
        gateway = self.under & _HSRP or any(w in _GATEWAY for w in low[:i])
        if rest[0] in _AUTHENTICATION and not gateway:
            return None
        return self._after(i + 1)

    def _mode(self, i: int, mode: int) -> int | None:
        """``authentication mode md5``, and what stands after the mode."""
        if mode >= len(self.low) - 1 or self.low[mode] == "eigrp":
            return None
        return self._after(mode)

    def _harmless(self, i: int, word: str, rest: list[str]) -> bool:
        """The known phrases that sound like a secret and aren't."""
        before = self.low[:i]
        if rest[0] in ("key-chain", "keychain", "fallback-key-chain") and len(rest) == 2:
            return True
        if _only_algorithms(rest) and not _STRONG.search(word) \
                and "community" not in word:
            return True
        if "passw" in word:
            return rest[0] in _PASSWORD_RULES and all(
                w in _PASSWORD_RULES or w.isdecimal() for w in rest)
        if "community" in word or word == "communities":
            if self._snmp(i):
                return False
            return bool(self.under & _POLICY) or any(w in _POLICIES for w in before) \
                or before[-1:] == ["match"] \
                or before[-1:] == ["set"] and all(map(_BGP_VALUE.fullmatch, rest)) \
                or ":" in rest[0] and all(map(_BGP_VALUE.fullmatch, rest))
        if word == "trusted-key":
            return all(w.isdecimal() or w == "-" for w in rest)
        if word == "key":
            number = rest[0].isdecimal() and len(rest[0]) < 6
            return (
                rest[0] == "chain" and len(rest) == 2
                or before[-1:] == ["crypto"] and rest[0] in ("generate", "zeroize")
                or number and "ntp" in before
                or number and bool(self.under & _KEYCHAIN) and len(rest) == 1
                or number and rest[1:2] == ["secret"] and "key-chain" in before)
        return False


#: After a number: ``message-digest-key 1 md5 …``, ``md5 1 key …``.
_NUMBERED = frozenset({
    "cipher", "md5", "sha", "sha1", "sha256", "sha384", "sha512", "hmac-md5", "hmac-sha-1",
    "hmac-sha-256", "sha2-256", "key", "cmac-aes", "aes-128-cmac", "aes-128-cmac-96"})


def _shape(word: str) -> bool:
    """Whether ``word`` looks like a hash or a key by itself."""
    if _HASH.search(word) or _HEX_PAIRS.search(word):
        return True
    for m in _HEX.finditer(word):
        run = m.group()
        if len(run) >= 20 or not run.isdecimal() and not run.isalpha():
            return True
    for m in _LONG.finditer(word):
        run = m.group()
        if any(c.isdecimal() for c in run) and any(c.isalpha() for c in run) \
                and not _INTERFACE.fullmatch(run) \
                and (len(run) >= 32 or run.lower() != run != run.upper()):
            return True
    return False


def _login(word: str) -> tuple[int, int] | None:
    """Where ``user:password`` is in ``scheme://user:password@host``."""
    at = word.rfind("@")
    if at < 0:
        return None
    start = word.find("://", 0, at)
    start = 0 if start < 0 else start + 3
    return (start, at) if ":" in word[start:at] else None


def _too_long(line: str) -> bool:
    return len(line) > MAX_LINE or line.count(" ") > MAX_WORDS and len(line.split()) > MAX_WORDS


def _is_hex_dump(line: str) -> bool:
    words = line.split()
    return len(words) > 1 and all(map(_HEX_GROUP.fullmatch, words)) \
        and sum(len(w) == 8 for w in words) >= len(words) - 1


#: What may be shown after a community: how it may be used.
_COMMUNITY_TAIL = re.compile(
    r"(?:ro|rw)(?: \d{1,4})?|authorization (?:read-only|read-write)", re.IGNORECASE)


def _mask(line: str, under: int, marked: bool) -> str:
    if _too_long(line) or _is_hex_dump(line):
        return MASK
    marked = marked or "SECRET-DATA" in line
    if marked:
        line = line.split("## SECRET-DATA")[0].rstrip()
    parts = _Line(line, under)
    found = parts.first()
    end, tail = len(line), ""
    if found is not None:
        word, value = found
        end, tail = parts.spans[value][0], MASK
        after = " ".join(parts.low[value + 1:])
        if "community" in parts.low[word] and _COMMUNITY_TAIL.fullmatch(after):
            tail += line[parts.spans[value][1]:].rstrip(" ;{")
    elif marked:
        # The device says there is one, and no word tells where.
        if parts.low[:1] == ["set"] and len(parts.spans) > 2:
            end = parts.spans[-1][0]
        else:
            end = parts.spans[0][1] if len(parts.spans) > 1 else 0
        tail = MASK if end == 0 or line[end - 1:end] == " " else f" {MASK}"
    out, at = [], 0
    for start, stop in ((m.start(), m.end()) for m in re.finditer(r"\S+", line[:end])):
        word = line[start:stop]
        if _shape(word):
            out += [line[at:start], MASK]
            at = stop
        elif login := _login(word):
            out += [line[at:start + login[0]], MASK]
            at = start + login[1]
    out.append(line[at:end])
    text = "".join(out) + tail
    # Tokens in a URL's query and in a header.
    return redact_secrets(text).replace(REDACTED, MASK) if "=" in text or "earer" in text else text


def mask_line(line: str, parents: Iterable[str] = (), *, marked: bool = False) -> str:
    """``line`` without its secret. ``parents`` are the lines it is under. ``marked``:
    the device itself said that there is one in it."""
    under = 0
    for parent in parents:
        under |= _flags(parent)
    return _mask(line, under, marked)


# ─── a whole text ────────────────────────────────────────────────────────────


def _walk(text: str) -> Iterator[tuple[int, str, int, bool]]:
    """``(number, line, what it is under, whether it is inside a key)``."""
    stack: list[tuple[int, int]] = []
    section = 0
    pem = dump = quoted = False
    for n, line in enumerate(text.split("\n"), 1):
        line = line.rstrip("\r")
        if pem or quoted:
            yield n, line, 0, True
            pem = pem and "-----END" not in line
            quoted = quoted and not _odd_quotes(line)
            continue
        bare = line.strip()
        if not bare:
            yield n, line, 0, False
            continue
        if dump:
            if all(map(_HEX_GROUP.fullmatch, bare.split()[:200])):
                yield n, line, 0, True
                continue
            dump = False
        indent = len(line) - len(line.lstrip())
        while stack and stack[-1][0] >= indent:
            stack.pop()
        if line.startswith("/"):
            section = _section(line)
        under = section | (stack[-1][1] if stack else 0)
        yield n, line, under, False
        stack.append((indent, under | _flags(line)))
        if "-----BEGIN" in line and "-----END" not in line:
            pem = True
        elif bare.startswith("certificate "):
            dump = True
        elif _odd_quotes(line) and not _too_long(line):
            # A secret in quotes that goes on in the next line.
            found = (parts := _Line(line, under)).first()
            quoted = found is not None and _odd_quotes(line[parts.spans[found[1]][0]:])


def _odd_quotes(line: str) -> bool:
    return (line.count('"') - line.count('\\"')) % 2 == 1


def mask_text(text: str) -> str:
    """A configuration without its secrets. It keeps its number of lines."""
    return "\n".join(
        MASK if inside else _mask(line, under, False)
        for _n, line, under, inside in _walk(text))


def key_lines(text: str) -> set[int]:
    """The numbers of the lines inside a key or a certificate, which don't show by
    themselves that they are."""
    return {n for n, _line, _under, inside in _walk(text) if inside}


# ─── lines a person writes ───────────────────────────────────────────────────

_SYNTAX = re.compile(
    r"\(\?(?:[:=!]|<[=!]|[aiLmsux]+\))"        # (?:  (?!  (?i)
    r"|\\[SswWdDbB]|\[\^(?:\\s| )\]"           # \S  [^ ]
    r"|\[(?:[a-zA-Z0-9]-[a-zA-Z0-9]|\\[wd])+\]"  # [A-Za-z0-9]
    r"|\{\d*(?:,\d*)?\}|[.*+?()^$]")


def _fine(word: str) -> bool:
    low = word.strip("\"';").lower()
    return low != "" and (not low.strip("*") or low.rstrip("*") in WELL_KNOWN)


def _fine_pattern(word: str) -> bool:
    return all(not (rest := _SYNTAX.sub("", part)) or rest in WELL_KNOWN
               for part in word.strip("\"';").lower().split("|"))


def _prefix_pattern(word: str) -> bool:
    if re.fullmatch(r"\[[\d-]+\]|\\d\+?|\[[\d-]+\]\+", word):
        return True
    return all(p in _PREFIX for p in re.sub(r"[()?:]", "", word).split("|"))


def _plain(line: str) -> str:
    """A pattern as the line it is for, as far as words go."""
    line = line.replace("[^ ]", r"\S").replace(r"[^\s]", r"\S")
    line = re.sub(r"\\s[+*]?|\[ \][+*]?|\\ ", " ", line.strip().removeprefix("^"))
    return re.sub(r"\\([-./:$\"])", r"\1", line.removesuffix("$"))


def secret_lines(text: str, *, regex: bool = False, parents: Iterable[str] = ()) -> list[int]:
    """The numbers of the lines in ``text`` with a secret in them. ``*`` in its place is
    fine, and so are the passwords everybody knows. ``regex``: the lines are patterns."""
    base = 0
    for parent in parents:
        base |= _flags(parent)
    out = []
    for n, line, under, inside in _walk(text):
        if inside or _too_long(line) or _is_hex_dump(line):
            out.append(n)
            continue
        fine = _fine_pattern if regex else _fine
        marked = "SECRET-DATA" in line
        line = line.split("## SECRET-DATA")[0]
        parts = _Line(_plain(line) if regex else line, base | under, fine=fine,
                      prefix=_prefix_pattern if regex else None)
        if parts.first() is not None \
                or marked and parts.spans and not fine(parts.raw(len(parts.spans) - 1)) \
                or "earer" in line and redact_secrets(line) != line \
                or any(_shape(w) or (at := _login(w)) and not fine(
                    w[slice(*at)].partition(":")[2]) for w in line.split()):
            out.append(n)
    return out
