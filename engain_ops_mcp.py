#!/usr/bin/env python3
"""
engain_ops_mcp.py - read-only EngAIn operations for Dragon, over MCP (stdio).

Three named operations, each a plain function that is testable on its own:

  door_status(source)            -> engain_door.py status  (read-only)
  door_query(source, query)      -> engain_door.py query   (read-only)
  gen2_scene(chapter_id, scene_id) -> Gen2 orchestrator, no --output (read-only)

engain_door.py's `ingest` is deliberately NOT exposed: it runs Mettaext's
pipeline_runner, which writes into EngAIn's stageroom.

Opt-in: tools are registered only when ENGAIN_OPS_ENABLED == "1". Hermes passes
that from its config `env:` block as "${ENGAIN_DRAGON_OPS}", so any Hermes
session started without ENGAIN_DRAGON_OPS=1 sees zero tools from this server.

Not a security boundary: Dragon keeps his other Hermes tools (incl. terminal).
These operations are a convenience and a structured-evidence path only.

Writes (the only ones this module makes; never inside EngAIn or this project):
  $XDG_STATE_HOME/engain/dragon3d/ops_artifacts/   (default ~/.local/state/...)
    - gen2_scene: the complete Gen2 artifact, always, as
      <scene_id>.<artifact_sha256[:16]>.json  (content-addressed; rewriting the
      same artifact is a no-op). The tool reply is a bounded summary that names
      this path and the artifact's sha256.
    - door_status/door_query: the complete door reply, only when it exceeds
      MAX_REPLY_CHARS, as door_<operation>.<sha256[:16]>.json.
  Files are written atomically (temp file in the same directory, then rename)
  with mode 0600 in a 0700 directory. Nothing deletes them.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

PROJECT_DIR = Path(__file__).resolve().parent
DOOR_PATH = PROJECT_DIR / "engain_door.py"
ENGAIN_PYTHON = "/usr/bin/python3"  # EngAIn's own interpreter, same as the Godot bridge uses
DEFAULT_ENGAIN_ROOT = "/home/mytruelove/Desktop/burdens_of_a_forgotten_past/EngAIn"

DOOR_TIMEOUT_S = 60
GEN2_TIMEOUT_S = 120
MAX_REPLY_CHARS = 16_000
MAX_LIST_ITEMS = 25
MAX_QUERY_CHARS = 200

CHAPTER_ID_RE = re.compile(r"^chapter\.[a-z0-9][a-z0-9_.]*$")
SCENE_ID_RE = re.compile(r"^scene\.([a-z0-9][a-z0-9_.]*)\.scene\d{3}$")
SOURCE_SUFFIXES = {".md", ".txt"}


class OpsError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _error(operation: str, exc: OpsError) -> dict:
    return {"ok": False, "operation": operation, "error": {"code": exc.code, "message": str(exc)}}


# ---------------------------------------------------------------- validation

def engain_root() -> Path:
    root = Path(os.environ.get("ENGAIN_ROOT") or DEFAULT_ENGAIN_ROOT)
    if not (root / "tier3" / "mettaextgen2" / "orchestrator.py").is_file():
        raise OpsError("ENGAIN_ROOT_INVALID", f"Gen2 orchestrator not found under {root}")
    return root


def validate_source(source: Any) -> Path:
    if not isinstance(source, str) or not source.strip() or "\x00" in source:
        raise OpsError("INVALID_SOURCE", "source must be a non-empty path string")
    path = Path(source)
    if not path.is_absolute():
        raise OpsError("INVALID_SOURCE", "source must be an absolute path")
    if path.suffix.lower() not in SOURCE_SUFFIXES:
        raise OpsError("INVALID_SOURCE", f"source must be one of {sorted(SOURCE_SUFFIXES)}")
    if not path.is_file():
        raise OpsError("SOURCE_NOT_FOUND", f"source file not found: {source}")
    return path


def validate_query(query: Any) -> str:
    if not isinstance(query, str) or not query.strip() or "\x00" in query:
        raise OpsError("INVALID_QUERY", "query must be a non-empty string")
    if len(query) > MAX_QUERY_CHARS:
        raise OpsError("INVALID_QUERY", f"query exceeds {MAX_QUERY_CHARS} characters")
    return query.strip()


def validate_scene_ids(chapter_id: Any, scene_id: Any) -> tuple[str, str]:
    if not isinstance(chapter_id, str) or not CHAPTER_ID_RE.match(chapter_id):
        raise OpsError("INVALID_CHAPTER_ID", "chapter_id must look like chapter.<book>.<name>")
    match = SCENE_ID_RE.match(scene_id) if isinstance(scene_id, str) else None
    if not match:
        raise OpsError("INVALID_SCENE_ID", "scene_id must look like scene.<book>.<name>.sceneNNN")
    if "chapter." + match.group(1) != chapter_id:
        raise OpsError("SCENE_CHAPTER_MISMATCH", f"{scene_id} does not belong to {chapter_id}")
    return chapter_id, scene_id


# ---------------------------------------------------------------- artifact store

def artifact_dir() -> Path:
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    path = base / "engain" / "dragon3d" / "ops_artifacts"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def store_artifact(stem: str, raw: bytes) -> tuple[Path, str]:
    digest = hashlib.sha256(raw).hexdigest()
    target = artifact_dir() / f"{stem}.{digest[:16]}.json"
    if not target.exists():
        fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=target.parent)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, target)
        finally:
            Path(tmp).unlink(missing_ok=True)
    return target, digest


# ---------------------------------------------------------------- subprocess

def _run(argv: list[str], *, cwd: Path, env_extra: dict, timeout: int) -> subprocess.CompletedProcess:
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(Path.home()),
           "PYTHONDONTWRITEBYTECODE": "1", **env_extra}
    try:
        return subprocess.run(argv, cwd=str(cwd), env=env, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise OpsError("TIMEOUT", f"{Path(argv[1]).name} exceeded {timeout}s") from exc
    except OSError as exc:
        raise OpsError("EXEC_FAILED", f"could not run {argv[0]}: {exc}") from exc


def _parse_json(stdout: bytes, label: str) -> dict:
    try:
        parsed = json.loads(stdout.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise OpsError("BAD_OUTPUT", f"{label} did not return one JSON document: {exc}") from exc
    if not isinstance(parsed, dict):
        raise OpsError("BAD_OUTPUT", f"{label} JSON root is not an object")
    return parsed


def _stderr_tail(proc: subprocess.CompletedProcess) -> str:
    return proc.stderr.decode("utf-8", "replace")[-600:]


# ---------------------------------------------------------------- operations

def _door(operation: str, args: list[str]) -> dict:
    root = engain_root()
    proc = _run([ENGAIN_PYTHON, str(DOOR_PATH), operation, *args], cwd=root,
                env_extra={"ENGAIN_ROOT": str(root)}, timeout=DOOR_TIMEOUT_S)
    if not proc.stdout.strip():
        raise OpsError("DOOR_FAILED", f"engain_door.py exited {proc.returncode}: {_stderr_tail(proc)}")
    reply = _parse_json(proc.stdout, "engain_door.py")  # door errors are JSON too; pass them through
    raw = json.dumps(reply, ensure_ascii=False, sort_keys=True).encode("utf-8")
    if len(raw) <= MAX_REPLY_CHARS:
        return reply
    path, digest = store_artifact(f"door_{operation}", raw)
    return {
        "ok": reply.get("ok"),
        "operation": operation,
        "authority": reply.get("authority"),
        "chapter_id": reply.get("chapter_id"),
        "truncated": True,
        "counts": {k: len(v) for k, v in reply.items() if isinstance(v, (list, dict))},
        "full_reply": {"path": str(path), "sha256": digest, "bytes": len(raw)},
    }


def door_status(source: str) -> dict:
    try:
        return _door("status", ["--source", str(validate_source(source))])
    except OpsError as exc:
        return _error("door_status", exc)


def door_query(source: str, query: str) -> dict:
    try:
        src = validate_source(source)
        return _door("query", ["--source", str(src), "--query", validate_query(query)])
    except OpsError as exc:
        return _error("door_query", exc)


def summarize_gen2(artifact: dict) -> dict:
    def items(key: str, fields: tuple[str, ...]) -> list:
        value = artifact.get(key) or []
        return [{f: e.get(f) for f in fields if f in e} for e in value[:MAX_LIST_ITEMS] if isinstance(e, dict)]

    sections = ("declared_entities", "declared_locations", "declared_events", "alias_candidates",
                "speech", "metadata_constraints", "continuity_flags", "spatial_signals",
                "distance_cues", "temporal_cues", "affect_cues", "terrain_descriptions",
                "challenges", "canon_claims")
    return {
        "contract": artifact.get("contract"),
        "parse_stage": artifact.get("parse_stage"),
        "authority_lane": artifact.get("authority_lane"),
        "scene": artifact.get("scene"),
        "source": artifact.get("source"),
        "source_sha256": artifact.get("source_sha256"),
        "source_text_id": artifact.get("source_text_id"),
        "counts": {k: len(artifact.get(k) or []) for k in sections},
        "entities": items("declared_entities", ("ref", "id", "surface", "status", "presence", "confidence")),
        "locations": items("declared_locations", ("ref", "id", "surface", "status", "confidence")),
        "warnings": [str(w)[:300] for w in (artifact.get("warnings") or [])[:MAX_LIST_ITEMS]],
    }


def gen2_scene(chapter_id: str, scene_id: str) -> dict:
    try:
        chapter_id, scene_id = validate_scene_ids(chapter_id, scene_id)
        root = engain_root()
        proc = _run([ENGAIN_PYTHON, "-m", "tier3.mettaextgen2.orchestrator",
                     "--chapter-id", chapter_id, "--scene-id", scene_id],
                    cwd=root, env_extra={"PYTHONPATH": "."}, timeout=GEN2_TIMEOUT_S)
        if proc.returncode != 0:
            raise OpsError("GEN2_FAILED", f"orchestrator exited {proc.returncode}: {_stderr_tail(proc)}")
        artifact = _parse_json(proc.stdout, "Gen2 orchestrator")
        if artifact.get("contract") != "mettaext.parse_artifact.v2":
            raise OpsError("BAD_OUTPUT", f"unexpected contract {artifact.get('contract')!r}")
        path, digest = store_artifact(scene_id, proc.stdout)
        return {
            "ok": True,
            "operation": "gen2_scene",
            "authority": "evidence_only",
            "chapter_id": chapter_id,
            "scene_id": scene_id,
            "summary": summarize_gen2(artifact),
            "full_artifact": {"path": str(path), "sha256": digest, "bytes": len(proc.stdout)},
        }
    except OpsError as exc:
        return _error("gen2_scene", exc)


# ---------------------------------------------------------------- MCP server

def build_server(enabled: bool):
    from mcp.server.fastmcp import FastMCP

    server = FastMCP("engain_ops")
    if enabled:
        server.tool(description="Read-only: Mettaext ingestion status for one manuscript chapter file "
                                "(absolute .md/.txt path).")(door_status)
        server.tool(description="Read-only: search one already-ingested chapter's Mettaext evidence "
                                "for a name or phrase.")(door_query)
        server.tool(description="Read-only: run EngAIn Gen2 on one Chapterroom scene. Returns a bounded "
                                "summary plus the path and sha256 of the full stored artifact.")(gen2_scene)
    return server


def main() -> None:
    build_server(os.environ.get("ENGAIN_OPS_ENABLED") == "1").run()


if __name__ == "__main__":
    main()
