"""External scores: connectors read formats from config, values scale correctly, names match."""

from __future__ import annotations

import csv
import io
import uuid
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from frontierlm.modules.external_scores.config import (
    ConfigError,
    discovered_key,
    humanize,
    parse_catalog,
    parse_source,
)
from frontierlm.modules.external_scores.connectors.base import (
    Columns,
    Record,
    Rule,
    merge_rules,
    split_source,
    to_date,
    to_float,
)
from frontierlm.modules.external_scores.connectors.csv_archive import (
    CsvArchiveSettings,
    _files,
    _manifest,
    parse_csv,
)
from frontierlm.modules.external_scores.connectors.html_table import (
    HtmlTableSettings,
    records_from_html,
)
from frontierlm.modules.external_scores.connectors.json_api import JsonApiSettings, records_from_item
from frontierlm.modules.external_scores.labs import LabIndex, domain_of
from frontierlm.modules.external_scores.matching import ModelIndex, normalize
from frontierlm.modules.external_scores.models import Provenance
from frontierlm.modules.external_scores.sync import _better, _scale_group

REPO = Path(__file__).resolve().parents[3]


def _csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


# ---- value parsing -----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("62.4%", 62.4),
        ("1,438", 1438.0),
        ("60.4 fixes", 60.4),
        ("-42.6", -42.6),
        ("", None),
        (True, None),
        (3, 3.0),
    ],
)
def test_to_float(raw: object, expected: float | None) -> None:
    assert to_float(raw) == expected


def test_to_date_handles_iso_timestamps() -> None:
    assert str(to_date("2026-03-06T20:48:02.000Z")) == "2026-03-06"
    assert to_date("not a date") is None


def test_split_source_sorts_urls_from_names() -> None:
    assert split_source("", "https://tbench.ai/lb") == ("https://tbench.ai/lb", None)
    assert split_source("https://arcprize.org", "ARC Prize Leaderboard") == (
        "https://arcprize.org",
        "ARC Prize Leaderboard",
    )


def test_later_rules_win() -> None:
    rule = merge_rules(
        [
            Rule(match="*", provenance=Provenance.UPSTREAM, runner=""),
            Rule(match="x", provenance=Provenance.BENCHMARK),
        ]
    )
    assert rule.provenance is Provenance.BENCHMARK and rule.runner == ""


# ---- scaling ------------------------------------------------------------------------------------
def _rec(v: float, **kw: object) -> Record:
    return Record(model_key="m", model_name="m", benchmark_key="b", value=v, **kw)  # type: ignore[arg-type]


def test_fractions_become_percent() -> None:
    assert _scale_group([_rec(0.25), _rec(0.9)], None) == (100.0, "%")


def test_elo_and_known_units_are_kept() -> None:
    assert _scale_group([_rec(1450), _rec(1320)], "elo") == (1.0, "elo")
    assert _scale_group([_rec(0.2), _rec(0.3)], "Brier") == (1.0, "Brier")  # not a percentage
    assert _scale_group([_rec(32), _rec(71)], None)[0] == 1.0


def test_explicit_scale_wins() -> None:
    assert _scale_group([_rec(7.65, scale=10.0)], None) == (10.0, "%")


def test_better_respects_direction() -> None:
    assert _better(2, 1, lower=False) and _better(1, 2, lower=True)


# ---- CSV archives ---------------------------------------------------------------------------------
def test_csv_rows_with_columns_from_config() -> None:
    text = _csv(
        [
            {
                "Model version": "gemini-2.5-flash",
                "Score": "0.4",
                "Organization": "Google",
                "Source": "https://x.org/lb",
            },
            {"Model version": "", "Score": "0.9", "Organization": "", "Source": ""},  # no model: skipped
            {"Model version": "m2", "Score": "n/a", "Organization": "", "Source": ""},  # no score: skipped
        ]
    )
    cols = Columns(
        model_key=["Model version"],
        lab=["Organization"],
        score=["mean_score", "Score"],
        source_url=["Source"],
    )
    recs = parse_csv(text, cols, Rule(match="*"), "arc_agi", "arc_agi_external.csv")
    assert len(recs) == 1
    assert (recs[0].model_key, recs[0].value, recs[0].lab, recs[0].source_url) == (
        "gemini-2.5-flash",
        0.4,
        "Google",
        "https://x.org/lb",
    )


def test_manifest_inside_the_archive_names_score_columns() -> None:
    meta = _csv(
        [
            {
                "benchmark": "Aider polyglot",
                "source_file": "aider.csv",
                "score_column": "Percent correct",
                "scale": "0.01",
            }
        ]
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("benchmark_metadata.csv", meta)
        z.writestr("aider.csv", _csv([{"Model version": "m", "Percent correct": "47.1"}]))
    files = _files(buf.getvalue(), "x.zip")
    settings = CsvArchiveSettings.model_validate(
        {
            "url": "x.zip",
            "columns": {"model_key": ["Model version"], "score": ["Score"]},
            "manifest": {
                "file": "benchmark_metadata.csv",
                "file_column": "source_file",
                "score_column": "score_column",
                "name_column": "benchmark",
                "scale_column": "scale",
            },
        }
    )
    info = _manifest(files, settings.manifest)  # type: ignore[arg-type]
    assert info["aider.csv"].score_column == "Percent correct"
    assert info["aider.csv"].scale == 0.01 and info["aider.csv"].name == "Aider polyglot"


# ---- JSON APIs ------------------------------------------------------------------------------------
def test_json_item_scores_object_and_url_template() -> None:
    s = JsonApiSettings.model_validate(
        {
            "url": "https://api.example/models",
            "model": {"key": "slug", "name": "name", "lab": "model_creator.name"},
            "scores_object": "evaluations",
            "source_url": "https://example/models/{slug}",
            "rules": [{"match": "deprecated_*", "skip": True}],
        }
    )
    item = {
        "slug": "gemini-2-5-flash",
        "name": "Gemini 2.5 Flash",
        "model_creator": {"name": "Google"},
        "evaluations": {"gpqa_diamond": 0.68, "deprecated_index": 1, "hle": None},
    }
    recs = records_from_item(item, s)
    assert [(r.benchmark_key, r.value) for r in recs] == [("gpqa_diamond", 0.68)]
    assert recs[0].lab == "Google" and recs[0].source_url == "https://example/models/gemini-2-5-flash"


def test_json_benchmark_name_can_come_from_the_item() -> None:
    s = JsonApiSettings.model_validate(
        {"url": "u", "model": {"key": "id"}, "scores": [{"path": "accuracy", "benchmark_field": "kind"}]}
    )
    recs = records_from_item({"id": "m", "kind": "gpqa", "accuracy": 0.5}, s)
    assert recs[0].benchmark_key == "gpqa"


# ---- HTML tables ----------------------------------------------------------------------------------
def test_html_table_picked_by_header_text() -> None:
    html = """<table><tr><th>Other</th></tr><tr><td>x</td></tr></table>
    <table><thead><tr><th>Rank</th><th>Model</th><th>Accuracy</th></tr></thead>
    <tbody><tr><td>1</td><td><a href="/m/a">Model A</a></td><td>62.4%</td></tr>
    <tr><td>2</td><td>Model B</td><td>—</td></tr></tbody></table>"""
    s = HtmlTableSettings.model_validate(
        {
            "url": "https://bench.example/lb",
            "table_with_header": "accuracy",
            "benchmark": "bench",
            "columns": {"model_key": ["Model"], "score": ["Accuracy"]},
        }
    )
    recs = records_from_html(html, s)
    assert [(r.model_key, r.value) for r in recs] == [("Model A", 62.4)]
    assert recs[0].source_url == "https://bench.example/m/a"


# ---- matching -------------------------------------------------------------------------------------
def _model(
    slug: str, name: str, ids: tuple[str, ...] = (), aliases: list[str] | None = None
) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        slug=slug,
        display_name=name,
        deployments=[SimpleNamespace(provider_model_id=i) for i in ids],
        metadata_={"aliases": aliases or []},
    )


def test_normalize() -> None:
    assert (
        normalize("Gemini 2.5 Flash") == normalize("gemini-2.5-flash") == normalize("models/gemini_2.5_flash")
    )


def test_exact_names_match_and_variants_are_only_suggested() -> None:
    flash = _model("gemini-2.5-flash", "Gemini 2.5 Flash", ("gemini-2.5-flash",))
    lite = _model("gemini-2.5-flash-lite", "Gemini 2.5 Flash-Lite")
    index = ModelIndex([flash, lite])  # type: ignore[list-item]
    assert index.match("Gemini 2.5 Flash", "") == flash.id
    assert index.match("gemini-2.5-flash-preview-05-20", "") is None
    assert index.suggest("gemini-2.5-flash-preview-05-20", "") == flash.id
    assert index.suggest("gemini-2.5-flash-lite-preview", "") == lite.id  # longest name wins


def test_a_name_two_models_share_is_never_auto_linked() -> None:
    a, b = _model("a", "Same"), _model("b", "Same")
    assert ModelIndex([a, b]).match("same", "") is None  # type: ignore[list-item]


# ---- labs -----------------------------------------------------------------------------------------
def test_results_on_the_labs_own_site_are_lab_reported() -> None:
    google = SimpleNamespace(
        key="google", name="Google", aliases=["Google DeepMind"], domains=["deepmind.google", "google.com"]
    )
    labs = LabIndex([google])  # type: ignore[list-item]
    own = _rec(0.5, lab="Google DeepMind", source_url="https://storage.deepmind.google/x.pdf")
    board = _rec(
        0.5, lab="Google", source_url="https://www.tbench.ai/leaderboard", provenance=Provenance.BENCHMARK
    )
    labs.classify(own)
    labs.classify(board)
    assert own.provenance is Provenance.LAB and own.runner == "Google"
    assert board.provenance is Provenance.BENCHMARK
    assert domain_of("https://www.Example.com:443/a") == "example.com"
    assert not LabIndex.owns(google, "https://notgoogle.com")  # type: ignore[arg-type]


# ---- configs --------------------------------------------------------------------------------------
def test_repo_configs_are_valid() -> None:
    directory = REPO / "configs" / "external"
    catalog = parse_catalog((directory / "catalog.yaml").read_text("utf-8"))
    assert catalog.benchmarks and catalog.categories and catalog.labs
    for f in sorted((directory / "sources").glob("*.yaml")):
        parse_source(f.read_text("utf-8"))


def test_bad_configs_are_reported_clearly() -> None:
    with pytest.raises(ConfigError, match="unknown 'ftp'"):
        parse_source("slug: x\nname: X\nconnector: ftp\n")
    with pytest.raises(ConfigError, match="unknown category"):
        parse_catalog("categories: []\nbenchmarks: [{key: a, name: A, category: nope}]\n")
    with pytest.raises(ConfigError, match="used by both"):
        parse_catalog(
            "benchmarks: [{key: a, name: A, aliases: ['s:x']}, {key: b, name: B, aliases: ['s:x']}]\n"
        )


def test_discovered_keys_and_names() -> None:
    assert discovered_key("epoch-ai", "New Bench_v2") == "epoch-ai:new-bench_v2"
    assert humanize("frontiermath_tier_4") == "Frontiermath Tier 4"


# ---- source API keys ------------------------------------------------------------------------------
def _source(ref: str | None = "AA_TEST_KEY", credential_id: uuid.UUID | None = None) -> SimpleNamespace:
    return SimpleNamespace(slug="aa", name="AA", credential_ref=ref, credential_id=credential_id)


def test_a_stored_key_wins_over_the_env_var(monkeypatch: pytest.MonkeyPatch) -> None:
    from frontierlm.modules.external_scores import keys

    monkeypatch.delenv("AA_TEST_KEY", raising=False)
    assert keys.needs_key(_source()) and not keys.has_key(_source())  # type: ignore[arg-type]
    assert keys.has_key(_source(ref=None))  # type: ignore[arg-type]  # needs none
    monkeypatch.setenv("AA_TEST_KEY", "from-env-123")
    assert keys.key_source(_source()) == "env"  # type: ignore[arg-type]
    assert keys.key_source(_source(credential_id=uuid.uuid4())) == "stored"  # type: ignore[arg-type]


async def test_stored_key_is_decrypted_and_replacing_one_drops_the_old(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from frontierlm.modules.external_scores import keys
    from frontierlm.modules.registry import credentials

    rows: dict[uuid.UUID, SimpleNamespace] = {}

    async def fake_store(_session: object, provider: str, value: str) -> SimpleNamespace:
        cred = SimpleNamespace(
            id=uuid.uuid4(), provider=provider, ciphertext="enc:" + value, hint=credentials.hint(value)
        )
        rows[cred.id] = cred
        return cred

    async def fake_decrypt(token: str) -> str:
        return token.removeprefix("enc:")

    class FakeSession:
        async def get(self, _cls: object, key: uuid.UUID) -> SimpleNamespace | None:
            return rows.get(key)

        async def delete(self, obj: SimpleNamespace) -> None:
            rows.pop(obj.id)

        async def flush(self) -> None:
            pass

    monkeypatch.setattr(credentials, "store", fake_store)
    monkeypatch.setattr(credentials, "decrypt", fake_decrypt)
    session, source = FakeSession(), _source()

    await keys.save(session, source, "  first-key-1234  ")  # type: ignore[arg-type]
    first = source.credential_id
    assert await keys.api_key(session, source) == "first-key-1234"  # type: ignore[arg-type]
    assert await keys.hint(session, source) == "••••1234"  # type: ignore[arg-type]
    assert rows[first].ciphertext != "first-key-1234"

    await keys.save(session, source, "second-key-5678")  # type: ignore[arg-type]
    assert first not in rows and len(rows) == 1

    await keys.remove(session, source)  # type: ignore[arg-type]
    assert source.credential_id is None and not rows


async def test_obviously_wrong_keys_are_refused() -> None:
    from frontierlm.core.errors import ValidationError
    from frontierlm.modules.external_scores import keys

    for bad in ("short", "has a space in it"):
        with pytest.raises(ValidationError):
            await keys.save(object(), _source(), bad)  # type: ignore[arg-type]


# ---- network failures -----------------------------------------------------------------------------
async def test_downloads_retry_dropped_connections_and_5xx(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    from frontierlm.modules.external_scores.connectors import base

    async def no_sleep(_s: float) -> None:
        pass

    monkeypatch.setattr(base.asyncio, "sleep", no_sleep)
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ConnectTimeout("handshake timed out", request=request)
        if calls == 2:
            return httpx.Response(503)
        return httpx.Response(200, content=b"data")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        ctx = base.FetchContext(http=http, source_slug="x", api_key=None)
        assert await base.download(ctx, "https://example.org/f.zip") == b"data"
    assert calls == 3


async def test_downloads_give_up_after_the_last_try(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    from frontierlm.modules.external_scores.connectors import base
    from frontierlm.modules.external_scores.sync import _failure_message

    async def no_sleep(_s: float) -> None:
        pass

    monkeypatch.setattr(base.asyncio, "sleep", no_sleep)

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        ctx = base.FetchContext(http=http, source_slug="x", api_key=None)
        with pytest.raises(httpx.ConnectTimeout) as info:
            await base.download(ctx, "https://epoch.ai/data/x.zip", attempts=2)
    message = _failure_message(info.value)
    assert message.startswith("couldn't reach epoch.ai: the connection timed out")


def test_feeds_share_an_endpoint_and_keep_their_own_credit() -> None:
    from frontierlm.modules.external_scores.connectors.json_api import JsonApiSettings

    s = JsonApiSettings.model_validate(
        {
            "url": "https://api.example/benchmarks",
            "model": {"key": "slug", "name": "name"},
            "feeds": [
                {
                    "query": {"source": "own"},
                    "scores": [{"path": "accuracy", "benchmark_field": "kind"}],
                    "runner": "Us",
                },
                {
                    "prefix": "arena",
                    "query": {"source": "arena"},
                    "model": {"key": "name"},
                    "scores": [{"path": "elo", "benchmark_field": "category"}],
                    "provenance": "benchmark",
                    "runner": "The Arena",
                },
            ],
        }
    )
    own, arena = (s.for_feed(f) for f in s.feeds)
    assert own.query == {"source": "own"} and arena.model.key == "name"
    rec = records_from_item({"slug": "a/m", "name": "M", "category": "website", "elo": 1200}, arena)[0]
    assert (rec.model_key, rec.benchmark_key, rec.runner, rec.provenance) == (
        "M",
        "website",
        "The Arena",
        Provenance.BENCHMARK,
    )
    assert records_from_item({"slug": "a/m", "kind": "gpqa", "accuracy": 0.7}, own)[0].runner == "Us"


def test_js_literal_reads_script_data() -> None:
    import json

    from frontierlm.modules.external_scores.connectors.json_api import js_literal

    script = """// leaderboard
    const rows = [
      { model: "Gemini 2.5 Flash (Sep '25)", score: '41.2%', org: 'Google', added: null, }, // trailing
      { model: "It's \\"quoted\\"", score: "1%", x: undefined },
    ];
    const other = [1];"""
    rows = json.loads(js_literal(script, "rows"))
    assert rows[0] == {
        "model": "Gemini 2.5 Flash (Sep '25)",
        "score": "41.2%",
        "org": "Google",
        "added": None,
    }
    assert rows[1]["model"] == 'It\'s "quoted"' and rows[1]["x"] is None


def test_select_items_flattens_nested_lists_and_objects() -> None:
    from frontierlm.modules.external_scores.connectors.json_api import select_items

    body = {
        "boards": [{"name": "Verified", "results": [{"m": "a"}]}, {"name": "Lite", "results": [{"m": "b"}]}]
    }
    items = select_items(body, "boards[].results") or []
    assert [(i["m"], i["_parent"]["name"]) for i in items] == [("a", "Verified"), ("b", "Lite")]
    assert select_items({"M1": {"s": 1}}, "") == [{"_key": "M1", "s": 1}]
    assert select_items({"x": 1}, "x") is None


def test_model_pattern_moves_variant_into_setting() -> None:
    from frontierlm.modules.external_scores.connectors.base import ConnectorSettings, split_model

    rec = Record(
        model_key="Gemini-2.5-Flash (FC)", model_name="Gemini-2.5-Flash (FC)", benchmark_key="b", value=1
    )
    split_model(rec, r"^(?P<model>.+?)\s*\((?P<setting>[^()]+)\)$")
    assert (rec.model_key, rec.model_name, rec.setting) == ("Gemini-2.5-Flash", "Gemini-2.5-Flash", "FC")
    with pytest.raises(ValueError):
        ConnectorSettings.model_validate({"model_pattern": "^(.+)$"})


def test_wide_csv_reads_one_benchmark_per_column(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    from frontierlm.modules.external_scores.connectors import csv_archive

    async def fake_download(*_: object, **__: object) -> bytes:
        return b"Model,Org,A,B\nM-1 (FC),Lab,77.5%,N/A\n"

    monkeypatch.setattr(csv_archive, "download", fake_download)
    s = csv_archive.CsvArchiveSettings.model_validate(
        {
            "url": "https://x/data.csv",
            "columns": {"model_key": ["Model"], "lab": ["Org"], "score": ["A"]},
            "scores": [{"column": "A", "benchmark": "a"}, {"column": "B", "benchmark": "b"}],
        }
    )

    async def run() -> list[Record]:
        return [r async for r in csv_archive.CsvArchiveConnector().fetch(s, None)]  # type: ignore[arg-type]

    recs = asyncio.run(run())
    assert [(r.model_key, r.benchmark_key, r.value, r.lab) for r in recs] == [("M-1 (FC)", "a", 77.5, "Lab")]


# --- lab tables (matrix) ------------------------------------------------------------------


def _is_model(name: str) -> bool:
    return name.lower().startswith(("gemini", "gpt", "claude", "kimi", "o3"))


def test_matrix_html_expands_spans_and_splits_parts() -> None:
    from frontierlm.modules.external_scores.connectors.matrix import (
        MatrixSettings,
        Page,
        html_grids,
        records_from_grid,
    )

    html = (
        "<table><tr><th>Category</th><th>Benchmark</th><th>Notes</th>"
        "<th>Gemini X</th><th>GPT-9</th><th>Claude Y</th></tr>"
        "<tr><th rowspan=3>Coding</th><td rowspan=2>SWE-sweep</td><td>mini-SWE</td>"
        "<td><strong>9.1%</strong></td><td>5.3%</td><td>—</td></tr>"
        "<tr><td>CLI</td><td>18.9%</td><td>13.5%</td><td>n/a</td></tr>"
        "<tr><td>Terminal-Bench 4.1</td><td></td><td><span>60.0%</span><span>High effort</span></td>"
        "<td>59.7%<sup>*</sup></td><td>63.9%</td></tr>"
        '<tr aria-hidden="true"><th>hidden</th><td>1</td><td></td><td>1</td><td>1</td><td>1</td></tr>'
        "</table>"
    )
    s = MatrixSettings(pages=[Page(url="https://deepmind.google/models/x")])
    recs = records_from_grid(html_grids(html)[0], s, s.pages[0], _is_model)
    got = {(r.model_name, r.benchmark_key, r.value, r.setting) for r in recs}
    assert got == {
        ("Gemini X", "SWE-sweep", 9.1, "mini-SWE"),
        ("GPT-9", "SWE-sweep", 5.3, "mini-SWE"),
        ("Gemini X", "SWE-sweep", 18.9, "CLI"),
        ("GPT-9", "SWE-sweep", 13.5, "CLI"),
        ("Gemini X", "Terminal-Bench 4.1", 60.0, "High effort"),
        ("GPT-9", "Terminal-Bench 4.1", 59.7, ""),
        ("Claude Y", "Terminal-Bench 4.1", 63.9, ""),
    }
    assert all(r.unit == "%" for r in recs)


def test_matrix_markdown_category_rows_prefixes_and_other_tables() -> None:
    from frontierlm.modules.external_scores.connectors.matrix import (
        MatrixSettings,
        Page,
        markdown_grids,
        records_from_grid,
    )

    md = """
| Parameter | Value |
| --- | --- |
| Total Parameters | 2.8T |

| Benchmark | Kimi K9<br>(max) | Opus 5.6 | GPT-9 |
| :--- | :---: | :---: | :---: |
| **Coding** | | | |
| Terminal-Bench 4.0 | 65.7 | 57.9<sup>†</sup> | - |
| xdev-bench (Internal) | 85.7 | 1 | 2 |
"""
    s = MatrixSettings(
        pages=[Page(url="https://huggingface.co/x/raw/main/README.md")],
        exclude_benchmarks=["*internal*"],
        model_prefixes=[{"match": ["opus *"], "prefix": "Claude "}],  # type: ignore[list-item]
    )
    recs = [r for g in markdown_grids(md) for r in records_from_grid(g, s, s.pages[0], _is_model)]
    assert {(r.model_name, r.benchmark_key, r.value, r.setting) for r in recs} == {
        ("Kimi K9", "Terminal-Bench 4.0", 65.7, "max"),
        ("Claude Opus 5.6", "Terminal-Bench 4.0", 57.9, ""),
    }


def test_matrix_models_in_rows_with_family_headings() -> None:
    from frontierlm.modules.external_scores.connectors.matrix import (
        MatrixSettings,
        Page,
        markdown_grids,
        records_from_grid,
    )

    md = """| Model | Prompt | MMLU | DROP<br>(F1, 3-shot) |
|:---:|:---:|:---:|:---:|
| **o3** | | | |
| o3-high [^1] | n/a | 93.3 | 89.8 |
"""
    s = MatrixSettings(pages=[Page(url="x.md")], orientation="models_in_rows", min_known_models=1)
    recs = records_from_grid(markdown_grids(md)[0], s, s.pages[0], _is_model)
    assert {(r.model_name, r.benchmark_key, r.value, r.setting) for r in recs} == {
        ("o3-high", "MMLU", 93.3, ""),
        ("o3-high", "DROP", 89.8, "F1, 3-shot"),
    }


def test_lab_tables_credit_own_models_and_report_others() -> None:
    from frontierlm.modules.external_scores.models import ExternalLab

    labs = LabIndex(
        [
            ExternalLab(
                key="google",
                name="Google",
                aliases=[],
                domains=["deepmind.google"],
                model_patterns=["gemini*"],
            ),
            ExternalLab(
                key="openai", name="OpenAI", aliases=[], domains=["openai.com"], model_patterns=["gpt*"]
            ),
        ]
    )
    assert labs.of_model("Gemini 4 Neon").key == "google"  # type: ignore[union-attr]
    assert labs.of_model("Llama 9") is None
    own, other = _rec(1, lab="Google"), _rec(1, lab="OpenAI")
    labs.credit(own, "google")
    labs.credit(other, "google")
    assert (own.provenance, own.runner) == (Provenance.LAB, "Google")
    assert (other.provenance, other.runner) == (Provenance.THIRD_PARTY, "Google")


def test_benchmark_names_match_across_publishers() -> None:
    from frontierlm.modules.external_scores.sync import name_key

    assert name_key("Terminal-Bench 4.1") == name_key("Terminal Bench 4.1") == name_key("terminal_bench 4.1")
    assert name_key("Terminal-Bench 4.1") != name_key("Terminal-Bench 4.0")
    assert name_key("τ²-bench") == name_key("tau²-bench")


def test_benchmark_labels_keep_how_it_was_run_as_the_setting() -> None:
    from frontierlm.modules.external_scores.connectors.matrix import split_benchmark

    assert split_benchmark("GPQA Diamond (Pass@1)") == ("GPQA Diamond", ["Pass@1"])
    assert split_benchmark("HLE w/ tools (Pass@1)") == ("HLE", ["w/ tools", "Pass@1"])
    assert split_benchmark("Chartography w/o tools") == ("Chartography", ["w/o tools"])
    assert split_benchmark("τ³-Banking") == ("τ³-Banking", [])
    assert split_benchmark("(Internal)") == ("(Internal)", [])
