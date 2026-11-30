# Contributing

To report a reproducible issue, include your Python version, the command, the expected result, the actual result and the smallest synthetic input that reproduces it. The included light-sensor generator makes an easy starting point. Keep personal, operational and third-party source data out of examples.

For a change, edit the dependency-free validator or its documentation, add a small regression case when behavior changes, and run the following from the repository root.

```sh
python -m unittest discover -s tests -v
python observation_qa.py check examples/light.csv --cadence-seconds 10
```

Describe the user-visible behavior in the pull request. For a format change, document compatibility for existing CSV and JSONL producers. Only contribute material you have the right to distribute under this repository's MIT license.
