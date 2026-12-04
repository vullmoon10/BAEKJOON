import argparse
from pathlib import Path

from rea.adapters.boj.client import BojClient
from rea.adapters.boj.notebooks import export_notebooks
from rea.core.pipeline import write_catalog


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Collect BOJ step metadata and generate study notebooks."
    )
    parser.add_argument("--output", type=Path, default=Path("BOJ_Study"))
    parser.add_argument("--existing", type=Path, default=None)
    parser.add_argument("--max-steps", type=int, default=None)
    parser.add_argument("--max-problems", type=int, default=None)
    parser.add_argument("--delay", type=float, default=1.5)
    parser.add_argument("--timeout", type=float, default=15.0)
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace generated notebooks that already exist (default: preserve them).",
    )
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    if args.delay < 0:
        parser.error("--delay must be zero or greater")
    if args.timeout <= 0:
        parser.error("--timeout must be greater than zero")
    if args.max_steps is not None and args.max_steps < 0:
        parser.error("--max-steps must be zero or greater")
    if args.max_problems is not None and args.max_problems < 0:
        parser.error("--max-problems must be zero or greater")

    client = BojClient(delay=args.delay, timeout=args.timeout)
    collection = client.collect(
        max_steps=args.max_steps,
        max_problems=args.max_problems,
    )
    count = export_notebooks(
        collection.steps,
        args.output,
        existing_dir=args.existing,
        overwrite=args.overwrite,
    )
    # Export first: this populates each problem's existing_solution_paths
    # before the Catalog is serialized.
    write_catalog(collection, args.output)

    print(f"Steps: {len(collection.steps)}")
    print(f"Problems collected: {collection.to_dict()['problem_count']}")
    print(f"Notebooks created/updated: {count}")
    print(f"Output: {args.output.resolve()}")


if __name__ == "__main__":
    main()
