"""The text of an iCalendar file (RFC 5545), for every calendar Danbyte gives
out. Whatever a name holds, it stays inside its own line."""
from __future__ import annotations

import datetime as dt
import re

#: Control characters have no place in a value; a tab is allowed.
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u2028\u2029]")
#: Bytes in a line without its break; a longer one goes on in the next.
WIDTH = 75


def escape(value: str) -> str:
    """A TEXT value."""
    value = re.sub(r"\r\n?", "\n", str(value))
    value = _CONTROL.sub("", value)
    return (value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\n", "\\n"))


def fold(line: str) -> str:
    """A line of more than :data:`WIDTH` bytes goes on after a space. Never cut
    inside a character."""
    out, size = [], 0
    for char in line:
        width = len(char.encode())
        if size + width > WIDTH:
            out.append("\r\n ")
            size = 1
        out.append(char)
        size += width
    return "".join(out)


def stamp(moment: dt.datetime) -> str:
    """A moment in UTC, ``20260814T220000Z``: every program shows it on the clock
    of its reader, also over a change of the clocks."""
    return moment.astimezone(dt.UTC).strftime("%Y%m%dT%H%M%SZ")


def calendar(lines: list[str]) -> bytes:
    """The lines as a file."""
    return "".join(f"{fold(line)}\r\n" for line in lines).encode()
