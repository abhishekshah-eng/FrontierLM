"""Link the models a source names to our models.

Only exact matches (after normalising case and punctuation) are linked automatically. Near
matches, such as a preview or a thinking-budget variant of one of our models, are *suggested*
and a person confirms them. Names we compare against come from the model itself (slug, display
name, the provider's model id on each connection) plus any aliases a person added.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from frontierlm.modules.external_scores.models import ExternalModel, MatchState
from frontierlm.modules.registry.models import Model


def normalize(text: str) -> str:
    """'Gemini 2.5 Flash' / 'gemini-2.5-flash' / 'models/gemini_2.5_flash' → 'gemini-2-5-flash'."""
    text = text.strip().lower().rsplit("/", 1)[-1]
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def model_names(m: Model) -> set[str]:
    names = {m.slug, m.display_name, *(d.provider_model_id for d in m.deployments)}
    aliases = (m.metadata_ or {}).get("aliases") or []
    names.update(a for a in aliases if isinstance(a, str))
    return {n for n in (normalize(x) for x in names if x) if n}


class ModelIndex:
    """normalised name → model id (names shared by two models are dropped as ambiguous)."""

    def __init__(self, models: list[Model]) -> None:
        owners: dict[str, set[uuid.UUID]] = {}
        for m in models:
            for n in model_names(m):
                owners.setdefault(n, set()).add(m.id)
        self.exact = {n: next(iter(ids)) for n, ids in owners.items() if len(ids) == 1}
        # longest first, so 'gemini-2-5-flash-lite' wins over 'gemini-2-5-flash'
        self._prefixes = sorted(self.exact, key=len, reverse=True)

    @classmethod
    async def load(cls, session: AsyncSession) -> ModelIndex:
        models = (await session.scalars(select(Model).options(selectinload(Model.deployments)))).all()
        return cls(list(models))

    def match(self, key: str, name: str) -> uuid.UUID | None:
        for candidate in (normalize(key), normalize(name)):
            if candidate in self.exact:
                return self.exact[candidate]
        return None

    def suggest(self, key: str, name: str) -> uuid.UUID | None:
        """One of our names followed by a variant suffix: 'gemini-2-5-flash-preview-05-20'."""
        if hit := self.match(key, name):
            return hit
        for candidate in (normalize(key), normalize(name)):
            for n in self._prefixes:
                if candidate.startswith(n + "-"):
                    return self.exact[n]
        return None


async def auto_match(session: AsyncSession, source_id: uuid.UUID | None = None) -> int:
    """Link unlinked models whose name matches exactly. Never touches a person's decision."""
    index = await ModelIndex.load(session)
    q = select(ExternalModel).where(ExternalModel.match == MatchState.NONE)
    if source_id:
        q = q.where(ExternalModel.source_id == source_id)
    linked = 0
    for em in (await session.scalars(q)).all():
        if model_id := index.match(em.key, em.name):
            em.model_id, em.match = model_id, MatchState.AUTO
            em.updated_at = datetime.now(UTC)
            linked += 1
    await session.flush()
    return linked
