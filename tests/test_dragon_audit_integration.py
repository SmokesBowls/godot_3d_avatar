import json
import os
from pathlib import Path
import subprocess
import pytest

from test_hermes_session_adapter import _adapter, _write_editor_report

ROOT = Path(__file__).resolve().parents[1]


def test_existing_report_and_directive_paths_emit_technical_audit_only(tmp_path, monkeypatch):
    directory = tmp_path / "audit"
    monkeypatch.setenv("ENGAIN_DRAGON_AUDIT_DIR", str(directory))
    adapter = _adapter(tmp_path / "project")
    adapter._publish_dragon_directive("Run the bounded diagnostic.", "client-audit")
    _write_editor_report(adapter.config, message_id="REPORT_AUDIT", result_text="Actual diagnostic outcome: exit 7, merged output.")
    path, basename, attempt = adapter._claim_coordination_report()
    report = adapter._read_coordination_report(path)
    assert report["message_id"] == "REPORT_AUDIT"
    adapter._dispose_coordination_report(path, basename, attempt, succeeded=True)
    assert (directory / "dragon_events.jsonl").exists(), "existing paths did not emit audit records"
    rows = [json.loads(line) for line in (directory / "dragon_events.jsonl").read_text().splitlines()]
    assert {"tool_request_published", "editor_report_received", "editor_report_consumed"} <= {e["event_type"] for e in rows}
    assert any(e["context"].get("report_id") == "REPORT_AUDIT" for e in rows)
    assert "exit 7" in (directory / "dragon_diagnostics.log").read_text()
    assert (directory / "dragon_responses.txt").read_text() == ""


def test_godot_acceptance_restart_and_audit_failure_do_not_change_lifecycle(tmp_path):
    directory = tmp_path / "audit"
    command = ["godot", "--headless", "--path", str(ROOT), "-s", "tests/test_dragon_audit_acceptance.gd"]
    env = {**os.environ, "ENGAIN_DRAGON_AUDIT_DIR": str(directory)}
    first = subprocess.run(command, env=env, capture_output=True, text=True, timeout=35)
    assert first.returncode == 0 and "PASS:" in first.stdout, first.stdout + first.stderr
    assert "SCRIPT ERROR" not in first.stderr
    assert "[DRAGON_RESPONSE]" in first.stdout
    reply = "  A complete Godot reply.\nSecond line.\n"
    assert (directory / "dragon_latest_response.txt").read_text() == reply
    before = (directory / "dragon_responses.txt").read_bytes()
    second = subprocess.run(command, env=env, capture_output=True, text=True, timeout=35)
    assert second.returncode == 0
    assert (directory / "dragon_responses.txt").read_bytes() == before
    assert "[DRAGON_RESPONSE]" not in second.stdout
    assert b"HUD_REDISPLAY" not in before and b"HIDDEN" not in before
    blocked = tmp_path / "blocked"
    blocked.write_text("not a directory")
    failed = subprocess.run(command, env={**env, "ENGAIN_DRAGON_AUDIT_DIR": str(blocked)}, capture_output=True, text=True, timeout=35)
    assert failed.returncode == 0 and "PASS:" in failed.stdout
    assert "DRAGON_AUDIT_WARNING" in failed.stdout + failed.stderr
    assert "[DRAGON_RESPONSE]" in failed.stdout


def test_continuity_audits_real_outcome_without_logging_player_prompt(tmp_path, monkeypatch):
    import engain_continuity_client
    import pytest

    directory = tmp_path / "audit"
    monkeypatch.setenv("ENGAIN_DRAGON_AUDIT_DIR", str(directory))
    monkeypatch.setenv("ENGAIN_CONTINUITY_DISPATCH", "1")
    monkeypatch.setenv("ENGAIN_CONTINUITY_SHARED_SESSION_ID", "shared-audit")
    adapter = _adapter(tmp_path / "project")
    monkeypatch.setattr(engain_continuity_client, "dispatch", lambda **kwargs: {"turn_id": 9, "response": "Reply", "actor": "hermes"})
    assert adapter._dispatch_via_engain_continuity("PRIVATE_PLAYER_PROMPT")["turn_id"] == 9

    def failure(**kwargs):
        raise engain_continuity_client.EngAinContinuityError("PRIVATE_FAILURE_DETAIL")

    monkeypatch.setattr(engain_continuity_client, "dispatch", failure)
    with pytest.raises(engain_continuity_client.EngAinContinuityError):
        adapter._dispatch_via_engain_continuity("PRIVATE_PLAYER_PROMPT")
    assert (directory / "dragon_events.jsonl").exists(), "continuity outcomes not audited"
    log = (directory / "dragon_diagnostics.log").read_text()
    assert "continuity_dispatch_completed" in log and "continuity_dispatch_failed" in log
    assert "PRIVATE_PLAYER_PROMPT" not in log and "PRIVATE_FAILURE_DETAIL" not in log
    assert "shared-audit" in log


def test_godot_pipe_preserves_large_unicode_response(tmp_path):
    command = ["godot", "--headless", "--path", str(ROOT), "-s", "tests/test_dragon_audit_acceptance.gd"]
    run = subprocess.run(command, env={**os.environ, "ENGAIN_DRAGON_AUDIT_DIR": str(tmp_path), "DRAGON_AUDIT_TEST_LONG": "1"}, capture_output=True, text=True, timeout=35)
    assert run.returncode == 0, run.stdout + run.stderr
    assert (tmp_path / "dragon_latest_response.txt").read_text() == "  A complete Godot reply.\nSecond line.\n" + "龍🐉" * 20000


def test_real_tool_event_consumer_separates_envelope_and_deduplicates_report(tmp_path):
    directory = tmp_path / "audit"
    paths = [tmp_path / "event-a.json", tmp_path / "event-b.json"]
    payload = {"kind": "dragon", "text": json.dumps({"analysis": "HIDDEN_ANALYSIS", "reasoning": "HIDDEN_REASONING", "narrative_response": "The final report reaction."}), "audit_context": {"session_id": "native-event", "shared_session_id": "shared-event", "request_id": "request-event", "report_id": "report-event"}}
    for path in paths:
        path.write_text(json.dumps(payload))
    command = ["godot", "--headless", "--path", str(ROOT), "-s", "tests/test_dragon_audit_events.gd"]
    run = subprocess.run(command, env={**os.environ, "ENGAIN_DRAGON_AUDIT_DIR": str(directory), "DRAGON_AUDIT_TEST_EVENTS": ";".join(map(str, paths))}, capture_output=True, text=True, timeout=35)
    assert run.returncode == 0 and "PASS:" in run.stdout, run.stdout + run.stderr
    assert "SCRIPT ERROR" not in run.stderr
    assert run.stdout.count("[DRAGON_RESPONSE]") == 1
    assert (directory / "dragon_latest_response.txt").read_text() == "The final report reaction."
    assert (directory / "dragon_responses.txt").read_text().count("The final report reaction.") == 1
    rows = [json.loads(line) for line in (directory / "dragon_events.jsonl").read_text().splitlines()]
    assert rows[0]["context"]["report_id"] == "report-event"
    assert all("HIDDEN" not in path.read_text() for path in directory.glob("*.log"))


@pytest.mark.parametrize("write_fails", [False, True])
def test_real_dock_reports_filing_outcome_in_isolated_mailbox(tmp_path, write_fails):
    directory = tmp_path / "audit"
    mailbox = tmp_path / "mailbox"
    (mailbox / "coordination").mkdir(parents=True)
    if write_fails:
        (mailbox / "coordination/inbox").write_text("blocked fixture inbox")
    command = ["bwrap", "--die-with-parent", "--unshare-net", "--unshare-pid", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--bind", str(tmp_path), str(tmp_path), "--bind", str(mailbox), "/mnt/data-drive/engain-runtime-mailboxes/dragon3d", "godot", "--headless", "--path", str(ROOT), "-s", "tests/test_dragon_audit_dock.gd"]
    env = {**os.environ, "ENGAIN_DRAGON_AUDIT_DIR": str(directory), "DRAGON_AUDIT_SANDBOX": "1"}
    for key, suffix in (("XDG_DATA_HOME", "data"), ("XDG_CONFIG_HOME", "config"), ("XDG_CACHE_HOME", "cache")):
        path = tmp_path / "xdg" / suffix
        path.mkdir(parents=True)
        env[key] = str(path)
    run = subprocess.run(command, env=env, capture_output=True, text=True, timeout=35)
    assert run.returncode == 0 and "PASS:" in run.stdout, run.stdout + run.stderr
    assert "SCRIPT ERROR" not in run.stderr
    rows = [json.loads(line) for line in (directory / "dragon_events.jsonl").read_text().splitlines()]
    report_event = next(e for e in rows if e["event_type"] == "editor_report_filed")
    assert report_event["details"]["status"] == ("write_failed" if write_fails else "filed")
    assert report_event["context"]["request_id"] == "dragonreq_audit_dock"
    assert report_event["context"]["report_id"]
    assert "exit 7" in (directory / "dragon_diagnostics.log").read_text()
    assert (directory / "dragon_responses.txt").read_text() == ""


def test_provider_warning_audit_never_copies_prompt_or_reasoning(tmp_path, monkeypatch):
    import hermes_session_adapter as module

    directory = tmp_path / "audit"
    monkeypatch.setenv("ENGAIN_DRAGON_AUDIT_DIR", str(directory))
    adapter = _adapter(tmp_path / "project")
    client = adapter.client
    client.session_id = adapter.active_session.provider_session_id
    envelope = json.dumps({"analysis": "HIDDEN_PROVIDER_ANALYSIS", "reasoning": "HIDDEN_PROVIDER_REASONING", "narrative_response": "Reply"})
    stdout = f"Warning: Unknown toolsets: {module.HERMES_EMPTY_TOOLSET}\n⚠ tirith security scanner unavailable\n" + envelope
    monkeypatch.setattr(client, "_run_bounded", lambda command: subprocess.CompletedProcess(command, 0, stdout, f"session_id: {client.session_id}\n"))
    with pytest.raises(module.HermesAdapterError, match="strict JSON"):
        client.chat([{"role": "user", "content": "PRIVATE_PROVIDER_PROMPT"}])
    assert (directory / "dragon_diagnostics.log").exists(), "provider warnings not audited"
    log = (directory / "dragon_diagnostics.log").read_text()
    assert "tirith security scanner unavailable" in log and '"returncode": 0' in log
    assert "HIDDEN_PROVIDER" not in log and "PRIVATE_PROVIDER_PROMPT" not in log
    assert (directory / "dragon_responses.txt").read_text() == ""
