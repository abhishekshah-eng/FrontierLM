"""ZIP collections: streaming reader, index, reference resolver and dataset detection."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from frontierlm.modules.dataset_imports.collection import structure as st
from frontierlm.modules.dataset_imports.collection.index import FileIndex
from frontierlm.modules.dataset_imports.collection.paths import normalize_ref, split_label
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


def test_split_labels() -> None:
    assert split_label("m/train_sample.jsonl") == "train_sample"
    assert split_label("d/train-00001-of-00004.jsonl") == "train"
    assert split_label("val.jsonl.gz") == "val"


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
def test_detects_independent_datasets_and_isolates_them(tmp_path: Path) -> None:
    files: dict[str, bytes | str] = {
        "bundle/vqa/data/train.jsonl": _jsonl([{"q": "?", "image": "images/1.jpg"}]),
        "bundle/vqa/data/test.jsonl": _jsonl([{"q": "?", "image": "images/2.jpg"}]),
        "bundle/vqa/images/1.jpg": PNG,
        "bundle/vqa/images/2.jpg": PNG + b"2",
        "bundle/ocr/ocr.jsonl": _jsonl([{"text": "t", "image": "scans/1.jpg"}, {"image": "scans/9.jpg"}]),
        "bundle/ocr/scans/1.jpg": PNG + b"3",
        "bundle/ocr/unused.jpg": PNG + b"4",
        "bundle/__MACOSX/._x": b"junk",
        "bundle/README.md": "readme",
    }
    idx, local = _index(tmp_path, files)
    det = st.detect(idx, local)
    assert det["wrapper"] == "bundle"
    by_key = {d["key"]: d for d in det["datasets"]}
    assert set(by_key) == {"vqa", "ocr"}
    assert by_key["vqa"]["root"] == "bundle/vqa"
    assert {f["split"] for f in by_key["vqa"]["files"]} == {"train", "test"}
    assert by_key["ocr"]["files"][0]["split"] == "test"  # single non-split-like file
    cfg = st.default_config("bundle", det, {})
    names = st.assign_scopes(idx, cfg)
    pos = {d.key: i for i, d in enumerate(cfg.datasets)}
    ocr = st.check_dataset(idx, cfg, pos["ocr"], local, [], names)
    assert ocr.by_status == {"exact_match": 1, "not_found": 1}
    # 2.jpg exists only in vqa: the ocr dataset must not reach into it
    ocr_res = st.build_resolver(idx, cfg, pos["ocr"], [], names)
    miss = ocr_res.resolve("images/2.jpg", "bundle/ocr")
    assert miss.status == MatchStatus.NOT_FOUND and "Vqa" in (miss.hint or "")
    assert idx.count("role = 'ignored'") == 1


def test_non_split_files_in_one_folder_become_datasets(tmp_path: Path) -> None:
    files: dict[str, bytes | str] = {
        "set/chart_qa.jsonl": _jsonl([{"q": 1}]),
        "set/doc_vqa.jsonl": _jsonl([{"q": 2}]),
    }
    idx, local = _index(tmp_path, files)
    det = st.detect(idx, local)
    assert len(det["datasets"]) == 2 and det["flags"]
