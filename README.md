# Observation QA

A small, offline tool for checking timestamped measurements from instruments or simulators. Give it a CSV or JSONL batch and its expected sampling cadence. It validates the records and reports completeness and quality flags for each stream and metric.

## What PTADSP is and who this is for

PTADSP is the **Precision Transboundary Animal Disease Surveillance Platform**. Surveillance work of that kind depends on readings from sensors, field instruments and simulations arriving on schedule and being trustworthy before anyone draws conclusions from them.

This repository holds a small, self-contained piece of that work: a checker for those readings. It is for people who collect timestamped measurements and want a quick, repeatable answer to three questions before they use a batch: is the file well formed, which time slots are missing, and how many readings did the source itself flag as suspect. It runs on a laptop with plain Python, needs no network or accounts, and prints a JSON report that a script or a person can read. It checks data quality only; it does not detect or diagnose disease.

## Install

Install from a clone to get the `observation-qa` command:

```sh
python -m pip install .
observation-qa check examples/light.csv --cadence-seconds 10
```

You can also run the script directly without installing, as shown below.

## First run

Use Python 3.10 or later. The tool uses the standard library.

```sh
python observation_qa.py check examples/light.csv --cadence-seconds 10
python observation_qa.py demo my-example.jsonl
python observation_qa.py check my-example.jsonl --cadence-seconds 10
python -m unittest discover -s tests -v
```

The sample has nine fictional illuminance measurements. The east instrument supplies all five slots and marks one value suspect. The west instrument supplies four of five slots, for 80% coverage. The generator creates a new output file and refuses to overwrite an existing file.

## Observation contract

Use exactly these six fields. Each nonempty JSONL file contains one object per line. A CSV file has a single header, in any column order. Both formats accept UTF-8 and an optional byte-order mark.

| Field | Meaning |
| --- | --- |
| `time_utc` | UTC calendar time at whole-second precision, e.g. `2030-04-01T12:00:00Z`. |
| `stream` | Pseudonymous instrument or simulator label, e.g. `demo-west`. |
| `metric` | Measurement name such as `illuminance`. |
| `value` | Finite numeric measurement. JSONL uses a JSON number. |
| `unit` | Stable label for the unit within a series, e.g. `lux`. |
| `quality` | Source assessment, either `ok` or `suspect`. |

Stream, metric and unit labels start with an ASCII letter and may contain letters, digits, underscores, hyphens or periods, up to 64 characters. Keep one unit for each stream/metric pair. Observations within a pair must advance in time; records from different pairs may interleave.

## Reading the report

The first observed timestamp anchors the sampling grid for each pair. Subsequent timestamps must land on this grid. The tool counts whole missing slots between successive records. Coverage is the percentage of expected slots containing a record from the first through the last timestamp, inclusive. A suspect record contributes to coverage and to the suspect count. A completely silent stream and missing time outside a series' observed span require an independent schedule to detect.

The `check` command prints a JSON report on success. The CLI returns 0 for valid input, 1 for validation or file errors, and 2 for invalid command syntax. Missing slots or suspect rows are reportable conditions in a valid batch. Consumers can apply their own policy to the summary. The checker performs no network access and retains one accumulator per stream/metric pair.

## Contributing and license

Use the [contribution guide](CONTRIBUTING.md) for changes to the contract or tests. The newly authored tools, examples and documentation in this repository are licensed under the [MIT License](LICENSE).
