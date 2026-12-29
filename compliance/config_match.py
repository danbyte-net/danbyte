"""Which lines a configuration misses, and which must go (#464).

Text in, answer out: nothing here reads the database.

    answer = judge(text, Asked(has="ntp server 192.0.2.1", has_not="ntp server *"))
    answer.state, answer.why, answer.missing, answer.extra

* A line fits when the whole line is the same. Spaces don't count. ``*`` is any text.
* An indented line is looked for right under the line it is indented under.
* A line that isn't indented must be there at the top level (of the block, with
  :attr:`Asked.block`). As a line that must *not* be there it is looked for at every
  level, so a line that is only found deeper is never missed.
* What fits a line that must be there is never one that must go.
* Junos is read as ``set`` lines, whichever form it and the rule are in
  (:mod:`compliance.config_junos`). There a line also fits when the configuration says
  more after it: ``set system services ssh`` is there when ssh has options.
* Comments, empty lines and the text of a banner are no configuration.

``PASSED`` is only said of a text that was read to its end. Everything else is
``UNKNOWN`` with a reason: no text, too much of it, a block nobody has, a pattern that
takes too long. Judging one text ends after :data:`LIMIT` seconds, whatever is asked:
``*`` is matched without going back, and patterns through ``danbyte_checks.patterns``.

The lines in an answer have their secrets hidden (``core.config_secrets``). There is no
way to get them otherwise.
"""
from __future__ import annotations

import time
from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass, field, replace

from core.config_secrets import MASK, key_lines, mask_line, secret_lines
from danbyte_checks import patterns

from . import config_junos
from .config_commands import changes, command_of

PASSED, FAILED, UNKNOWN = "passed", "failed", "unknown"

#: Why nobody knows.
EMPTY = "empty"
TOO_LARGE = "too_large"
BROKEN = "broken"            # it stops in the middle
NO_BLOCK = "no_block"        # no block starts with that
NO_BLOCK_WITH = "no_block_with"   # none of them has that line
SLOW = "slow"
PATTERN = "pattern"          # not a pattern any more
NOTHING = "nothing"          # the rule asks nothing
OTHER_FORM = "other_form"    # one is Junos and the other isn't
JUNOS_BLOCKS = "junos_blocks"     # blocks can't be looked at there yet
GROUPS = "groups"            # a Junos group with <*> may say it

#: Bytes of a configuration.
MAX_SIZE = 2 * 1024 * 1024
#: Lines in one box of a rule, and characters in a line.
MAX_LINES = 200
MAX_LINE = 255
#: Lines an answer has; its counts are whole.
SHOWN = 20
#: Lines of a configuration one rule marks at most.
MARKED = 1000
#: Seconds for one text and one rule, and what patterns may take of it.
LIMIT = 5.0
PATTERN_LIMIT = 1.0


@dataclass(frozen=True)
class Asked:
    """What a rule asks, as it is written."""

    has: str = ""
    has_not: str = ""
    block: str = ""
    block_if: str = ""
    regex: bool = False


@dataclass(frozen=True)
class Shown:
    """A line of an answer, without secrets."""

    line: str
    #: The lines it is under, the outermost first.
    within: tuple[str, ...] = ()
    #: Its number in the configuration; None for one that isn't there.
    number: int | None = None
    #: A missing line: what stands in its place, the same command with another value.
    #: ``number`` is of that one then.
    now: str = ""


@dataclass
class Marks:
    """Where in the configuration a rule fails, by line number."""

    #: Lines that must not be there.
    extra: list[int] = field(default_factory=list)
    #: ``{line: which of texts are missing under it}``.
    under: dict[int, list[int]] = field(default_factory=dict)
    #: ``{line: which of texts it must be}``: the same command with another value.
    other: dict[int, list[int]] = field(default_factory=dict)
    #: Which of texts are missing and have no line they belong under.
    top: list[int] = field(default_factory=list)
    #: Missing lines as the rule has them, without secrets. ``within`` starts below the
    #: line that is marked.
    texts: list[Shown] = field(default_factory=list)
    #: More than :data:`MARKED` were found.
    more: bool = False


@dataclass
class Answer:
    state: str
    why: str = ""
    missing: list[Shown] = field(default_factory=list)
    extra: list[Shown] = field(default_factory=list)
    missing_count: int = 0
    extra_count: int = 0
    #: Lines the rule has others under and that are nowhere it looks. A line that must not
    #: be there can't be found under one, so it passes: a typing mistake has to show.
    absent: list[Shown] = field(default_factory=list)
    #: Lines that must be there and are, as the device has them. Only without blocks.
    present: list[Shown] = field(default_factory=list)
    present_count: int = 0
    #: Blocks that were looked at, and how many of them fail. Both 0 without blocks.
    blocks: int = 0
    failed_blocks: int = 0
    marks: Marks = field(default_factory=Marks)


class Unread(Exception):
    """Nothing can be said of the text."""

    def __init__(self, why: str):
        super().__init__(why)
        self.why = why


class _Clock:
    def __init__(self, seconds: float):
        self.end = time.monotonic() + seconds

    def check(self) -> None:
        if time.monotonic() > self.end:
            raise Unread(SLOW)

    def over(self, items, every: int = 512):
        """``items``, as long as there is time."""
        for n, item in enumerate(items):
            if n % every == 0:
                self.check()
            yield item


# ─── the configuration ───────────────────────────────────────────────────────

#: The parent of a line that is under none.
TOP = -1


class Config:
    """The lines of a configuration: their text with single spaces, the line each is
    under, and its number in the text."""

    def __init__(self, text: str):
        self.source = text
        self.texts: list[str] = []
        self.parents: list[int] = []
        self.numbers: list[int] = []
        #: Numbers of the lines the device itself marked as secret.
        self.marked: set[int] = set()
        self.junos = False
        #: What applied groups say, and which line says it; the parts where one has <*>.
        self.groups: Config | None = None
        self.wild: set[str] = set()
        self._sorted: list[str] | None = None

    def add(self, text: str, parent: int, number: int) -> int:
        self.texts.append(text)
        self.parents.append(parent)
        self.numbers.append(number)
        return len(self.texts) - 1

    def index(self) -> None:
        self.where: dict[str, list[int]] = defaultdict(list)
        for i, text in enumerate(self.texts):
            self.where[text].append(i)

    @property
    def sorted(self) -> list[str]:
        if self._sorted is None:
            self._sorted = sorted(self.where)
        return self._sorted

    def under(self, i: int) -> list[int]:
        """The lines line ``i`` is under, the outermost first."""
        out = []
        while (i := self.parents[i]) != TOP:
            out.append(i)
        return out[::-1]


def read(text: str) -> Config:
    """``text`` in lines, or :class:`Unread`."""
    text = text or ""
    if len(text) > MAX_SIZE or len(text.encode("utf-8", "surrogatepass")) > MAX_SIZE:
        raise Unread(TOO_LARGE)
    # Not splitlines(): that also ends a line at a form feed, and the numbers shift.
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    text = "\n".join(lines)   # every part counts lines the same way
    config = Config(text)
    if form := config_junos.form_of(lines):
        _junos(config, text if form == "braces" else lines, form)
    else:
        _indented(config, lines)
    if not config.texts:
        raise Unread(EMPTY)
    config.index()
    return config


def _junos(config: Config, source, form: str) -> None:
    convert = config_junos.from_braces if form == "braces" else config_junos.from_set
    try:
        found, config.marked = convert(source)
    except config_junos.Broken:
        raise Unread(BROKEN) from None
    except config_junos.TooMuch:
        raise Unread(TOO_LARGE) from None
    config.junos = True
    for number, line in found:
        config.add(line, TOP, number)
    says, config.wild = config_junos.from_groups(config.texts)
    if says:
        config.groups = Config("")
        config.groups.junos = True
        for i, line in says.items():
            config.groups.add(line, TOP, i)
        config.groups.index()


def _is_comment(bare: str) -> bool:
    return not bare or bare[0] in "!#"


def _indented(config: Config, lines: list[str]) -> None:
    skip = _banners(lines)
    stack: list[tuple[int, int]] = []
    end = 0
    for n, line in enumerate(lines):
        if n < end:
            continue
        if n in skip:
            end = skip[n]   # its first line is configuration, the text isn't
        bare = " ".join(line.split())
        if _is_comment(bare):
            continue
        indent = _indent(line)
        while stack and stack[-1][0] >= indent:
            stack.pop()
        stack.append((indent, config.add(bare, stack[-1][1] if stack else TOP, n + 1)))


def _indent(line: str) -> int:
    if "\t" in line:
        line = line.expandtabs(8)
    return len(line) - len(line.lstrip())


def _banners(lines: list[str]) -> dict[int, int]:
    """``{first line of a banner: the line after its last}``, for the banners over
    several lines. Text in a banner that looks like configuration must not count, and a
    line after it that does must not be taken for text."""
    out: dict[int, int] = {}
    if any(line.startswith((": Saved", "ASA Version")) for line in lines[:50]):
        return out   # every line of an ASA's banner says "banner"
    end = 0
    for n, line in enumerate(lines):
        if n < end or not line.startswith("banner "):
            continue
        words = line.split(None, 2)
        if len(words) == 2:
            # Arista EOS: up to a line EOF.
            sure, ends = False, lambda text: text.strip() == "EOF"
        elif len(words) == 3:
            text = words[2]
            mark = text[:2] if text[0] == "^" else text[:1]
            if mark.isalnum() or mark in text[len(mark):]:
                continue   # all of it on this line
            sure, ends = text[0] in "^\x03", lambda text, mark=mark: mark in text
        else:
            continue
        for m in range(n + 1, len(lines)):
            if not sure and lines[m].startswith("banner "):
                break   # one banner line after another, each whole
            if ends(lines[m]):
                out[n] = end = m + 1
                break
        else:
            if len(words) == 3:
                raise Unread(BROKEN)
    return out


# ─── one line of a rule ──────────────────────────────────────────────────────


class _Same:
    """The line itself."""

    def __init__(self, text: str):
        self.text = text

    def among(self, config: Config, clock: _Clock):
        if config.junos:
            n = len(self.text)
            return [t for t in clock.over(_starting(config, self.text)) if t[n:n + 1] in ("", " ")]
        return [self.text] if self.text in config.where else []


class _Star:
    """A line with ``*`` in it. Each part is looked for once, from left to right, so no
    text makes it go back."""

    def __init__(self, text: str):
        self.text = text
        self.head, *middle, self.tail = text.split("*")
        self.middle = [part for part in middle if part]
        self.least = len(self.head) + len(self.tail)

    def fits(self, text: str) -> bool:
        if len(text) < self.least or not text.startswith(self.head) \
                or not text.endswith(self.tail):
            return False
        at, end = len(self.head), len(text) - len(self.tail)
        for part in self.middle:
            at = text.find(part, at, end)
            if at < 0:
                return False
            at += len(part)
        return True

    def among(self, config: Config, clock: _Clock):
        more = _Star(f"{self.text} *") if config.junos and self.tail else None
        return [t for t in clock.over(_starting(config, self.head))
                if self.fits(t) or more is not None and more.fits(t)]


class _Pattern:
    """A regular expression for the whole line."""

    def __init__(self, text: str):
        self.rx = patterns.compile(text)

    def among(self, config: Config, clock: _Clock):
        return [t for t in clock.over(config.where, 64) if self.rx.fullmatch(t)]


def _starting(config: Config, head: str):
    """The different lines that start with ``head``."""
    if not head:
        yield from config.where
        return
    texts = config.sorted
    for i in range(bisect_left(texts, head), len(texts)):
        if not texts[i].startswith(head):
            return
        yield texts[i]


def _matcher(text: str, regex: bool = False):
    if regex:
        return _Pattern(text)
    return _Star(text) if "*" in text else _Same(text)


@dataclass
class _Wanted:
    """A line of a rule, with the one it is under."""

    text: str
    parent: _Wanted | None
    number: int
    leaf: bool = True
    #: The lines of the configuration that fit, wherever they are.
    fits: list[int] = field(default_factory=list)
    #: And those of an applied group that say it.
    grouped: list[int] = field(default_factory=list)

    @property
    def within(self) -> tuple[str, ...]:
        out, node = [], self.parent
        while node is not None:
            out.append(node.text)
            node = node.parent
        return tuple(out[::-1])


def lines_of(text: str) -> list[_Wanted]:
    """The lines somebody wrote in a box, each once."""
    out: list[_Wanted] = []
    seen: dict[tuple, _Wanted] = {}
    stack: list[tuple[int, _Wanted]] = []
    for n, line in enumerate(_split(text), 1):
        bare = " ".join(line.split())
        if _is_comment(bare):
            continue
        indent = _indent(line)
        while stack and stack[-1][0] >= indent:
            stack.pop()
        parent = stack[-1][1] if stack else None
        key = (id(parent), bare)
        if key not in seen:
            seen[key] = _Wanted(bare, parent, n)
            out.append(seen[key])
        if parent is not None:
            parent.leaf = False
        stack.append((indent, seen[key]))
    return out


def _split(text: str) -> list[str]:
    return (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")


def _asked_of(config: Config, text: str, asked: Asked) -> list[_Wanted]:
    """The lines of one box in the form ``config`` has. A rule for another form is
    :class:`Unread`: its lines are never there, which says nothing."""
    lines = lines_of(text)
    if not lines or config.junos and asked.regex:
        if lines and not all(_for_junos(line.text) for line in lines):
            raise Unread(OTHER_FORM)
        return lines
    raw = _split(text)
    form = _rule_form(raw)
    if not config.junos:
        no_set = next(_starting(config, "set "), None) is None
        if form == "set" and not asked.block.strip() and no_set \
                or form == "braces" and not any(t[-1] == ";" for t in config.where):
            raise Unread(OTHER_FORM)
        return lines
    if not form:
        raise Unread(OTHER_FORM)
    try:
        found, _marked = config_junos.from_braces(text) if form == "braces" \
            else config_junos.from_set(raw, whole=False)
    except (config_junos.Broken, config_junos.TooMuch):
        raise Unread(OTHER_FORM) from None
    return [_Wanted(line, None, n) for line, n in {t: n for n, t in found}.items()]


def _rule_form(raw: list[str]) -> str:
    """:func:`config_junos.form_of` for the few lines of a rule."""
    bare = [" ".join(line.split()) for line in raw if not _is_comment(line.strip())]
    if all(line.split(" ")[0] in config_junos.VERBS for line in bare):
        return "set"
    return "braces" if any(_ends_statement(line) for line in bare) else ""


def _ends_statement(line: str) -> bool:
    return line.split("##")[0].rstrip().endswith(";") or "; }" in line


def _for_junos(pattern: str) -> bool:
    start = pattern.lstrip("^(?:")
    return start.startswith((*config_junos.VERBS, ".", "\\", "["))


# ─── judging ─────────────────────────────────────────────────────────────────


def judge(text: str, asked: Asked, *, limit: float = LIMIT) -> Answer:
    """What ``asked`` says of a configuration."""
    clock = _Clock(limit)
    try:
        return judge_read(read(text), asked, clock=clock)
    except Unread as exc:
        return Answer(UNKNOWN, exc.why)


def judge_read(config: Config, asked: Asked, *, limit: float = LIMIT,
               clock: _Clock | None = None) -> Answer:
    """:func:`judge` for a text that is read already: one device has many rules."""
    clock = clock or _Clock(limit)
    try:
        with patterns.budget(min(limit, PATTERN_LIMIT)):
            return _judge(config, asked, clock)
    except Unread as exc:
        return Answer(UNKNOWN, exc.why)
    except patterns.SlowPattern:
        return Answer(UNKNOWN, SLOW)
    except patterns.PatternError:
        return Answer(UNKNOWN, PATTERN)


def _judge(config: Config, asked: Asked, clock: _Clock) -> Answer:
    has = _asked_of(config, asked.has, asked)
    has_not = _asked_of(config, asked.has_not, asked)
    if not has and not has_not:
        return Answer(UNKNOWN, NOTHING)
    if config.junos and asked.block.strip():
        return Answer(UNKNOWN, JUNOS_BLOCKS)
    blocks = _blocks(config, asked, clock)
    near = _nearest(config, set(blocks)) if asked.block.strip() else None
    for line in (*has, *has_not):
        # Lines with others under them are never patterns: see problems().
        matcher = _matcher(line.text, asked.regex and line.leaf)
        for t in matcher.among(config, clock):
            line.fits += config.where[t]
        if groups := config.groups:
            for t in matcher.among(groups, clock):
                line.grouped += [groups.numbers[i] for i in groups.where[t]]
    places, wanted, at = _found(config, has, blocks, clock)
    extra, places_not = _extra(config, has_not, near, wanted, clock)
    if config.wild and not extra and any(
            asked.regex or _may_be_wild(line.text, config.wild) for line in has_not):
        extra = None
    others = _others(config, asked, has, places, at, wanted, blocks, clock)
    answer = _answer(config, asked, has, places, extra, blocks, near, others, clock)
    if answer.state == FAILED:
        answer.marks = _marks(
            config, asked, has, places, at, extra or [], blocks, others, clock)
    answer.absent = _absent([*has, *has_not], {**places, **places_not})
    if near is None:
        there = [line for line in has if line.leaf and places[id(line)]]
        answer.present_count = len(there)
        keys = key_lines(config.source) if there else set()
        answer.present = [_line(config, min(at[id(line)]), keys) for line in there[:SHOWN]]
    return answer


def _absent(lines: list[_Wanted], places: dict) -> list[Shown]:
    """The lines with others under them that aren't there, each once. Under one that is
    missing itself no other is named."""
    out: dict[Shown, None] = {}
    for line in lines:
        if not line.leaf and not places[id(line)] and (
                line.parent is None or places[id(line.parent)]):
            above: tuple[str, ...] = ()
            for text in line.within:
                above += (_of_rule(text, list(above), False),)
            out[Shown(_of_rule(line.text, list(line.within), False), above)] = None
    return list(out)[:SHOWN]


def _may_be_wild(line: str, wild: set[str]) -> bool:
    part = (line.split(" ") + [""])[1]
    return part in wild or "*" in part


def _blocks(config: Config, asked: Asked, clock: _Clock) -> list[int]:
    """The lines whose blocks the rule looks at; only :data:`TOP` for the whole."""
    start = " ".join(asked.block.split())
    if not start:
        return [TOP]
    blocks = sorted(i for t in _matcher(start).among(config, clock) for i in config.where[t])
    if not blocks:
        raise Unread(NO_BLOCK)
    only = " ".join(asked.block_if.split())
    if only:
        near = _nearest(config, set(blocks))
        having: set[int] = set()
        for t in _matcher(only).among(config, clock):
            for i in clock.over(config.where[t]):
                block = near[i]
                while block != TOP and block not in having:
                    having.add(block)
                    block = near[block]
        blocks = [i for i in blocks if i in having]
        if not blocks:
            raise Unread(NO_BLOCK_WITH)
    return blocks


def _nearest(config: Config, blocks: set[int]) -> list[int]:
    """For each line the innermost block it is in, or :data:`TOP`."""
    out: list[int] = []
    for parent in config.parents:
        out.append(parent if parent == TOP or parent in blocks else out[parent])
    return out


def _found(config: Config, has: list[_Wanted], blocks: list[int], clock: _Clock):
    """``({line of the rule: blocks that have it}, lines that are asked for, {line of the
    rule: {line that fits: its block}})``."""
    inside = set(blocks)
    at: dict[int, dict[int, int]] = {}   # line of the rule → {line: its block}
    places: dict[int, set[int]] = {}
    wanted: set[int] = set()
    for line in has:
        above = at.get(id(line.parent)) if line.parent else None
        here: dict[int, int] = {}
        for i in clock.over(line.fits):
            parent = config.parents[i]
            if above is None and parent in inside:
                here[i] = parent
            elif above is not None and parent in above:
                here[i] = above[parent]
        at[id(line)] = here
        places[id(line)] = set(here.values())
        # Written without a line above it, it is fine everywhere.
        wanted.update(line.fits if line.parent is None else here)
        wanted.update(line.grouped)
    return places, wanted, at


def _extra(config: Config, has_not: list[_Wanted], near, wanted: set[int],
           clock: _Clock) -> tuple[list[int], dict[int, set[int]]]:
    """The lines that must go, in their order, and where each line of the rule is."""
    at: dict[int, set[int]] = {}
    out: set[int] = set()
    for line in has_not:
        above = at[id(line.parent)] if line.parent else None
        here = {
            i for i in clock.over([*line.fits, *line.grouped])
            if (near is None or near[i] != TOP if above is None else config.parents[i] in above)}
        at[id(line)] = here
        if line.leaf:
            out |= here - wanted
    return sorted(out), at


def _others(config: Config, asked: Asked, has: list[_Wanted], places, at, wanted: set[int],
            blocks: list[int], clock: _Clock) -> dict[tuple[int, int], int]:
    """``{(block, line of the rule that is missing in it): the line that has the same
    command with another value}``. Only where there is no doubt: one line of the rule, one
    line of the configuration, right under the same line, and a command that stands once.
    A wrong one is worse than none."""
    if asked.regex:
        return {}
    commands: dict[int, tuple[str, str]] = {}
    count: dict[tuple, int] = defaultdict(int)
    for line in has:
        above = line.parent.text if line.parent else " ".join(asked.block.split())
        start, command = command_of(line.text, above, junos=config.junos)
        if command:
            count[id(line.parent), command] += 1
            if line.leaf and "*" not in line.text and not line.grouped \
                    and not changes(line.text):
                commands[id(line)] = start, command
    out: dict[tuple[int, int], int] = {}
    for line in has:
        start, command = commands.get(id(line), ("", ""))
        if not command or count[id(line.parent), command] != 1:
            continue
        there: dict[int, list[int]] = defaultdict(list)   # line above → such lines
        for t in clock.over(_starting(config, start)):
            for i in config.where[t]:
                parent = config.parents[i]
                above = "" if parent == TOP else config.texts[parent]
                if command_of(t, above, junos=config.junos)[1] == command:
                    there[parent].append(i)
        parents: dict[int, list[int]] = defaultdict(list)   # block → lines above
        if line.parent is not None:
            for i, block in at[id(line.parent)].items():
                parents[block].append(i)
        for block in clock.over(blocks, 64):
            above = parents[block] if line.parent is not None else [block]
            if block in places[id(line)] or len(above) != 1:
                continue
            such = there.get(above[0], ())
            if len(such) == 1 and such[0] not in wanted and not changes(config.texts[such[0]]):
                out[block, id(line)] = such[0]
    return out


def _answer(config: Config, asked: Asked, has, places, extra, blocks, near, others,
            clock: _Clock) -> Answer:
    """``extra`` None: nobody knows whether there are such lines."""
    known, extra = extra is not None, extra or []
    answer = Answer(PASSED, extra_count=len(extra))
    failed: set[int] = set()
    with_extra: set[int] = set()
    keys = key_lines(config.source) if extra or others else set()
    for block in clock.over(blocks, 64):
        for line in has:
            if block not in places[id(line)]:
                failed.add(block)
                answer.missing_count += 1
                if len(answer.missing) < SHOWN:
                    shown = _missing(config, asked, line, block)
                    if (other := others.get((block, id(line)))) is not None:
                        now = _line(config, other, keys)
                        shown = replace(shown, now=now.line, number=now.number)
                    answer.missing.append(shown)
    for i in clock.over(extra):
        block = near[i] if near is not None else TOP
        while block not in with_extra:   # a block in another block fails both
            with_extra.add(block)
            if block == TOP or near[block] == TOP:
                break
            block = near[block]
    failed |= with_extra
    if extra:
        answer.extra = [_line(config, i, keys) for i in extra[:SHOWN]]
    if near is not None:
        answer.blocks, answer.failed_blocks = len(blocks), len(failed)
    if answer.missing_count or answer.extra_count:
        answer.state = FAILED
    elif not known:
        answer.state, answer.why = UNKNOWN, GROUPS
    return answer


def _marks(config: Config, asked: Asked, has, places, at, extra, blocks, others,
           clock: _Clock) -> Marks:
    """A missing line is marked at the lowest line above it that is there, and at the line
    that has its command with another value."""
    def mark(into: dict[int, list[int]], i: int, text: int) -> None:
        number = config.numbers[i]
        if number not in into and len(into) >= MARKED:
            out.more = True
        elif text not in (here := into.setdefault(number, [])):
            here.append(text)

    out = Marks()
    numbers = list(dict.fromkeys(config.numbers[i] for i in extra[:MARKED * 2]))
    out.extra, out.more = numbers[:MARKED], len(numbers) > MARKED or len(extra) > MARKED * 2
    inside: dict[int, dict[int, list[int]]] = {}   # line of the rule → {block: its lines}
    known: dict[tuple, int] = {}
    for block in clock.over(blocks, 64):
        for line in has:
            if block in places[id(line)]:
                continue
            above = line.parent
            while above is not None and block not in places[id(above)]:
                above = above.parent
            key = (id(line), id(above))
            if key not in known:
                known[key] = len(out.texts)
                shown = _missing(config, asked, line, block)
                # Its last ones are the rule's own; those from the marked line up go.
                n = len(line.within) - (len(above.within) + 1 if above is not None else 0)
                out.texts.append(Shown(shown.line, shown.within[len(shown.within) - n:]))
            if (other := others.get((block, id(line)))) is not None:
                mark(out.other, other, known[key])
            if above is None:
                lines = [block]
            else:
                if id(above) not in inside:
                    inside[id(above)] = found = defaultdict(list)
                    for i, its in at[id(above)].items():
                        found[its].append(i)
                lines = inside[id(above)][block]
            for i in lines:
                if i == TOP:
                    out.top.append(known[key])
                else:
                    mark(out.under, i, known[key])
    return out


def _path(config: Config, i: int) -> list[str]:
    """The lines from the top down to line ``i``."""
    return [config.texts[j] for j in config.under(i)] + [config.texts[i]]


def _masked(path: list[str]) -> tuple[str, ...]:
    return tuple(mask_line(line, path[:n]) for n, line in enumerate(path))


def _line(config: Config, i: int, keys: set[int]) -> Shown:
    path, number = _path(config, i), config.numbers[i]
    line = MASK if number in keys else mask_line(
        path[-1], path[:-1], marked=number in config.marked)
    return Shown(line, _masked(path[:-1]), number)


def _missing(config: Config, asked: Asked, line: _Wanted, block: int) -> Shown:
    """The line as the rule has it. A rule can't be saved with a secret in it, and if one
    was all the same it isn't shown."""
    path = [] if block == TOP else _path(config, block)
    within = _masked(path)
    for text in line.within:
        within += (_of_rule(text, path, False),)
        path = [*path, text]
    return Shown(_of_rule(line.text, path, asked.regex and line.leaf), within)


def _of_rule(text: str, path: list[str], regex: bool) -> str:
    return mask_line(text, path) if secret_lines(text, regex=regex, parents=path) else text


def shown(text: str) -> str:
    """A line of a rule, without a secret."""
    return _of_rule(" ".join(text.split()), [], False)


# ─── a rule before it is saved ───────────────────────────────────────────────

#: Seconds all patterns of a rule may take to check.
CHECK_LIMIT = 3.0
_SPECIAL = frozenset("\\[](){}*+?^$|")

SECRET = "Line {n} may have a password or key in it. Write * in its place."
SECRET_PATTERN = r"Line {n} may have a password or key in it. Write \S+ in its place."


def problems(asked: Asked) -> dict[str, list[str]]:
    """``{field of Asked: what is wrong with it}``. No message quotes a line, which may
    be the secret it is about."""
    out: dict[str, list[str]] = {}

    def say(where: str, text: str) -> None:
        out.setdefault(where, []).append(text)

    above = [asked.block] if asked.block.strip() else []
    deadline = time.monotonic() + CHECK_LIMIT
    any_line = False
    for name in ("has", "has_not"):
        text = getattr(asked, name)
        raw = _split(text)
        if len(raw) > MAX_LINES:
            say(name, f"At most {MAX_LINES} lines.")
            continue
        hidden = [n for n, line in enumerate(raw, 1) if MASK in line]
        if hidden:
            say(name, f"Line {hidden[0]} has {MASK} in it, which hides something. Write * in "
                      "its place.")
            continue
        long = [n for n, line in enumerate(raw, 1) if len(line) > MAX_LINE]
        if long:
            say(name, f"Line {long[0]} is longer than {MAX_LINE} characters.")
            continue
        for n in secret_lines(text, regex=asked.regex, parents=above):
            say(name, (SECRET_PATTERN if asked.regex else SECRET).format(n=n))
        lines = lines_of(text)
        if not asked.regex and _rule_form(raw) == "braces" and lines:
            if "inactive:" in text:
                say(name, "Leave out what is inactive.")
            try:
                config_junos.from_braces(text)
            except (config_junos.Broken, config_junos.TooMuch):
                say(name, "The braces don't match. Paste from the top level, such as "
                          "system { … }.")
        any_line = any_line or bool(lines)
        for line in lines:
            if problem := _problem(line, asked, deadline):
                say(name, f"Line {line.number}: {problem}")
                break
    for name in ("block", "block_if"):
        text = getattr(asked, name)
        if len(text) > MAX_LINE:
            say(name, f"At most {MAX_LINE} characters.")
        elif text.strip() and ("\n" in text or "\r" in text or _is_comment(text.strip())):
            say(name, "One line of the configuration.")
        elif secret_lines(text, parents=above if name == "block_if" else ()):
            say(name, "This line may have a password or key in it. Write * in its place.")
    if asked.block_if.strip() and not asked.block.strip():
        say("block_if", "First say which blocks.")
    if not any_line and not out:
        say("has", "Write at least one line that must or must not be there.")
    return out


def _problem(line: _Wanted, asked: Asked, deadline: float) -> str:
    if not line.leaf:
        if asked.regex and _SPECIAL & set(line.text):
            return ("A line with others under it can't be a pattern. To check every "
                    "interface, choose Each block.")
        if "*" in line.text:
            return ("A line with others under it can't have * in it. To check every "
                    "interface, choose Each block.")
        return ""
    if asked.regex:
        if time.monotonic() > deadline:
            return "These patterns take too long to match; simplify them."
        return patterns.check(line.text)
    words = line.text.split(None, 2)
    if words[0] == "banner" and len(words) == 3 and "*" not in words[2]:
        try:
            _banners([line.text])
        except Unread:
            return "The text of a banner can't be checked. Write banner motd *."
    return ""
