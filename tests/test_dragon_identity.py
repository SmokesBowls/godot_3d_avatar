"""Identity extraction step 1 (2026-10-06): the frozen Hermes identity lives in
dragon_identity.json, is loaded fail-closed, and the adapter derives every
identity constant from it with values unchanged."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import dragon_identity  # noqa: E402

FROZEN = {
    "schema": "engain.dragon_identity.v1",
    "profile_id": "sol56",
    "hermes_profile": "default",
    "companion_ref": "hermes_b",
    "provider": "openai-codex",
    "model": "gpt-5.6-sol",
    "persisted_session_id": "20260731_065008_63a62d",
    "hermes_executable": "/home/mytruelove/.local/bin/hermes",
    "hermes_executable_sha256": "e02455b2b8f5bb4dc9646c22bd1e6ca8869cd98aeb3b8b22e2c0840efaf1aa42",
}


def _write(tmp_path: Path, data) -> Path:
    path = tmp_path / "dragon_identity.json"
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return path


def test_committed_identity_file_holds_the_previously_frozen_values() -> None:
    assert json.loads(dragon_identity.DEFAULT_IDENTITY_PATH.read_text(encoding="utf-8")) == FROZEN
    ident = dragon_identity.load_dragon_identity()
    assert (ident.provider, ident.model, ident.persisted_session_id) == (
        "openai-codex", "gpt-5.6-sol", "20260731_065008_63a62d")
    assert ident.hermes_executable == Path("/home/mytruelove/.local/bin/hermes")


def test_missing_file_fails_closed(tmp_path: Path) -> None:
    with pytest.raises(dragon_identity.DragonIdentityError, match="missing"):
        dragon_identity.load_dragon_identity(tmp_path / "absent.json")


@pytest.mark.parametrize("mutate, message", [
    (lambda d: d.pop("model"), "keys mismatch"),
    (lambda d: d.update(extra="x"), "keys mismatch"),
    (lambda d: d.update(schema="engain.dragon_identity.v0"), "schema"),
    (lambda d: d.update(model="gpt 5.6 sol"), "safe identifier"),
    (lambda d: d.update(persisted_session_id="../escape"), "safe identifier"),
    (lambda d: d.update(hermes_executable="hermes"), "absolute"),
    (lambda d: d.update(hermes_executable_sha256="E02455"), "64 lowercase hex"),
])
def test_invalid_identity_rejected(tmp_path: Path, mutate, message: str) -> None:
    data = dict(FROZEN)
    mutate(data)
    with pytest.raises(dragon_identity.DragonIdentityError, match=message):
        dragon_identity.load_dragon_identity(_write(tmp_path, data))


def test_non_object_and_bad_json_rejected(tmp_path: Path) -> None:
    with pytest.raises(dragon_identity.DragonIdentityError, match="JSON object"):
        dragon_identity.load_dragon_identity(_write(tmp_path, [FROZEN]))
    with pytest.raises(dragon_identity.DragonIdentityError, match="unreadable"):
        dragon_identity.load_dragon_identity(_write(tmp_path, "{not json"))


def test_adapter_constants_derive_from_identity_file() -> None:
    import hermes_session_adapter as adapter
    ident = dragon_identity.load_dragon_identity()
    assert adapter.DRAGON_IDENTITY == ident
    assert adapter.FROZEN_PROVIDER == ident.provider
    assert adapter.FROZEN_MODEL == ident.model
    assert adapter.PERSISTED_HERMES_B_SESSION_ID == ident.persisted_session_id
    assert adapter.COMPANION_REF == ident.companion_ref
    assert adapter.HERMES_PROFILE == ident.hermes_profile
    assert adapter.TRUSTED_HERMES_EXECUTABLE == ident.hermes_executable
    assert adapter.TRUSTED_HERMES_EXECUTABLE_SHA256 == ident.hermes_executable_sha256
    assert adapter.AdapterConfig.__dataclass_fields__["model"].default == ident.model
    assert adapter.AdapterConfig.__dataclass_fields__["provider"].default == ident.provider


def test_no_identity_literals_left_in_python_sources() -> None:
    for name in ("hermes_session_adapter.py", "live_claim_race_participant.py"):
        source = (PROJECT_ROOT / name).read_text(encoding="utf-8")
        for literal in (FROZEN["model"], FROZEN["persisted_session_id"], FROZEN["hermes_executable_sha256"]):
            assert f'"{literal}"' not in source, f"{literal} still hard-coded in {name}"
