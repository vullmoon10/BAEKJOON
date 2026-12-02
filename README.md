# BOJ REA

BOJ REA is the first reference adapter for the REA (Reverse Engineering Anything) architecture.

## Scope

- Collect BOJ step names and problem IDs/titles from the public step pages.
- Normalize them into REA data models.
- Generate one study notebook per problem.
- Optionally attach code cells from an existing local notebook collection by problem ID.

The collector intentionally stores problem metadata and canonical links, not full problem statements, examples, or images. Open the linked BOJ page to read the original statement.

## Quick start

Python 3.10+

```bash
python -m pip install -e .
python -m rea.adapters.boj --output ./BOJ_Study
```

Limit a test run:

```bash
python -m rea.adapters.boj --output ./BOJ_Study --max-steps 2 --max-problems 5
```

Attach existing solutions:

```bash
python -m rea.adapters.boj --output ./BOJ_Study --existing ./BAEKJOON_split
```

## Output

```text
BOJ_Study/
  catalog.json
  01_입출력과_사칙연산/
    1000_A더하기B/
      1000_A더하기B.ipynb
```

## Responsible collection

- Uses a descriptive User-Agent.
- Waits between requests (default: 1.5 seconds).
- Uses timeouts and bounded retries.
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

This is an initial reference implementation, not a production crawler. BOJ page markup can change; parser tests should be updated when that happens.
