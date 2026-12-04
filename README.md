# BOJ REA

BOJ REA is the first reference adapter for the REA (Reverse Engineering Anything) architecture.

## Notebook bundle

The distributable `BOJ-Study-full.zip` is the complete notebook collection. Official BOJ step 5 (문자열, 11 problems) is merged into this archive, not kept only as a separate folder. The workflow also writes an identical `study.zip` compatibility copy and verifies both archives contain the complete 5-step catalog.

- [Download BOJ-Study-full.zip](https://github.com/vullmoon10/BAEKJOON/raw/refs/heads/rea/boj-local-judge/BOJ-Study-full.zip)
- [Download study.zip](https://github.com/vullmoon10/BAEKJOON/raw/refs/heads/rea/boj-local-judge/study.zip)

## Scope

- Collect BOJ step names and problem IDs/titles from the public step pages.
- Normalize them into REA data models.
- Generate one study notebook per problem.
- Optionally attach code cells from an existing local notebook collection by problem ID.
- Write a machine-readable `catalog.json` containing collected metadata and solution mappings.
- Run Python solutions against local test files with time, memory, and output limits.

The collector intentionally stores public step-page metadata and canonical links, not full problem statements, examples, or images. Open the linked BOJ page to read the original statement.

## Requirements

- Python 3.10+
- Network access to `www.acmicpc.net` for live collection
- Python local judge: Python 3.10+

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

## Local judge

The initial judge executes Python solutions. Create a test directory with matching `.in` and `.out` files:

```text
tests/
  sample.in
  sample.out
  edge.in
  edge.out
```

Run:

```bash
python -m rea.judge ./solution.py --tests ./tests \
  --time-limit 2 --memory-limit 256 --output-limit 16
```

- Time limit: wall-clock seconds per test (default 2).
- Memory limit: MiB per solution process (default 256). Enforced with POSIX address-space limits or a Windows Job Object.
- Output limit: MiB of stdout per test (default 16).
- Verdicts: `AC`, `WA`, `TLE`, `MLE` (where the OS reports a memory-limit kill), `OLE`, `RE`, `CE`, and judge/configuration errors.
- Output comparison ignores differences in whitespace by comparing whitespace-separated tokens. Problems requiring special floating-point or custom checking need a custom checker (not included yet).

Example:

```bash
python -m rea.judge ./solution.py --tests ./tests
```

**Security note:** this is a personal local checker, not a hardened hostile-code sandbox. Run only code you trust. OS-level limits do not prevent every form of system access.

## Existing notebook protection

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

Local Judge
  ├── Python syntax check
  ├── isolated subprocess execution
  ├── time / memory / output limits
  └── verdict and report
```

This is the initial BOJ reference implementation. BOJ page markup can change; parser tests should be updated when that happens.

## Tests

Run the test suite locally:

```bash
python -m pip install -e . pytest
pytest -q
```

GitHub Actions runs the unit suite and a bounded live smoke test (one step, up to five problems). The smoke test is not a full-catalog collection.


## REA Desktop (single-file application)

A standalone Tkinter desktop app is also available in `REA.py`. It uses only the Python standard library for local judging and notebook management.

Run:

```bash
python REA.py
```

Run its built-in regression checks:

```bash
python REA.py --self-test
```

The desktop app can open an existing notebook folder or ZIP archive, read the REA `catalog.json` format, find notebooks by BOJ problem ID, edit and save the solution cell, watch external notebook changes, run local test cases, and keep case-by-case history in SQLite.

It also includes **BOJ problem search and one-click notebook creation**. Use **BOJ 문제 검색·추가** in the toolbar to search public problem metadata by number, Korean title, or solved.ac query syntax. Select a result to create a minimal `.ipynb` in the active notebook folder (or the app-managed `%LOCALAPPDATA%/REA/notebooks` folder when no suitable folder is open). This uses the public solved.ac search API; it does not download or reproduce problem statements. The notebook contains the canonical BOJ link and an editable solution cell.

The toolbar's **자가 진단** button runs the built-in regression tests and displays their output inside the app. The same test can still be run from a terminal with `python REA.py --self-test`.

### Automatic publishing policy

- Saving a solution triggers local judging.
- GitHub publishing is allowed only when every configured local test passes (AC), Git sync is enabled, and the exact saved source is the source that passed.
- Automatic publishing is restricted to the `rea/boj-local-judge` branch. The `main` branch is never used by this workflow.
- Git must be installed and the notebook folder must be inside a clone with an authenticated `origin` remote. GitHub authentication is handled by the user's Git credential manager; REA does not ask for or store a password or token.
- A Git push failure is reported; REA does not force-push or overwrite remote history.

### BOJ submission handoff

The BOJ button opens the official submission form after confirmation. If optional Playwright is installed, REA can open a persistent local browser profile, wait for the user's own BOJ login, and prefill the source and Python 3 language when the page exposes those controls. The user must review the form and press BOJ's final Submit button manually. REA does not automate CAPTCHA or submit on the user's behalf. The submission-status button opens BOJ's public status page for that problem.

Optional browser helper:

```bash
python -m pip install playwright
python -m playwright install chromium
```

Without Playwright, REA copies the source to the clipboard and opens the official submission page.

### Important judging limits

- Local AC means the solution passed the test cases configured in REA; it is not a guarantee of BOJ AC because hidden tests are not available locally.
- POSIX memory enforcement uses OS resource limits. Windows uses a Job Object when available and process-memory monitoring as a fallback.
- This is a personal local runner, not a hardened sandbox for hostile code. Run only code you trust.
