"""CLI: python -m nx_tools.validate_pack PACK_DIR"""
import argparse
import json
import sys
from pathlib import Path

from .pack_ref import validate


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Validate an nx.pack directory.")
    parser.add_argument("pack_dir", type=Path)
    pack_dir = parser.parse_args(argv).pack_dir
    errors = validate(pack_dir)
    if errors:
        print("\n".join(errors))
        return 1
    chunks = json.loads((pack_dir / "manifest.json").read_bytes())["chunks"]
    print(f"{'tier':<10}{'chunks':>8}{'stored bytes':>16}{'raw bytes':>16}")
    for tier in ("overview", "map", "detail"):
        in_tier = [c for c in chunks if c["tier"] == tier]
        print(f"{tier:<10}{len(in_tier):>8}{sum(c['length'] for c in in_tier):>16}{sum(c['raw_length'] for c in in_tier):>16}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
