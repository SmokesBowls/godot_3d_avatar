"""dragon_identity.py - the Dragon's Hermes identity as explicit configuration.

Step 1 of identity extraction (2026-10-06): the provider / model / persisted
session / trusted-executable identity that hermes_session_adapter.py used to
hard-code now lives in `dragon_identity.json` next to this file. This is not a
selector. There is exactly one identity file and it is read as-is. Values are
unchanged from the frozen constants they replace.

Fail-closed: a missing, unreadable or invalid identity file raises
DragonIdentityError. There is no fallback identity, because a silent default
would defeat the point of the freeze.

Stdlib only, so lightweight callers (live_claim_race_participant.py) can import
it without pulling in the adapter's dependency chain.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

IDENTITY_SCHEMA = "engain.dragon_identity.v1"
DEFAULT_IDENTITY_PATH = Path(__file__).resolve().with_name("dragon_identity.json")

_SAFE_IDENTIFIER = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_REQUIRED_KEYS = frozenset({
    "schema", "profile_id", "hermes_profile", "companion_ref", "provider", "model",
    "persisted_session_id", "hermes_executable", "hermes_executable_sha256",
})


class DragonIdentityError(RuntimeError):
    pass


@dataclass(frozen=True)
class DragonIdentity:
    profile_id: str
    hermes_profile: str
    companion_ref: str
    provider: str
    model: str
    persisted_session_id: str
    hermes_executable: Path
    hermes_executable_sha256: str


def load_dragon_identity(path: Path = DEFAULT_IDENTITY_PATH) -> DragonIdentity:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise DragonIdentityError(f"dragon identity file missing: {path}") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise DragonIdentityError(f"dragon identity file unreadable: {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise DragonIdentityError(f"dragon identity must be a JSON object: {path}")
    keys = set(raw)
    if keys != _REQUIRED_KEYS:
        raise DragonIdentityError(
            f"dragon identity keys mismatch: missing={sorted(_REQUIRED_KEYS - keys)} "
            f"unexpected={sorted(keys - _REQUIRED_KEYS)}"
        )
    if raw["schema"] != IDENTITY_SCHEMA:
        raise DragonIdentityError(f"dragon identity schema must be {IDENTITY_SCHEMA!r}")
    for key in ("profile_id", "hermes_profile", "companion_ref", "provider", "model", "persisted_session_id"):
        value = raw[key]
        if not isinstance(value, str) or not _SAFE_IDENTIFIER.fullmatch(value):
            raise DragonIdentityError(f"dragon identity {key} is not a safe identifier: {value!r}")
    executable = raw["hermes_executable"]
    if not isinstance(executable, str) or not Path(executable).is_absolute():
        raise DragonIdentityError("dragon identity hermes_executable must be an absolute path")
    digest = raw["hermes_executable_sha256"]
    if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
        raise DragonIdentityError("dragon identity hermes_executable_sha256 must be 64 lowercase hex chars")
    return DragonIdentity(
        profile_id=raw["profile_id"],
        hermes_profile=raw["hermes_profile"],
        companion_ref=raw["companion_ref"],
        provider=raw["provider"],
        model=raw["model"],
        persisted_session_id=raw["persisted_session_id"],
        hermes_executable=Path(executable),
        hermes_executable_sha256=digest,
    )
