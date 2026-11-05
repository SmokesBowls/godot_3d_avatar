"""Step 2 (2026-10-07): fresh-vs-resume Hermes provider session binding.

The approved profile stays in dragon_identity.json. The active provider
session lives in .godot/dragon_session_binding.json, is rotated only by
`launch_dragon3d.sh --fresh-session`, is written atomically, and is honoured by
the adapter, the Godot bridge and capture. No real Hermes call and no real
binding write happen here: every test uses a temporary project directory and
fake session creators.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import dragon_identity  # noqa: E402
import dragon_session_binding as dsb  # noqa: E402

IDENTITY = dragon_identity.load_dragon_identity()
GENESIS = IDENTITY.persisted_session_id
NEW_A = "20261007_040000_aaaaaa"
NEW_B = "20261007_050000_bbbbbb"


def _binding_bytes(project: Path) -> bytes | None:
    path = dsb.binding_path(project)
    return path.read_bytes() if path.exists() else None


def _write_raw_binding(project: Path, data) -> None:
    path = dsb.binding_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


def _valid_record(**overrides) -> dict:
    record = {
        "schema": dsb.BINDING_SCHEMA, "profile_id": IDENTITY.profile_id,
        "provider_session_id": NEW_A, "previous_provider_session_id": GENESIS,
        "bound_at": "2026-10-07T04:00:00Z",
    }
    record.update(overrides)
    return record


# --- resolution ---------------------------------------------------------------

def test_no_binding_resumes_genesis_session_exactly_as_before(tmp_path: Path) -> None:
    active = dsb.load_active_session(IDENTITY, tmp_path)
    assert (active.provider_session_id, active.source) == (GENESIS, "genesis")
    assert _binding_bytes(tmp_path) is None  # resolving never writes


def test_fresh_rotation_binds_new_session_and_later_resumes_it(tmp_path: Path) -> None:
    first = dsb.rotate_fresh_session(IDENTITY, tmp_path, lambda: NEW_A, now=lambda: "2026-10-07T04:00:00Z")
    assert (first.provider_session_id, first.previous_provider_session_id) == (NEW_A, GENESIS)
    # A subsequent normal launch (plain resolution) resumes the newly bound session.
    assert dsb.load_active_session(IDENTITY, tmp_path).provider_session_id == NEW_A
    second = dsb.rotate_fresh_session(IDENTITY, tmp_path, lambda: NEW_B, now=lambda: "2026-10-07T05:00:00Z")
    assert (second.provider_session_id, second.previous_provider_session_id) == (NEW_B, NEW_A)
    on_disk = json.loads(dsb.binding_path(tmp_path).read_text(encoding="utf-8"))
    assert on_disk == _valid_record(provider_session_id=NEW_B, previous_provider_session_id=NEW_A,
                                    bound_at="2026-10-07T05:00:00Z")
    assert all(isinstance(v, str) for v in on_disk.values())  # Godot strict-syntax parity


@pytest.mark.parametrize("failure", ["creator_raises", "same_session_returned", "unsafe_id", "no_id"])
@pytest.mark.parametrize("existing", [False, True], ids=["no_binding", "existing_binding"])
def test_failed_fresh_leaves_binding_untouched(tmp_path: Path, failure: str, existing: bool) -> None:
    if existing:
        dsb.rotate_fresh_session(IDENTITY, tmp_path, lambda: NEW_A, now=lambda: "2026-10-07T04:00:00Z")
    before = _binding_bytes(tmp_path)
    active_before = dsb.load_active_session(IDENTITY, tmp_path).provider_session_id

    def creator():
        if failure == "creator_raises":
            raise RuntimeError("hermes down")
        if failure == "same_session_returned":
            return active_before
        if failure == "unsafe_id":
            return "../escape"
        return None

    with pytest.raises((RuntimeError, dsb.DragonSessionBindingError)):
        dsb.rotate_fresh_session(IDENTITY, tmp_path, creator)
    assert _binding_bytes(tmp_path) == before
    assert dsb.load_active_session(IDENTITY, tmp_path).provider_session_id == active_before
    state_dir = dsb.binding_path(tmp_path).parent
    if state_dir.exists():
        assert list(state_dir.glob(".dragon_session_binding.json.*.tmp")) == []


def test_crash_before_rename_keeps_old_binding_and_no_temp(tmp_path: Path, monkeypatch) -> None:
    dsb.rotate_fresh_session(IDENTITY, tmp_path, lambda: NEW_A, now=lambda: "2026-10-07T04:00:00Z")
    before = _binding_bytes(tmp_path)

    def exploding_replace(*args, **kwargs):
        raise OSError("simulated crash before rename")

    monkeypatch.setattr(dsb.os, "replace", exploding_replace)
    with pytest.raises(OSError):
        dsb.rotate_fresh_session(IDENTITY, tmp_path, lambda: NEW_B)
    assert _binding_bytes(tmp_path) == before
    assert list(dsb.binding_path(tmp_path).parent.glob(".dragon_session_binding.json.*.tmp")) == []


@pytest.mark.parametrize("data, fragment", [
    (_valid_record(profile_id="sol61"), "belongs to profile"),
    (_valid_record(extra="x"), "keys mismatch"),
    (dict((k, v) for k, v in _valid_record().items() if k != "bound_at"), "keys mismatch"),
    (_valid_record(schema="engain.dragon_session_binding.v0"), "schema"),
    (_valid_record(provider_session_id="../x"), "safe identifier"),
    (_valid_record(previous_provider_session_id=NEW_A), "identical"),
    (_valid_record(bound_at=1789925538.8), "bound_at"),
    (json.dumps(_valid_record())[:-1] + ",}", "not valid JSON"),
    ("[]", "JSON object"),
])
def test_invalid_binding_fails_closed_and_blocks_rotation(tmp_path: Path, data, fragment) -> None:
    _write_raw_binding(tmp_path, data)
    with pytest.raises(dsb.DragonSessionBindingError, match=fragment):
        dsb.load_active_session(IDENTITY, tmp_path)
    before = _binding_bytes(tmp_path)
    with pytest.raises(dsb.DragonSessionBindingError):
        dsb.rotate_fresh_session(IDENTITY, tmp_path, lambda: NEW_B)
    assert _binding_bytes(tmp_path) == before


def test_symlinked_binding_is_refused(tmp_path: Path) -> None:
    target = tmp_path / "elsewhere.json"
    target.write_text(json.dumps(_valid_record()), encoding="utf-8")
    dsb.binding_path(tmp_path).parent.mkdir(parents=True)
    dsb.binding_path(tmp_path).symlink_to(target)
    with pytest.raises(dsb.DragonSessionBindingError):
        dsb.load_active_session(IDENTITY, tmp_path)


# --- the fresh-session creator uses the hardened client without --resume ----------

def test_create_hermes_session_opens_new_session_through_hardened_client(tmp_path: Path, monkeypatch) -> None:
    import hermes_session_adapter as adapter
    seen = {}

    class FakeClient:
        def __init__(self, **kwargs):
            seen.update(kwargs)

        def chat(self, messages):
            seen["messages"] = messages
            return "Fresh session ready."

        def take_provider_receipt(self):
            return adapter.ProviderInvocationReceipt(session_id=NEW_A, response_sha256="0" * 64,
                                                     narrative_response="Fresh session ready.")

    monkeypatch.setattr(adapter, "HermesCLIClient", FakeClient)
    assert dsb.create_hermes_session(IDENTITY, tmp_path) == NEW_A
    assert seen["session_id"] is None and seen["allow_new_session"] is True
    assert (seen["provider"], seen["model"], seen["profile"]) == (IDENTITY.provider, IDENTITY.model, IDENTITY.hermes_profile)


def test_client_builds_no_resume_command_only_when_explicitly_allowed(tmp_path: Path) -> None:
    import hermes_session_adapter as adapter
    message = [{"role": "user", "content": "x"}]
    with pytest.raises(adapter.HermesAdapterError):
        adapter.HermesCLIClient(session_id=None).build_contract_command(message)
    fresh = adapter.HermesCLIClient(session_id=None, allow_new_session=True).build_contract_command(message)
    assert "--resume" not in fresh
    resumed = adapter.HermesCLIClient(session_id=NEW_A, allow_new_session=True).build_contract_command(message)
    assert resumed[resumed.index("--resume") + 1] == NEW_A


# --- the adapter honours the active binding ---------------------------------------

def _state(session: str, processed: list[str] | None = None) -> dict:
    return {"profile": IDENTITY.hermes_profile, "companion_ref": IDENTITY.companion_ref,
            "provider": IDENTITY.provider, "model": IDENTITY.model, "session_id": session,
            "processed_request_ids": processed or []}


def test_adapter_resumes_active_binding_and_migrates_one_rotation_lag(tmp_path: Path) -> None:
    import hermes_session_adapter as adapter
    dsb.rotate_fresh_session(IDENTITY, tmp_path, lambda: NEW_A, now=lambda: "2026-10-07T04:00:00Z")
    state_file = tmp_path / ".godot" / "engain_hermes_session.json"
    processed = ["req_" + "1" * 32]
    state_file.write_text(json.dumps(_state(GENESIS, processed)), encoding="utf-8")  # crash left state behind

    worker = adapter.HermesSessionAdapter(adapter.AdapterConfig(project_dir=tmp_path))
    assert worker.active_session.provider_session_id == NEW_A
    worker._load_state()
    assert worker.client.session_id == NEW_A
    assert worker.processed_request_ids == processed
    assert json.loads(state_file.read_text(encoding="utf-8"))["session_id"] == NEW_A


def test_adapter_refuses_state_from_an_unrelated_session(tmp_path: Path) -> None:
    import hermes_session_adapter as adapter
    dsb.rotate_fresh_session(IDENTITY, tmp_path, lambda: NEW_A, now=lambda: "2026-10-07T04:00:00Z")
    dsb.rotate_fresh_session(IDENTITY, tmp_path, lambda: NEW_B, now=lambda: "2026-10-07T05:00:00Z")
    state_file = tmp_path / ".godot" / "engain_hermes_session.json"
    state_file.write_text(json.dumps(_state(GENESIS)), encoding="utf-8")  # two rotations behind
    worker = adapter.HermesSessionAdapter(adapter.AdapterConfig(project_dir=tmp_path))
    worker._load_state()
    assert worker.client.session_id is None  # prepare() then refuses: missing or mismatched


def test_adapter_fails_closed_on_profile_mismatched_binding(tmp_path: Path) -> None:
    import hermes_session_adapter as adapter
    _write_raw_binding(tmp_path, _valid_record(profile_id="sol61"))
    with pytest.raises(adapter.HermesAdapterError, match="session binding is invalid"):
        adapter.HermesSessionAdapter(adapter.AdapterConfig(project_dir=tmp_path))


def test_initialize_session_state_uses_active_session(tmp_path: Path, monkeypatch) -> None:
    import hermes_session_adapter as adapter
    monkeypatch.setattr(adapter, "MAILBOX_PROJECT_ROOT", str(tmp_path))
    (tmp_path / ".godot").mkdir()
    dsb.rotate_fresh_session(IDENTITY, tmp_path, lambda: NEW_A, now=lambda: "2026-10-07T04:00:00Z")
    assert adapter.initialize_session_state() is True
    assert json.loads((tmp_path / ".godot" / "engain_hermes_session.json").read_text())["session_id"] == NEW_A
    assert adapter.initialize_session_state() is False  # validates against the active session


# --- authority boundaries -------------------------------------------------------------

def test_only_the_binding_cli_and_launcher_can_rotate() -> None:
    writers = re.compile(r"\b(write_binding|rotate_fresh_session|create_hermes_session)\s*\(|allow_new_session\s*=\s*True")
    offenders = []
    for path in list(PROJECT_ROOT.glob("*.py")) + list((PROJECT_ROOT / "scripts").glob("*.gd")) + list((PROJECT_ROOT / "addons").rglob("*.gd")):
        if path.name == "dragon_session_binding.py":
            continue
        if writers.search(path.read_text(encoding="utf-8", errors="replace")):
            offenders.append(path.name)
    assert offenders == []
    for path in (PROJECT_ROOT / "scripts").glob("*.gd"):
        source = path.read_text(encoding="utf-8")
        assert not re.search(r"FileAccess\.open\(\s*SESSION_BINDING_PATH\s*,\s*FileAccess\.WRITE", source), path.name
    launcher = (PROJECT_ROOT / "launch_dragon3d.sh").read_text(encoding="utf-8")
    assert launcher.count("dragon_session_binding.py\" fresh") == 1
    restart_helper = PROJECT_ROOT / "restart_dragon3d_runtime.sh"
    assert "fresh" not in restart_helper.read_text(encoding="utf-8")


def test_shared_engain_continuity_session_is_untouched(tmp_path: Path) -> None:
    # Neither the rotation code nor the launcher reads, sets or exports the shared
    # continuity session id (a docstring may name it to say exactly that).
    usage = re.compile(r"(environ[^\n]*ENGAIN_CONTINUITY_SHARED_SESSION_ID|getenv\([^\n]*ENGAIN_CONTINUITY_SHARED"
                       r"|ENGAIN_CONTINUITY_SHARED_SESSION_ID\s*=|export\s+ENGAIN_CONTINUITY_SHARED)")
    for name in ("dragon_session_binding.py", "launch_dragon3d.sh"):
        assert not usage.search((PROJECT_ROOT / name).read_text(encoding="utf-8")), name
    before = dict(os.environ)
    dsb.rotate_fresh_session(IDENTITY, tmp_path, lambda: NEW_A)
    assert dict(os.environ) == before


# --- launcher flag ----------------------------------------------------------------------

_FAKE = """#!/usr/bin/env python3
import json, os, signal, sys, time
from pathlib import Path
log = Path(os.environ["EVENT_LOG"])
def record(role, event):
    with log.open("a") as h:
        h.write(json.dumps({"role": role, "event": event, "argv": sys.argv[1:]}) + "\\n")
if len(sys.argv) > 1 and sys.argv[1].endswith("dragon_session_binding.py"):
    record("fresh", "ran")
    raise SystemExit(int(os.environ.get("FRESH_EXIT_CODE", "0")))
role = "editor" if "--editor" in sys.argv else "runtime"
signal.signal(signal.SIGTERM, lambda *a: (record(role, "terminated"), sys.exit(0)))
record(role, "started")
while True:
    time.sleep(0.05)
"""


def _launch(tmp_path: Path, args: list[str], fresh_exit: int = 0):
    fake = tmp_path / "fake"
    fake.write_text(_FAKE, encoding="utf-8")
    fake.chmod(0o755)
    authority = tmp_path / "EngAIn" / "tier1/engainos/server/presence_authority_server.py"
    authority.parent.mkdir(parents=True)
    authority.write_text("# fixture\n", encoding="utf-8")
    log = tmp_path / "events.jsonl"
    env = dict(os.environ, GODOT_COMMAND=str(fake), PYTHON_COMMAND=str(fake),
               ENGAIN_REPO_ROOT=str(tmp_path / "EngAIn"), EVENT_LOG=str(log), FRESH_EXIT_CODE=str(fresh_exit))
    proc = subprocess.Popen([str(PROJECT_ROOT / "launch_dragon3d.sh"), *args], cwd=tmp_path, env=env,
                            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return proc, log


def _events(log: Path) -> list[dict]:
    return [json.loads(l) for l in log.read_text().splitlines()] if log.exists() else []


def _wait_roles(log: Path, roles: set[str], timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if roles <= {e["role"] for e in _events(log) if e["event"] in ("started", "ran")}:
            return
        time.sleep(0.02)
    raise AssertionError(f"roles {roles} not seen: {_events(log)}")


def _stop(proc) -> None:
    if proc.poll() is None:
        proc.send_signal(signal.SIGTERM)
        proc.communicate(timeout=5)


def test_launcher_default_never_rotates(tmp_path: Path) -> None:
    proc, log = _launch(tmp_path, [])
    try:
        _wait_roles(log, {"editor", "runtime"})
        assert not any(e["role"] == "fresh" for e in _events(log))
    finally:
        _stop(proc)


def test_launcher_fresh_session_rotates_once_before_anything_starts(tmp_path: Path) -> None:
    proc, log = _launch(tmp_path, ["--fresh-session"])
    try:
        _wait_roles(log, {"fresh", "editor", "runtime"})
        events = _events(log)
        assert events[0]["role"] == "fresh"
        assert events[0]["argv"] == [str(PROJECT_ROOT / "dragon_session_binding.py"), "fresh",
                                     "--project-dir", str(PROJECT_ROOT)]
        assert sum(e["role"] == "fresh" for e in events) == 1
    finally:
        _stop(proc)


def test_launcher_failed_fresh_starts_nothing(tmp_path: Path) -> None:
    proc, log = _launch(tmp_path, ["--fresh-session"], fresh_exit=1)
    output, _ = proc.communicate(timeout=10)
    assert proc.returncode == 1
    assert [e["role"] for e in _events(log)] == ["fresh"]
    assert "binding is unchanged" in output


def test_launcher_rejects_unknown_arguments(tmp_path: Path) -> None:
    proc, log = _launch(tmp_path, ["--model", "sol61"])
    output, _ = proc.communicate(timeout=10)
    assert proc.returncode == 2
    assert _events(log) == []
    assert "unknown argument" in output


# --- Godot bridge and capture honour the active binding ------------------------------------

def _godot_project(tmp_path: Path, binding) -> Path:
    project = tmp_path / "proj"
    (project / "scripts").mkdir(parents=True)
    for name in ("EngAInBridge3D.gd", "PerceptionCapture3D.gd", "DragonAudit.gd"):
        shutil.copyfile(PROJECT_ROOT / "scripts" / name, project / "scripts" / name)
    shutil.copyfile(PROJECT_ROOT / "dragon_audit.py", project / "dragon_audit.py")
    shutil.copyfile(PROJECT_ROOT / "dragon_identity.json", project / "dragon_identity.json")
    (project / "project.godot").write_text('config_version=5\n[application]\nconfig/name="binding proof"\n', encoding="utf-8")
    if binding is not None:
        (project / ".godot").mkdir()
        (project / ".godot" / "dragon_session_binding.json").write_text(
            binding if isinstance(binding, str) else json.dumps(binding), encoding="utf-8")
    return project


_RUNNER = """extends SceneTree
func _initialize() -> void:
	var Bridge = load("res://scripts/EngAInBridge3D.gd")
	var bridge = Bridge.new()
	var ident: Dictionary = Bridge.load_identity(Bridge.IDENTITY_PATH)["identity"]
	var ref := {"companion_ref": ident.get("companion_ref"), "provider": ident.get("provider"), "model": ident.get("model")}
	var with_genesis := ref.duplicate()
	with_genesis["session_id"] = ident.get("persisted_session_id")
	var with_new := ref.duplicate()
	with_new["session_id"] = "%s"
	print("BINDING_RESULT=" + JSON.stringify({
		"enabled": not bridge._identity.is_empty(), "error": bridge._identity_error,
		"active": bridge._active_session_id,
		"accepts_genesis": bridge._validate_provider_session(with_genesis),
		"accepts_new": bridge._validate_provider_session(with_new),
	}))
	bridge.free()
	quit(0)
"""


def _run_godot(project: Path) -> dict:
    runner = project / "runner.gd"
    runner.write_text(_RUNNER % NEW_A, encoding="utf-8")
    done = subprocess.run([shutil.which("godot") or "godot", "--headless", "--path", str(project), "--script", str(runner)],
                          text=True, capture_output=True, timeout=60, check=False)
    out = done.stdout + done.stderr
    lines = [l for l in out.splitlines() if l.startswith("BINDING_RESULT=")]
    assert done.returncode == 0 and len(lines) == 1, out
    return json.loads(lines[0].split("=", 1)[1])


def test_godot_bridge_follows_the_active_binding(tmp_path: Path) -> None:
    genesis = _run_godot(_godot_project(tmp_path / "g", None))
    assert genesis["enabled"] and genesis["active"] == GENESIS
    assert genesis["accepts_genesis"] and not genesis["accepts_new"]

    bound = _run_godot(_godot_project(tmp_path / "b", _valid_record()))
    assert bound["enabled"] and bound["active"] == NEW_A
    assert bound["accepts_new"] and not bound["accepts_genesis"]


@pytest.mark.parametrize("binding", [
    _valid_record(profile_id="sol61"),
    _valid_record(extra="x"),
    json.dumps(_valid_record())[:-1] + ",}",
    _valid_record(bound_at="yesterday"),
], ids=["other_profile", "extra_key", "trailing_comma", "bad_bound_at"])
def test_godot_bridge_disables_itself_on_invalid_binding(tmp_path: Path, binding) -> None:
    result = _run_godot(_godot_project(tmp_path, binding))
    assert result["enabled"] is False
    assert "session binding" in result["error"]
    assert not result["accepts_genesis"] and not result["accepts_new"]
