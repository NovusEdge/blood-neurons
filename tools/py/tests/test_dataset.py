import hashlib
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.ipc as ipc
import pyarrow.parquet as pq
import pytest

from nx_tools import dataset as DS
from nx_tools.make_tiny_dataset import build

FIXTURE = Path(__file__).resolve().parents[3] / "specs" / "fixtures" / "dataset" / "tiny"


@pytest.fixture
def root(tmp_path):
    out = tmp_path / "tiny"
    build(out)
    return out


def read(root, rel):
    return ipc.open_file(root / rel).read_all()


def rewrite(root, rel, table):
    """Replace a shard and keep the manifest's hash and row count in step, so only the content is wrong."""
    rows, digest = DS.write_table(root, rel, table)
    manifest = json.loads((root / "manifest.json").read_text())
    for shard in manifest["shards"]:
        if shard["path"] == rel:
            shard["rows"], shard["sha256"] = rows, digest
    DS.write_manifest(root, manifest)


def with_column(table, name, values):
    i = table.schema.get_field_index(name)
    return table.set_column(i, table.schema.field(i), pa.array(values, table.schema.field(i).type))


def test_tiny_dataset_validates(root):
    assert DS.validate(root) == []


def test_validator_catches_link_outside_window(tmp_path):
    out = tmp_path / "tiny"
    build(out, bad_link=True)
    assert any("link_window" in e for e in DS.validate(out))


def test_validator_catches_hash_mismatch(root):
    p = root / "tables" / "vocab.arrow"
    p.write_bytes(p.read_bytes() + b"\0")
    assert any("sha256" in e for e in DS.validate(root))


@pytest.mark.parametrize(
    "rel, column, value, rule",
    [
        ("tables/links/L00.arrow", "weight", -0.5, "weight"),
        ("tables/links/L00.arrow", "sign", 0, "sign"),
        ("tables/links/L00.arrow", "target", 16, "target"),
        ("tables/lens/L00.arrow", "pole", 2, "pole"),
        ("tables/lens/L00.arrow", "token", 32, "vocab_size"),
        ("tables/lens/L00.arrow", "neuron", 8, "shard"),
    ],
)
def test_validator_catches_bad_value(root, rel, column, value, rule):
    table = read(root, rel)
    values = table[column].to_pylist()
    values[-1] = value
    rewrite(root, rel, with_column(table, column, values))
    errs = DS.validate(root)
    assert any(e.startswith(rel) and rule in e for e in errs), errs


@pytest.mark.parametrize("rel, column, value, rule", [
    ("tables/lens/L00.arrow", "score", float("nan"), "score"),
    ("tables/stats/L00.arrow", "value", float("inf"), "finite"),
])
def test_validator_catches_non_finite_floats(root, rel, column, value, rule):
    table = read(root, rel)
    values = table[column].to_pylist()
    values[-1] = value
    rewrite(root, rel, with_column(table, column, values))
    assert any(e.startswith(rel) and rule in e for e in DS.validate(root))


def test_validator_catches_a_boolean_stat_that_is_neither_0_nor_1(root):
    rel = "tables/stats/L00.arrow"
    table = read(root, rel)
    values = table["value"].to_pylist()
    values[table["stat"].to_pylist().index("supported_BH")] = 0.5
    rewrite(root, rel, with_column(table, "value", values))
    assert any("supported_BH must be 0 or 1" in e for e in DS.validate(root))


def test_validator_checks_enum_values_against_their_labels(root):
    manifest = json.loads((root / "manifest.json").read_text())
    # steer_kl holds fractions, so treating it as an enum breaks every row.
    manifest["enums"] = {"steer_kl": ["low", "high"]}
    DS.write_manifest(root, manifest)
    assert any("enum labels" in e for e in DS.validate(root))


@pytest.mark.parametrize("rel, source, target, kind", [
    # The writer of L01 keeps the pair backwards: the later neuron as source.
    ("tables/links/L01.arrow", 8, 0, "weights_only"),
    ("tables/links/L00.arrow", 1, 0, "routing_weighted"),
])
def test_validator_catches_a_link_written_backwards(root, rel, source, target, kind):
    link = {"source": source, "target": target, "sign": 1, "weight": 0.5, "kind": kind}
    rewrite(root, rel, pa.Table.from_pylist([link], schema=DS.SCHEMAS["links"]))
    assert f"{rel}: direction: source {source} must be below target {target}" in DS.validate(root)


def test_validator_catches_a_shard_listed_twice(root):
    manifest = json.loads((root / "manifest.json").read_text())
    manifest["shards"].append(next(s for s in manifest["shards"] if s["table"] == "links"))
    DS.write_manifest(root, manifest)
    assert any("listed twice" in e for e in DS.validate(root))


def test_validator_requires_the_descriptor_hash(root):
    descriptor = json.loads((root / "descriptor.json").read_text())
    del descriptor["meta"]["hash"]
    (root / "descriptor.json").write_text(json.dumps(descriptor))
    assert any("meta.hash is missing" in e for e in DS.validate(root))


def test_validator_names_a_column_written_as_nullable(root):
    rel = "tables/neurons/L00.arrow"
    table = read(root, rel)
    loose = pa.schema([field.with_nullable(True) if field.name == "layer" else field for field in table.schema])
    rewrite(root, rel, table.cast(loose))
    assert f"{rel}: schema: column layer: nullable is True, expected False" in DS.validate(root)


@pytest.mark.parametrize("rel", ["tables/lens/L00.arrow", "tables/links/L00.arrow", "tables/stats/L00.arrow"])
def test_validator_catches_unsorted_rows(root, rel):
    table = read(root, rel)
    rewrite(root, rel, table.take(pc.sort_indices(table["neuron" if "neuron" in table.schema.names else "source"], sort_keys=[("", "descending")])))
    assert any(e.startswith(rel) and "sort" in e for e in DS.validate(root))


@pytest.mark.parametrize("rel", ["manifest.json", "descriptor.json", "tables/lenses.arrow", "arrays/layout/L00.safetensors"])
def test_unreadable_file_is_an_error_string(root, rel):
    (root / rel).write_bytes(b"{")
    errs = DS.validate(root)
    assert any(e.startswith(rel) for e in errs), errs


def test_unknown_table_is_only_hash_checked(root):
    (root / "tables" / "rollouts.arrow").write_bytes(b"not arrow")
    manifest = json.loads((root / "manifest.json").read_text())
    shard = dict(manifest["shards"][0], table="rollouts", path="tables/rollouts.arrow")
    shard["sha256"] = hashlib.sha256(b"not arrow").hexdigest()
    manifest["shards"].append(shard)
    DS.write_manifest(root, manifest)
    assert DS.validate(root) == []


def test_moe_shards_are_per_expert(tmp_path):
    """Expert blocks share a layer, so paths and id bounds have to follow the group."""
    text = (FIXTURE.parents[1] / "descriptor" / "moe_min.json").read_bytes()
    descriptor = json.loads(text)
    (tmp_path / "descriptor.json").write_bytes(text)
    digest = descriptor["meta"]["hash"]
    provenance = dict.fromkeys(DS.PROVENANCE_KEYS) | {"schema": DS.SCHEMA, "descriptor_hash": digest}
    shards = []

    def listed(table, layer, group, written):
        path = DS.shard_path(table, layer, None if table in DS.MODEL_TABLES else group)
        shards.append({"table": table, "layer": layer, "group": group, "path": path,
                       "rows": written[0], "sha256": written[1], "provenance": provenance})

    for name in DS.MODEL_TABLES:
        listed(name, 0, 0, DS.write_table(tmp_path, DS.shard_path(name), DS.SCHEMAS[name].empty_table()))
    for r in descriptor["addressing"]["ranges"]:
        n, layer, group = r["count"], r["layer"], r["group"]
        rows = [{"neuron": r["id_base"] + i, "layer": layer, "group": group, "index": i, "kind": r["kind"]}
                for i in range(n)]
        table = pa.Table.from_pylist(rows, schema=DS.SCHEMAS["neurons"])
        listed("neurons", layer, group, DS.write_table(tmp_path, DS.shard_path("neurons", layer, group), table))
        listed("layout", layer, group, DS.write_layout(tmp_path, layer, [[0.5, 0.5]] * n, method="t", group=group))
    DS.write_manifest(tmp_path, {"schema": DS.SCHEMA, "descriptor_hash": digest, "params": {"link_window": 1},
                                 "enums": {}, "shards": shards, "sources": []})
    assert (tmp_path / "tables" / "neurons" / "L01G001.arrow").is_file()
    assert DS.validate(tmp_path) == []


def test_parquet_mirror_matches_arrow(root):
    a = read(root, "tables/lens/L00.arrow")
    b = pq.read_table(root / "mirror" / "parquet" / "tables" / "lens" / "L00.parquet")
    assert a.equals(b.cast(a.schema))


def test_committed_fixture_is_current(root):
    built = {p.relative_to(root) for p in root.rglob("*") if p.is_file()}
    committed = {p.relative_to(FIXTURE) for p in FIXTURE.rglob("*") if p.is_file()}
    assert committed == built
    for f in sorted(built):
        assert (FIXTURE / f).read_bytes() == (root / f).read_bytes(), str(f)
