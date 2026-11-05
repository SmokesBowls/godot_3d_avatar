from __future__ import annotations

import importlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONTEXT = {"session_id": "native-1", "request_id": "req-1", "client_request_id": "client-1"}
OUTPUTS = ("dragon_responses.txt", "dragon_latest_response.txt", "dragon_diagnostics.log", "dragon_events.jsonl")


def audit():
    assert importlib.util.find_spec("dragon_audit") is not None, "persistent audit sink is missing"
    return importlib.import_module("dragon_audit")


def record(tmp_path, text="A complete reply.", context=None):
    return audit().record_event("response_accepted", context or CONTEXT, text=text, directory=tmp_path)


def events(path):
    return [json.loads(line) for line in (path / "dragon_events.jsonl").read_text().splitlines()]


def test_four_outputs_separate_complete_text_from_metadata(tmp_path):
    reply = "  Full reply.\n\nUnicode: 龍 🐉\n" + "unabridged " * 18000
    result = record(tmp_path, reply)
    assert result["ok"] and result["new_response"]
    assert (tmp_path / "dragon_latest_response.txt").read_text() == reply
    history = (tmp_path / "dragon_responses.txt").read_text()
    assert history.startswith(reply) and history.count(reply) == 1
    assert all((tmp_path / name).exists() for name in OUTPUTS)
    assert "native-1" not in history and "response_accepted" not in history
    log = (tmp_path / "dragon_diagnostics.log").read_text()
    assert "req-1" in log and "response_accepted" in log and "Full reply" not in log
    event = events(tmp_path)[0]
    assert event["timestamp"].endswith("+00:00")
    assert event["context"] == CONTEXT
    assert event["event_type"] == "response_accepted"


def test_envelope_directives_reasoning_and_secrets_never_persist(tmp_path):
    raw = json.dumps({"analysis": "HIDDEN_ANALYSIS", "reasoning": "HIDDEN_REASONING", "narrative_response": "Hello.\n[EDITOR_REQUEST]RUN_PRIVATE_TOOL[/EDITOR_REQUEST]\n<think>HIDDEN_THINK</think>\napi_key=sk-veryprivateexample123456789"})
    result = record(tmp_path, raw)
    assert "Hello." in result["clean_text"]
    assert "[REDACTED]" in result["clean_text"]
    audit().record_event("editor_report", CONTEXT, {"report_id": "report-1", "status": "failed", "result_text": raw, "reasoning": "HIDDEN_REASONING", "authorization": "Bearer PRIVATE_AUTH", "errors": ["password=PRIVATE_PASSWORD"]}, directory=tmp_path)
    for path in tmp_path.iterdir():
        if path.is_file():
            data = path.read_bytes()
            for forbidden in (b"HIDDEN_ANALYSIS", b"HIDDEN_REASONING", b"HIDDEN_THINK", b"RUN_PRIVATE_TOOL", b"sk-veryprivateexample123456789", b"PRIVATE_AUTH", b"PRIVATE_PASSWORD"):
                assert forbidden not in data, (path.name, forbidden)


def test_unknown_json_and_known_adapter_errors_are_not_conversation(tmp_path):
    record(tmp_path, '{"reasoning":"private", "unexpected":"envelope"}')
    record(tmp_path, "Hermes timed out.", {**CONTEXT, "request_id": "req-2", "diagnostic": True})
    assert (tmp_path / "dragon_responses.txt").read_text() == ""
    assert (tmp_path / "dragon_latest_response.txt").read_text() == ""
    assert all(e["event_type"] == "response_excluded" for e in events(tmp_path))


def test_dedup_survives_restart_and_does_not_rollback_latest(tmp_path):
    record(tmp_path, "First")
    prefix = (tmp_path / "dragon_responses.txt").read_bytes()
    record(tmp_path, "Second", {**CONTEXT, "request_id": "req-2"})
    payload = {"event_type": "response_accepted", "context": CONTEXT, "text": "First"}
    run = subprocess.run([sys.executable, str(ROOT / "dragon_audit.py"), "--stdin"], input=json.dumps(payload) + "\n", text=True, capture_output=True, env={**os.environ, "ENGAIN_DRAGON_AUDIT_DIR": str(tmp_path)})
    assert run.returncode == 0, run.stderr
    assert not json.loads(run.stdout)["new_response"]
    history = (tmp_path / "dragon_responses.txt").read_bytes()
    assert history.startswith(prefix) and history.count(b"First") == 1
    assert (tmp_path / "dragon_latest_response.txt").read_text() == "Second"
    assert len(events(tmp_path)) == 2


def test_identical_text_in_distinct_turns_is_not_deduplicated(tmp_path):
    record(tmp_path, "Yes")
    record(tmp_path, "Yes", {**CONTEXT, "request_id": "req-2"})
    assert (tmp_path / "dragon_responses.txt").read_text().count("Yes") == 2


def test_report_retry_dedup_uses_report_identity_not_event_filename(tmp_path):
    context = {"session_id": "native-1", "report_id": "report-1", "event_id": "event-a"}
    record(tmp_path, "Done.", context)
    record(tmp_path, "Done.", {**context, "event_id": "event-b"})
    assert (tmp_path / "dragon_responses.txt").read_text().count("Done.") == 1


def test_technical_results_preserve_outcomes_without_transcript_pollution(tmp_path):
    details = {"status": "failed", "exit_code": 7, "stdout": "out", "stderr": "err", "runtime_result": {"status": "not_checked"}}
    context = {**CONTEXT, "report_id": "report-7", "attempt": 1}
    audit().record_event("editor_report_received", context, details, directory=tmp_path)
    assert (tmp_path / "dragon_responses.txt").read_text() == ""
    assert events(tmp_path)[0]["details"] == details
    assert "report-7" in (tmp_path / "dragon_diagnostics.log").read_text()


def test_bad_directory_is_nonfatal_and_does_not_echo_sensitive_error(tmp_path, capsys):
    blocked = tmp_path / "blocked"
    blocked.write_text("not a directory")
    result = record(blocked, "Still display this reply.")
    assert not result["ok"] and result["clean_text"] == "Still display this reply."
    assert "DRAGON_AUDIT_WARNING" in capsys.readouterr().err
    assert blocked.read_text() == "not a directory"


def test_partial_append_is_completed_on_retry_without_duplicate(tmp_path, monkeypatch):
    module = audit()
    original = module.AuditWriter._append_pending
    injected = False

    def fail_partial(self, row):
        nonlocal injected
        if row["stream"] == "dragon_responses.txt" and not injected:
            injected = True
            with (self.directory / row["stream"]).open("ab") as handle:
                handle.write(row["body"].encode("utf-8")[:5])
            raise OSError("simulated short write")
        return original(self, row)

    monkeypatch.setattr(module.AuditWriter, "_append_pending", fail_partial)
    assert not record(tmp_path, "Recover this response")["ok"]
    monkeypatch.setattr(module.AuditWriter, "_append_pending", original)
    assert record(tmp_path, "Recover this response")["ok"]
    assert (tmp_path / "dragon_responses.txt").read_text().count("Recover this response") == 1
    assert (tmp_path / "dragon_latest_response.txt").read_text() == "Recover this response"
    assert len(events(tmp_path)) == 1


def test_concurrent_duplicate_writers_append_once(tmp_path):
    payload = json.dumps({"event_type": "response_accepted", "context": CONTEXT, "text": "Concurrent reply"}) + "\n"
    workers = [subprocess.Popen([sys.executable, str(ROOT / "dragon_audit.py"), "--stdin"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={**os.environ, "ENGAIN_DRAGON_AUDIT_DIR": str(tmp_path)}) for _ in range(5)]
    for worker in workers:
        output, error = worker.communicate(payload, timeout=15)
        assert worker.returncode == 0, error
        assert json.loads(output)["ok"]
    assert (tmp_path / "dragon_responses.txt").read_text().count("Concurrent reply") == 1
    assert len(events(tmp_path)) == 1


def test_default_is_outside_project_and_private(tmp_path, monkeypatch):
    monkeypatch.delenv("ENGAIN_DRAGON_AUDIT_DIR", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    module = audit()
    assert module.audit_directory() == tmp_path / "engain/dragon3d/audit"
    result = module.record_event("startup", CONTEXT)
    assert result["ok"]
    for path in module.audit_directory().iterdir():
        if path.is_file():
            assert path.stat().st_mode & 0o077 == 0


def test_audit_directory_inside_source_is_refused():
    result = audit().record_event("startup", CONTEXT, directory=ROOT / "forbidden-audit")
    assert not result["ok"]
    assert not (ROOT / "forbidden-audit").exists()


def test_latest_write_failure_is_recoverable_without_history_rewrite(tmp_path, monkeypatch):
    module = audit()
    original = module.os.replace

    def failed_replace(*args, **kwargs):
        raise PermissionError("simulated latest-file failure")

    monkeypatch.setattr(module.os, "replace", failed_replace)
    assert not record(tmp_path, "Durable history reply")["ok"]
    before = (tmp_path / "dragon_responses.txt").read_bytes()
    monkeypatch.setattr(module.os, "replace", original)
    assert record(tmp_path, "Durable history reply")["ok"]
    assert (tmp_path / "dragon_responses.txt").read_bytes() == before
    assert (tmp_path / "dragon_latest_response.txt").read_text() == "Durable history reply"


def test_plain_markdown_opening_is_not_misclassified_as_json(tmp_path):
    reply = "[The island](https://example.com) is where I am."
    record(tmp_path, reply)
    assert (tmp_path / "dragon_latest_response.txt").read_text() == reply


@pytest.mark.parametrize("opening", ["```json\n", "```\n"])
def test_fenced_model_envelope_cannot_leak_reasoning(tmp_path, opening):
    record(tmp_path, opening + json.dumps({"analysis": "PRIVATE_FENCED_ANALYSIS", "reasoning": "PRIVATE_FENCED_REASONING", "narrative_response": "Visible final reply"}) + "\n```")
    assert (tmp_path / "dragon_latest_response.txt").read_text() == "Visible final reply"
    for path in tmp_path.iterdir():
        if path.is_file():
            assert b"PRIVATE_FENCED" not in path.read_bytes()
