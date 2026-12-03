# BOJ REA

BOJ REA is the first reference adapter for the REA (Reverse Engineering Anything) architecture.

## Scope

- Collect BOJ step names and problem IDs/titles from the public step pages.
- Normalize them into REA data models.
- Generate one study notebook per problem.
- Optionally attach code cells from an existing local notebook collection by problem ID.
- Write a machine-readable `catalog.json` containing collected metadata and solution mappings.

The collector intentionally stores public step-page metadata and canonical links, not full problem statements, examples, or images. Open the linked BOJ page to read the original statement.

## Requirements

- Python 3.10+
- Network access to `www.acmicpc.net` for live collection

## Quick start

Install:

```bash
python -m pip install -e .
```

Collect BOJ steps:

```bash
python -m rea.adapters.boj --output ./BOJ_Study
```

Limit a test run:

```bash
python -m rea.adapters.boj --output ./BOJ_Study --max-steps 1 --max-problems 5
```

Attach existing solutions:

```bash
python -m rea.adapters.boj \
  --output ./BOJ_Study \
  --existing ./BAEKJOON_split
```

Configure request timing:

```bash
python -m rea.adapters.boj \
  --output ./BOJ_Study \
  --delay 1.5 \
  --timeout 20
```

### Existing notebook protection

Existing generated notebooks are preserved by default. If a target notebook already exists, the exporter leaves it untouched.

To explicitly regenerate and replace existing generated notebooks:

```bash
python -m rea.adapters.boj --output ./BOJ_Study --overwrite
```

Use `--overwrite` carefully: edits made directly inside generated notebooks will be replaced.

## CLI options

| Option | Default | Description |
|---|---:|---|
| `--output` | `./BOJ_Study` | Output directory |
| `--existing` | none | Existing notebook directory to map by problem ID |
| `--max-steps` | all | Maximum number of BOJ steps to collect |
| `--max-problems` | all | Maximum total number of problems to collect |
| `--delay` | `1.5` seconds | Minimum interval between HTTP requests (the client enforces at least 0.5 seconds) |
| `--timeout` | `15` seconds | HTTP request timeout |
| `--overwrite` | off | Replace existing generated notebooks |

Negative collection limits and invalid timing values are rejected.

## Output

```text
BOJ_Study/
  catalog.json
  01_입출력과_사칙연산/
    1000_A더하기B/
      1000_A더하기B.ipynb
```

The Catalog is regenerated on each run. Notebook files are preserved unless `--overwrite` is supplied.

## Responsible collection

- Uses a descriptive User-Agent.
- Waits between requests (default: 1.5 seconds; minimum: 0.5 seconds).
- Uses configurable timeouts and bounded retries.
- Does not attempt login, CAPTCHA bypass, or access-control circumvention.
- Does not bulk-copy copyrighted statement text or images.

## Architecture

```text
REA Core
  ├── normalized models
  ├── adapter protocol
  ├── collection pipeline
  └── notebook exporter

BOJ Adapter
  ├── step-page client
  ├── HTML parser
  └── BOJ-specific mapping
```

This is the initial BOJ reference implementation. BOJ page markup can change; parser tests should be updated when that happens.

## Tests

Run the test suite locally:

```bash
python -m pip install -e . pytest
pytest -q
```

GitHub Actions runs the unit suite and a bounded live smoke test (one step, up to five problems). The smoke test is not a full-catalog collection.
