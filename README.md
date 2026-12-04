# BOJ REA

BOJ REA is the first reference adapter for the REA (Reverse Engineering Anything) architecture.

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


## Standalone desktop app (REA.py)

The repository also provides a single-file desktop application. It uses only the Python standard library; install packages are not required.

Requirements: Python 3.10+ with Tkinter.

```powershell
py -3 REA.py
```

Choose the folder containing your BOJ `.ipynb` collection, or import a ZIP. REA scans recursively and matches a problem by notebook metadata, BOJ URL, heading, or filename. Use **저장 + 채점** to write the edited solution into the notebook's solution cell, clear stale cell outputs, and run its local test cases. A folder of matching `.in`/`.out` files can be imported in one operation. **전체 채점** runs all loaded problems.

Useful command-line checks:

```powershell
py -3 REA.py --self-test
py -3 REA.py --scan .\\BOJ_Study
```

The local judge supports token-based comparison (BOJ-style whitespace handling) or exact comparison, per-problem time/memory/output limits, and per-test verdict history. POSIX uses resource limits; Windows uses a Job Object memory cap when the host permits it, with private-memory polling as a fallback on managed systems that block nested Job Objects. In fallback mode the limit measures the submitted Python process, not any child processes. GitHub publishing is optional: enable **저장 시 GitHub 원격 반영** only when the notebook is inside a Git repository with an `origin` remote and your Git credential helper is configured. It commits the selected notebook on the current branch and never force-pushes; remote conflicts or missing permissions leave the local notebook intact.

**Important:** REA does not submit to the BOJ online judge or access BOJ account credentials. It grades only against the local test cases you provide. Running code is not a hardened security sandbox, so only run code you trust.
