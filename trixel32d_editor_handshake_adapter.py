#!/usr/bin/env python3
"""Narrow Dragon-side adapter for the proven Trixel3.2d handshake.

Scope, deliberately tight (2026-09-23 handshake proof, not a general
integration): this module does exactly two things.

1. Runs the already-proven, already-real EngAIn <-> Trixel3.2d transport
   chain by invoking EngAIn's trixel32d_editor_handshake_proof_v1.py as a
   SEPARATE PROCESS (never a cross-repo import -- matches the same
   no-cross-repo-code-import discipline EngAIn itself uses for the
   Trixel3.2d boundary; see that script's own docstring).
2. Packages the real, factual result of that run into the SAME
   editor-report shape hermes_session_adapter.py's existing coordination
   lane already expects (EDITOR_REPORT_SCHEMA_ID / EDITOR_REPORT_KEYS),
   and writes it into a coordination inbox using the SAME atomic-drop
   convention _claim_coordination_report() already claims from. This is
   an existing, live, production channel (Dragon <-> Editor coordination
   reports) -- nothing new is added to hermes_session_adapter.py itself.

Explicitly NOT in scope: WorldField generation from prose, scene
construction, Godot import, a new capability/tool-registry framework, a
new authorization model, or any lifecycle vocabulary beyond the real one
this repo already uses (INTAKE_ACCEPTED / REJECTED / applied / failed).
The report's runtime_result fields are copied verbatim from the real
receipt's own hardcoded-False fields (collision_authorized,
godot_runtime_executed, scene_attached, world_mutated,
runtime_quarantine_changed) -- this adapter never asserts anything
stronger than what the receipt itself proves: transport/processing
acceptance, not canon admission, not a loaded/visible scene.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from hermes_session_adapter import (  # noqa: E402
    CALLER_ID,
    COORDINATION_MESSAGE_ID_PATTERN,
    EDITOR_REPORT_SCHEMA_ID,
)

ENGAIN_REPO_ROOT = Path(
    "/home/mytruelove/Desktop/burdens_of_a_forgotten_past/EngAIn"
)
EDITOR_HANDSHAKE_EXECUTOR = (
    ENGAIN_REPO_ROOT / "executors" / "trixel32d_editor_handshake_proof_v1.py"
)
RESULT_LINE_PREFIX = "EDITOR_HANDSHAKE_RESULT: "

_MESSAGE_ID_SAFE = re.compile(r"[^0-9A-Za-z_]")


class HandshakeTransportError(RuntimeError):
    """The EngAIn-side executor could not be run or produced no parseable result."""


def run_trixel_handshake(*, timeout_seconds: float = 130.0) -> dict[str, Any]:
    """Runs the real, proven EngAIn<->Trixel3.2d transport chain as a
    subprocess and returns its parsed EDITOR_HANDSHAKE_RESULT line.

    Never imports EngAIn or Trixel3.2d code directly -- the subprocess
    boundary is the point, not an implementation convenience."""
    if not EDITOR_HANDSHAKE_EXECUTOR.exists():
        raise HandshakeTransportError(
            f"EngAIn editor-handshake executor not found: {EDITOR_HANDSHAKE_EXECUTOR}"
        )
    try:
        proc = subprocess.run(
            [sys.executable, str(EDITOR_HANDSHAKE_EXECUTOR)],
            cwd=ENGAIN_REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        raise HandshakeTransportError(
            f"trixel32d_editor_handshake_proof_v1.py timed out after {timeout_seconds}s"
        ) from exc

    result_line = None
    for line in proc.stdout.splitlines():
        if line.startswith(RESULT_LINE_PREFIX):
            result_line = line[len(RESULT_LINE_PREFIX):]
    if result_line is None:
        raise HandshakeTransportError(
            "no EDITOR_HANDSHAKE_RESULT line in executor output; "
            f"returncode={proc.returncode} stdout={proc.stdout!r} stderr={proc.stderr!r}"
        )
    try:
        parsed = json.loads(result_line)
    except json.JSONDecodeError as exc:
        raise HandshakeTransportError(
            f"EDITOR_HANDSHAKE_RESULT line was not valid JSON: {result_line!r}"
        ) from exc
    parsed["_returncode"] = proc.returncode
    parsed["_stdout"] = proc.stdout
    parsed["_stderr"] = proc.stderr
    return parsed


def build_editor_report(
    handshake: dict[str, Any],
    *,
    parent_message_id: str = "dragon_trixel32d_handshake_proof",
) -> dict[str, Any]:
    """Maps a real run_trixel_handshake() result onto the existing
    engain.editor_report.v1 shape. Invents no new lifecycle vocabulary --
    "applied"/"failed" are the only two status values this schema itself
    accepts (see hermes_session_adapter._read_coordination_report)."""
    ok = bool(handshake.get("ok"))
    status = "applied" if ok else "failed"
    request_id = handshake.get("request_id") or "unknown_request"
    raw_message_id = f"trixel_handshake_{request_id}_{int(time.time())}"
    message_id = _MESSAGE_ID_SAFE.sub("_", raw_message_id)[:128]
    if not COORDINATION_MESSAGE_ID_PATTERN.fullmatch(message_id):
        raise ValueError(f"generated message_id does not satisfy the coordination pattern: {message_id!r}")

    handshake_status = handshake.get("status", "unknown")
    if ok:
        execution_summary = (
            f"Trixel3.2d editor handshake {handshake_status} for request_id={request_id}, "
            f"surface_id={handshake.get('surface_id')}."
        )
        errors: list[dict[str, Any]] = []
        result_text = (
            f"receipt_path={handshake.get('receipt_path')} "
            f"request_sha256={handshake.get('request_sha256')} "
            f"response_sha256={handshake.get('response_sha256')}"
        )
    else:
        execution_summary = (
            f"Trixel3.2d editor handshake FAILED ({handshake_status}) for request_id={request_id}."
        )
        errors = [{
            "message": handshake.get("error")
            or handshake.get("stderr")
            or f"handshake status={handshake_status}",
        }]
        result_text = None

    runtime_result = {
        "collision_authorized": bool(handshake.get("collision_authorized", False)),
        "godot_runtime_executed": bool(handshake.get("godot_runtime_executed", False)),
        "scene_attached": bool(handshake.get("scene_attached", False)),
        "world_mutated": bool(handshake.get("world_mutated", False)),
        "runtime_quarantine_changed": bool(handshake.get("runtime_quarantine_changed", False)),
    }

    return {
        "schema": EDITOR_REPORT_SCHEMA_ID,
        "message_id": message_id,
        "parent_message_id": parent_message_id,
        "source": "editor",
        "destination": CALLER_ID,
        "kind": "trixel32d_handshake_report",
        "created_at": time.time(),
        "edit_id": f"trixel32d_{request_id}",
        "edit_receipt_state": handshake_status,
        "status": status,
        "files_created": [],
        "files_modified": [],
        "files_deleted": [],
        "execution_summary": execution_summary,
        "errors": errors,
        "warnings": [],
        "validation_result": {"status": handshake_status, "checks": []},
        "runtime_result": runtime_result,
        "body": execution_summary,
        "result_text": result_text,
    }


def write_editor_report(coordination_inbox_dir: Path, report: dict[str, Any]) -> Path:
    """Writes one editor_report.<message_id>.attempt0.json into the inbox
    using the exact filename convention _claim_coordination_report()
    already claims from -- no new file convention introduced."""
    message_id = report["message_id"]
    coordination_inbox_dir.mkdir(parents=True, exist_ok=True)
    path = coordination_inbox_dir / f"editor_report.{message_id}.attempt0.json"
    if path.exists():
        raise FileExistsError(f"editor report already exists, refusing to overwrite: {path}")
    path.write_text(json.dumps(report), encoding="utf-8")
    return path


def main() -> int:
    handshake = run_trixel_handshake()
    report = build_editor_report(handshake)
    print(f"[trixel32d_editor_handshake_adapter] handshake ok={handshake.get('ok')} "
          f"status={handshake.get('status')} request_id={handshake.get('request_id')}")
    print(f"[trixel32d_editor_handshake_adapter] report message_id={report['message_id']} "
          f"status={report['status']}")
    return 0 if handshake.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
