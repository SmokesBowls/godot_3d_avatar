"""Identity extraction step 1, Godot half (2026-10-06).

EngAInBridge3D.gd loads the same dragon_identity.json the Python adapter
loads, fails closed when it is missing or invalid, and validates every
provider_session_ref against the loaded identity. Runs the real bridge script
in headless Godot; the project's identity file is only read, never modified.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
GODOT = Path("/home/mytruelove/.local/bin/godot")
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import dragon_identity  # noqa: E402

MARKER = "DRAGON_IDENTITY_BRIDGE_RESULTS="


def _run(tmp_path: Path, files: dict[str, Any]) -> dict[str, Any]:
    paths = {}
    for name, content in files.items():
        if content is None:
            paths[name] = str(tmp_path / f"{name}.json")  # deliberately absent
            continue
        path = tmp_path / f"{name}.json"
        path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
        paths[name] = str(path)
    paths_file = tmp_path / "paths.json"
    paths_file.write_text(json.dumps(paths), encoding="utf-8")
    runner = tmp_path / "identity_runner.gd"
    runner.write_text(
        """extends SceneTree

func _initialize() -> void:
    var Bridge = load("res://scripts/EngAInBridge3D.gd")
    var results := {}
    var bridge = Bridge.new()
    results["loaded"] = bridge._identity
    results["load_error"] = bridge._identity_error
    var ident: Dictionary = bridge._identity
    var good := {
        "companion_ref": ident.get("companion_ref"), "provider": ident.get("provider"),
        "model": ident.get("model"), "session_id": ident.get("persisted_session_id"),
    }
    results["accepts_matching"] = bridge._validate_provider_session(good)
    var other_model := good.duplicate()
    other_model["model"] = "gpt-6.1-sol"
    results["rejects_other_model"] = not bridge._validate_provider_session(other_model)
    var other_session := good.duplicate()
    other_session["session_id"] = "20990101_000000_ffffff"
    results["rejects_other_session"] = not bridge._validate_provider_session(other_session)
    var request: Dictionary = bridge._build_mailbox_request("hi", "req_x", "dragon3d_x_1", {}, 1.0)
    results["request_companion_ref"] = request["additional_context"]["companion_ref"]
    bridge._identity = {}
    results["empty_identity_rejects"] = not bridge._validate_provider_session(good)
    bridge.free()
    var paths: Variant = JSON.parse_string(FileAccess.get_file_as_string("%s"))
    var errors := {}
    for name in paths:
        var outcome: Dictionary = Bridge.load_identity(paths[name])
        errors[name] = {"error": outcome["error"], "empty": outcome["identity"].is_empty()}
    results["files"] = errors
    print("%s" + JSON.stringify(results))
    quit(0)
"""
        % (str(paths_file).replace("\\", "\\\\").replace('"', '\\"'), MARKER),
        encoding="utf-8",
    )
    completed = subprocess.run(
        [str(GODOT), "--headless", "--path", str(PROJECT_ROOT), "--script", str(runner)],
        text=True, capture_output=True, timeout=60, check=False,
    )
    output = completed.stdout + completed.stderr
    assert completed.returncode == 0, output
    lines = [line for line in output.splitlines() if line.startswith(MARKER)]
    assert len(lines) == 1, output
    return json.loads(lines[0][len(MARKER):])


def test_bridge_loads_same_identity_and_validates_against_it(tmp_path: Path) -> None:
    good = json.loads(dragon_identity.DEFAULT_IDENTITY_PATH.read_text(encoding="utf-8"))
    bad_model = dict(good, model="gpt 6.1")
    extra_key = dict(good, selector="sol61")
    wrong_schema = dict(good, schema="engain.dragon_identity.v0")
    relative_exe = dict(good, hermes_executable="hermes")
    short_sha = dict(good, hermes_executable_sha256="e02455")
    results = _run(tmp_path, {
        "valid": good, "missing": None, "not_json": "{oops", "not_object": [good],
        "bad_model": bad_model, "extra_key": extra_key, "wrong_schema": wrong_schema,
        "relative_exe": relative_exe, "short_sha": short_sha,
    })

    py = dragon_identity.load_dragon_identity()
    loaded = results["loaded"]
    assert results["load_error"] == ""
    assert (loaded["provider"], loaded["model"], loaded["persisted_session_id"], loaded["companion_ref"]) == (
        py.provider, py.model, py.persisted_session_id, py.companion_ref)

    assert results["accepts_matching"] is True
    assert results["rejects_other_model"] is True
    assert results["rejects_other_session"] is True
    assert results["request_companion_ref"] == py.companion_ref
    assert results["empty_identity_rejects"] is True

    files = results["files"]
    assert files["valid"] == {"error": "", "empty": False}
    expected_errors = {
        "missing": "missing", "not_json": "unreadable", "not_object": "JSON object",
        "bad_model": "model is not a safe identifier", "extra_key": "keys mismatch",
        "wrong_schema": "schema", "relative_exe": "absolute path", "short_sha": "64 lowercase hex",
    }
    for name, fragment in expected_errors.items():
        assert files[name]["empty"] is True, name
        assert fragment in files[name]["error"], (name, files[name])
