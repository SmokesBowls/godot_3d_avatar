#!/usr/bin/env python3
"""dragon_session_binding.py - which Hermes provider session the Dragon is on.

Identity extraction step 2 (2026-10-07): the approved profile (provider,
model, companion, trusted binary) stays in dragon_identity.json. The
*operational* question of which Hermes session is active lives here, so the
session can rotate when its context bloats or hangs without the profile
changing.

    <project>/.godot/dragon_session_binding.json   (engain.dragon_session_binding.v1)

Resolution (read-only, used by the adapter, the race participant and, through
its own GDScript reader, the Godot bridge and capture):
  * no binding file    -> the identity's persisted_session_id (the genesis
                          session; exactly the behaviour before this step)
  * valid binding file -> its provider_session_id
  * invalid binding    -> DragonSessionBindingError (fail closed; never a
                          silent fall back to genesis)

Rotation happens only through this module's command line, which the launcher
calls for `launch_dragon3d.sh --fresh-session`:
  1. read and validate the current binding;
  2. create a new Hermes session (one bootstrap turn without --resume, via
     the adapter's hardened HermesCLIClient);
  3. validate the new id (safe identifier, different from the current one);
  4. write the binding atomically (O_EXCL temp file in the same directory,
     fsync, re-read and validate, rename into place, fsync the directory).
Any failure before the rename leaves the existing binding untouched. Old
Hermes sessions are never deleted. Nothing in the Dragon's own request,
response or coordination paths imports the write path. The shared EngAIn
continuity session (ENGAIN_CONTINUITY_SHARED_SESSION_ID) is not touched: a
fresh provider session is a new reasoning window on the same Dragon.

Importable parts are stdlib-only; HermesCLIClient is imported lazily, by the
`fresh` command only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import stat
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import dragon_identity

BINDING_SCHEMA = "engain.dragon_session_binding.v1"
BINDING_FILENAME = "dragon_session_binding.json"
MAX_BINDING_BYTES = 65_536
_KEYS = frozenset({"schema", "profile_id", "provider_session_id", "previous_provider_session_id", "bound_at"})
_SAFE_IDENTIFIER = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
# Every value is a string so the Godot reader can apply the same strict
# "JSON object of strings" syntax gate it uses for dragon_identity.json.
_BOUND_AT = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")
BOOTSTRAP_MESSAGE = (
    "Session bootstrap for the EngAIn 3D Dragon. A fresh Hermes provider session is "
    "being opened because the previous one is being retired. Nothing has happened in "
    "the world. Respond per your contract with an observation whose narrative_response "
    "is: Fresh session ready."
)


class DragonSessionBindingError(RuntimeError):
    pass


@dataclass(frozen=True)
class SessionBinding:
    profile_id: str
    provider_session_id: str
    previous_provider_session_id: Optional[str]
    bound_at: Optional[str]
    source: str  # "genesis" (no binding file) | "binding"


def binding_path(project_dir: Path) -> Path:
    return Path(project_dir) / ".godot" / BINDING_FILENAME


def _reject_duplicate_keys(pairs):
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise DragonSessionBindingError(f"duplicate key in session binding: {key!r}")
        seen[key] = value
    return seen


def _validate(raw: object, identity: dragon_identity.DragonIdentity) -> SessionBinding:
    if not isinstance(raw, dict):
        raise DragonSessionBindingError("session binding must be a JSON object")
    if set(raw) != _KEYS:
        raise DragonSessionBindingError(
            f"session binding keys mismatch: missing={sorted(_KEYS - set(raw))} "
            f"unexpected={sorted(set(raw) - _KEYS)}"
        )
    if raw["schema"] != BINDING_SCHEMA:
        raise DragonSessionBindingError(f"session binding schema must be {BINDING_SCHEMA!r}")
    if raw["profile_id"] != identity.profile_id:
        raise DragonSessionBindingError(
            f"session binding belongs to profile {raw['profile_id']!r}, not {identity.profile_id!r}"
        )
    session = raw["provider_session_id"]
    if not isinstance(session, str) or not _SAFE_IDENTIFIER.fullmatch(session):
        raise DragonSessionBindingError("session binding provider_session_id is not a safe identifier")
    previous = raw["previous_provider_session_id"]
    if not isinstance(previous, str) or (previous and not _SAFE_IDENTIFIER.fullmatch(previous)):
        raise DragonSessionBindingError(
            "session binding previous_provider_session_id must be \"\" or a safe identifier")
    if previous == session:
        raise DragonSessionBindingError("session binding previous and active sessions are identical")
    bound_at = raw["bound_at"]
    if not isinstance(bound_at, str) or not _BOUND_AT.fullmatch(bound_at):
        raise DragonSessionBindingError("session binding bound_at must be UTC 'YYYY-MM-DDTHH:MM:SSZ'")
    return SessionBinding(identity.profile_id, session, previous or None, bound_at, "binding")


def _read_bounded_regular(path: Path) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        raise DragonSessionBindingError(f"session binding unreadable: {path}: {exc}") from exc
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise DragonSessionBindingError("session binding is not a regular file")
        data = os.read(fd, MAX_BINDING_BYTES + 1)
    finally:
        os.close(fd)
    if len(data) > MAX_BINDING_BYTES:
        raise DragonSessionBindingError("session binding exceeds the safe size limit")
    return data


def load_active_session(identity: dragon_identity.DragonIdentity, project_dir: Path) -> SessionBinding:
    path = binding_path(project_dir)
    try:
        os.lstat(path)
    except FileNotFoundError:
        return SessionBinding(identity.profile_id, identity.persisted_session_id, None, None, "genesis")
    try:
        raw = json.loads(_read_bounded_regular(path).decode("utf-8"), object_pairs_hook=_reject_duplicate_keys)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DragonSessionBindingError(f"session binding is not valid JSON: {exc}") from exc
    return _validate(raw, identity)


def write_binding(identity: dragon_identity.DragonIdentity, project_dir: Path,
                  provider_session_id: str, previous_provider_session_id: Optional[str],
                  bound_at: str) -> SessionBinding:
    """Atomically replace the binding. Raises before the rename on any problem."""
    record = {
        "schema": BINDING_SCHEMA,
        "profile_id": identity.profile_id,
        "provider_session_id": provider_session_id,
        "previous_provider_session_id": previous_provider_session_id or "",
        "bound_at": bound_at,
    }
    expected = _validate(record, identity)  # never write something we would refuse to read
    payload = (json.dumps(record, indent=2, sort_keys=True) + "\n").encode("utf-8")

    state_dir = binding_path(project_dir).parent
    state_dir.mkdir(parents=True, exist_ok=True)
    dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    dir_fd = os.open(state_dir, dir_flags)
    temp_name = f".{BINDING_FILENAME}.{secrets.token_hex(8)}.tmp"
    temp_created = False
    try:
        fd = os.open(temp_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
                     | getattr(os, "O_CLOEXEC", 0), 0o600, dir_fd=dir_fd)
        temp_created = True
        try:
            view = memoryview(payload)
            while view:
                written = os.write(fd, view)
                view = view[written:]
            os.fsync(fd)
        finally:
            os.close(fd)
        reread = json.loads(_read_bounded_regular(state_dir / temp_name).decode("utf-8"),
                            object_pairs_hook=_reject_duplicate_keys)
        if _validate(reread, identity) != expected:
            raise DragonSessionBindingError("session binding temp file did not round-trip")
        os.replace(temp_name, BINDING_FILENAME, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        temp_created = False
        os.fsync(dir_fd)
    finally:
        if temp_created:
            try:
                os.unlink(temp_name, dir_fd=dir_fd)
            except FileNotFoundError:
                pass
        os.close(dir_fd)
    return expected


def rotate_fresh_session(identity: dragon_identity.DragonIdentity, project_dir: Path,
                         create_session: Callable[[], str],
                         now: Callable[[], str] = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                         ) -> SessionBinding:
    current = load_active_session(identity, project_dir)  # refuses to rotate over a corrupt binding
    new_session = create_session()
    if not isinstance(new_session, str) or not _SAFE_IDENTIFIER.fullmatch(new_session):
        raise DragonSessionBindingError(f"new Hermes session id is not a safe identifier: {new_session!r}")
    if new_session == current.provider_session_id:
        raise DragonSessionBindingError("Hermes returned the current session instead of a fresh one")
    return write_binding(identity, project_dir, new_session, current.provider_session_id, now())


def create_hermes_session(identity: dragon_identity.DragonIdentity, project_dir: Path) -> str:
    """One bootstrap turn without --resume through the adapter's hardened client."""
    import hermes_session_adapter as adapter  # lazy: heavy dependency chain

    client = adapter.HermesCLIClient(
        provider=identity.provider, model=identity.model, profile=identity.hermes_profile,
        project_dir=Path(project_dir), session_id=None, allow_new_session=True,
    )
    client.chat([{"role": "user", "content": BOOTSTRAP_MESSAGE}])
    receipt = client.take_provider_receipt()
    if receipt is None:
        raise DragonSessionBindingError("Hermes did not confirm the new session")
    return receipt.session_id


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(description="Show or rotate the Dragon's Hermes provider session.")
    parser.add_argument("command", choices=("show", "fresh"))
    parser.add_argument("--project-dir", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args(argv)
    try:
        identity = dragon_identity.load_dragon_identity()
        if args.command == "show":
            binding = load_active_session(identity, args.project_dir)
        else:
            binding = rotate_fresh_session(identity, args.project_dir,
                                           lambda: create_hermes_session(identity, args.project_dir))
    except Exception as exc:  # report and exit non-zero; the binding is unchanged
        print(f"dragon_session_binding: {args.command} failed, binding unchanged: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({
        "profile_id": binding.profile_id, "provider_session_id": binding.provider_session_id,
        "previous_provider_session_id": binding.previous_provider_session_id,
        "bound_at": binding.bound_at, "source": binding.source,
    }))
    return 0


if __name__ == "__main__":
    sys.exit(main())
