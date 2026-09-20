"""
Isolated tests for engain_door.py's error contracts that a real, live
Mettaext run doesn't naturally exercise: INGEST_FAILED, MANIFEST_INVALID,
EVIDENCE_NOT_FOUND, QUERY_FAILED. Everything here runs against a fake
ENGAIN_ROOT built under tmp_path with minimal fixture artifacts and a
monkeypatched subprocess.run -- the real Mettaext checkout is never
touched or damaged to force these cases.

The happy paths (status/ingest/query against a real chapter, and the
fail-closed stem-collision guard) were already proven live against the
real repo -- see full audit/09-15-2026-engain-door-implementation-proof.md
in the audit repo. This file covers what that live pass explicitly did
not: the four error codes that require deliberately breaking something.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import engain_door  # noqa: E402


# ---------------------------------------------------------------------------
# Fixture helpers
# ---------------------------------------------------------------------------

@pytest.fixture()
def engain_root(tmp_path: Path) -> Path:
    root = tmp_path / "fake_engain_root"
    mettaext = root / "tier3" / "mettaext"
    mettaext.mkdir(parents=True)
    (mettaext / "pipeline_runner.py").write_text("# stub, never executed in tests\n")
    (mettaext / "stageroom" / "output" / "chapterroom").mkdir(parents=True)
    (mettaext / "stageroom" / "output" / "passroom").mkdir(parents=True)
    return root


def make_source(tmp_path: Path, name: str, content: str = "hello world\n") -> Path:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return path.resolve()


def write_passA(engain_root: Path, source: Path, chapter_id: str) -> Path:
    chapterroom = engain_door.chapterroom_root(engain_root)
    passA_path = chapterroom / f"out_passA_{source.stem}.json"
    passA_path.write_text(
        json.dumps({
            "contract": "engain.chapter_intake_manifest.v1",
            "chapter_id": chapter_id,
            "source_file": str(source.resolve()),
            "title": "test",
            "book_hint": "",
            "era_hint": "",
        }),
        encoding="utf-8",
    )
    return passA_path


def write_scene_index(
    engain_root: Path,
    chapter_id: str,
    scene_ids: list[str],
    boundary_method: str | None = None,
    authority_state: str | None = None,
    authored_scene_boundaries_proven: bool | None = None,
) -> Path:
    index_dir = engain_door.chapterroom_root(engain_root) / "scene_packets" / chapter_id
    index_dir.mkdir(parents=True, exist_ok=True)
    index_path = index_dir / "scene_packets_index.json"
    index_data = {
        "chapter_id": chapter_id,
        "scene_count": len(scene_ids),
        "packets": [
            {"scene_id": sid, "chapter_id": chapter_id, "scene_index": i + 1}
            for i, sid in enumerate(scene_ids)
        ],
    }
    if boundary_method is not None:
        index_data["boundary_method"] = boundary_method
    if authority_state is not None:
        index_data["authority_state"] = authority_state
    if authored_scene_boundaries_proven is not None:
        index_data["authored_scene_boundaries_proven"] = authored_scene_boundaries_proven
    index_path.write_text(json.dumps(index_data), encoding="utf-8")
    return index_path


def write_pass1(engain_root: Path, scene_id: str, body_lines: list[str]) -> Path:
    scene_dir = engain_door.passroom_root(engain_root) / scene_id
    scene_dir.mkdir(parents=True, exist_ok=True)
    pass1_path = scene_dir / f"out_pass1_{scene_id}.txt"
    lines = [
        "{type:narration} @scene_id: " + scene_id,
        "{type:scene_header} ---",
    ] + [f"{{type:narration}} {line}" for line in body_lines]
    pass1_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return pass1_path


def write_zonj(engain_root: Path, scene_id: str, raw_text: str | None = None, entities_observed=None) -> Path:
    scene_dir = engain_door.passroom_root(engain_root) / scene_id
    scene_dir.mkdir(parents=True, exist_ok=True)
    zonj_path = scene_dir / f"{scene_id}.zonj.json"
    if raw_text is not None:
        zonj_path.write_text(raw_text, encoding="utf-8")
    else:
        zonj_path.write_text(
            json.dumps({"@id": scene_id, "=entities_observed": entities_observed or []}),
            encoding="utf-8",
        )
    return zonj_path


class FakeCompletedProcess:
    def __init__(self, returncode: int, stdout: str = "", stderr: str = ""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


# ---------------------------------------------------------------------------
# INGEST_FAILED
# ---------------------------------------------------------------------------

def test_ingest_failed_nonzero_exit(engain_root, tmp_path, monkeypatch):
    source = make_source(tmp_path, "never_ingested_a.md")

    def fake_run(cmd, cwd, capture_output, text, timeout):
        return FakeCompletedProcess(returncode=1, stdout="[1] Running...\n", stderr="boom: pass2 crashed\n")

    monkeypatch.setattr(engain_door.subprocess, "run", fake_run)

    with pytest.raises(engain_door.DoorError) as exc_info:
        engain_door.op_ingest(engain_root, source)
    assert exc_info.value.code == "INGEST_FAILED"
    assert "exited 1" in exc_info.value.message


def test_ingest_failed_timeout(engain_root, tmp_path, monkeypatch):
    source = make_source(tmp_path, "never_ingested_b.md")

    def fake_run(cmd, cwd, capture_output, text, timeout):
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=timeout, output="partial\n", stderr="stuck\n")

    monkeypatch.setattr(engain_door.subprocess, "run", fake_run)

    with pytest.raises(engain_door.DoorError) as exc_info:
        engain_door.op_ingest(engain_root, source)
    assert exc_info.value.code == "INGEST_FAILED"
    assert "timed out" in exc_info.value.message


def test_ingest_failed_exit_zero_but_no_artifact_landed(engain_root, tmp_path, monkeypatch):
    """pipeline_runner claims success but nothing was actually written --
    the door must not trust the exit code alone."""
    source = make_source(tmp_path, "never_ingested_c.md")

    def fake_run(cmd, cwd, capture_output, text, timeout):
        return FakeCompletedProcess(returncode=0, stdout="✓ Pipeline complete!\n")

    monkeypatch.setattr(engain_door.subprocess, "run", fake_run)

    with pytest.raises(engain_door.DoorError) as exc_info:
        engain_door.op_ingest(engain_root, source)
    assert exc_info.value.code == "INGEST_FAILED"
    assert "no valid Pass A artifact" in exc_info.value.message


# ---------------------------------------------------------------------------
# MANIFEST_INVALID (ingest-only, post-run verification)
# ---------------------------------------------------------------------------

def test_manifest_invalid_missing_after_apparent_success(engain_root, tmp_path, monkeypatch):
    source = make_source(tmp_path, "manifest_missing.md")
    chapter_id = "chapter.test.manifest_missing"

    def fake_run(cmd, cwd, capture_output, text, timeout):
        # Simulate pipeline_runner having actually written Pass A + the
        # scene index, but never reaching the final manifest-write step.
        write_passA(engain_root, source, chapter_id)
        write_scene_index(engain_root, chapter_id, [f"scene.{chapter_id}.scene001"])
        return FakeCompletedProcess(returncode=0, stdout="✓ Pipeline complete!\n")

    monkeypatch.setattr(engain_door.subprocess, "run", fake_run)

    with pytest.raises(engain_door.DoorError) as exc_info:
        engain_door.op_ingest(engain_root, source)
    assert exc_info.value.code == "MANIFEST_INVALID"
    assert "missing" in exc_info.value.message


def test_manifest_invalid_malformed_json(engain_root, tmp_path, monkeypatch):
    source = make_source(tmp_path, "manifest_malformed.md")
    chapter_id = "chapter.test.manifest_malformed"

    def fake_run(cmd, cwd, capture_output, text, timeout):
        write_passA(engain_root, source, chapter_id)
        write_scene_index(engain_root, chapter_id, [f"scene.{chapter_id}.scene001"])
        manifest_path = engain_door.stageroom_root(engain_root) / "mettaext_done_manifest.json"
        manifest_path.write_text("{not valid json", encoding="utf-8")
        return FakeCompletedProcess(returncode=0, stdout="✓ Pipeline complete!\n")

    monkeypatch.setattr(engain_door.subprocess, "run", fake_run)

    with pytest.raises(engain_door.DoorError) as exc_info:
        engain_door.op_ingest(engain_root, source)
    assert exc_info.value.code == "MANIFEST_INVALID"
    assert "not valid JSON" in exc_info.value.message


# ---------------------------------------------------------------------------
# EVIDENCE_NOT_FOUND (query-only)
# ---------------------------------------------------------------------------

def test_evidence_not_found_all_scenes_missing_pass1(engain_root, tmp_path):
    source = make_source(tmp_path, "evidence_gap.md")
    chapter_id = "chapter.test.evidence_gap"
    write_passA(engain_root, source, chapter_id)
    write_scene_index(engain_root, chapter_id, [
        f"scene.{chapter_id}.scene001",
        f"scene.{chapter_id}.scene002",
    ])
    # Deliberately never write out_pass1_*.txt for either scene.

    with pytest.raises(engain_door.DoorError) as exc_info:
        engain_door.op_query(engain_root, source, "anything")
    assert exc_info.value.code == "EVIDENCE_NOT_FOUND"


def test_partial_evidence_gap_is_not_an_error(engain_root, tmp_path):
    """One scene missing its pass1 file, one scene present -- this is a
    warning, not a hard failure, per the contract."""
    source = make_source(tmp_path, "evidence_partial.md")
    chapter_id = "chapter.test.evidence_partial"
    scene_ok = f"scene.{chapter_id}.scene001"
    scene_missing = f"scene.{chapter_id}.scene002"
    write_passA(engain_root, source, chapter_id)
    write_scene_index(engain_root, chapter_id, [scene_ok, scene_missing])
    write_pass1(engain_root, scene_ok, ["The lighthouse keeper waited."])
    write_zonj(engain_root, scene_ok, entities_observed=[])
    # scene_missing gets no out_pass1_*.txt at all.

    result = engain_door.op_query(engain_root, source, "lighthouse")
    assert result["ok"] is True
    assert result["hit_count"] == 1
    assert scene_missing in result["warning"]


# ---------------------------------------------------------------------------
# QUERY_FAILED
# ---------------------------------------------------------------------------

def test_query_failed_empty_query_string(engain_root, tmp_path):
    source = make_source(tmp_path, "whatever.md")
    with pytest.raises(engain_door.DoorError) as exc_info:
        engain_door.op_query(engain_root, source, "   ")
    assert exc_info.value.code == "QUERY_FAILED"
    assert "non-empty" in exc_info.value.message


def test_query_failed_malformed_zonj_artifact(engain_root, tmp_path):
    """A pass1 file that's fine, but the corresponding zonj.json is
    corrupt -- a malformed evidence artifact reaching query handling."""
    source = make_source(tmp_path, "malformed_zonj.md")
    chapter_id = "chapter.test.malformed_zonj"
    scene_id = f"scene.{chapter_id}.scene001"
    write_passA(engain_root, source, chapter_id)
    write_scene_index(engain_root, chapter_id, [scene_id])
    write_pass1(engain_root, scene_id, ["Someone mentioned Igigi here."])
    write_zonj(engain_root, scene_id, raw_text="{this is not valid json at all")

    with pytest.raises(engain_door.DoorError) as exc_info:
        engain_door.op_query(engain_root, source, "Igigi")
    assert exc_info.value.code == "QUERY_FAILED"


# ---------------------------------------------------------------------------
# Sanity: confirm the fixtures themselves produce a normal success case,
# so a failure above is attributable to the specific fault injected and
# not to a broken fixture helper.
# ---------------------------------------------------------------------------

def test_fixture_sanity_normal_query_succeeds(engain_root, tmp_path):
    source = make_source(tmp_path, "sanity.md")
    chapter_id = "chapter.test.sanity"
    scene_id = f"scene.{chapter_id}.scene001"
    write_passA(engain_root, source, chapter_id)
    write_scene_index(engain_root, chapter_id, [scene_id])
    write_pass1(engain_root, scene_id, ["Igigi walked through the gate."])
    write_zonj(engain_root, scene_id, entities_observed=[
        {"name": "Igigi", "known": False, "spawnable": False, "classification": "unknown", "mentions": 1}
    ])

    result = engain_door.op_query(engain_root, source, "Igigi")
    assert result["ok"] is True
    assert result["hit_count"] == 2
    kinds = {h["kind"] for h in result["hits"]}
    assert kinds == {"raw_text", "entity_observation"}


# ---------------------------------------------------------------------------
# 2026-09-19 door-visibility fix (engain-avatar-audit's
# 09-19-2026-engain-door-contract-amendment-authored-boundary-
# provenance.md): status must surface boundary_method/authority_state/
# authored_scene_boundaries_proven from scene_packets_index.json --
# fields Pass B/C already compute and record, previously read into
# resolve_status() and then silently discarded. No new inference: this
# is a pure read-through.
# ---------------------------------------------------------------------------

def test_status_surfaces_authored_boundary_provenance(engain_root, tmp_path):
    source = make_source(tmp_path, "authored.md")
    chapter_id = "chapter.test.authored"
    scene_id = f"scene.{chapter_id}.scene001"
    write_passA(engain_root, source, chapter_id)
    write_scene_index(
        engain_root, chapter_id, [scene_id],
        boundary_method="authored_scene_marker",
        authority_state="SCENE_BOUNDARY_AUTHORED",
        authored_scene_boundaries_proven=True,
    )

    result = engain_door.op_status(engain_root, source)
    assert result["ok"] is True
    assert result["ingestion_status"] == "existing"
    assert result["boundary_method"] == "authored_scene_marker"
    assert result["authority_state"] == "SCENE_BOUNDARY_AUTHORED"
    assert result["authored_scene_boundaries_proven"] is True


def test_status_surfaces_mechanical_boundary_provenance(engain_root, tmp_path):
    """The other real value these fields take -- confirms this isn't
    hardcoded to only recognize the authored case."""
    source = make_source(tmp_path, "mechanical.md")
    chapter_id = "chapter.test.mechanical"
    scene_id = f"scene.{chapter_id}.scene001"
    write_passA(engain_root, source, chapter_id)
    write_scene_index(
        engain_root, chapter_id, [scene_id],
        boundary_method="mechanical_word_chunk",
        authority_state="SCENE_BOUNDARY_MECHANICAL",
        authored_scene_boundaries_proven=False,
    )

    result = engain_door.op_status(engain_root, source)
    assert result["boundary_method"] == "mechanical_word_chunk"
    assert result["authority_state"] == "SCENE_BOUNDARY_MECHANICAL"
    assert result["authored_scene_boundaries_proven"] is False


def test_status_boundary_fields_none_when_index_predates_them(engain_root, tmp_path):
    """Backward compatibility: an older scene_packets_index.json written
    before this fix exists has no such keys at all -- status must return
    None for them, not raise or fabricate a value."""
    source = make_source(tmp_path, "legacy_index.md")
    chapter_id = "chapter.test.legacy_index"
    scene_id = f"scene.{chapter_id}.scene001"
    write_passA(engain_root, source, chapter_id)
    write_scene_index(engain_root, chapter_id, [scene_id])  # no boundary/authority kwargs

    result = engain_door.op_status(engain_root, source)
    assert result["ingestion_status"] == "existing"
    assert result["scene_count"] == 1
    assert result["boundary_method"] is None
    assert result["authority_state"] is None
    assert result["authored_scene_boundaries_proven"] is None


def test_status_boundary_fields_none_when_not_ingested(engain_root, tmp_path):
    source = make_source(tmp_path, "never_touched.md")
    result = engain_door.op_status(engain_root, source)
    assert result["ingestion_status"] == "not_ingested"
    assert result["boundary_method"] is None
    assert result["authority_state"] is None
    assert result["authored_scene_boundaries_proven"] is None
