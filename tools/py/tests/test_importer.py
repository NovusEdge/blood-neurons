from pathlib import Path
import pyarrow.ipc as ipc
import pytest
from nx_tools import dataset as DS
from nx_tools.importer import build
from fake_sources import write_fake_sources

DESC = Path(__file__).resolve().parents[3] / "specs" / "fixtures" / "descriptor" / "dense_min.json"

def imported(tmp_path, **sources):
    src = write_fake_sources(tmp_path / "src", **sources)
    out = tmp_path / "ds"
    build.run(src=src, descriptor=DESC, out=out, link_window=1, expect_rows=None)
    return out

def read(out, path):
    return ipc.open_file(out / path).read_all().to_pylist()

def test_import_fake_sources_validates(tmp_path):
    src = write_fake_sources(tmp_path / "src")
    out = tmp_path / "ds"
    build.run(src=src, descriptor=DESC, out=out, link_window=1, expect_rows=None)
    assert DS.validate(out) == []

def test_up_maps_to_positive_pole(tmp_path):
    src = write_fake_sources(tmp_path / "src")
    out = tmp_path / "ds"
    build.run(src=src, descriptor=DESC, out=out, link_window=1, expect_rows=None)
    t = ipc.open_file(out / "tables" / "lens" / "L00.arrow").read_all().to_pydict()
    steer_pos = [tok for lens, pole, tok in zip(t["lens"], t["pole"], t["token"]) if lens == 0 and pole == 0]
    assert steer_pos[:3] == [1, 2, 3]  # fake_sources puts up = [1, 2, 3] for neuron 0

def test_links_outside_window_are_dropped(tmp_path):
    src = write_fake_sources(tmp_path / "src", far_link=True)
    out = tmp_path / "ds"
    build.run(src=src, descriptor=DESC, out=out, link_window=1, expect_rows=None)
    assert DS.validate(out) == []

def test_row_count_assertion(tmp_path):
    src = write_fake_sources(tmp_path / "src")
    with pytest.raises(AssertionError, match="catalog rows"):
        build.run(src=src, descriptor=DESC, out=tmp_path / "ds", link_window=1, expect_rows=(589824, 41963))

def test_links_merge_both_lists_and_prefer_the_down_weight(tmp_path):
    rows = read(imported(tmp_path), "tables/links/L00.arrow")
    got = {(r["source"], r["target"]): (r["sign"], r["weight"]) for r in rows}
    assert len(rows) == 9
    assert got[(0, 8)] == (1, 1.0)  # in both lists, down says z = 1 and up says z = 9
    assert got[(2, 9)] == (-1, 4.5)  # listed only as neuron 9's upstream link

def test_catalog_and_scale_rows_land_on_their_pole(tmp_path):
    out = imported(tmp_path)
    stats = {(r["neuron"], r["stat"], r["pole"]): r["value"] for r in read(out, "tables/stats/L01.arrow")}
    # Neuron 9 is layer 1, neuron 1; its catalog sign -1 row is pole 1, flag "sampling_unstable".
    assert stats[(9, "confidence_flag", 0)] == 0 and stats[(9, "confidence_flag", 1)] == 1
    assert (stats[(9, "steer_kl", 0)], stats[(9, "steer_kl", 1)]) == (10, 11)
    assert (stats[(9, "act_scale", 0)], stats[(9, "act_scale", 1)]) == (9, -18)
    drivers = [(r["rank"], r["token"], r["score"]) for r in read(out, "tables/lens/L01.arrow")
               if r["neuron"] == 9 and r["lens"] == 6 and r["pole"] == 1]
    assert drivers == [(0, 7, 0.5), (1, 8, 0.25)]

def test_source_notices_travel_with_the_dataset(tmp_path):
    out = imported(tmp_path)
    for name, origin in (("catalog-NOTICE", "catalog/NOTICE"), ("upstream-LICENSE", "upstream/LICENSE")):
        assert (out / "licences" / name).read_text() == f"text of {origin}\n"
