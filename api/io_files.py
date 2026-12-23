"""Reading an import file, row by row and within bounds.

Nothing here holds a whole file: a CSV or JSON file is walked, a sheet is
streamed, and the rows go to a :class:`RowStore` on disk that hands any of
them back by number. A file of 100,000 rows costs an import the memory of a
few hundred.
"""
from __future__ import annotations

import codecs
import csv
import hashlib
import io
import json
import os
import re
import tempfile
import time
import zipfile
from array import array

from .bulk_import import sniff_delimiter
from .spreadsheet import csv_unescape

MAX_IMPORT_ROWS = 100_000
#: Rows scanned, blank ones included, before giving up. Spreadsheets often
#: carry thousands of formatted-but-empty rows, so blank rows do not count
#: against MAX_IMPORT_ROWS - but they cannot run forever either.
MAX_IMPORT_SCANNED_ROWS = MAX_IMPORT_ROWS * 4
#: A workbook larger than this is refused before it is opened. XLSX is zipped
#: XML, so a small file can hold a very large sheet; the limits below are what
#: really bounds the work, this only stops the obviously absurd.
MAX_IMPORT_BYTES = 50 * 1024 * 1024
#: The same for a CSV or JSON file, which is as large as it looks.
MAX_TEXT_BYTES = 200 * 1024 * 1024
#: Cells one sheet row may hold. Wider rows are refused before openpyxl
#: builds them: its reader materialises a whole row at once. A CSV header too.
MAX_IMPORT_COLUMNS = 500
#: XLSX limits checked on the zip itself, before openpyxl opens it (#374).
#: The upload cap bounds the compressed file only; XML compresses a
#: thousandfold, so the unpacked size and the shared-strings table (which
#: openpyxl loads whole, even in read-only mode) are capped as well.
MAX_XLSX_UNPACKED_BYTES = 300 * 1024 * 1024
MAX_XLSX_SHARED_STRINGS = 500_000
MAX_XLSX_MEMBERS = 1000
#: One JSON record.
MAX_RECORD = 1024 * 1024
#: A store keeps this much in memory before it goes to disk.
_IN_MEMORY = 4 * 1024 * 1024


class TooManyRows(ValueError):
    """The import has more rows than the cap; raised while reading."""


class FileTooLarge(TooManyRows):
    """The file is past a size limit; raised before it is opened."""


def _too_many() -> TooManyRows:
    return TooManyRows(f"Too many rows (max {MAX_IMPORT_ROWS}).")


class RowStore:
    """Rows as JSON lines in a file, read back by their number from 0."""

    def __init__(self, fh=None):
        self._fh = fh or tempfile.SpooledTemporaryFile(max_size=_IN_MEMORY)  # noqa: SIM115
        self._at = array("Q")
        self._end = 0
        #: Every column seen, in the file's order.
        self.columns: dict[str, None] = {}

    @classmethod
    def open(cls, path) -> RowStore:
        """The rows kept at ``path``."""
        store = cls(open(path, "rb"))  # noqa: SIM115 - kept open for as long as the store
        for line in store._fh:
            store._at.append(store._end)
            store._end += len(line)
        return store

    def append(self, row: dict) -> None:
        line = json.dumps(row, separators=(",", ":"), default=str).encode() + b"\n"
        self._fh.write(line)
        self._at.append(self._end)
        self._end += len(line)
        self.columns.update(dict.fromkeys(k for k in row if k))

    def __len__(self) -> int:
        return len(self._at)

    def __getitem__(self, i: int) -> dict:
        self._fh.seek(self._at[i])
        return json.loads(self._fh.readline())

    def chunks(self, rows: int | None = None):
        """The stored bytes, of the first ``rows`` rows only when given."""
        left = self._end if rows is None or rows >= len(self) else self._at[rows]
        self._fh.seek(0)
        while left > 0:
            chunk = self._fh.read(min(1 << 20, left))
            left -= len(chunk)
            yield chunk


class Source:
    """What is being imported: an uploaded file, or the text or rows of a
    JSON body. ``fmt`` is csv, json or xlsx."""

    def __init__(self, fmt: str, fh=None, rows=None):
        self.fmt = fmt
        self.fh = fh
        self._rows = rows

    @classmethod
    def of(cls, request) -> Source:
        upload = request.FILES.get("file")
        if upload is not None:
            return cls.of_file(upload, upload.name or "", upload.size or 0)
        data = request.data if isinstance(request.data, dict) else {}
        if isinstance(data.get("rows"), list):
            return cls("json", rows=[r for r in data["rows"] if isinstance(r, dict)])
        text = str(data.get("content") or "")
        fmt = "json" if data.get("format") == "json" else "csv"
        return cls(fmt, io.BytesIO(text.encode("utf-8", "surrogatepass")))

    @classmethod
    def of_file(cls, fh, name: str, size: int) -> Source:
        fh.seek(0)
        head = fh.read(512)
        fh.seek(0)
        ext = os.path.splitext(name)[1].lower()
        if head[:2] == b"PK" or ext in (".xlsx", ".xlsm"):
            if size > MAX_IMPORT_BYTES:
                raise FileTooLarge(f"The file is larger than {_mb(MAX_IMPORT_BYTES)} MB.")
            check_xlsx(fh)
            return cls("xlsx", fh)
        if size > MAX_TEXT_BYTES:
            raise FileTooLarge(f"The file is larger than {_mb(MAX_TEXT_BYTES)} MB.")
        is_json = ext == ".json" or (
            ext != ".csv" and head.removeprefix(codecs.BOM_UTF8).lstrip()[:1] in (b"[", b"{"))
        return cls("json" if is_json else "csv", fh)

    def digest(self) -> str:
        """A fingerprint of the content as it was sent."""
        seen = hashlib.sha256()
        if self._rows is not None:
            seen.update(json.dumps(self._rows, sort_keys=True, default=str).encode())
        else:
            self.fh.seek(0)
            while chunk := self.fh.read(1 << 20):
                seen.update(chunk)
        return seen.hexdigest()

    def rows(self):
        """Every row that holds something, as ``{column: value}``. Raises
        :class:`TooManyRows` past the cap."""
        if self._rows is not None:
            found = iter(self._rows)
        else:
            self.fh.seek(0)
            found = {"xlsx": _xlsx_rows, "json": _json_rows, "csv": _csv_rows}[self.fmt](self.fh)
        for n, row in enumerate(found):
            if n >= MAX_IMPORT_ROWS:
                raise _too_many()
            yield row

    def read_into(self, store: RowStore, *, until: float | None = None, least: int = 0,
                  beat=None) -> bool:
        """Put the rows into ``store``. Stops once ``until`` (monotonic) has
        passed and ``least`` rows are in; whether it got to the end."""
        for n, row in enumerate(self.rows(), start=1):
            store.append(row)
            if n % 200 == 0:
                if beat is not None:
                    beat()
                if until is not None and n >= least and time.monotonic() > until:
                    return False
        return True


def _mb(n: int) -> int:
    return n // (1024 * 1024)


def _encoding(fh) -> str:
    """UTF-8, or what Excel saves a plain CSV as in western Windows."""
    decoder = codecs.getincrementaldecoder("utf-8")()
    fh.seek(0)
    try:
        while chunk := fh.read(1 << 20):
            decoder.decode(chunk)
        decoder.decode(b"", final=True)
    except UnicodeDecodeError:
        return "cp1252"
    finally:
        fh.seek(0)
    return "utf-8-sig"


def _csv_rows(fh):
    encoding = _encoding(fh)

    def text():
        fh.seek(0)
        return io.TextIOWrapper(io.BufferedReader(_Raw(fh)), encoding=encoding,
                                errors="replace", newline="")

    delimiter = sniff_delimiter(text().readline(1 << 20).rstrip("\r\n"))
    rows = csv.DictReader(text(), delimiter=delimiter)
    if len(rows.fieldnames or ()) > MAX_IMPORT_COLUMNS:
        # Every row is filled up to the header's width, so two bytes a row
        # would build a row as wide as this one.
        raise FileTooLarge(f"The file has too many columns (max {MAX_IMPORT_COLUMNS}).")
    for row in rows:
        # Our own exports mark text that looks like a formula; take that off.
        yield {k: csv_unescape(v) for k, v in row.items() if k is not None}


class _Raw(io.RawIOBase):
    """Django's upload as a raw stream ``TextIOWrapper`` can read. Closing it
    leaves the upload open."""

    def __init__(self, fh):
        self._fh = fh

    def readable(self):
        return True

    def readinto(self, b):
        data = self._fh.read(len(b))
        b[:len(data)] = data
        return len(data)


def _json_rows(fh):
    from vulnerabilities.streaming import JsonStream

    stream = JsonStream(fh, value_cap=MAX_RECORD)
    first = stream.peek()
    if not first:
        return
    if first == "{":
        yield stream.value()
        stream.end()
        return
    if first != "[":
        raise ValueError("JSON must be a list of objects.")
    for row in stream.iter_array(MAX_IMPORT_SCANNED_ROWS):
        if isinstance(row, dict):
            yield row
    stream.end()


def _xlsx_rows(fh):
    from openpyxl import load_workbook

    ws = load_workbook(fh, read_only=True, data_only=True).active
    # Streamed, so the cap stops a sheet and not its last row (#225).
    rows = ws.iter_rows(values_only=True, max_col=MAX_IMPORT_COLUMNS)
    first = next(rows, None)
    if first is None:
        return
    headers = [(str(h).strip() if h is not None else "") for h in first]
    for scanned, r in enumerate(rows, start=1):
        if scanned > MAX_IMPORT_SCANNED_ROWS:
            raise _too_many()
        d = {h: ("" if v is None else str(v)) for h, v in zip(headers, r, strict=False)}
        if any(v != "" for v in d.values()):
            yield d


_XLSX_TAG = re.compile(rb"<(?:\w{1,16}:)?(si|row|c)[\s>/]")


def check_xlsx(upload) -> None:
    """Refuse a workbook that would unpack past the limits, reading only the
    zip directory and streaming the XML through a tag counter (#374).

    Every member counts towards the unpacked size; a zip entry is never
    read past its declared size, so the directory is a safe upper bound.
    Shared strings (``<si>``) are counted wherever they are, as is the
    widest row, because openpyxl loads the string table whole and builds a
    row at a time."""

    upload.seek(0)
    with zipfile.ZipFile(upload) as zf:
        infos = zf.infolist()
        if len(infos) > MAX_XLSX_MEMBERS:
            raise FileTooLarge("The workbook has too many parts.")
        mb = MAX_XLSX_UNPACKED_BYTES // (1024 * 1024)
        if sum(i.file_size for i in infos) > MAX_XLSX_UNPACKED_BYTES:
            raise FileTooLarge(f"The workbook is too large once unpacked (max {mb} MB).")
        strings = 0
        for info in infos:
            if info.is_dir():
                continue
            cells = 0
            with zf.open(info) as f:
                tail = b""
                while True:
                    chunk = f.read(1024 * 1024)
                    buf = tail + chunk
                    cut = len(buf) if not chunk else max(len(buf) - 32, 0)
                    for m in _XLSX_TAG.finditer(buf, 0, len(buf)):
                        if m.start() >= cut:
                            break
                        tag = m.group(1)
                        if tag == b"si":
                            strings += 1
                            if strings > MAX_XLSX_SHARED_STRINGS:
                                raise FileTooLarge(
                                    "The workbook holds too many distinct texts "
                                    f"(max {MAX_XLSX_SHARED_STRINGS})."
                                )
                        elif tag == b"row":
                            cells = 0
                        else:
                            cells += 1
                            if cells > MAX_IMPORT_COLUMNS:
                                raise FileTooLarge(
                                    f"A row has too many columns (max {MAX_IMPORT_COLUMNS})."
                                )
                    if not chunk:
                        break
                    tail = buf[cut:]
