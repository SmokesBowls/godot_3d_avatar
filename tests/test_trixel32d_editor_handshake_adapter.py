"""Gates for trixel32d_editor_handshake_adapter.py -- the narrow Dragon-side
adapter for the proven Trixel3.2d handshake (2026-09-23).

Deliberately scoped: these gates prove the ADAPTER's report-building and
inbox-writing logic is correct and that the resulting report survives
hermes_session_adapter.py's real, unmodified, production coordination-
report validation (_claim_coordination_report / _read_coordination_report
/ _format_tool_completion_text / _dispose_coordination_report) -- the
exact same functions the live turn loop already calls. They stub
run_trixel_handshake()'s result rather than re-running the real
cross-repo subprocess transport on every test invocation (that real,
one-time transport proof is a separate, permanent artifact -- see
trixel32d_editor_handshake_round_trip_proof_v1.py). Nothing here invents
new lifecycle vocabulary, new fields, or asserts canon/world-mutation
semantics the real receipt does not itself carry.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import hermes_session_adapter as hsa
import trixel32d_editor_handshake_adapter as adapter


def _adapter_instance(tmp_path: Path) -> hsa.HermesSessionAdapter:
    return hsa.HermesSessionAdapter(
        hsa.AdapterConfig(project_dir=tmp_path), director_bridge=object()
    )


def _stub_accepted_handshake() -> dict[str, Any]:
    return {
        "ok": True,
        "status": "INTAKE_ACCEPTED",
        "request_id": "t32dreq_001241884d12dff0",
        "surface_id": "t32dsurface_deadbeefcafef00d",
        "receipt_path": "/fake/runtime/trixel32d_reports/editor_handshake_receipt.json",
        "request_sha256": "a" * 64,
        "response_sha256": "b" * 64,
        "collision_authorized": False,
        "godot_runtime_executed": False,
        "scene_attached": False,
        "world_mutated": False,
        "runtime_quarantine_changed": False,
        "_returncode": 0,
        "_stdout": "",
        "_stderr": "",
    }


def _stub_rejected_handshake() -> dict[str, Any]:
    return {
        "ok": False,
        "status": "DISPATCH_REJECTED",
        "request_id": "t32dreq_001241884d12dff0",
        "error": "slot already occupied",
        "_returncode": 1,
        "_stdout": "",
        "_stderr": "",
    }


def test_build_editor_report_accepted_maps_to_applied_with_no_invented_fields() -> None:
    report = adapter.build_editor_report(_stub_accepted_handshake())
    assert set(report.keys()) == hsa.EDITOR_REPORT_KEYS
    assert report["schema"] == hsa.EDITOR_REPORT_SCHEMA_ID
    assert report["source"] == "editor"
    assert report["destination"] == hsa.CALLER_ID
    assert report["status"] == "applied"
    assert report["files_created"] == []
    assert report["files_modified"] == []
    assert report["files_deleted"] == []
    # Real receipt's hardcoded-False fields must survive verbatim -- the
    # adapter must never assert anything stronger than the receipt itself.
    assert report["runtime_result"] == {
        "collision_authorized": False,
        "godot_runtime_executed": False,
        "scene_attached": False,
        "world_mutated": False,
        "runtime_quarantine_changed": False,
    }
    assert "t32dreq_001241884d12dff0" in report["execution_summary"]


def test_build_editor_report_rejected_maps_to_failed_with_real_error() -> None:
    report = adapter.build_editor_report(_stub_rejected_handshake())
    assert report["status"] == "failed"
    assert len(report["errors"]) == 1
    assert "occupied" in report["errors"][0]["message"]
    assert report["result_text"] is None


def test_build_editor_report_message_id_matches_coordination_pattern() -> None:
    report = adapter.build_editor_report(_stub_accepted_handshake())
    assert hsa.COORDINATION_MESSAGE_ID_PATTERN.fullmatch(report["message_id"])


def test_write_editor_report_uses_existing_filename_convention(tmp_path: Path) -> None:
    hsa_adapter = _adapter_instance(tmp_path)
    report = adapter.build_editor_report(_stub_accepted_handshake())
    path = adapter.write_editor_report(hsa_adapter.config.coordination_inbox_dir, report)
    assert path.name == f"editor_report.{report['message_id']}.attempt0.json"
    assert path.parent == hsa_adapter.config.coordination_inbox_dir


def test_write_editor_report_refuses_to_overwrite(tmp_path: Path) -> None:
    hsa_adapter = _adapter_instance(tmp_path)
    report = adapter.build_editor_report(_stub_accepted_handshake())
    adapter.write_editor_report(hsa_adapter.config.coordination_inbox_dir, report)
    with pytest.raises(FileExistsError):
        adapter.write_editor_report(hsa_adapter.config.coordination_inbox_dir, report)


def test_real_dragon_claim_pipeline_accepts_the_written_report_end_to_end(
    tmp_path: Path,
) -> None:
    """The proof this whole adapter exists for: a report this adapter
    writes must be indistinguishable, to hermes_session_adapter.py's own
    real production validation, from any other editor report. Every call
    below is the exact unmodified method the live turn loop itself calls
    -- none of it is reimplemented or mocked here."""
    hsa_adapter = _adapter_instance(tmp_path)
    report = adapter.build_editor_report(_stub_accepted_handshake())
    written_path = adapter.write_editor_report(hsa_adapter.config.coordination_inbox_dir, report)
    assert written_path.exists()

    claim = hsa_adapter._claim_coordination_report()
    assert claim is not None
    claimed_path, original_basename, attempt = claim
    assert original_basename == written_path.name
    assert attempt == 0

    read_back = hsa_adapter._read_coordination_report(claimed_path)
    assert read_back is not None, "real production validation rejected the adapter's own report"
    assert read_back == report

    formatted = hsa._format_tool_completion_text(read_back)
    assert "DONE" in formatted
    assert report["parent_message_id"] in formatted

    hsa_adapter._dispose_coordination_report(claimed_path, original_basename, attempt, succeeded=True)
    consumed_path = hsa_adapter.config.coordination_consumed_dir / original_basename
    assert consumed_path.exists()
    assert not claimed_path.exists()


def test_real_dragon_claim_pipeline_rejected_handshake_reads_as_failed(
    tmp_path: Path,
) -> None:
    hsa_adapter = _adapter_instance(tmp_path)
    report = adapter.build_editor_report(_stub_rejected_handshake())
    adapter.write_editor_report(hsa_adapter.config.coordination_inbox_dir, report)

    claim = hsa_adapter._claim_coordination_report()
    assert claim is not None
    claimed_path, original_basename, attempt = claim
    read_back = hsa_adapter._read_coordination_report(claimed_path)
    assert read_back is not None
    assert read_back["status"] == "failed"

    formatted = hsa._format_tool_completion_text(read_back)
    assert "FAILED" in formatted

    hsa_adapter._dispose_coordination_report(claimed_path, original_basename, attempt, succeeded=False)
