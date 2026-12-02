import argparse
from pathlib import Path

from rea.adapters.boj.client import BojClient
from rea.adapters.boj.notebooks import export_notebooks
from rea.core.pipeline import write_catalog


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Collect BOJ step metadata and generate study notebooks."
    )
    parser.add_argument("--output", type=Path, default=Path("BOJ_Study"))
    parser.add_argument("--existing", type=Path, default=None)
    parser.add_argument("--max-steps", type=int, default=None)
    parser.add_argument("--max-problems", type=int, default=None)
    parser.add_argument("--delay", type=float, default=1.5)
    args = parser.parse_args()

    client = BojClient(delay=args.delay)
    collection = client.collect(
        max_steps=args.max_steps,
        max_problems=args.max_problems,
    )
    write_catalog(collection, args.output)
    count = export_notebooks(
        collection.steps, args.output, args.existing
    )
    print(f"Steps: {len(collection.steps)}")
    print(f"Problems/notebooks: {count}")
    print(f"Output: {args.output.resolve()}")


if __name__ == "__main__":
    main()
