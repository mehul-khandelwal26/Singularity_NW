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

from ..observations import DailyEquities, InvalidReport, check_financial_values, valid_isin
from .sources import MONTHS, SWITCH, archive_url

MAX_BYTES = 32 * 1024 * 1024
FIELDS = {
    "legacy": "TIMESTAMP SYMBOL SERIES ISIN OPEN HIGH LOW CLOSE TOTTRDQTY TOTTRDVAL",
    "udiff": "TradDt TckrSymb SctySrs ISIN OpnPric HghPric LwPric ClsPric TtlTradgVol TtlTrfVal",
}


@dataclass(frozen=True)
class Report:
    schema: str
    rows: int
    equities: int
    checksum: str


def detect_schema(header):
    available_columns = set(header)
    matches = []
    for format_name, names in FIELDS.items():
        required_columns = set(names.split())
        if required_columns.issubset(available_columns):
            matches.append(format_name)

    # Empty trailing headings can occur in legacy reports.
    named_columns = [name for name in header if name]
    has_duplicates = len(set(named_columns)) != len(named_columns)
    if len(matches) != 1 or has_duplicates:
        raise InvalidReport("SCHEMA_ERROR", "Missing, duplicate or ambiguous headers")
    return matches[0]


def check_eq_values(values, line_number):
    for field in values:
        if len(field) > 40 or not field.replace(".", "", 1).isdecimal():
            raise InvalidReport("ROW_ERROR", f"Invalid numeric field at row {line_number}")

    numbers = tuple(map(Decimal, values))
    opening, high, low, close, volume, turnover = numbers
    check_financial_values(opening, high, low, close, volume, turnover, line_number)
    return numbers


def check_table(stream, day, minimum, collect=None):
    reader = csv.reader(stream, strict=True)
    header = [name.strip() for name in next(reader, [])]
    schema = detect_schema(header)
    columns = [header.index(name) for name in FIELDS[schema].split()]
    minimum_width = len(header) - header.count("")
    expected = day.isoformat()
    if schema == "legacy":
        expected = f"{day.day:02}-{MONTHS[day.month - 1]}-{day.year}"

    equities = DailyEquities()
    count = 0
    for row in reader:
        if not row:
            continue
        count += 1
        if len(row) < minimum_width or any(row[len(header):]):
            raise InvalidReport("CORRUPT_RESPONSE", f"Ragged row {reader.line_num}")
        fields = [row[index].strip() for index in columns]
        stamp, symbol, series, isin = fields[:4]
        if stamp.upper() != expected:
            raise InvalidReport("DATE_MISMATCH", f"Row {reader.line_num} has date {stamp[:30]}")
        numbers = None
        if equities.check_identity(symbol, series, isin, reader.line_num):
            numbers = check_eq_values(fields[4:], reader.line_num)
        if collect is not None:
            collect(fields, numbers)

    expected_schema = "legacy" if day < SWITCH else "udiff"
    if schema != expected_schema:
        raise InvalidReport("SCHEMA_REVIEW", f"{day} expected {expected_schema}, detected {schema}")
    if len(equities.symbols) < minimum:
        raise InvalidReport("LOW_COVERAGE", f"Only {len(equities.symbols)} distinct EQ symbols")
    return schema, count, len(equities.symbols)


def expected_member(archive, expected):
    members = archive.infolist()
    if len(members) != 1 or members[0].filename != expected:
        raise InvalidReport("UNEXPECTED_MEMBER", f"Expected only {expected}")

    member = members[0]
    supported = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
    if member.file_size > MAX_BYTES or member.compress_type not in supported:
        raise InvalidReport("CORRUPT_RESPONSE", "Oversized or unsupported member")
    return member


def check_archive(source, expected, day, minimum, collect):
    with zipfile.ZipFile(source) as archive:
        csv_file = expected_member(archive, expected)
        with archive.open(csv_file) as member:
            with io.TextIOWrapper(member, encoding="utf-8-sig", newline="") as stream:
                return check_table(stream, day, minimum, collect)


def validate(path: Path, day: date, minimum=1000, *, collect=None) -> Report:
    """Collect provisional rows only. The archive is verified when this returns."""
    if minimum < 1:
        raise ValueError("Minimum coverage must be positive")
    if not 0 < path.stat().st_size <= MAX_BYTES:
        raise InvalidReport("CORRUPT_RESPONSE", "Empty or oversized archive")
    expected = archive_url(day).split("/")[-1].removesuffix(".zip")
    try:
        # Hash the same open file we parsed, even if the path is replaced.
        with path.open("rb") as source:
            schema, rows, equities = check_archive(source, expected, day, minimum, collect)
            source.seek(0)
            checksum = hashlib.file_digest(source, "sha256").hexdigest()
    except InvalidReport:
        raise
    except (zipfile.BadZipFile, csv.Error, UnicodeError, RuntimeError, EOFError,
            zlib.error, InvalidOperation, IndexError, ValueError) as exc:
        raise InvalidReport("CORRUPT_RESPONSE", str(exc)) from exc
    return Report(schema, rows, equities, checksum)
