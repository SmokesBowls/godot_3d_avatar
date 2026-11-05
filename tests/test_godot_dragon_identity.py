"""Exercise the actual GDScript identity boundary in an isolated Godot project.

No live mailbox, provider, capture or launcher is invoked. Different identities
are test fixtures, not a runtime selector or a second production authority.
"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
IDENTITY = json.loads((ROOT / "dragon_identity.json").read_text(encoding="utf-8"))
WIRE_KEYS = {"companion_ref": "companion_ref", "provider": "provider",
             "model": "model", "session_id": "persisted_session_id"}


def _ref(identity: dict) -> dict:
    return {wire: identity[key] for wire, key in WIRE_KEYS.items()}


@pytest.fixture(scope="module")
def matrix(tmp_path_factory) -> dict:
    godot = shutil.which("godot")
    assert godot, "Godot is required to prove the real identity gate"
    project = tmp_path_factory.mktemp("godot_identity")
    (project / "scripts").mkdir()
    for name in ("EngAInBridge3D.gd", "PerceptionCapture3D.gd", "DragonAudit.gd"):
        shutil.copyfile(ROOT / "scripts" / name, project / "scripts" / name)
    shutil.copyfile(ROOT / "dragon_audit.py", project / "dragon_audit.py")
    (project / "project.godot").write_text('config_version=5\n[application]\nconfig/name="Identity boundary proof"\n', encoding="utf-8")
    cases = [{"name": "current", "identity": IDENTITY, "response": _ref(IDENTITY), "valid": True}]
    alternate = dict(IDENTITY, companion_ref="fixture_companion", provider="fixture-provider",
                     model="fixture-model", persisted_session_id="fixture_session")
    cases.extend([
        {"name": "alternate", "identity": alternate, "response": _ref(alternate), "valid": True},
        {"name": "alternate_rejects_old", "identity": alternate, "response": _ref(IDENTITY), "valid": True},
        {"name": "missing_file", "missing": True, "response": _ref(IDENTITY), "valid": False},
        {"name": "bad_json", "raw": "{not json", "response": _ref(IDENTITY), "valid": False},
        {"name": "trailing_comma", "raw": json.dumps(IDENTITY)[:-1] + ",}", "response": _ref(IDENTITY), "valid": False},
        {"name": "trailing_junk", "raw": json.dumps(IDENTITY) + "garbage", "response": _ref(IDENTITY), "valid": False},
        {"name": "raw_control", "raw": json.dumps(dict(IDENTITY, hermes_executable="/fixture\npath")).replace("\\n", "\n"), "response": _ref(IDENTITY), "valid": False},
        {"name": "pretty_crlf", "raw": " \t\r\n" + json.dumps(IDENTITY, indent=2).replace("\n", "\r\n") + "\t\r\n", "response": _ref(IDENTITY), "valid": True},
        {"name": "valid_escapes", "identity": dict(IDENTITY, hermes_executable='/fixture/quote"slash\\newline\nunicodeé'), "response": _ref(IDENTITY), "valid": True},
        {"name": "array", "identity": [IDENTITY], "response": _ref(IDENTITY), "valid": False},
        {"name": "null", "identity": None, "response": _ref(IDENTITY), "valid": False},
    ])
    for key in IDENTITY:
        data = dict(IDENTITY)
        data.pop(key)
        cases.append({"name": "missing_" + key, "identity": data, "response": _ref(IDENTITY), "valid": False})
    invalid = {
        "wrong_schema": dict(IDENTITY, schema="wrong"),
        "extra_key": dict(IDENTITY, unexpected="x"),
        "relative_executable": dict(IDENTITY, hermes_executable="hermes"),
        "bad_digest": dict(IDENTITY, hermes_executable_sha256="BAD"),
        "unsafe_session": dict(IDENTITY, persisted_session_id="../escape"),
    }
    for key in ("profile_id", "hermes_profile", "companion_ref", "provider", "model", "persisted_session_id"):
        invalid["empty_" + key] = dict(IDENTITY, **{key: ""})
        invalid["numeric_" + key] = dict(IDENTITY, **{key: 17})
    cases.extend({"name": name, "identity": data, "response": _ref(IDENTITY), "valid": False}
                 for name, data in invalid.items())
    for key in WIRE_KEYS:
        ref = _ref(IDENTITY)
        ref[key] = "mismatch"
        cases.append({"name": "mismatch_" + key, "identity": IDENTITY, "response": ref, "valid": True})
        ref = _ref(IDENTITY)
        ref.pop(key)
        cases.append({"name": "response_missing_" + key, "identity": IDENTITY, "response": ref, "valid": True})
    ref = _ref(IDENTITY)
    ref["extra"] = "bad"
    cases.append({"name": "response_extra", "identity": IDENTITY, "response": ref, "valid": True})
    cases.append({"name": "response_non_object", "identity": IDENTITY, "response": [], "valid": True})
    (project / "cases.json").write_text(json.dumps(cases), encoding="utf-8")
    runner = project / "runner.gd"
    runner.write_text('''extends SceneTree

func _initialize() -> void:
    var script = load("res://scripts/EngAInBridge3D.gd")
    var cases = JSON.parse_string(FileAccess.get_file_as_string("res://cases.json"))
    var results := {}
    for test in cases:
        if FileAccess.file_exists("res://dragon_identity.json"):
            DirAccess.remove_absolute(ProjectSettings.globalize_path("res://dragon_identity.json"))
        if not test.get("missing", false):
            var file = FileAccess.open("res://dragon_identity.json", FileAccess.WRITE)
            file.store_string(test.get("raw", JSON.stringify(test.get("identity"))))
            file.close()
        var bridge = script.new()
        var logs: Array = []
        bridge.log_line.connect(func(kind, text): logs.append({"kind": kind, "text": text}))
        var accepted = bridge._validate_provider_session(test["response"])
        bridge._ready()
        bridge._active_request_id = "req_fixture"
        bridge._active_client_request_id = "dragon3d_fixture"
        var response := {
            "request_id": "req_fixture", "client_request_id": "dragon3d_fixture",
            "narrative_response": "fixture observation", "action_type": "OBSERVATION",
            "state_changes": {}, "director_analysis": "fixture", "reasoning": "fixture",
            "entropy_impact": 0.0, "timestamp": 1.0,
            "provider_session_ref": test["response"],
            "perception_result": {
                "schema": "engain.runtime_perception_result.v1",
                "requested_state": "not_requested", "effective_state": "not_requested",
                "capture_id": null, "capture_event": null, "capture_phase": null,
                "captured_at": null, "metadata_sha256": null, "image_sha256": null,
                "structured_snapshot_supplied": false, "viewport_image_attached": false,
                "failure_code": null,
            },
        }
        var correlated_accepted = bridge._validate_correlated_response(response)
        var request = bridge._build_mailbox_request("fixture", "req_fixture", "dragon3d_fixture", {}, 1.0)
        var blocked = bridge._capture_producer == null
        if blocked:
            bridge.submit("must not dispatch")
        results[test["name"]] = {
            "accepted": accepted,
            "correlated_accepted": correlated_accepted,
            "processing": bridge.is_processing(),
            "accepted_after_ready": bridge._validate_provider_session(test["response"]),
            "startup_blocked": blocked,
            "request": request,
            "busy": bridge._busy,
            "submission_counter": bridge._submission_counter,
            "provider_execution_count": bridge.provider_execution_count,
            "logs": logs,
        }
        bridge.free()
    # Each bridge gets one startup snapshot, never a fallback from an older instance.
    var file = FileAccess.open("res://dragon_identity.json", FileAccess.WRITE)
    file.store_string(JSON.stringify(cases[0]["identity"]))
    file.close()
    var bridge = script.new()
    var initial = bridge._validate_provider_session(cases[0]["response"])
    file = FileAccess.open("res://dragon_identity.json", FileAccess.WRITE)
    file.store_string("{broken")
    file.close()
    var next_bridge = script.new()
    results["invalid_next_startup"] = {
        "initial": initial,
        "accepted": next_bridge._validate_provider_session(cases[0]["response"]),
    }
    bridge.free()
    next_bridge.free()
    print("DRAGON_IDENTITY_PROOF=" + JSON.stringify(results))
    quit(0)
''', encoding="utf-8")
    run = subprocess.run([godot, "--headless", "--path", str(project), "--script", str(runner)],
                         capture_output=True, text=True, timeout=45, check=False)
    output = run.stdout + run.stderr
    assert run.returncode == 0, output
    assert not any(token in output for token in ("Parse Error", "Failed to load script")), output
    lines = [line for line in output.splitlines() if line.startswith("DRAGON_IDENTITY_PROOF=")]
    assert len(lines) == 1, output
    return {"results": json.loads(lines[0].split("=", 1)[1]), "cases": cases, "output": output}


def test_real_godot_accepts_current_shared_config(matrix):
    result = matrix["results"]["current"]
    assert result["accepted"] and result["accepted_after_ready"]
    assert not result["startup_blocked"]
    assert result["request"]["additional_context"]["companion_ref"] == IDENTITY["companion_ref"]


def test_real_godot_uses_loaded_values_not_fallback_identity(matrix):
    result = matrix["results"]["alternate"]
    assert result["accepted"] and result["accepted_after_ready"]
    assert result["request"]["additional_context"]["companion_ref"] == "fixture_companion"
    assert not matrix["results"]["alternate_rejects_old"]["accepted"]


def test_real_godot_config_failures_block_startup_request_and_response(matrix):
    assert "SCRIPT ERROR" not in matrix["output"], matrix["output"][-1800:]
    for case in matrix["cases"]:
        if case["valid"]:
            continue
        result = matrix["results"][case["name"]]
        assert not result["accepted"], case["name"]
        assert not result["accepted_after_ready"], case["name"]
        assert result["startup_blocked"], case["name"]
        assert not result["processing"], case["name"]
        assert result["request"] == {}, case["name"]
        assert not result["busy"] and result["submission_counter"] == 0, case["name"]
        assert result["provider_execution_count"] == 0, case["name"]
        assert any(log["kind"] == "err" for log in result["logs"]), case["name"]
        assert not any("bridge ready" in log["text"] for log in result["logs"]), case["name"]


def test_real_godot_response_mismatches_and_unknown_fields_reject(matrix):
    for case in matrix["cases"]:
        if case["name"].startswith(("mismatch_", "response_")):
            result = matrix["results"][case["name"]]
            assert not result["accepted"] and not result["accepted_after_ready"], case["name"]


def test_real_correlated_response_gate_preserves_the_config_identity_decision(matrix):
    for case in matrix["cases"]:
        result = matrix["results"][case["name"]]
        assert result["correlated_accepted"] == result["accepted"], case["name"]
    assert matrix["results"]["current"]["correlated_accepted"]


def test_python_and_real_godot_agree_on_each_config_and_response(matrix, tmp_path):
    from dragon_identity import DragonIdentityError, load_dragon_identity

    for case in matrix["cases"]:
        path = tmp_path / (case["name"] + ".json")
        if not case.get("missing"):
            path.write_text(case.get("raw", json.dumps(case.get("identity"))), encoding="utf-8")
        try:
            identity = load_dragon_identity(path)
        except DragonIdentityError:
            valid = False
            expected_response = None
        else:
            valid = True
            expected_response = {wire: getattr(identity, key) for wire, key in WIRE_KEYS.items()}
        result = matrix["results"][case["name"]]
        assert valid == case["valid"], case["name"]
        assert result["startup_blocked"] == (not valid), case["name"]
        assert result["accepted"] == (valid and case["response"] == expected_response), case["name"]


def test_invalid_next_startup_cannot_fall_back_to_previous_identity(matrix):
    result = matrix["results"]["invalid_next_startup"]
    assert result["initial"]
    assert not result["accepted"]
