"""Write specs/fixtures/cjson/vectors.json from the reference canonical_json.

Run from tools/py: uv run python -m nx_tools.make_cjson_vectors
"""
import hashlib
import json
from pathlib import Path

from .descriptor import canonical_json

OUT = Path(__file__).resolve().parents[3] / "specs" / "fixtures" / "cjson" / "vectors.json"

INPUTS = [
    '{"b":1,"a":2}',
    '{"a":[3,{"z":null,"y":true}]}',
    r'{"s":"\u001f\"\\/"}',
    '{"é":"ü","e":"x"}',
    '{"n":12}',
    "[]",
    r'{"k":"line\nbreak\ttab"}',
]
BAD = ["1.5", "1e3", "-12"]


def vector(text: str) -> dict:
    canonical = canonical_json(json.loads(text))
    return {
        "input": text,
        "canonical": canonical.decode("utf-8"),
        "sha256": hashlib.sha256(canonical).hexdigest(),
    }


def main() -> None:
    for text in BAD:
        try:
            canonical_json(json.loads(text))
        except ValueError:
            continue
        raise SystemExit(f"the reference accepted {text}")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc = {"vectors": [vector(t) for t in INPUTS], "bad": BAD}
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
