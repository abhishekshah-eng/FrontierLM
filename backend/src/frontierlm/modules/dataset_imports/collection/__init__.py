"""ZIP collections: one archive → several datasets, with their assets indexed and references resolved.

Pieces (all pure or local-disk only, so they can be tested without services):

- ``zipreader``  streams the central directory and member bytes without extracting the archive.
- ``paths``      reference normalization and path helpers.
- ``index``      the disk-backed (SQLite) file index with exact / name / suffix lookups.
- ``resolver``   the prioritized reference-matching engine.
- ``structure``  detection of datasets, splits and subsets inside the archive.
- ``refs``       finding and rewriting asset references inside JSONL records.
"""
