"""
Tests for engain_door_client.py -- the one place Dragon's bridge is
allowed to cross the CLI/JSON boundary into engain_door.py, always as a
subprocess, never as a module import.

Two layers: mocked-subprocess tests for the client's own plumbing
(timeout, non-JSON stdout, OS-level failure to launch), and one real,
unmocked end-to-end test that actually shells out to engain_door.py
against the live EngAIn checkout -- "Dragon can knock, door answers,
Dragon can read the answer" -- skipped automatically when this
machine's ENGAIN_ROOT / already-ingested test chapter aren't available,
so the suite stays portable.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import engain_door_client  # noqa: E402


class FakeCompletedProcess:
    def __init__(self, returncode: int, stdout: str = "", stderr: str = ""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def test_returns_door_success_payload_unmodified(monkeypatch):
    payload = {"ok": True, "operation": "query", "hits": [{"kind": "raw_text"}]}

    def fake_run(cmd, capture_output, text, timeout):
        assert cmd[1] == str(engain_door_client.ENGAIN_DOOR_PATH)
        assert cmd[2] == "query"
        assert "--source" in cmd and "--query" in cmd
        return FakeCompletedProcess(returncode=0, stdout=json.dumps(payload))

    monkeypatch.setattr(engain_door_client.subprocess, "run", fake_run)
    result = engain_door_client.query_engain_door("/some/source.md", "Igigi")
    assert result == payload


def test_returns_door_error_payload_unmodified_not_raised(monkeypatch):
    """A well-formed ok:false door response (e.g. INGEST_REQUIRED) is
    data the caller reads, not an exception -- only a plumbing failure
    on this side of the boundary raises."""
    payload = {"ok": False, "operation": "query", "error": "INGEST_REQUIRED"}

    def fake_run(cmd, capture_output, text, timeout):
        return FakeCompletedProcess(returncode=1, stdout=json.dumps(payload))

    monkeypatch.setattr(engain_door_client.subprocess, "run", fake_run)
    result = engain_door_client.query_engain_door("/some/source.md", "Igigi")
    assert result["ok"] is False
    assert result["error"] == "INGEST_REQUIRED"


def test_timeout_raises_client_error(monkeypatch):
    def fake_run(cmd, capture_output, text, timeout):
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=timeout)

    monkeypatch.setattr(engain_door_client.subprocess, "run", fake_run)
    with pytest.raises(engain_door_client.EngainDoorClientError, match="timed out"):
        engain_door_client.query_engain_door("/some/source.md", "Igigi")


def test_non_json_stdout_raises_client_error(monkeypatch):
    def fake_run(cmd, capture_output, text, timeout):
        return FakeCompletedProcess(returncode=0, stdout="not json at all")

    monkeypatch.setattr(engain_door_client.subprocess, "run", fake_run)
    with pytest.raises(engain_door_client.EngainDoorClientError, match="valid JSON"):
        engain_door_client.query_engain_door("/some/source.md", "Igigi")


def test_launch_failure_raises_client_error(monkeypatch):
    def fake_run(cmd, capture_output, text, timeout):
        raise OSError("no such interpreter")

    monkeypatch.setattr(engain_door_client.subprocess, "run", fake_run)
    with pytest.raises(engain_door_client.EngainDoorClientError, match="could not invoke"):
        engain_door_client.query_engain_door("/some/source.md", "Igigi")


# ---------------------------------------------------------------------------
# Real, unmocked end-to-end proof -- skipped when this machine's live
# EngAIn checkout / already-ingested test chapter aren't present.
# ---------------------------------------------------------------------------

_ENGAIN_ROOT = os.environ.get("ENGAIN_ROOT")
_LIVE_SOURCE = "/home/mytruelove/Downloads/obsidianburdenNov25/book_04_sage_saga/016_the_choice_third_coming.md"
_LIVE_AVAILABLE = bool(_ENGAIN_ROOT) and Path(_ENGAIN_ROOT, "tier3/mettaext/pipeline_runner.py").exists() and Path(_LIVE_SOURCE).exists()


@pytest.mark.skipif(not _LIVE_AVAILABLE, reason="ENGAIN_ROOT / live test chapter not available on this machine")
def test_live_dragon_can_knock_door_answers_dragon_can_read_it():
    result = engain_door_client.query_engain_door(_LIVE_SOURCE, "Igigi")
    assert result["ok"] is True
    assert result["operation"] == "query"
    assert result["authority"] == "evidence_only"
    kinds = {h["kind"] for h in result["hits"]}
    assert "raw_text" in kinds
    assert "entity_observation" in kinds
    igigi_obs = next(h for h in result["hits"] if h["kind"] == "entity_observation")
    assert igigi_obs["known"] is False
    assert igigi_obs["spawnable"] is False
