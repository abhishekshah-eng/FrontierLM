"""ZIP collections: streaming reader, index, reference resolver and dataset detection."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from frontierlm.modules.dataset_imports.collection import structure as st
from frontierlm.modules.dataset_imports.collection.index import FileIndex
from frontierlm.modules.dataset_imports.collection.paths import folder_splits, normalize_ref, split_label
from frontierlm.modules.dataset_imports.collection.refs import detect_fields, iter_refs
from frontierlm.modules.dataset_imports.collection.resolver import (
    MatchStatus,
    ReferenceResolver,
    detect_prefix_rules,
    make_rules,
)
from frontierlm.modules.dataset_imports.collection.zipreader import extract_to, iter_entries, iter_member

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


def _jsonl(rows: list[dict]) -> str:
    return "\n".join(json.dumps(r) for r in rows) + "\n"


def _zip(path: Path, files: dict[str, bytes | str]) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return path


def _index(tmp_path: Path, files: dict[str, bytes | str]) -> tuple[FileIndex, dict[str, Path]]:
    z = _zip(tmp_path / "a.zip", files)
    idx, _ = FileIndex.build(tmp_path / "i.db", z, max_total_bytes=10**9, max_entries=10**6)
    local = {}
    with z.open("rb") as fh:
        for row in idx.entries("role = 'data'"):
            target = tmp_path / "jsonl" / row["path"]
            extract_to(fh, idx.zip_entry(row), target)
            local[row["path"]] = target
    return idx, local


# ---- reader ---------------------------------------------------------------------------------------
def test_reader_matches_zipfile(tmp_path: Path) -> None:
    files = {"a/x.txt": b"hello" * 1000, "b/ünï.png": PNG, "c.bin": b"z" * 10}
    z = _zip(tmp_path / "r.zip", files)
    entries = {e.name: e for e in iter_entries(z)}
    assert set(entries) == set(files)
    with z.open("rb") as fh:
        for name, data in files.items():
            assert b"".join(iter_member(fh, entries[name])) == data


def test_reader_handles_prepended_stub(tmp_path: Path) -> None:
    z = _zip(tmp_path / "r.zip", {"d/f.png": PNG})
    sfx = tmp_path / "sfx.zip"
    sfx.write_bytes(b"#!stub\n" * 50 + z.read_bytes())
    (entry,) = list(iter_entries(sfx))
    with sfx.open("rb") as fh:
        assert b"".join(iter_member(fh, entry)) == PNG


# ---- normalization ----------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("raw", "path", "absolute", "url"),
    [
        ("images\\a b.jpg", "images/a b.jpg", False, False),
        ("./images//x%20y.jpg", "images/x y.jpg", False, False),
        ("/home/u/pool/img/1.jpg", "home/u/pool/img/1.jpg", True, False),
        ("C:\\data\\img\\1.JPG", "data/img/1.JPG", True, False),
        ("https://cdn.x.com/img/1.png?sig=abc#frag", "img/1.png", True, True),
        ("file:///mnt/d/1.png", "mnt/d/1.png", True, False),
        ("../images/1.png", "../images/1.png", False, False),
    ],
)
def test_normalize_ref(raw: str, path: str, absolute: bool, url: bool) -> None:
    n = normalize_ref(raw)
    assert (n.path, n.absolute, n.url) == (path, absolute, url)


def test_split_labels_are_original_file_names() -> None:
    assert split_label("m/train_sample.jsonl") == "train_sample"
    assert split_label("d/train-00001-of-00004.jsonl") == "train-00001-of-00004"  # no shard merging
    assert split_label("val.jsonl.gz") == "val"
    assert split_label("x/Train Set.JSONL") == "Train Set"  # case and spaces kept
    assert folder_splits(["x/a.jsonl", "x/a.jsonl.gz"]) == {
        "x/a.jsonl": "a.jsonl",
        "x/a.jsonl.gz": "a.jsonl.gz",
    }


# ---- resolver ---------------------------------------------------------------------------------------
ARCHIVE = {
    "pack/ds/manifests/test.jsonl": _jsonl([{"id": 1, "images": ["x"]}]),
    "pack/ds/images/px2048/a.jpg": PNG,
    "pack/ds/images/raw/a.jpg": PNG + b"raw",  # same name, different folder
    "pack/ds/images/px2048/only.jpg": PNG,
    "pack/ds/images/Case.jpg": PNG,
    "pack/ds/docs/My File.pdf": b"%PDF-1.4",
}


def _resolver(idx: FileIndex, **kw) -> ReferenceResolver:
    return ReferenceResolver(idx, scope=None, root="pack/ds", **kw)


def test_resolution_levels(tmp_path: Path) -> None:
    idx, _ = _index(tmp_path, ARCHIVE)
    r = _resolver(idx)
    cases = {
        "pack/ds/images/px2048/a.jpg": MatchStatus.EXACT_MATCH,
        "images/px2048/a.jpg": MatchStatus.EXACT_MATCH,  # relative to the dataset root
        "../images/px2048/a.jpg": MatchStatus.NORMALIZED_MATCH,  # relative to the JSONL folder
        "images\\px2048\\a.jpg": MatchStatus.NORMALIZED_MATCH,
        "docs/My%20File.pdf": MatchStatus.NORMALIZED_MATCH,
        "/home/ubuntu/pool/images/px2048/a.jpg": MatchStatus.SUFFIX_MATCH,
        "images/a.jpg": MatchStatus.NOT_FOUND,  # no file has this path; same-name files ≠ same file
        "px2048/a.jpg": MatchStatus.SUFFIX_MATCH,
        "/elsewhere/a.jpg": MatchStatus.NOT_FOUND,
        "/elsewhere/only.jpg": MatchStatus.NOT_FOUND,  # same name, different folder: not trusted
        "pack/images/only.jpg": MatchStatus.NOT_FOUND,  # folders differ from the real path
        "images/case.jpg": MatchStatus.NOT_FOUND,  # case-sensitive by default
        "images/px2048/a.png": MatchStatus.NOT_FOUND,  # extension must match
        "https://cdn.example.com/nothing/here.jpg": MatchStatus.EXTERNAL_URL,
        "https://cdn.example.com/x/px2048/only.jpg?sig=1": MatchStatus.SUFFIX_MATCH,
        "data:image/png;base64,AAAA": MatchStatus.INLINE,
    }
    for ref, want in cases.items():
        got = r.resolve(ref, "pack/ds/manifests")
        assert got.status == want, (ref, got)
    miss = r.resolve("images/a.jpg", "pack/ds/manifests")
    assert miss.candidates == ["pack/ds/images/px2048/a.jpg", "pack/ds/images/raw/a.jpg"]
    assert "other folders" in (miss.hint or "")
    assert "case differs" in (r.resolve("images/case.jpg", "pack/ds/manifests").hint or "")
    dup = _zip_two_roots(tmp_path)
    assert dup.resolve("/x/shared/a.jpg").status == MatchStatus.AMBIGUOUS


def _zip_two_roots(tmp_path: Path) -> ReferenceResolver:
    """Two different files whose last two path parts are identical → ambiguous, never picked."""
    d = tmp_path / "two"
    d.mkdir()
    idx, _ = _index(d, {"p/one/shared/a.jpg": PNG, "p/two/shared/a.jpg": PNG + b"2"})
    return ReferenceResolver(idx, scope=None)


def test_prefix_rules_aliases_manual_and_case(tmp_path: Path) -> None:
    idx, _ = _index(tmp_path, ARCHIVE)
    rules = detect_prefix_rules([("home/u/pool/images/px2048/a.jpg", "pack/ds/images/px2048/a.jpg")] * 3)
    assert rules[0]["source"] == "/home/u/pool/" and rules[0]["target"] == "pack/ds/"
    r = _resolver(idx, rules=make_rules([], rules))
    assert r.resolve("/home/u/pool/images/raw/a.jpg").status == MatchStatus.PREFIX_MATCH
    alias = _resolver(idx, rules=make_rules([{"source": "/srv/", "target": "pack/ds/images/raw"}], []))
    got = alias.resolve("/srv/a.jpg")
    assert got.status == MatchStatus.PREFIX_MATCH and got.path == "pack/ds/images/raw/a.jpg"
    manual = _resolver(idx, manual={"images/a.jpg": "pack/ds/images/raw/a.jpg"})
    assert manual.resolve("images/a.jpg").status == MatchStatus.MANUAL_MATCH
    ci = _resolver(idx, case_sensitive=False)
    assert ci.resolve("images/case.JPG").status == MatchStatus.EXACT_MATCH


def test_filename_fallback_is_opt_in_and_never_guesses(tmp_path: Path) -> None:
    idx, _ = _index(tmp_path, ARCHIVE)
    assert _resolver(idx).resolve("/x/only.jpg").status == MatchStatus.NOT_FOUND
    opt_in = _resolver(idx, allow_filename=True)
    assert opt_in.resolve("/x/only.jpg").status == MatchStatus.FILENAME_MATCH
    assert opt_in.resolve("/x/a.jpg").status == MatchStatus.AMBIGUOUS  # two a.jpg files


# ---- refs -------------------------------------------------------------------------------------------
def test_detect_and_rewrite_nested_fields() -> None:
    rec = {
        "images": ["a.jpg", "b.png"],
        "messages": [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "c.jpg"}}]}],
        "note": "see the photo",
    }
    fields = [f["path"] for f in detect_fields([rec])]
    assert set(fields) == {"images", "messages[*].content[*].image_url.url"}
    for _, ref, set_ in iter_refs(rec, fields):
        set_("asset://" + ref)
    assert rec["images"] == ["asset://a.jpg", "asset://b.png"]
    assert rec["messages"][0]["content"][0]["image_url"]["url"] == "asset://c.jpg"
    assert rec["note"] == "see the photo"  # free text is never touched


# ---- detection --------------------------------------------------------------------------------------
NESTED: dict[str, bytes | str] = {
    # root folder with its own JSONL, a nested dataset two levels down, and folders without JSONL
    "bundle/root.jsonl": _jsonl([{"q": "?", "image": "shared/s.jpg"}]),
    "bundle/shared/s.jpg": PNG,
    "bundle/vqa/data/train.jsonl": _jsonl([{"q": "?", "image": "../images/1.jpg"}]),
    "bundle/vqa/data/Test Set.jsonl": _jsonl([{"q": "?", "image": "../images/2.jpg"}]),
    "bundle/vqa/images/1.jpg": PNG + b"1",
    "bundle/vqa/images/2.jpg": PNG + b"2",
    "bundle/vqa/data/hard/hard.jsonl": _jsonl([{"q": "?", "image": "../../images/1.jpg"}]),
    "bundle/ocr/ocr.jsonl": _jsonl(
        [
            {"text": "t", "image": "scans/1.jpg"},
            {"image": "../vqa/images/2.jpg"},  # another dataset's asset, by relative path
            {"image": "../../../../etc/passwd.jpg"},  # climbs out of the ZIP
            {"image": "scans/9.jpg"},  # missing
        ]
    ),
    "bundle/ocr/scans/1.jpg": PNG + b"3",
    "bundle/ocr/unused.jpg": PNG + b"4",
    "bundle/__MACOSX/._x": b"junk",
    "bundle/README.md": "readme",
}


def test_every_jsonl_folder_is_a_dataset_under_an_always_present_root(tmp_path: Path) -> None:
    idx, local = _index(tmp_path, NESTED)
    det = st.detect(idx, local)
    assert det["wrapper"] == "bundle"
    by_root = {d["root"]: d for d in det["datasets"]}
    assert list(by_root) == ["bundle", "bundle/ocr", "bundle/vqa/data", "bundle/vqa/data/hard"]
    root, ocr, vqa, hard = (by_root[k] for k in by_root)
    assert root["is_root"] and root["parent"] is None
    assert ocr["parent"] == root["key"] and vqa["parent"] == root["key"]  # 'vqa/' has no JSONL: a folder
    assert hard["parent"] == vqa["key"]
    # each dataset owns only the JSONL files directly in its folder, named after the file
    assert [f["path"] for f in root["files"]] == ["bundle/root.jsonl"]
    assert {f["split"] for f in vqa["files"]} == {"train", "Test Set"}
    assert [f["path"] for f in hard["files"]] == ["bundle/vqa/data/hard/hard.jsonl"]
    assert len({d["key"] for d in det["datasets"]}) == 4
    assert idx.count("role = 'ignored'") == 1


def test_root_dataset_exists_without_jsonl(tmp_path: Path) -> None:
    files: dict[str, bytes | str] = {"top/a/x.jsonl": _jsonl([{"q": 1}]), "top/assets/i.png": PNG}
    idx, local = _index(tmp_path, files)
    det = st.detect(idx, local)
    roots = [d for d in det["datasets"] if d["is_root"]]
    assert len(roots) == 1 and roots[0]["root"] == "top" and roots[0]["files"] == []
    cfg = st.default_config("top", det, {})
    assert [d.key for d in cfg.built()] == [roots[0]["key"], "a"]
    assert [d.key for d in cfg.included()] == ["a"]  # only datasets with records are mapped


def test_file_ownership_is_the_deepest_dataset_folder_only(tmp_path: Path) -> None:
    idx, local = _index(tmp_path, NESTED)
    cfg = st.default_config("bundle", st.detect(idx, local), {})
    st.assign_scopes(idx, cfg)

    def owner(path: str) -> str:
        row = idx.by_path(path)
        assert row is not None
        return cfg.datasets[row["scope"]].root

    assert owner("bundle/vqa/data/hard/hard.jsonl") == "bundle/vqa/data/hard"  # not also its parent
    assert owner("bundle/vqa/data/train.jsonl") == "bundle/vqa/data"
    assert owner("bundle/vqa/images/1.jpg") == "bundle"  # 'vqa/images' is outside every nested dataset
    assert owner("bundle/ocr/scans/1.jpg") == "bundle/ocr"
    assert owner("bundle/README.md") == "bundle"


def test_any_dataset_resolves_any_collection_file_but_never_outside(tmp_path: Path) -> None:
    idx, local = _index(tmp_path, NESTED)
    cfg = st.default_config("bundle", st.detect(idx, local), {})
    names = st.assign_scopes(idx, cfg)
    pos = {d.root: i for i, d in enumerate(cfg.datasets)}
    ocr = st.check_dataset(idx, cfg, pos["bundle/ocr"], local, [], names)
    assert ocr.by_status == {"exact_match": 1, "normalized_match": 1, "not_found": 2}
    res = st.build_resolver(idx, cfg, pos["bundle/ocr"], [], names)
    assert res.resolve("../vqa/images/2.jpg", "bundle/ocr").path == "bundle/vqa/images/2.jpg"
    escaped = res.resolve("../../../../etc/passwd.jpg", "bundle/ocr")
    assert escaped.path is None and "outside the ZIP" in (escaped.hint or "")
    assert res.resolve("shared/s.jpg", "bundle/ocr").path == "bundle/shared/s.jpg"  # from the collection root
    hard = st.check_dataset(idx, cfg, pos["bundle/vqa/data/hard"], local, [], names)
    assert hard.by_status == {"normalized_match": 1}


def test_duplicate_file_names_need_their_path(tmp_path: Path) -> None:
    files: dict[str, bytes | str] = {
        "c/a/x.jsonl": _jsonl([{"image": "img.png"}, {"image": "b/img.png"}]),
        "c/a/img.png": PNG + b"a",
        "c/b/img.png": PNG + b"b",
    }
    idx, local = _index(tmp_path, files)
    cfg = st.default_config("c", st.detect(idx, local), {})
    names = st.assign_scopes(idx, cfg)
    pos = {d.root: i for i, d in enumerate(cfg.datasets)}
    res = st.build_resolver(idx, cfg, pos["c/a"], [], names)
    assert res.resolve("img.png", "c/a").path == "c/a/img.png"  # its own folder first
    assert res.resolve("b/img.png", "c/a").path == "c/b/img.png"  # relative to the collection root
    assert res.resolve("zzz/img.png", "c/a").status == MatchStatus.NOT_FOUND


def test_collection_yaml_in_the_zip_renames_datasets_and_splits(tmp_path: Path) -> None:
    from frontierlm.modules.dataset_imports.collection.manifest import apply_manifest

    idx, local = _index(tmp_path, NESTED)
    det = st.detect(idx, local)
    text = """
frontierlm_collection: 1
collection: {root: old-top}
datasets:
  - path: old-top/vqa/data
    name: Visual QA
    jsonl_files:
      - {path: old-top/vqa/data/Test Set.jsonl, split: test}
  - path: old-top/ocr
    include: false
"""
    notes = apply_manifest(text, det)
    by_root = {d["root"]: d for d in det["datasets"]}
    assert by_root["bundle/vqa/data"]["name"] == "Visual QA"
    assert {f["split"] for f in by_root["bundle/vqa/data"]["files"]} == {"train", "test"}
    assert by_root["bundle/ocr"]["include"] is False
    assert notes and "2 of 2" in notes[0]
    assert apply_manifest("frontierlm_collection: [unclosed", det)  # unreadable YAML is reported, never fatal
