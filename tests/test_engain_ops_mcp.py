"""Tests for engain_ops_mcp.py: validation, the three read-only operations,
bounded Gen2 replies, and opt-in tool registration.

The live tests run real engain_door.py / Gen2 against the EngAIn checkout and
assert EngAIn's git status is unchanged. Server tests need the `mcp` SDK
(Hermes venv): ~/.hermes/hermes-agent/venv/bin/python -m pytest <this file>
"""

import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import engain_ops_mcp as ops  # noqa: E402

ENGAIN = Path(ops.DEFAULT_ENGAIN_ROOT)
CHAPTER = "chapter.book009.048_the_ledger_born"
SCENE = "scene.book009.048_the_ledger_born.scene005"
SOURCE = "/mnt/data-drive/obsidianburdenNov25not vault/book_09_bureaucratic_debt/048_the_ledger_born.md"
live = pytest.mark.skipif(not (ENGAIN / "tier3/mettaextgen2/orchestrator.py").is_file() or not Path(SOURCE).is_file(),
                          reason="EngAIn checkout or manuscript not present")


@pytest.fixture(autouse=True)
def isolated_state(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("ENGAIN_ROOT", str(ENGAIN))
    return tmp_path / "state" / "engain" / "dragon3d" / "ops_artifacts"


def _engain_status() -> str:
    return subprocess.run(["git", "status", "--porcelain"], cwd=ENGAIN, capture_output=True, text=True).stdout


@pytest.mark.parametrize("chapter,scene,code", [
    ("chapter.x; rm -rf /", SCENE, "INVALID_CHAPTER_ID"),
    (CHAPTER, "scene.book009.048_the_ledger_born.scene5", "INVALID_SCENE_ID"),
    (CHAPTER, "scene.book009.049_other.scene001", "SCENE_CHAPTER_MISMATCH"),
    (None, SCENE, "INVALID_CHAPTER_ID"),
])
def test_gen2_rejects_bad_ids_without_running(monkeypatch, chapter, scene, code):
    monkeypatch.setattr(ops, "_run", lambda *a, **k: pytest.fail("subprocess must not run"))
    assert ops.gen2_scene(chapter, scene)["error"]["code"] == code


@pytest.mark.parametrize("source,code", [
    ("relative/ch.md", "INVALID_SOURCE"),
    ("/tmp/does_not_exist_048.md", "SOURCE_NOT_FOUND"),
    ("/etc/passwd", "INVALID_SOURCE"),
    ("", "INVALID_SOURCE"),
])
def test_door_rejects_bad_source_without_running(monkeypatch, source, code):
    monkeypatch.setattr(ops, "_run", lambda *a, **k: pytest.fail("subprocess must not run"))
    assert ops.door_status(source)["error"]["code"] == code
    assert ops.door_query(source, "Senareth")["error"]["code"] == code


def test_door_query_rejects_bad_query(monkeypatch, tmp_path):
    monkeypatch.setattr(ops, "_run", lambda *a, **k: pytest.fail("subprocess must not run"))
    src = tmp_path / "ch.md"
    src.write_text("x")
    assert ops.door_query(str(src), "")["error"]["code"] == "INVALID_QUERY"
    assert ops.door_query(str(src), "x" * 201)["error"]["code"] == "INVALID_QUERY"


@live
def test_gen2_scene_live_bounded_and_stored(isolated_state):
    before = _engain_status()
    reply = ops.gen2_scene(CHAPTER, SCENE)
    assert _engain_status() == before, "EngAIn working tree changed"
    assert reply["ok"] is True and reply["authority"] == "evidence_only"
    assert len(json.dumps(reply)) < ops.MAX_REPLY_CHARS
    summary = reply["summary"]
    assert summary["contract"] == "mettaext.parse_artifact.v2"
    assert len(summary["source_sha256"]) == 64
    assert summary["counts"]["declared_entities"] == len(summary["entities"]) == 8
    assert any("spatial_signals" in w for w in summary["warnings"])
    full = Path(reply["full_artifact"]["path"])
    assert full.parent == isolated_state and full.stat().st_mode & 0o777 == 0o600
    stored = json.loads(full.read_text())
    assert stored["source_sha256"] == summary["source_sha256"]
    assert reply["full_artifact"]["bytes"] > ops.MAX_REPLY_CHARS
    # Same artifact again: content-addressed, no second file.
    assert ops.gen2_scene(CHAPTER, SCENE)["full_artifact"]["path"] == str(full)
    assert len(list(isolated_state.glob("*.json"))) == 1


@live
def test_door_status_and_query_live_read_only():
    before = _engain_status()
    status = ops.door_status(SOURCE)
    query = ops.door_query(SOURCE, "Geralt")
    assert _engain_status() == before, "EngAIn working tree changed"
    assert status["ok"] is True and status["operation"] == "status"
    assert query["ok"] is True and query["operation"] == "query"
    assert len(json.dumps(query)) <= ops.MAX_REPLY_CHARS + 2000


def _tool_names(enabled: bool) -> list:
    pytest.importorskip("mcp")
    return sorted(t.name for t in asyncio.run(ops.build_server(enabled).list_tools()))


def test_server_registers_three_tools_only_when_enabled():
    assert _tool_names(True) == ["door_query", "door_status", "gen2_scene"]
    assert _tool_names(False) == []
