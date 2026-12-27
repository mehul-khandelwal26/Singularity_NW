"""Dated NSE schedule evidence for the frozen cohort."""
import csv
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from io import StringIO

from . import security_history


@dataclass(frozen=True)
class Rule:
    kind: str
    start: date
    available: date | None
    end: date | None
    end_available: date | None
    reference: str

    def blocks(self, day, week_starts, *, retrospective=False):
        # Listing investigations explain gaps only. Never infer a historical
        # decision from the first row or a subsequent annual report.
        if self.kind == "listing":
            return retrospective and day < self.start
        if day < self.start or (not retrospective and day < self.available):
            return False
        if self.end and day >= self.end:
            if retrospective or day >= self.end_available:
                return False
        return self.kind == "withdrawal" or day not in week_starts


def first_sessions(days):
    # Use the whole exchange calendar, including sessions before entry.
    weeks = {}
    for day in sorted(days):
        weeks.setdefault(day.isocalendar()[:2], day)
    return set(weeks.values())


def disclosure(row, prefix):
    published = date.fromisoformat(row[prefix + "published"])
    available = date.fromisoformat(row[prefix + "available"])
    if available < published:
        raise ValueError("Availability precedes publication")
    return available


def parse(row, members):
    key = row["security_id"]
    kind = row["kind"]
    start = date.fromisoformat(row["start"])
    if kind not in ("listing", "weekly", "withdrawal") or key not in members:
        raise ValueError(f"Unknown restriction or security {kind} {key}")
    symbol, isin, _ = security_history.expected(members[key], key, start)
    if (symbol, isin) != (row["symbol"], row["isin"]):
        raise ValueError(f"Wrong restriction identity for {key} on {start}")
    if not row["source"].startswith("https://") or not row["evidence"] or not row["reference"]:
        raise ValueError("Incomplete restriction evidence")
    available = None
    if kind != "listing" or row["published"] or row["available"]:
        available = disclosure(row, "")
    end = end_available = None
    reference = row["reference"]
    if row["end"]:
        end = date.fromisoformat(row["end"])
        if kind == "listing" or end <= start:
            raise ValueError("Invalid restriction interval")
        end_available = disclosure(row, "end_")
        if (not row["end_reference"] or not row["end_evidence"]
                or not row["end_source"].startswith("https://")):
            raise ValueError("Missing exit evidence")
        reference += " / " + row["end_reference"]
    elif any(row[field] for field in row if field.startswith("end_")):
        raise ValueError("Exit evidence without an end date")
    return Rule(kind, start, available, end, end_available, reference)


def load(content, members):
    rules = defaultdict(list)
    reader = csv.DictReader(StringIO(content.decode("utf-8-sig")))
    required = {"security_id", "symbol", "isin", "kind", "start", "end"}
    for field in ("published", "available", "reference", "source", "evidence"):
        required.update((field, "end_" + field))
    headers = reader.fieldnames or []
    if len(set(headers)) != len(headers) or not required.issubset(headers):
        raise ValueError("Invalid restriction evidence headers")
    for row in reader:
        if None in row or None in row.values():
            raise ValueError("Malformed restriction evidence")
        rule = parse(row, members)
        rules[row["security_id"]].append(rule)
    if not rules:
        raise ValueError("Empty restriction evidence")
    for key, history in rules.items():
        history.sort(key=lambda rule: (rule.kind != "listing", rule.start))
        for previous, rule in zip(history, history[1:]):
            boundary = previous.end
            if previous.kind == "listing":
                boundary = previous.start
            if rule.kind == "listing" or not boundary or boundary > rule.start:
                raise ValueError(f"Overlapping restriction evidence for {key}")
    return rules
