# Invented test scenarios

All match metadata, players, event timelines, counters and unit definitions are
invented by `tools/generate_fixtures.py`. No replay or API response is an input. Game unit names and the map name are public game vocabulary; numerical
properties are deliberately simplified test values, not a game balance reference.

Regenerate from the repository root:

```
python -m tools.generate_fixtures tests/fixtures
```

The generator accepts only an output directory. Decoded JSON output and gzip headers are deterministic. Compressed bytes may
differ between zlib versions; reproducibility compares the full decoded payload. Short, full and Geo scenarios exercise unavailable checkpoints, team
death, economy, roles, self-destruct, constructor hand-off and self-tech behavior.
The full-match golden table detects changes after regeneration; independent metric
unit tests and hand-calculated synthetic expectations establish correctness.
Never regenerate the golden table merely to silence a metric failure.

`playbooks/` holds three invented playbooks written by hand (not generated); they
exist only so the parser and grader tests have realistic files to read.
