"""A deployment shows only the masked ending of its key, never the key."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from frontierlm.modules.registry.models import Deployment, Pathway
from frontierlm.modules.registry.service import deployment_out


def _deployment(ref: str | None, settings: dict | None = None) -> Deployment:
    return Deployment(
        id=uuid.uuid4(),
        model_id=uuid.uuid4(),
        name="d",
        pathway=Pathway.API,
        adapter="gemini",
        provider_model_id="gemini-2.5-flash",
        endpoint_url=None,
        credential_ref=ref,
        rate_limit_rpm=None,
        max_concurrency=4,
        is_active=True,
        settings=settings or {},
        created_at=datetime.now(UTC),
    )


def test_env_key_shows_only_its_last_characters(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HINT_TEST_KEY", "AIzaSy-secret-value-a91f")
    out = deployment_out(_deployment("HINT_TEST_KEY"))
    assert out.credential_configured and out.credential_hint == "••••a91f"
    assert "secret" not in out.model_dump_json()


def test_stored_key_uses_the_hint_saved_with_it(monkeypatch: pytest.MonkeyPatch) -> None:
    out = deployment_out(_deployment(f"cred:{uuid.uuid4()}", {"key_hint": "OAuth 764086051850…"}))
    assert out.credential_configured and out.credential_hint == "OAuth 764086051850…"


def test_missing_or_unneeded_keys_have_no_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HINT_TEST_KEY", raising=False)
    missing = deployment_out(_deployment("HINT_TEST_KEY"))
    assert not missing.credential_configured and missing.credential_hint is None
    assert deployment_out(_deployment(None)).credential_hint is None
