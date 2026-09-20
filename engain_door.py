#!/usr/bin/env python3
"""
engain_door.py - Dragon's explicit, read-only doorway into Mettaext.

Standalone CLI, invoked as a subprocess by Dragon's bridge. Never scans
or chooses source chapters; the caller always supplies an explicit
--source path. Owns ENGAIN_ROOT resolution, Mettaext's stageroom layout,
chapter/scene id derivation, and evidence normalization. Does not own
canon decisions, source discovery, or runtime mutation -- those stay
with MrLore / Dragon / the Builder, per Mettaext's own stageroom
doctrine ("Mettaext does not dispatch. Consumers pull from stageroom.
Presence in stageroom is evidence only, not canon, not runtime truth.").

Interface frozen in the engain-avatar-audit repo before this file was
written:
  full audit/09-15-2026-engain-door-contract-v1.md
  full audit/09-15-2026-engain-door-contract-amendment-fail-closed-collision.md

stdout carries exactly one JSON document per invocation, nothing else.
All diagnostics (including Mettaext's own chatty subprocess output)
go to stderr.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

RAW_TEXT_HIT_CAP = 200
INGEST_TIMEOUT_S = 180
ELIGIBLE_SEGMENT_TAGS = {"narration", "dialogue"}


class DoorError(Exception):
    def __init__(self, code: str, message: str, detail: Any = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail


def _exit_code_for(code: str) -> int:
    return 2 if code == "INGEST_FAILED" else 1


# ---------------------------------------------------------------------------
# ENGAIN_ROOT / stageroom layout
# ---------------------------------------------------------------------------

def resolve_engain_root() -> Path:
    raw = os.environ.get("ENGAIN_ROOT")
    if not raw:
        raise DoorError("METTAEXT_NOT_FOUND", "ENGAIN_ROOT is not set.")
    root = Path(raw)
    if not (root / "tier3" / "mettaext" / "pipeline_runner.py").exists():
        raise DoorError(
            "METTAEXT_NOT_FOUND",
            f"$ENGAIN_ROOT/tier3/mettaext/pipeline_runner.py not found under {root}",
        )
    return root


def resolve_source(raw_source: str) -> Path:
    src = Path(raw_source)
    if not src.exists():
        raise DoorError("SOURCE_NOT_FOUND", f"Source not found: {raw_source}")
    return src.resolve()


def stageroom_root(engain_root: Path) -> Path:
    return engain_root / "tier3" / "mettaext" / "stageroom"


def chapterroom_root(engain_root: Path) -> Path:
    return stageroom_root(engain_root) / "output" / "chapterroom"


def passroom_root(engain_root: Path) -> Path:
    return stageroom_root(engain_root) / "output" / "passroom"


def rel_to_stageroom(path: Path, engain_root: Path) -> str:
    return str(path.resolve().relative_to(stageroom_root(engain_root).resolve()))


# ---------------------------------------------------------------------------
# Status / idempotency / collision detection
#
# Pass A's own output filename is out_passA_<input_stem>.json -- named
# from the bare input filename only, no folder/book context, even though
# the chapter_id INSIDE it is folder-aware (verified: real run produced
# out_passA_016_the_choice_third_coming.json containing
# chapter_id "chapter.book004.016_the_choice_third_coming"). Two
# different sources sharing a stem would collide at this path. Guard:
# read the existing artifact's source_file field (verified: always
# str(Path(input).resolve())) and require an exact match.
# ---------------------------------------------------------------------------

def resolve_status(engain_root: Path, source: Path) -> dict:
    stem = source.stem
    passA_path = chapterroom_root(engain_root) / f"out_passA_{stem}.json"

    if not passA_path.exists():
        return {
            "ingestion_status": "not_ingested",
            "chapter_id": None,
            "scene_count": None,
            "boundary_method": None,
            "authority_state": None,
            "authored_scene_boundaries_proven": None,
            "collision": None,
            "warning": None,
        }

    try:
        passA_data = json.loads(passA_path.read_text(encoding="utf-8"))
    except Exception:
        return {
            "ingestion_status": "not_ingested",
            "chapter_id": None,
            "scene_count": None,
            "boundary_method": None,
            "authority_state": None,
            "authored_scene_boundaries_proven": None,
            "collision": None,
            "warning": (
                f"Existing Pass A artifact at {passA_path} could not be "
                "parsed as JSON; treating as not ingested."
            ),
        }

    recorded_source = passA_data.get("source_file")
    if recorded_source is None or Path(recorded_source).resolve() != source:
        return {
            "ingestion_status": "stem_collision",
            "chapter_id": None,
            "scene_count": None,
            "boundary_method": None,
            "authority_state": None,
            "authored_scene_boundaries_proven": None,
            "collision": {
                "expected_artifact": rel_to_stageroom(passA_path, engain_root),
                "conflicting_source": recorded_source,
            },
            "warning": (
                "A different source with the same filename stem occupies "
                "the expected Pass A artifact path. This source has not "
                "been ingested and ingest will refuse until the collision "
                "is resolved."
            ),
        }

    chapter_id = passA_data.get("chapter_id")
    scene_count = None
    boundary_method = None
    authority_state = None
    authored_scene_boundaries_proven = None
    if chapter_id:
        index_path = (
            chapterroom_root(engain_root)
            / "scene_packets"
            / chapter_id
            / "scene_packets_index.json"
        )
        if index_path.exists():
            try:
                index_data = json.loads(index_path.read_text(encoding="utf-8"))
                scene_count = index_data.get("scene_count")
                # 2026-09-19 door-visibility fix (engain-avatar-audit's
                # 09-19-2026-engain-door-contract-amendment-authored-
                # boundary-provenance.md): scene_packets_index.json has
                # carried these three fields since passC_scene_packet_
                # writer.py was written -- they were simply never read
                # here. No new inference: this is the same authority_
                # state/boundary_method/authored_scene_boundaries_proven
                # Pass B/C already compute and record.
                boundary_method = index_data.get("boundary_method")
                authority_state = index_data.get("authority_state")
                authored_scene_boundaries_proven = index_data.get(
                    "authored_scene_boundaries_proven"
                )
            except Exception:
                pass

    return {
        "ingestion_status": "existing",
        "chapter_id": chapter_id,
        "scene_count": scene_count,
        "boundary_method": boundary_method,
        "authority_state": authority_state,
        "authored_scene_boundaries_proven": authored_scene_boundaries_proven,
        "collision": None,
        "warning": None,
    }


# ---------------------------------------------------------------------------
# status
# ---------------------------------------------------------------------------

def op_status(engain_root: Path, source: Path) -> dict:
    st = resolve_status(engain_root, source)
    return {
        "ok": True,
        "operation": "status",
        "authority": "evidence_only",
        "source": {"path": str(source), "exists": True},
        "ingestion_status": st["ingestion_status"],
        "chapter_id": st["chapter_id"],
        "scene_count": st["scene_count"],
        "boundary_method": st["boundary_method"],
        "authority_state": st["authority_state"],
        "authored_scene_boundaries_proven": st["authored_scene_boundaries_proven"],
        "collision": st["collision"],
        "warning": st["warning"],
    }


# ---------------------------------------------------------------------------
# ingest
# ---------------------------------------------------------------------------

def op_ingest(engain_root: Path, source: Path) -> dict:
    st = resolve_status(engain_root, source)

    if st["ingestion_status"] == "stem_collision":
        raise DoorError(
            "SOURCE_STEM_COLLISION",
            "Refusing to ingest: a different source already occupies this "
            "chapter's expected Pass A artifact path. pipeline_runner was "
            "not invoked.",
            detail=st["collision"],
        )

    if st["ingestion_status"] == "existing":
        return {
            "ok": True,
            "operation": "ingest",
            "authority": "evidence_only",
            "source": {"path": str(source), "exists": True},
            "ingestion_status": "existing",
            "chapter_id": st["chapter_id"],
            "scene_count": st["scene_count"],
            "warning": None,
        }

    cmd = [sys.executable, "-m", "tier3.mettaext.pipeline_runner", str(source)]
    try:
        result = subprocess.run(
            cmd,
            cwd=str(engain_root),
            capture_output=True,
            text=True,
            timeout=INGEST_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired as exc:
        sys.stderr.write(exc.stdout or "")
        sys.stderr.write(exc.stderr or "")
        raise DoorError(
            "INGEST_FAILED",
            f"pipeline_runner timed out after {INGEST_TIMEOUT_S}s.",
            detail=(exc.stderr or "")[-4000:],
        )

    sys.stderr.write(result.stdout or "")
    sys.stderr.write(result.stderr or "")

    if result.returncode != 0:
        tail = (result.stderr or result.stdout or "")[-4000:]
        raise DoorError(
            "INGEST_FAILED",
            f"pipeline_runner exited {result.returncode}.",
            detail=tail,
        )

    post = resolve_status(engain_root, source)
    if post["ingestion_status"] != "existing":
        raise DoorError(
            "INGEST_FAILED",
            "pipeline_runner exited 0 but no valid Pass A artifact was "
            "found afterward.",
            detail={"observed_status": post["ingestion_status"]},
        )

    manifest_path = stageroom_root(engain_root) / "mettaext_done_manifest.json"
    if not manifest_path.exists():
        raise DoorError(
            "MANIFEST_INVALID",
            "Pass A artifacts landed but mettaext_done_manifest.json is "
            "missing after ingest.",
            detail=str(manifest_path),
        )
    try:
        json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise DoorError(
            "MANIFEST_INVALID",
            "Pass A artifacts landed but mettaext_done_manifest.json is "
            "not valid JSON.",
            detail=str(exc),
        )

    return {
        "ok": True,
        "operation": "ingest",
        "authority": "evidence_only",
        "source": {"path": str(source), "exists": True},
        "ingestion_status": "created",
        "chapter_id": post["chapter_id"],
        "scene_count": post["scene_count"],
        "warning": None,
    }


# ---------------------------------------------------------------------------
# query - lane A (raw text) + lane B (=entities_observed)
# ---------------------------------------------------------------------------

def _iter_scene_ids(engain_root: Path, chapter_id: str) -> list:
    index_path = (
        chapterroom_root(engain_root) / "scene_packets" / chapter_id / "scene_packets_index.json"
    )
    if not index_path.exists():
        raise DoorError(
            "EVIDENCE_NOT_FOUND",
            f"scene_packets_index.json not found for {chapter_id}.",
        )
    try:
        index_data = json.loads(index_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise DoorError(
            "QUERY_FAILED", f"scene_packets_index.json could not be parsed: {exc}"
        )
    return [p["scene_id"] for p in index_data.get("packets", []) if "scene_id" in p]


def _parse_pass1_line(line: str) -> Optional[tuple]:
    """Returns (tag, rest) for a '{type:TAG[, key:value]} REST' line, or
    None if the line doesn't match that verified format."""
    if not line.startswith("{type:"):
        return None
    close = line.find("}")
    if close == -1:
        return None
    header = line[len("{type:"):close]
    tag = header.split(",")[0].strip()
    rest = line[close + 1:].lstrip()
    return tag, rest


def _raw_text_hits(engain_root: Path, chapter_id: str, scene_id: str, query: str) -> Optional[list]:
    pass1_path = passroom_root(engain_root) / scene_id / f"out_pass1_{scene_id}.txt"
    if not pass1_path.exists():
        return None

    try:
        lines = pass1_path.read_text(encoding="utf-8").splitlines()
    except Exception as exc:
        raise DoorError("QUERY_FAILED", f"{pass1_path} could not be read: {exc}")

    last_marker_idx = -1
    for i, raw_line in enumerate(lines):
        parsed = _parse_pass1_line(raw_line)
        if parsed and parsed[0] == "scene_header":
            last_marker_idx = i

    q = query.lower()
    hits = []
    for i, raw_line in enumerate(lines):
        if i <= last_marker_idx:
            continue
        parsed = _parse_pass1_line(raw_line)
        if not parsed:
            continue
        tag, rest = parsed
        if tag not in ELIGIBLE_SEGMENT_TAGS:
            continue
        if q in rest.lower():
            hits.append({
                "kind": "raw_text",
                "scene_id": scene_id,
                "chapter_id": chapter_id,
                "artifact": rel_to_stageroom(pass1_path, engain_root),
                "artifact_line": i + 1,
                "segment_type": tag,
                "text": rest,
            })
    return hits


def _entity_observation_hits(engain_root: Path, chapter_id: str, scene_id: str, query: str) -> Optional[list]:
    zonj_path = passroom_root(engain_root) / scene_id / f"{scene_id}.zonj.json"
    if not zonj_path.exists():
        return None

    try:
        data = json.loads(zonj_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise DoorError("QUERY_FAILED", f"{zonj_path} could not be parsed: {exc}")

    entities = data.get("=entities_observed") or []
    q = query.lower()
    hits = []
    for ent in entities:
        name = ent.get("name", "") or ""
        if q in name.lower():
            hits.append({
                "kind": "entity_observation",
                "scene_id": scene_id,
                "chapter_id": chapter_id,
                "artifact": rel_to_stageroom(zonj_path, engain_root),
                "name": ent.get("name"),
                "known": ent.get("known"),
                "spawnable": ent.get("spawnable"),
                "classification": ent.get("classification"),
                "mentions": ent.get("mentions"),
            })
    return hits


def op_query(engain_root: Path, source: Path, query: str) -> dict:
    if not query or not query.strip():
        raise DoorError("QUERY_FAILED", "--query must be a non-empty string.")

    st = resolve_status(engain_root, source)

    if st["ingestion_status"] == "stem_collision":
        raise DoorError(
            "SOURCE_STEM_COLLISION",
            "A different source occupies this chapter's expected Pass A "
            "artifact. Query refused; no evidence was read.",
            detail=st["collision"],
        )

    if st["ingestion_status"] == "not_ingested":
        raise DoorError(
            "INGEST_REQUIRED",
            "Source has not been ingested. Call `ingest` before `query`.",
        )

    chapter_id = st["chapter_id"]
    scene_ids = _iter_scene_ids(engain_root, chapter_id)

    hits: list = []
    missing_scenes: list = []
    truncated = False

    for scene_id in scene_ids:
        raw_hits = _raw_text_hits(engain_root, chapter_id, scene_id, query)
        if raw_hits is None:
            missing_scenes.append(scene_id)
            continue
        for h in raw_hits:
            if len(hits) >= RAW_TEXT_HIT_CAP:
                truncated = True
                break
            hits.append(h)
        if truncated:
            break

    if missing_scenes and len(missing_scenes) == len(scene_ids):
        raise DoorError(
            "EVIDENCE_NOT_FOUND",
            f"No raw-text evidence found for any scene of {chapter_id}.",
            detail={"scene_ids": scene_ids},
        )

    if not truncated:
        for scene_id in scene_ids:
            if scene_id in missing_scenes:
                continue
            ent_hits = _entity_observation_hits(engain_root, chapter_id, scene_id, query)
            if ent_hits is None:
                continue
            for h in ent_hits:
                if len(hits) >= RAW_TEXT_HIT_CAP:
                    truncated = True
                    break
                hits.append(h)
            if truncated:
                break

    response = {
        "ok": True,
        "operation": "query",
        "authority": "evidence_only",
        "source": {"path": str(source), "chapter_id": chapter_id},
        "ingestion_status": "existing",
        "query": query,
        "hit_count": len(hits),
        "truncated": truncated,
        "hits": hits,
    }
    if missing_scenes:
        response["warning"] = "Skipped scenes with missing evidence: " + ", ".join(missing_scenes)
    return response


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_error_payload(operation: str, source_path: Optional[str], err: DoorError) -> dict:
    return {
        "ok": False,
        "operation": operation,
        "authority": "evidence_only",
        "error": err.code,
        "message": err.message,
        "detail": err.detail,
        "source": {"path": source_path},
    }


def main() -> int:
    parser = argparse.ArgumentParser(prog="engain_door.py")
    sub = parser.add_subparsers(dest="operation", required=True)

    p_status = sub.add_parser("status")
    p_status.add_argument("--source", required=False)

    p_ingest = sub.add_parser("ingest")
    p_ingest.add_argument("--source", required=False)

    p_query = sub.add_parser("query")
    p_query.add_argument("--source", required=False)
    p_query.add_argument("--query", required=False)

    args = parser.parse_args()
    operation = args.operation
    raw_source = getattr(args, "source", None)

    if not raw_source:
        payload = build_error_payload(
            operation, None, DoorError("SOURCE_REQUIRED", "--source is required.")
        )
        print(json.dumps(payload))
        return _exit_code_for(payload["error"])

    try:
        engain_root = resolve_engain_root()
        source = resolve_source(raw_source)

        if operation == "status":
            payload = op_status(engain_root, source)
        elif operation == "ingest":
            payload = op_ingest(engain_root, source)
        else:
            payload = op_query(engain_root, source, getattr(args, "query", None) or "")

        print(json.dumps(payload))
        return 0

    except DoorError as err:
        payload = build_error_payload(operation, raw_source, err)
        print(json.dumps(payload))
        return _exit_code_for(err.code)


if __name__ == "__main__":
    sys.exit(main())
