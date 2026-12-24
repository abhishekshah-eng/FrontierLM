# External benchmark results

Results other people publish (leaderboards, independent evaluators, labs' own reports) are
pulled in from the sources configured here and shown in each model's **Benchmark ledger**.
Nothing about a particular source or benchmark lives in code: connectors know a data
format, and these files say what to read.

| File | What it holds |
|---|---|
| `catalog.yaml` | Categories, labs (names, domains, logo) and benchmarks (unit, direction, ranking weight, and the `source:key` aliases each source uses for them) |
| `sources/<slug>.yaml` | One source: connector, URL, which fields/columns hold the model, the score and the source link, who ran the results (`provenance`), licence and citation |

Connectors: `csv_archive` (CSV or ZIP of CSVs, optionally self-describing via a manifest),
`json_api` (paged JSON), `huggingface_rows` (a Hugging Face dataset's Parquet export),
`html_table` (a table on a leaderboard page), `manual` (entered in the UI).

```sh
frontierlm external validate        # check every file
frontierlm external load            # write catalog + sources to the database
frontierlm external sync all        # or a slug; the control worker also syncs on each source's schedule
```

Sources that need a key say so with `credential_env` (and `credential_url`, where to get one).
Add the key on the Benchmark sources page (**Configure API key**): it is stored encrypted, like
model API keys, and never shown again. The env var named in `credential_env` still works as a fallback.
Benchmarks a source publishes that the catalog doesn't list yet are added as Uncategorized;
add an alias in `catalog.yaml` and they merge into that entry on the next `load`.
Edits made in the UI (category, unit, weight, enabled, schedule) are kept across loads.

**Provenance.** `benchmark` (the maintainers' leaderboard) and `independent` rows are
*verified* and are what "best verified" and rankings use. `lab` rows (the developer's own
numbers, including any row whose link is on the developer's own domain) are shown apart and
never ranked. `upstream` means the source collected the number without saying who ran it.
