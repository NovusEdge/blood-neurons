"""Write specs/fixtures/descriptor/canonical_cases.json: python -m nx_tools.make_canonical_cases OUT"""
import json
import sys
from pathlib import Path

from .descriptor import MAX_INT, canonical_json

CASES = {
    "key order": {"b": 1, "B": 2, "a": 3, "_": 4},
    # A UTF-16 code unit sort puts U+1F600 first.
    "keys above U+FFFF": {"\U0001f600": 2, "\uff01": 1},
    "escapes": {"s": "\x1f \" \\ / \n \t \x7f \u2028 \u00e9"},
    "every control character": "".join(map(chr, range(32))),
    "nested": {"z": [[], {}, [{"b": [True, False, None], "a": {"d": [1], "c": ""}}]]},
    "integer bounds": [0, MAX_INT],
}


def main(out):
    cases = [{"name": name, "input": value, "canonical_hex": canonical_json(value).hex()}
             for name, value in CASES.items()]
    # ASCII escapes keep the invisible input characters readable in the file.
    Path(out).write_text(json.dumps(cases, indent=2) + "\n", encoding="ascii")


if __name__ == "__main__":
    main(sys.argv[1])
