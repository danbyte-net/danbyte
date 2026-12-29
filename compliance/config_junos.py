"""Junos configurations as ``set`` lines (#464).

``show configuration`` has braces, people paste ``set`` lines. Both become one form here:

    system { services { ssh; } }      →   set system services ssh
    members [ a b ];                  →   … members a   and   … members b

What is ``inactive:`` or under a ``deactivate`` line isn't in force and is left out, like a
comment. Groups are not merged into the rest: :func:`from_groups` says what they would add.

Braces that don't close, or a string without its end, are :class:`Broken`: the text isn't
whole, so nothing may be said of it. A small text can stand for a very long list of
``set`` lines, so there is a limit on those too.
"""
from __future__ import annotations

import re
from collections.abc import Iterable

#: Characters all ``set`` lines of a text may have together.
MAX_OUT = 32 * 1024 * 1024
#: Braces in braces. Junos has some fifteen.
MAX_DEPTH = 100

VERBS = ("set", "deactivate", "activate", "protect", "delete")
_TOKEN = re.compile(
    r'\s+|/\*.*?\*/|\#[^\n]*|"(?:[^"\\]|\\.)*+"|[{};\[\]]|[^\s{};"\[\]]+', re.DOTALL)
_WORD = re.compile(r'"(?:[^"\\]|\\.)*+"|[\[\]]|[^\s"\[\]]+')
_QUOTED = re.compile(r"[\s{};\[\]\"#]")


class Broken(Exception):
    """The text stops in the middle."""


class TooMuch(Exception):
    """It stands for too many lines."""


def _bare(word: str) -> str:
    """``"x"`` and ``x`` are the same; quotes stay where they are needed."""
    if len(word) > 2 and word[0] == word[-1] == '"' and not _QUOTED.search(word[1:-1]):
        return word[1:-1]
    return word


def _lines(words: list[str]) -> list[str]:
    """``words`` as one line, or one for each word in ``[ … ]``."""
    if words.count("[") == words.count("]") == 1:
        start, end = words.index("["), words.index("]")
        if start < end:
            before, after = " ".join(words[:start]), " ".join(words[end + 1:])
            return [" ".join(filter(None, (before, word, after)))
                    for word in words[start + 1:end]] or [f"{before} {after}".strip()]
    return [" ".join(words)]


# ─── which form it is in ─────────────────────────────────────────────────────


def _meaningful(lines: Iterable[str]) -> list[str]:
    out = []
    for line in lines:
        bare = line.split("##")[0].strip()
        if bare and bare[0] not in "#!" and not bare.startswith("/*"):
            out.append(bare)
    return out


def form_of(lines: list[str]) -> str:
    """``"braces"``, ``"set"`` or ``""``: by the text itself, not by the platform."""
    bare = _meaningful(lines)
    if not bare:
        return ""
    if sum(line.split(None, 1)[0] in VERBS for line in bare) > len(bare) * 0.9:
        # FortiOS has "set" too, but under "config".
        return "set" if any(line.startswith("set ") for line in lines) else ""
    if sum(line[-1] in "{};" for line in bare) > len(bare) / 2 \
            and any(line.endswith(";") or "; }" in line for line in bare):
        return "braces"
    return ""


# ─── to set lines ────────────────────────────────────────────────────────────


class _Out:
    def __init__(self):
        self.lines: list[tuple[int, str]] = []
        self.size = 0

    def add(self, number: int, words: list[str]) -> None:
        for line in _lines(words):
            # Counted before it is kept: a long path before each of many short lines.
            self.size += len(line) + 40
            if self.size > MAX_OUT:
                raise TooMuch
            self.lines.append((number, line))


def from_braces(text: str) -> tuple[list[tuple[int, str]], set[int]]:
    """``([(number of the line it ends on, set line)], numbers of the lines the device
    marked as secret)``."""
    out, marked = _Out(), set()
    path: list[list[str]] = [["set"]]
    kids: list[bool] = [False]
    opened: list[int] = [1]
    words: list[str] = []
    off = 0          # how many levels of an inactive statement we are in
    at, number = 0, 1

    def flat() -> list[str]:
        if words[:1] == ["["]:
            raise Broken   # "[edit system]": where it belongs is lost
        return [w for part in path for w in part] + words

    while at < len(text):
        m = _TOKEN.match(text, at)
        if m is None:
            raise Broken   # a quote without its end
        token, at = m.group(), m.end()
        first = token[0]
        if first.isspace():
            number += token.count("\n")
        elif first == "#":
            if "SECRET-DATA" in token:
                marked.add(number)
        elif token.startswith("/*"):
            if len(token) < 4 or not token.endswith("*/"):
                raise Broken
            number += token.count("\n")
        elif first == "{":
            if not words or words[0] == "[" or len(path) > MAX_DEPTH:
                raise Broken
            if off or words[0] == "inactive:":
                off += 1
            kids[-1] = True
            path.append(_flags(words))
            kids.append(False)
            opened.append(number)
            words = []
        elif first == "}":
            if len(path) == 1 or words:
                raise Broken
            if not kids[-1] and not off:
                # Nothing in it, but it is there. Its line is where it starts.
                out.add(opened[-1], flat())
            path.pop()
            kids.pop()
            opened.pop()
            off = max(off - 1, 0)
        elif first == ";":
            if words and words[0] != "inactive:" and not off:
                words = _flags(words)
                out.add(number, flat())
            kids[-1] = True
            words = []
        else:
            words.append(_bare(token))
            number += token.count("\n")
    if len(path) > 1 or words:
        raise Broken
    return out.lines, marked


def _flags(words: list[str]) -> list[str]:
    """Without the marks before a statement that aren't part of it."""
    return words[1:] if words[0] in ("inactive:", "protect:") else words


def from_set(lines: Iterable[str], *, whole: bool = True) -> tuple[
        list[tuple[int, str]], set[int]]:
    """The same for lines that start with ``set``. ``whole``: a configuration, where a
    ``deactivate`` line takes away what is under it; not the lines of a rule."""
    out, marked = _Out(), set()
    off: set[tuple[str, ...]] = set()
    rows: list[tuple[int, list[str]]] = []
    for number, line in enumerate(lines, 1):
        if "## SECRET-DATA" in line:
            marked.add(number)
            line = line.split("## SECRET-DATA")[0]
        bare = line.strip()
        if not bare or bare[0] in "#!":
            continue
        words = [_bare(w) for w in _WORD.findall(bare)]
        if bare.count('"') % 2:
            words = bare.split()   # as it is
        if whole and words[0] == "deactivate":
            if len(words) > MAX_DEPTH:
                raise TooMuch
            off.add(tuple(words[1:]))
        rows.append((number, words))
    sizes = sorted({len(p) for p in off})
    for number, words in rows:
        if words[0] == "set" and any(
                tuple(words[1:size + 1]) in off for size in sizes if size < len(words)):
            continue
        out.add(number, words)
    return out.lines, marked


# ─── groups ──────────────────────────────────────────────────────────────────


def from_groups(lines: list[str]) -> tuple[dict[int, str], set[str]]:
    """``({line: what it says where its group is applied}, first words of the parts
    where a group has <*>)``. Only groups that are applied somewhere."""
    applied: set[str] = set()
    inside: dict[str, set[str]] = {}   # group → groups it applies itself
    for line in lines:
        head, found, name = line.partition(" apply-groups ")
        if found:
            name = name.split(" ")[0]
            if head.startswith("set groups "):
                inside.setdefault(head.split(" ")[2], set()).add(name)
            else:
                applied.add(name)
    todo = list(applied)
    while todo:
        more = inside.get(todo.pop(), set()) - applied
        applied |= more
        todo += more
    says: dict[int, str] = {}
    wild: set[str] = set()
    for i, line in enumerate(lines):
        words = line.split(" ", 3)
        if len(words) == 4 and words[:2] == ["set", "groups"] and words[2] in applied:
            if "<" in words[3]:
                wild.add(words[3].split(" ")[0])
            else:
                says[i] = f"set {words[3]}"
    return says, wild
