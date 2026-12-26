"""CLI: python -m nx_tools.validate_dataset <dir>. Prints each broken rule; exit 1 if any."""
import sys

from .dataset import validate


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: python -m nx_tools.validate_dataset <dataset-dir>", file=sys.stderr)
        return 2
    errors = validate(argv[0])
    for error in errors:
        print(error)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
