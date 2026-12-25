"""Model developers (from the catalog): resolve the names sources use, and spot lab-reported rows."""

from __future__ import annotations

import fnmatch
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.modules.external_scores.connectors import Record
from frontierlm.modules.external_scores.matching import normalize
from frontierlm.modules.external_scores.models import ExternalLab, Provenance


def domain_of(url: str | None) -> str | None:
    if not url:
        return None
    host = urlparse(url.strip()).netloc.lower().split("@")[-1].split(":")[0]
    return host.removeprefix("www.") or None


class LabIndex:
    def __init__(self, labs: list[ExternalLab]) -> None:
        self.labs = labs
        self._names: dict[str, ExternalLab] = {}
        for lab in labs:
            for n in (lab.key, lab.name, *(lab.aliases or [])):
                self._names.setdefault(normalize(str(n)), lab)
        self._patterns = [
            (str(p).lower(), lab) for lab in labs for p in (getattr(lab, "model_patterns", None) or [])
        ]

    @classmethod
    async def load(cls, session: AsyncSession) -> LabIndex:
        return cls(list((await session.scalars(select(ExternalLab))).all()))

    def find(self, name: str | None) -> ExternalLab | None:
        return self._names.get(normalize(name)) if name else None

    @staticmethod
    def owns(lab: ExternalLab, url: str | None) -> bool:
        host = domain_of(url)
        if not host:
            return False
        return any(host == d or host.endswith("." + d) for d in lab.domains or [])

    def of_model(self, name: str | None) -> ExternalLab | None:
        """Whose model this is, from the catalog's model name patterns."""
        n = (name or "").strip().lower()
        return next((lab for p, lab in self._patterns if n and fnmatch.fnmatchcase(n, p)), None)

    def credit(self, r: Record, reported_by: str) -> None:
        """Rows from a lab's own tables: its models' rows are lab-reported; other labs' models in
        the same table are third-party ('reported by' that lab)."""
        reporter = self.find(reported_by)
        name = reporter.name if reporter else reported_by
        own = reporter is not None and self.find(r.lab) is reporter
        r.provenance, r.runner = (Provenance.LAB if own else Provenance.THIRD_PARTY), name

    def classify(self, r: Record) -> None:
        """A result published on the model developer's own site is lab-reported, whatever the
        source's default says (aggregators re-publish lab numbers alongside leaderboard runs)."""
        lab = self.find(r.lab)
        if lab and self.owns(lab, r.source_url):
            r.provenance, r.runner = Provenance.LAB, lab.name
