"""Validate timestamped observation batches and summarize per-stream coverage."""
import argparse
import csv
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import re
import sys


COLUMNS = ("time_utc", "stream", "metric", "value", "unit", "quality")
LABEL = re.compile(r"[a-zA-Z][a-zA-Z0-9_.-]{0,63}")
UTC_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


class BatchError(ValueError):
    """A row breaks the documented observation contract."""


@dataclass
class Series:
    first: datetime
    last: datetime
    unit: str
    count: int = 0
    suspect: int = 0
    missing_slots: int = 0


def unfold(pairs):
    row = {}
    for key, value in pairs:
        if key in row:
            raise BatchError(f"duplicate JSON field {key!r}")
        row[key] = value
    return row


def records(path):
    with path.open(encoding="utf-8-sig", newline="") as source:
        if path.suffix.lower() == ".csv":
            reader = csv.DictReader(source, strict=True)
            if sorted(reader.fieldnames or []) != sorted(COLUMNS):
                raise BatchError("expected the six documented CSV columns")
            for row in reader:
                yield reader.line_num, row
        elif path.suffix.lower() == ".jsonl":
            for line_num, line in enumerate(source, 1):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line, object_pairs_hook=unfold)
                except ValueError as err:
                    raise BatchError(f"line {line_num}: {err}") from err
                yield line_num, row
        else:
            raise BatchError("file extension must be .csv or .jsonl")


def parse(row, csv_input):
    if not isinstance(row, dict) or set(row) != set(COLUMNS):
        raise BatchError("expected exactly the six observation fields")
    for key in ("stream", "metric", "unit"):
        if not isinstance(row[key], str) or not LABEL.fullmatch(row[key]):
            raise BatchError(f"invalid {key} label")
    if row["quality"] not in ("ok", "suspect"):
        raise BatchError("quality must be ok or suspect")
    timestamp = row["time_utc"]
    if not isinstance(timestamp, str) or not UTC_TIME.fullmatch(timestamp):
        raise BatchError("expected UTC time YYYY-MM-DDTHH:MM:SSZ")
    try:
        moment = datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError as err:
        raise BatchError("impossible calendar time") from err
    raw = row["value"]
    if not csv_input and type(raw) not in (int, float):
        raise BatchError("JSON value must be a number")
    try:
        value = float(raw)
    except (ValueError, TypeError, OverflowError) as err:
        raise BatchError("value must be a finite number") from err
    if not math.isfinite(value):
        raise BatchError("value must be a finite number")
    return moment


def summarize(path, cadence):
    """Treat the first sample in each stream and metric as its cadence anchor."""
    if type(cadence) is not int or cadence < 1:
        raise BatchError("cadence must be a positive integer in seconds")
    series = {}
    total = 0
    for line, row in records(path):
        try:
            moment = parse(row, path.suffix.lower() == ".csv")
            key = (row["stream"], row["metric"])
            bucket = series.get(key)
            if bucket is None:
                bucket = Series(moment, moment, row["unit"])
                series[key] = bucket
            else:
                if row["unit"] != bucket.unit:
                    raise BatchError("unit changed within a series")
                difference = int((moment - bucket.last).total_seconds())
                if difference <= 0:
                    raise BatchError("timestamp duplicated or reversed within series")
                slots, remainder = divmod(difference, cadence)
                if remainder:
                    raise BatchError("time lies off the requested cadence grid")
                bucket.missing_slots += slots - 1
                bucket.last = moment
            bucket.count += 1
            bucket.suspect += int(row["quality"] == "suspect")
            total += 1
        except BatchError as err:
            raise BatchError(f"line {line}: {err}") from err
    if total == 0:
        raise BatchError("file contains no observations")
    groups = []
    for (stream, metric), bucket in sorted(series.items()):
        expected = bucket.count + bucket.missing_slots
        groups.append(dict(stream=stream, metric=metric, unit=bucket.unit,
                           first_utc=bucket.first.strftime("%Y-%m-%dT%H:%M:%SZ"),
                           last_utc=bucket.last.strftime("%Y-%m-%dT%H:%M:%SZ"),
                           observed=bucket.count, expected=expected, missing=bucket.missing_slots,
                           suspect=bucket.suspect, coverage_percent=round(100*bucket.count/expected, 2)))
    return dict(format_version=1, cadence_seconds=cadence, rows=total, series=groups)


def demo(destination):
    """Generate two fictional light sensors and one intentional gap."""
    start = datetime(2030, 4, 1, 12, tzinfo=timezone.utc)
    with destination.open("x", encoding="utf-8", newline="") as target:
        if destination.suffix.lower() == ".csv":
            writer = csv.DictWriter(target, COLUMNS)
            writer.writeheader()
            write = writer.writerow
        else:
            def write(row):
                target.write(json.dumps(row) + "\n")
        for index in range(5):
            for stream in ("demo-east", "demo-west"):
                if stream == "demo-west" and index == 2:
                    continue
                write(dict(time_utc=(start + timedelta(seconds=10*index)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                           stream=stream, metric="illuminance", value=200+3*index, unit="lux",
                           quality="suspect" if index==3 and stream=="demo-east" else "ok"))


def main(args=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="validate a batch and print a JSON summary")
    check.add_argument("file", type=Path)
    check.add_argument("--cadence-seconds", type=int, required=True)
    generate = commands.add_parser("demo", help="create a new synthetic .csv or .jsonl file")
    generate.add_argument("file", type=Path)
    options = parser.parse_args(args)
    try:
        if options.command == "check":
            print(json.dumps(summarize(options.file, options.cadence_seconds), indent=2))
        else:
            if options.file.suffix.lower() not in (".csv", ".jsonl"):
                raise BatchError("demo output requires a .csv or .jsonl file")
            demo(options.file)
        return 0
    except (BatchError, OSError, UnicodeError, csv.Error) as err:
        print(str(err), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
