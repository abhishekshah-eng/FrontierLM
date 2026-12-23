import gzip
import json
import zipfile

import openpyxl
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from frontierlm.modules.dataset_imports.formats import FormatError, count_rows, iter_batches, list_data_files
from frontierlm.modules.dataset_imports.formats.readers import UNREADABLE


def rows_of(tmp_path, files):
    data, assets = list_data_files(files, tmp_path, 10**9)
    return {d.name: [r for b in iter_batches(d, 2) for r in b] for d in data}, data, assets


def test_csv_semicolon_quotes_and_gzip(tmp_path):
    p = tmp_path / "train.csv"
    p.write_text('id;question;answer\n1;"Hello; world";A\n\n2;Q2;\n', encoding="utf-8")
    g = tmp_path / "test.csv.gz"
    with gzip.open(g, "wt") as fh:
        fh.write("id,q\n1,x\n")
    rows, data, _ = rows_of(tmp_path, [(p, "train.csv"), (g, "test.csv.gz")])
    assert rows["train.csv"] == [
        {"id": "1", "question": "Hello; world", "answer": "A"},
        {"id": "2", "question": "Q2", "answer": None},
    ]
    assert [d.split_hint for d in data] == ["test", "train"]
    assert rows["test.csv.gz"] == [{"id": "1", "q": "x"}]


def test_jsonl_bad_line_and_json_wrapper(tmp_path):
    a = tmp_path / "a.jsonl"
    a.write_text('{"x": 1}\nnot json\n{"x": 2}\n')
    b = tmp_path / "b.json"
    b.write_text(json.dumps({"version": 1, "data": [{"q": "a"}, {"q": "b"}]}))
    c = tmp_path / "c.json"
    c.write_text(json.dumps([{"q": 1.5}, 3]))
    rows, _, _ = rows_of(tmp_path, [(a, "a.jsonl"), (b, "b.json"), (c, "c.json")])
    assert rows["a.jsonl"][0] == {"x": 1} and UNREADABLE in rows["a.jsonl"][1]
    assert rows["b.json"] == [{"q": "a"}, {"q": "b"}]
    assert rows["c.json"] == [{"q": 1.5}, {"value": 3}]


def test_parquet_and_xlsx_sheets(tmp_path):
    p = tmp_path / "d.parquet"
    pq.write_table(pa.table({"q": ["a", "b", "c"], "n": [1, 2, 3]}), p)
    x = tmp_path / "book.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "train"
    ws.append(["q", "q", None])
    ws.append(["hi", "dup", 5])
    wb.create_sheet("test").append(["only header"])
    wb.save(x)
    rows, data, _ = rows_of(tmp_path, [(p, "d.parquet"), (x, "book.xlsx")])
    assert rows["d.parquet"][2] == {"q": "c", "n": 3}
    assert rows["book.xlsx"] == [{"q": "hi", "q_2": "dup", "column_3": 5}]
    assert count_rows(next(d for d in data if d.format == "parquet")) == 3


def test_zip_data_assets_and_traversal(tmp_path):
    z = tmp_path / "bundle.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("data/test.jsonl", '{"img": "images/cat.png"}\n')
        zf.writestr("images/cat.png", b"\x89PNG\r\n\x1a\n0000")
        zf.writestr("../evil.txt", "x")
        zf.writestr("__MACOSX/._junk", "x")
    _rows, data, assets = rows_of(tmp_path, [(z, "bundle.zip")])
    assert [d.name for d in data] == ["data/test.jsonl"] and data[0].split_hint == "test"
    assert "images/cat.png" in assets and "cat.png" in assets
    assert not (tmp_path.parent / "evil.txt").exists()


def test_rejects_unsupported_and_fake_files(tmp_path):
    x = tmp_path / "old.xls"
    x.write_bytes(b"\xd0\xcf\x11\xe0")
    with pytest.raises(FormatError, match="xls"):
        list_data_files([(x, "old.xls")], tmp_path, 10**9)
    f = tmp_path / "fake.parquet"
    f.write_text("hello")
    with pytest.raises(FormatError):
        list_data_files([(f, "fake.parquet")], tmp_path, 10**9)
