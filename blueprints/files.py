"""Blueprint files: export a blueprint as YAML and read one back
(docs/features/blueprints.md, Import and export).

The file is the body with a header of comment lines on top, so it can
also be pasted into the editor as it is::

    # Danbyte blueprint
    # name: Branch office
    # version: 3
    # description: One rack, a router and a switch.

Reading takes the header apart as plain text and hands the body to the API's
own serializer, which checks it with the schema's safe loader. Nothing in a
file is run or trusted beyond that.
"""
from __future__ import annotations

import re

import yaml
from django.utils.text import slugify

from . import schema

MARK = "# Danbyte blueprint"
#: The largest file read: the body cap plus room for the header.
MAX_FILE = schema.MAX_BODY + 4 * 1024
_HEADER_RE = re.compile(r"^#\s?(name|description|version):\s?(.*)$")
_MORE_RE = re.compile(r"^#\s{3}(.*)$")
#: A version number as a file or a query gives it: ASCII digits, at most 9.
NUMBER_RE = re.compile(r"[0-9]{1,9}")
#: How deep the builder's document may nest, and roughly how much text it
#: may hold, before it is written as YAML.
MAX_DEPTH = 8
MAX_DOCUMENT = 4 * schema.MAX_BODY


class FileError(Exception):
    pass


class _Dumper(yaml.SafeDumper):
    """Lists indented under their key, as the docs write them."""

    def increase_indent(self, flow=False, indentless=False):
        return super().increase_indent(flow, False)


def _flat(value) -> bool:
    return not isinstance(value, (dict, list))


def _short(data) -> bool:
    """Whether ``{k: v, ...}`` could fit in 72 characters. YAML never writes
    a plain value shorter than ``str`` does, so this is a lower bound and a
    long mapping skips the trial dump."""
    return 2 * len(data) + sum(len(str(k)) + len(str(v)) + 2 for k, v in data.items()) < 72


def _represent_dict(dumper, data):
    # A short mapping of plain values stays on one line: {type: text, ...}.
    one_line = all(_flat(v) for v in data.values()) and _short(data) and len(
        yaml.dump(data, Dumper=yaml.SafeDumper, default_flow_style=True,
                  width=10**6, allow_unicode=True)) <= 72
    return dumper.represent_mapping("tag:yaml.org,2002:map", data.items(),
                                    flow_style=one_line)


def _represent_list(dumper, data):
    return dumper.represent_sequence("tag:yaml.org,2002:seq", data,
                                     flow_style=all(_flat(v) for v in data))


_Dumper.add_representer(dict, _represent_dict)
_Dumper.add_representer(list, _represent_list)


def dump(doc: dict) -> str:
    """A body as YAML text: ``parameters`` then ``objects``, a blank line
    between them. ``doc`` holds plain values only (what :func:`schema.load`
    gives back)."""
    parts = []
    for key in ("parameters", "objects"):
        if doc.get(key):
            parts.append(yaml.dump({key: doc[key]}, Dumper=_Dumper, sort_keys=False,
                                   allow_unicode=True, width=88))
    return "\n".join(parts)


def check_document(doc: dict) -> None:
    """The builder's document within reach of a body: at most
    :data:`schema.MAX_OBJECTS` objects and :data:`schema.MAX_PARAMETERS`
    parameters, :data:`MAX_DEPTH` levels and :data:`MAX_DOCUMENT` characters
    of keys and text. Walks without recursion. Raises :class:`FileError`."""
    objects, params = doc.get("objects"), doc.get("parameters")
    if isinstance(objects, list) and len(objects) > schema.MAX_OBJECTS:
        raise FileError(f"More than {schema.MAX_OBJECTS} objects; split the blueprint.")
    if isinstance(params, dict) and len(params) > schema.MAX_PARAMETERS:
        raise FileError(f"At most {schema.MAX_PARAMETERS} parameters.")
    size = 0
    stack = [(doc, 1)]
    while stack:
        value, depth = stack.pop()
        if isinstance(value, (dict, list)):
            if depth > MAX_DEPTH:
                raise FileError(f"Nested deeper than {MAX_DEPTH} levels.")
            items = value.items() if isinstance(value, dict) else enumerate(value)
            for k, v in items:
                size += len(k) + 2 if isinstance(k, str) else 2
                stack.append((v, depth + 1))
        else:
            size += len(value) if isinstance(value, str) else 8
        if size > MAX_DOCUMENT:
            raise FileError(f"The document is larger than {MAX_DOCUMENT // 1024} KB.")


def _clean(text: str) -> str:
    return " ".join((text or "").split())


def export_text(blueprint) -> str:
    """The file for ``blueprint``: header, a blank line, the body."""
    lines = [MARK, f"# name: {_clean(blueprint.name)}", f"# version: {blueprint.version}"]
    desc = [_clean(x) for x in (blueprint.description or "").splitlines()]
    desc = [x for x in desc if x]
    if desc:
        lines.append(f"# description: {desc[0]}")
        lines += [f"#   {x}" for x in desc[1:]]
    body = blueprint.body or ""
    if body and not body.endswith("\n"):
        body += "\n"
    return "\n".join(lines) + "\n\n" + body


def filename(blueprint) -> str:
    return f"{slugify(blueprint.slug or blueprint.name) or 'blueprint'}.yaml"


def read(text: str) -> dict:
    """``{name, description, version, body}`` from a file. The header is
    optional; the body keeps every line after it. Raises :class:`FileError`."""
    if not isinstance(text, str):
        raise FileError("Upload a .yaml file.")
    if len(text) > MAX_FILE:
        raise FileError(f"The file is larger than {MAX_FILE // 1024} KB.")
    if "\x00" in text:
        raise FileError("This is not a text file.")
    text = text.lstrip("\ufeff").replace("\r\n", "\n")
    lines = text.split("\n")
    out = {"name": "", "description": "", "version": None}
    i = 0
    if lines and lines[0].strip() == MARK:
        i = 1
        last = None
        while i < len(lines) and lines[i].startswith("#"):
            m = _HEADER_RE.match(lines[i])
            more = _MORE_RE.match(lines[i])
            if m:
                last = m.group(1)
                value = m.group(2).strip()
                if last == "version":
                    out["version"] = int(value) if NUMBER_RE.fullmatch(value) else None
                else:
                    out[last] = value
            elif more and last == "description":
                out["description"] += "\n" + more.group(1).strip()
            i += 1
        while i < len(lines) and not lines[i].strip():
            i += 1
    out["name"] = out["name"][:128]
    out["body"] = "\n".join(lines[i:])
    return out
