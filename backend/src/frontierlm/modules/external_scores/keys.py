"""API keys for sources: one entered in the UI (stored encrypted, like model keys) or, failing
that, the env var the source's config names. Keys are decrypted only to make a request and are
never returned by the API."""

from __future__ import annotations

from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.core.config import get_settings
from frontierlm.core.errors import ValidationError
from frontierlm.modules.external_scores.models import ExternalSource
from frontierlm.modules.registry import credentials
from frontierlm.modules.registry.models import Credential

MIN_LENGTH = 8
MAX_LENGTH = 500


def needs_key(source: ExternalSource) -> bool:
    return bool(source.credential_ref)


def key_source(source: ExternalSource) -> Literal["stored", "env"] | None:
    if source.credential_id is not None:
        return "stored"
    if get_settings().resolve_secret(source.credential_ref):
        return "env"
    return None


def has_key(source: ExternalSource) -> bool:
    """True when the source can run: it needs no key, or one is stored or in the environment."""
    return not needs_key(source) or key_source(source) is not None


async def api_key(session: AsyncSession, source: ExternalSource) -> str | None:
    if source.credential_id is not None:
        cred = await session.get(Credential, source.credential_id)
        if cred is not None:
            return await credentials.decrypt(cred.ciphertext)
    return get_settings().resolve_secret(source.credential_ref)


async def hint(session: AsyncSession, source: ExternalSource) -> str | None:
    """What may be shown of the key in use: the stored key's last characters, or the env var's name."""
    if source.credential_id is not None:
        cred = await session.get(Credential, source.credential_id)
        return cred.hint if cred else None
    if get_settings().resolve_secret(source.credential_ref):
        return source.credential_ref
    return None


async def save(session: AsyncSession, source: ExternalSource, value: str) -> None:
    value = value.strip()
    if not MIN_LENGTH <= len(value) <= MAX_LENGTH or any(c.isspace() for c in value):
        raise ValidationError("that doesn't look like an API key")
    old = source.credential_id
    cred = await credentials.store(session, f"source:{source.slug}"[:50], value)
    source.credential_id = cred.id
    await session.flush()
    if old is not None:
        await _drop(session, old)


async def remove(session: AsyncSession, source: ExternalSource) -> None:
    old = source.credential_id
    source.credential_id = None
    await session.flush()
    if old is not None:
        await _drop(session, old)


async def _drop(session: AsyncSession, credential_id: object) -> None:
    cred = await session.get(Credential, credential_id)
    if cred is not None:
        await session.delete(cred)
        await session.flush()
