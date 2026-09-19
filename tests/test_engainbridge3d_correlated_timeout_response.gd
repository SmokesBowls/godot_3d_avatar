extends SceneTree

## Real, executed proof for the 2026-09-18 fix
## (09-18-2026-hermes-timeout-and-correlation-fix-plan.md, engain-avatar-audit):
##
## 1. _validate_correlated_response() accepts a response that carries the
##    correct call_id (the adapter-side half of this fix), and still
##    rejects one that's missing it (the exact defect that produced
##    "Response rejected as malformed, mismatched, or stale" for every
##    prior adapter-side error response, timeout or otherwise).
## 2. The outer mailbox-timeout diagnostic now reports WAIT_TIMEOUT_SEC's
##    real, dynamically-computed value instead of the literal "180.0" the
##    string carried before this fix, regardless of what that value is.
##
## No mailbox file is read or written by this script: _validate_
## correlated_response() is a pure function over an in-memory Dictionary
## and instance state, and the one _process() call below is asserted safe
## beforehand (RESPONSE_MAILBOX_PATH must not exist -- if it does, this
## script refuses to run rather than risk touching a real in-flight
## response).
##
## Run: godot --headless -s tests/test_engainbridge3d_correlated_timeout_response.gd

const Bridge := preload("res://scripts/EngAInBridge3D.gd")

var _captured_err_lines: Array[String] = []

func _on_log_line(kind: String, text: String) -> void:
	if kind == "err":
		_captured_err_lines.append(text)

func _fail(message: String) -> void:
	print("FAIL: " + message)
	quit(1)

func _init() -> void:
	if FileAccess.file_exists(Bridge.RESPONSE_MAILBOX_PATH):
		_fail("refusing to run: a real response.json exists at %s" % Bridge.RESPONSE_MAILBOX_PATH)
		return

	var bridge := Bridge.new()
	bridge.log_line.connect(_on_log_line)

	# --- Part 1: correlation acceptance / rejection -----------------------
	bridge._active_call_id = "req_test_call"
	bridge._active_request_id = "req_test_call"
	bridge._active_client_request_id = "dragon3d_test_client_1"
	# A non-empty active capture id simulates a current_perception-routed
	# turn (the shape _build_request() in the Python test suite models);
	# perception_result.effective_state == "rejected" then short-circuits
	# _validate_perception_result() to true regardless of the other
	# capture fields -- exactly what _error_response() with a real,
	# non-None perception produces. This keeps the test isolated to the
	# one thing this fix actually changes (call_id), not the separate,
	# unverified question of whether a *text-only*-routed timeout's
	# perception_result shape also validates -- out of scope here.
	bridge._active_capture_id = "cap_test_1"

	var good_response := {
		"call_id": "req_test_call",
		"request_id": "req_test_call",
		"client_request_id": "dragon3d_test_client_1",
		"narrative_response": "Hermes timed out. The dragon is still here; please try again.",
		"action_type": "OBSERVATION",
		"state_changes": {},
		"director_analysis": "Hermes adapter error",
		"reasoning": "Structured runtime adapter failure; no viewport image attached",
		"entropy_impact": 0.0,
		"timestamp": Time.get_unix_time_from_system(),
		"provider_session_ref": {
			"companion_ref": "hermes_b",
			"provider": "openai-codex",
			"model": "gpt-5.6-sol",
			"session_id": "20260731_065008_63a62d",
		},
		"perception_result": {
			"schema": "engain.runtime_perception_result.v1",
			"requested_state": "full",
			"effective_state": "rejected",
			"capture_id": "cap_test_1",
			"capture_event": "message_received",
			"capture_phase": "pre_dispatch_player_view.v1",
			"captured_at": Time.get_unix_time_from_system(),
			"metadata_sha256": null,
			"image_sha256": null,
			"structured_snapshot_supplied": false,
			"viewport_image_attached": false,
			"failure_code": "PROVIDER_TIMEOUT",
		},
	}
	if not bridge._validate_correlated_response(good_response):
		_fail("a correctly-correlated response (with call_id present) was rejected")
		return

	var missing_call_id_response := good_response.duplicate(true)
	missing_call_id_response.erase("call_id")
	if bridge._validate_correlated_response(missing_call_id_response):
		_fail("a response missing call_id was WRONGLY accepted -- this was the live defect")
		return

	# --- Part 2: truthful timeout diagnostic text --------------------------
	bridge._busy = true
	bridge._capture_pending = false
	bridge.WAIT_TIMEOUT_SEC = 42.0
	bridge._active_started_msec = Time.get_ticks_msec() - 43000
	_captured_err_lines.clear()
	bridge._process(0.0)

	var found_correct_text := false
	var found_stale_literal := false
	for line in _captured_err_lines:
		if line == "Mailbox timeout after 42.0 seconds.":
			found_correct_text = true
		if line.begins_with("Mailbox timeout after 180.0 seconds."):
			found_stale_literal = true
	if not found_correct_text:
		_fail("timeout diagnostic did not report the real WAIT_TIMEOUT_SEC (42.0); saw: %s" % [_captured_err_lines])
		return
	if found_stale_literal:
		_fail("timeout diagnostic still printed the stale hardcoded '180.0' literal")
		return

	print("OK: correlated response accepted, uncorrelated response rejected, diagnostic text truthful")
	quit(0)
