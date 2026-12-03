import argparse
from pathlib import Path

from rea.judge.runner import run_suite


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run a Python solution against local .in/.out tests with time and memory limits."
    )
    parser.add_argument("source", type=Path, help="Python solution file")
    parser.add_argument("--tests", type=Path, required=True, help="Directory containing matching name.in/name.out files")
    parser.add_argument("--time-limit", type=float, default=2.0, help="Wall-clock limit per test in seconds (default: 2)")
    parser.add_argument("--memory-limit", type=int, default=256, help="Memory limit per process in MiB (default: 256)")
    parser.add_argument("--output-limit", type=int, default=16, help="Maximum stdout size in MiB (default: 16)")
    args = parser.parse_args()
    if args.time_limit <= 0 or args.memory_limit <= 0 or args.output_limit <= 0:
        parser.error("all resource limits must be greater than zero")
    try:
        results = run_suite(
            args.source, args.tests,
            time_limit=args.time_limit,
            memory_limit_mb=args.memory_limit,
            output_limit_mb=args.output_limit,
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    for result in results:
        suffix = f" — {result.message}" if result.message else ""
        print(f"{result.case}: {result.verdict} ({result.elapsed_seconds:.3f}s, memory cap {result.memory_limit_mb} MiB){suffix}")
    accepted = sum(result.verdict == "AC" for result in results)
    print(f"\nResult: {accepted}/{len(results)} passed")
    raise SystemExit(0 if accepted == len(results) else 1)


if __name__ == "__main__":
    main()
