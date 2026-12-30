# BOJ REA

BOJ REA is the first reference adapter for the REA (Reverse Engineering Anything) architecture.

## Notebook bundle

The distributable `BOJ-Study-full.zip` is the single source of truth for the complete notebook collection, including official BOJ step 5 (문자열, 11 problems). There is no separate step-5 folder or merge step. REA reads the stage metadata from the archive's `catalog.json` and provides a stage filter in its desktop interface.

- [Download BOJ-Study-full.zip](https://github.com/vullmoon10/BAEKJOON/raw/refs/heads/Local-BOJ-Checkpoint/BOJ-Study-full.zip)

## Scope

- Collect BOJ step names and problem IDs/titles from the public step pages.
- Normalize them into REA data models.
- Generate one study notebook per problem.
- Optionally attach code cells from an existing local notebook collection by problem ID.
- Write a machine-readable `catalog.json` containing collected metadata and solution mappings.
- Run Python solutions against local test files with time, memory, and output limits.

The collector intentionally stores public step-page metadata and canonical links, not full problem statements, examples, or images. Open the linked BOJ page to read the original statement.

## Browser Edition (recommended)

REA includes a browser-based workspace in `index.html`. It is distributed with the repository source ZIP, so no desktop GUI installation is required.

### Start

1. Download the [Local-BOJ-Checkpoint ZIP archive](https://github.com/vullmoon10/BAEKJOON/archive/refs/heads/Local-BOJ-Checkpoint.zip).
2. Extract the archive.
3. Open `index.html` in a modern browser.
4. Choose **ZIP 열기** and load `BOJ-Study-full.zip`, or choose **폴더 열기** and select an extracted notebook folder.
5. Select a problem, edit its solution cell, add sample/custom input-output cases, and run the local checks.
6. Choose **수정본 ZIP 내보내기** to export the edited notebook collection.

The browser edition uses JSZip and Pyodide from public CDNs. An internet connection is required to load those libraries and the Python runtime. Once loaded, the Python solution code runs in the browser through Pyodide; it is not submitted to BOJ.

### Browser edition limitations

- This is a client-side learning tool, not a server-hosted multi-user service.
- Browser execution does not provide the same OS-level CPU, memory, and process isolation as the Python CLI judge.
- Browser execution runs in a dedicated Web Worker. Each test has a 2-second wall-clock limit; a timeout terminates the worker and stops the remaining cases in that run.
- Standard output is capped at 1 MiB per test. The browser runner does not provide OS-level memory isolation, so memory-intensive code can still affect browser resource usage. Run only code you trust.
- Local test AC means only that the configured cases passed; it does not guarantee BOJ AC.
- Test cases are stored in the browser's local storage by problem ID. Exported ZIPs contain notebook edits and archive files, not browser-local test-case storage.
- ZIP import/export preserves non-notebook files as well as notebooks and catalog metadata.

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

### Local-only verification policy

- REA saves solutions to the selected local notebook and runs the configured local test cases.
- Automatic GitHub commit/push after an AC result is disabled and removed from the desktop workflow.
- BOJ submission-form preparation and submission-status shortcuts are removed. REA does not submit code to BOJ.
- GitHub remains the source repository for project development, but solution verification does not publish user solutions.
- Local test results are stored in the app's SQLite history.

### Local verification workflow

1. Select a problem from the loaded notebook collection.
2. Edit the solution cell and save it locally.
3. Run the configured sample and custom test cases.
4. Review per-case verdicts, execution time, and history.
5. Add public BOJ examples or custom edge cases to improve local coverage.

### Important judging limits

- Local AC means the solution passed the test cases configured in REA; it is not a guarantee of BOJ AC because hidden tests are not available locally.
- POSIX memory enforcement uses OS resource limits. Windows uses a Job Object when available and process-memory monitoring as a fallback.
- This is a personal local runner, not a hardened sandbox for hostile code. Run only code you trust.
