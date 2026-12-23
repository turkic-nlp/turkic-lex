"""Streaming reader for MediaWiki SQL dumps (one tuple per line, as in the 2024+ dumps).

    for row in sql_rows(path):            # -> list of fields: int, bytes or None
        ...
Strings are returned as bytes (they can be binary, e.g. sort keys); decode titles with title().
"""
import gzip
import re

_FIELD = re.compile(rb"'((?:[^'\\]|\\.)*)'|(NULL)|([^,]+)")
_ESC = re.compile(rb"\\(.)")
_ESC_MAP = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"0": b"\x00", b"Z": b"\x1a"}


def _unescape(b):
    return _ESC.sub(lambda m: _ESC_MAP.get(m.group(1), m.group(1)), b) if b"\\" in b else b


def _tuples(path):
    with gzip.open(path, "rb") as f:
        for line in f:
            if not line.startswith(b"("):
                if line.startswith(b"INSERT") and b"VALUES (" in line:   # older one-line-per-INSERT dumps
                    body = line.split(b"VALUES ", 1)[1].rstrip(b";\n")
                    for t in re.split(rb"\),\(", body.strip(b"()")):
                        yield t
                continue
            yield line.rstrip(b"\n").rstrip(b",;").rstrip(b")")[1:]


def sql_rows(path):
    for t in _tuples(path):
        row = []
        for m in _FIELD.finditer(t):
            if m.group(1) is not None:
                row.append(_unescape(m.group(1)))
            elif m.group(2):
                row.append(None)
            else:
                v = m.group(3).strip()
                try:
                    row.append(int(v))
                except ValueError:
                    try:
                        row.append(float(v))
                    except ValueError:
                        row.append(v)
        yield row


def int_rows(path, n):
    """Fast path for all-integer tables (pagelinks): yields tuples of the first n ints."""
    rx = re.compile(rb"^\((" + rb"),(".join([rb"-?\d+"] * n) + rb")")
    with gzip.open(path, "rb") as f:
        for line in f:
            m = rx.match(line)
            if m:
                yield tuple(int(x) for x in m.groups())


def first_last_int_rows(path):
    """Fast path for categorylinks: (cl_from, cl_type, cl_target_id) without decoding the binary sort keys."""
    rx = re.compile(rb"^\((\d+),.*,'(page|subcat|file)',\d+,(\d+)\)[,;]?\s*$", re.S)
    with gzip.open(path, "rb") as f:
        for line in f:
            m = rx.match(line)
            if m:
                yield int(m.group(1)), m.group(2).decode(), int(m.group(3))


def title(b):
    return b.decode("utf-8", "replace").replace("_", " ") if isinstance(b, bytes) else str(b)
