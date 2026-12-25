"""Connector registry. One connector per data *format*; sources configure them in YAML."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import ClassVar

from frontierlm.modules.external_scores.connectors.base import (
    Connector,
    ConnectorSettings,
    FetchContext,
    Record,
)
from frontierlm.modules.external_scores.connectors.csv_archive import CsvArchiveConnector
from frontierlm.modules.external_scores.connectors.html_table import HtmlTableConnector
from frontierlm.modules.external_scores.connectors.huggingface import HuggingFaceRowsConnector
from frontierlm.modules.external_scores.connectors.json_api import JsonApiConnector
from frontierlm.modules.external_scores.connectors.matrix import MatrixConnector


class ManualConnector(Connector):
    """Scores entered by people (lab-reported numbers from model cards, launch posts, papers)."""

    name: ClassVar[str] = "manual"
    Settings: ClassVar[type[ConnectorSettings]] = ConnectorSettings

    async def fetch(self, settings: ConnectorSettings, ctx: FetchContext) -> AsyncIterator[Record]:
        return
        yield  # pragma: no cover


CONNECTORS: dict[str, type[Connector]] = {
    c.name: c
    for c in (
        CsvArchiveConnector,
        JsonApiConnector,
        HuggingFaceRowsConnector,
        HtmlTableConnector,
        MatrixConnector,
        ManualConnector,
    )
}

__all__ = ["CONNECTORS", "Connector", "FetchContext", "Record"]
