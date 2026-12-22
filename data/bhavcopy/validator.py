"""Validate one original ZIP without extracting it to disk."""

import csv
import hashlib
import io
import zipfile
import zlib
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .sources import MONTHS, archive_url

MAX_BYTES = 32 * 1024 * 1024
FIELDS = {
    "legacy": "TIMESTAMP SYMBOL SERIES ISIN OPEN HIGH LOW CLOSE TOTTRDQTY TOTTRDVAL",
    "udiff": "TradDt TckrSymb SctySrs ISIN OpnPric HghPric LwPric ClsPric TtlTradgVol TtlTrfVal",
}


class InvalidReport(ValueError):
    def __init__(self, status, detail):
        super().__init__(detail)
        self.status = status


@dataclass(frozen=True)
class Report:
    schema: str
    rows: int
    equities: int
    checksum: str


def check_table(stream, day, minimum):
    reader = csv.reader(stream, strict=True)
    header = [name.strip() for name in next(reader, [])]
    matches = [key for key, names in FIELDS.items() if set(names.split()) <= set(header)]
    names = [name for name in header if name]
    if len(matches) != 1 or len(set(names)) != len(names):
        raise InvalidReport("SCHEMA_ERROR", "Missing, duplicate or ambiguous headers")
    schema = matches[0]
    columns = [header.index(name) for name in FIELDS[schema].split()]
    expected = day.isoformat()
    if schema == "legacy":
        expected = f"{day.day:02}-{MONTHS[day.month - 1]}-{day.year}"

    equities = set()
    count = 0
    for row in reader:
        if not row:
            continue
        count += 1
        if len(row) < len(header) - header.count("") or any(row[len(header):]):
            raise InvalidReport("CORRUPT_RESPONSE", f"Ragged row {reader.line_num}")
        stamp, symbol, series, isin, *values = [row[i].strip() for i in columns]
        if stamp.upper() != expected:
            raise InvalidReport("DATE_MISMATCH", f"Row {reader.line_num} has date {stamp[:30]}")
        if not symbol or not series:
            raise InvalidReport("ROW_ERROR", f"Missing identity at row {reader.line_num}")
        if series != "EQ":
            continue
        if not isin or symbol in equities:
            raise InvalidReport("ROW_ERROR", f"Missing ISIN or repeated EQ symbol at row {reader.line_num}")
        equities.add(symbol)
        if any(len(v) > 40 or not v.replace(".", "", 1).isdecimal() for v in values):
            raise InvalidReport("ROW_ERROR", f"Invalid numeric field at row {reader.line_num}")
        opening, high, low, close, volume, turnover = map(Decimal, values)
        if not (0 < low <= opening <= high and low <= close <= high and
                volume == int(volume) and turnover >= 0):
            raise InvalidReport("ROW_ERROR", f"Invalid EQ values at row {reader.line_num}")
    if len(equities) < minimum:
        raise InvalidReport("LOW_COVERAGE", f"Only {len(equities)} distinct EQ symbols")
    return schema, count, len(equities)


def validate(path: Path, day: date, minimum=1000) -> Report:
    if minimum < 1:
        raise ValueError("Minimum coverage must be positive")
    if not 0 < path.stat().st_size <= MAX_BYTES:
        raise InvalidReport("CORRUPT_RESPONSE", "Empty or oversized archive")
    expected = archive_url(day).split("/")[-1].removesuffix(".zip")
    try:
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
            if len(members) != 1 or members[0].filename != expected:
                raise InvalidReport("UNEXPECTED_MEMBER", f"Expected only {expected}")
            if members[0].file_size > MAX_BYTES or members[0].compress_type not in (
                zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED
            ):
                raise InvalidReport("CORRUPT_RESPONSE", "Oversized or unsupported member")
            with archive.open(members[0]) as member:
                with io.TextIOWrapper(member, encoding="utf-8-sig", newline="") as stream:
                    info = check_table(stream, day, minimum)
    except InvalidReport:
        raise
    except (zipfile.BadZipFile, csv.Error, UnicodeError, RuntimeError, EOFError,
            zlib.error, InvalidOperation, IndexError, ValueError) as exc:
        raise InvalidReport("CORRUPT_RESPONSE", str(exc)) from exc
    with path.open("rb") as source:
        return Report(*info, hashlib.file_digest(source, "sha256").hexdigest())
