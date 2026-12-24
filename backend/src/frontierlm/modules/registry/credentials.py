"""API keys entered in the UI, encrypted at rest (Fernet).

The encryption key is generated on first use and kept in the ``app_settings`` table; nothing
needs configuring. A deployment's ``credential_ref`` is either an env var name
(``GEMINI_API_KEY``) or a stored credential (``cred:<uuid>``). Keys are decrypted only where a
request is sent, and never returned by the API.
"""

from __future__ import annotations

import json
import uuid

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.core.config import get_settings
from frontierlm.core.errors import ValidationError
from frontierlm.db.session import session_scope
from frontierlm.modules.registry.models import AppSetting, Credential

PREFIX = "cred:"
KEY_SETTING = "credentials.encryption_key"

_fernet: Fernet | None = None


async def _cipher() -> Fernet:
    """The instance's encryption key: created once (first writer wins) in its own transaction,
    so a rolled-back request can never leave a cached key that isn't in the table."""
    global _fernet
    if _fernet is None:
        async with session_scope() as session:
            await session.execute(
                insert(AppSetting)
                .values(key=KEY_SETTING, value=Fernet.generate_key().decode())
                .on_conflict_do_nothing(index_elements=["key"])
            )
            row = await session.get(AppSetting, KEY_SETTING)
            assert row is not None
            value = row.value
        _fernet = Fernet(value.encode())
    return _fernet


async def encrypt(value: str) -> str:
    return (await _cipher()).encrypt(value.encode()).decode()


async def decrypt(token: str) -> str:
    try:
        return (await _cipher()).decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise ValidationError("a stored API key can't be decrypted; enter it again") from exc


def hint(value: str) -> str:
    """What may be shown of a secret. For OAuth credentials (JSON) that is the client id's
    start, which is not secret; never any part of the client secret or refresh token."""
    if value.lstrip().startswith("{"):
        try:
            client = str(json.loads(value).get("client_id") or "")
        except (ValueError, AttributeError):
            client = ""
        return f"OAuth {client[:12]}…" if client else "OAuth credentials"  # column holds 20
    return "••••" + value[-4:] if len(value) >= 8 else "••••"


def is_stored(ref: str | None) -> bool:
    return bool(ref and ref.startswith(PREFIX))


async def store(session: AsyncSession, provider: str, api_key: str) -> Credential:
    cred = Credential(provider=provider, ciphertext=await encrypt(api_key), hint=hint(api_key))
    session.add(cred)
    await session.flush()
    return cred


async def resolve(session: AsyncSession, ref: str | None) -> str | None:
    """The secret behind a credential_ref: a stored key or an env var."""
    if not ref:
        return None
    if is_stored(ref):
        try:
            cred = await session.get(Credential, uuid.UUID(ref.removeprefix(PREFIX)))
        except ValueError:
            return None
        return await decrypt(cred.ciphertext) if cred else None
    return get_settings().resolve_secret(ref)
