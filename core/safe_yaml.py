"""The one way to read YAML that somebody brings: an upload, a pack, a library
file, a form (#614).

YAML can say very much with very little. ``<<: [*a, *a, *a]`` eight levels deep
is half a kilobyte and unfolds into millions of keys, which holds a web worker
for a minute and fills its memory. So the text is first walked as a stream,
which builds nothing, and refused for aliases, merge keys, too many levels or
too many values. Then it is read, by the safe loader, and refused for a value
that no database or answer could hold: ``.nan``, half a character, a date that
is none.

Everything is raised as :class:`Refused`, a ``yaml.YAMLError`` whose text is for
the person: ``Line 4: aliases (*) are not allowed.``
``core/tests_safe_yaml.py`` reads the code and fails for another way in.
"""
from __future__ import annotations

import contextlib
import math
from contextvars import ContextVar

import yaml

#: The longest text read, where the caller sets no limit of its own.
MAX_BYTES = 2 * 1024 * 1024
#: How deep lists and mappings may nest. A device type needs four.
MAX_DEPTH = 50
#: Values, lists and mappings in one document.
MAX_VALUES = 500_000
#: The same for all documents of one request, see :func:`together`.
MAX_TOGETHER = 1_000_000
#: Characters of a number or a date.
MAX_NUMBER = 100

_Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
_NOT_TEXT = yaml.reader.Reader.NON_PRINTABLE
#: Tags whose text PyYAML turns into something else, and may fail to.
_READ = frozenset(f"tag:yaml.org,2002:{t}" for t in ("float", "int", "bool", "timestamp"))


_left: ContextVar[list[int] | None] = ContextVar("yaml_values_left", default=None)


@contextlib.contextmanager
def together(max_values: int | None = None):
    """Everything read inside shares one limit: each file of an upload may be
    just small enough while all of them hold a web worker for half a minute.
    A document that is read twice counts twice, as it costs twice."""
    token = _left.set([MAX_TOGETHER if max_values is None else max_values])
    try:
        yield
    finally:
        _left.reset(token)


class Refused(yaml.YAMLError):
    """Why the text can't be used, for the person who brought it."""

    def __init__(self, problem: str, line: int | None = None):
        self.line = line
        super().__init__(f"Line {line}: {problem}" if line else problem[:1].upper() + problem[1:])


def unusable(value) -> str:
    """Why one value can't be kept or shown, or "": a number that isn't one, or
    a character that is half of one or that a database can't hold."""
    if isinstance(value, float) and not math.isfinite(value):
        return f"{value} is not a number that can be used here."
    if isinstance(value, str):
        for c in value:
            if c == "\0" or "\ud800" <= c <= "\udfff":
                return f"the character {ascii(c)[1:-1]} can't be used in text."
    return ""


def first_unusable(value) -> str:
    """:func:`unusable` for anything inside ``value``, keys included."""
    stack = [value]
    while stack:
        one = stack.pop()
        if isinstance(one, dict):
            stack += [*one, *one.values()]
        elif isinstance(one, (list, tuple)):
            stack += one
        elif problem := unusable(one):
            return problem
    return ""


def load(raw: str | bytes | None, *, max_bytes: int = MAX_BYTES, anchors: bool = True):
    """The document in ``raw`` as plain values; None for an empty one.
    ``anchors=False`` refuses a name for a value (``&a``) as well."""
    loader, node = _nodes(raw, max_bytes, anchors)
    try:
        return None if node is None else loader.construct_document(node)
    except yaml.YAMLError as exc:
        raise _said(exc) from None
    except (ValueError, KeyError, AttributeError, OverflowError, TypeError, RecursionError):
        raise Refused("a value in it can't be read.") from None
    finally:
        loader.dispose()


def compose(raw: str | bytes | None, *, max_bytes: int = MAX_BYTES, anchors: bool = True):
    """The same as nodes, with the line each one is on."""
    loader, node = _nodes(raw, max_bytes, anchors)
    loader.dispose()
    return node


def _nodes(raw, max_bytes, anchors):
    text = _text(raw, max_bytes)
    try:
        _walk(text, anchors)
        loader = _Loader(text)
        node = loader.get_single_node()
    except Refused:
        raise
    except yaml.YAMLError as exc:
        raise _said(exc) from None
    except RecursionError:
        raise Refused("it is nested too deep.") from None
    if node is not None:
        _values(loader, node)
    return loader, node


def _text(raw, max_bytes) -> str:
    raw = raw or ""
    # Characters of a str are counted first, so that a huge one isn't encoded.
    if len(raw) > max_bytes or (
            isinstance(raw, str) and len(raw.encode("utf-8", "surrogatepass")) > max_bytes):
        size = f"{max_bytes // (1024 * 1024)} MB" if max_bytes >= 1024 * 1024 \
            else f"{max_bytes // 1024} KB"
        raise Refused(f"it is larger than {size}.")
    if isinstance(raw, bytes):
        try:
            raw = raw.decode(
                "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
        except UnicodeDecodeError:
            raise Refused("it isn't UTF-8 text.") from None
    if bad := _NOT_TEXT.search(raw):
        raise Refused(f"the character {ascii(bad.group())[1:-1]} can't be used here.",
                      raw.count("\n", 0, bad.start()) + 1)
    return raw


def _walk(text: str, anchors: bool) -> None:
    depth = values = 0
    left = _left.get()
    for event in yaml.parse(text, Loader=_Loader):
        if isinstance(event, yaml.AliasEvent) or (
                not anchors and getattr(event, "anchor", None)):
            what = "aliases (*)" if anchors else "anchors and aliases (& and *)"
            raise Refused(f"{what} are not allowed.", event.start_mark.line + 1)
        if isinstance(event, yaml.CollectionEndEvent):
            depth -= 1
            continue
        if not isinstance(event, yaml.NodeEvent):
            continue
        values += 1
        if values > MAX_VALUES:
            raise Refused(f"it holds more than {MAX_VALUES:,} values.")
        if left is not None:
            if left[0] <= 0:
                raise Refused("the files are too large together. Bring fewer at a time.")
            left[0] -= 1
        if isinstance(event, yaml.CollectionStartEvent):
            depth += 1
            if depth > MAX_DEPTH:
                raise Refused(f"it is nested more than {MAX_DEPTH} levels deep.",
                              event.start_mark.line + 1)
        elif event.value == "<<" and event.implicit[0] or event.tag == "tag:yaml.org,2002:merge":
            raise Refused("merge keys (<<) are not allowed.", event.start_mark.line + 1)


def _values(loader, root) -> None:
    stack = [root]
    while stack:
        node = stack.pop()
        if isinstance(node, yaml.MappingNode):
            for pair in reversed(node.value):
                stack += reversed(pair)
            continue
        if isinstance(node, yaml.SequenceNode):
            stack += reversed(node.value)
            continue
        problem = unusable(node.value)
        if not problem and node.tag in _READ and len(node.value) > MAX_NUMBER:
            # Reading ``1:59:59:…`` takes time with the square of its length.
            problem = f"a number or date may be {MAX_NUMBER} characters long."
        elif not problem and node.tag in _READ:
            try:
                problem = unusable(loader.yaml_constructors[node.tag](loader, node))
            except (ValueError, KeyError, AttributeError, OverflowError):
                # A date that is none, a number with thousands of digits.
                problem = f"{node.value[:40]} can't be read; put it in quotes."
        if problem:
            raise Refused(problem, node.start_mark.line + 1)


def _said(exc: yaml.YAMLError) -> Refused:
    mark = getattr(exc, "problem_mark", None) or getattr(exc, "context_mark", None)
    problem = getattr(exc, "problem", None) or "it isn't valid YAML"
    return Refused(f"{problem}.", mark.line + 1 if mark is not None else None)
