extends SceneTree

const Bridge = preload("res://scripts/EngAInBridge3D.gd")

func _init() -> void:
	var bridge = Bridge.new()
	if not bridge.has_method("_accept_correlated_response"):
		print("FAIL: accepted-response audit hook missing")
		bridge.free()
		quit(1)
		return
	var response := {
		"call_id": "req_audit", "request_id": "req_audit", "client_request_id": "client_audit",
		"narrative_response": "  A complete Godot reply.\nSecond line.\n",
		"action_type": "OBSERVATION", "state_changes": {},
		"director_analysis": "HIDDEN_DIRECTOR", "reasoning": "HIDDEN_REASONING", "entropy_impact": 0.0,
		"timestamp": Time.get_unix_time_from_system(),
		"provider_session_ref": {"companion_ref": bridge._identity["companion_ref"], "provider": bridge._identity["provider"], "model": bridge._identity["model"], "session_id": bridge._active_session_id},
		"perception_result": {"schema": "engain.runtime_perception_result.v1", "requested_state": "not_requested", "effective_state": "not_requested", "capture_id": null, "capture_event": null, "capture_phase": null, "captured_at": null, "metadata_sha256": null, "image_sha256": null, "structured_snapshot_supplied": false, "viewport_image_attached": false, "failure_code": null},
	}
	if OS.get_environment("DRAGON_AUDIT_TEST_LONG") == "1":
		response["narrative_response"] += "龍🐉".repeat(20000)
	bridge._busy = true
	bridge._active_call_id = "req_audit"
	bridge._active_request_id = "req_audit"
	bridge._active_client_request_id = "client_audit"
	var wrong: Dictionary = response.duplicate(true)
	wrong["request_id"] = "wrong"
	if bridge.call("_accept_correlated_response", wrong):
		print("FAIL: stale response accepted")
		quit(1)
		return
	if not bridge.call("_accept_correlated_response", response) or bridge._busy:
		print("FAIL: accepted response changed lifecycle behavior")
		quit(1)
		return
	# HUD redisplay is intentionally not an acceptance event.
	bridge._emit_dragon("HUD_REDISPLAY_MUST_NOT_BE_LOGGED")
	bridge.free()
	print("PASS: real correlated acceptance with observational audit")
	quit(0)
