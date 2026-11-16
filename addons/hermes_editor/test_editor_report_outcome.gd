extends SceneTree

## build_editor_report() outcome separation (2026-11-16). Builds reports only;
## writes nothing to the coordination mailbox. Run:
##   godot --headless --path . -s addons/hermes_editor/test_editor_report_outcome.gd

const Bridge := preload("res://addons/hermes_editor/hermes_bridge.gd")

var _failures := 0


func _init() -> void:
	var request := {"message_id": "dragonreq_test_outcome"}

	# Applied and valid, not in the active world.
	var ok := Bridge.build_editor_report(request, {"success": true, "response": "STATUS: COMPLETED",
		"live_tree_changes": PackedStringArray(["modified: scripts/DragonAvatar3D.gd"])})
	_expect(ok, "applied", {"changes": "applied", "validation": "passed", "publication": "not_published", "completion": "complete"})

	# Files written but validation fails: must not say applied (the reported bug).
	var invalid := Bridge.build_editor_report(request, {"success": true, "response": "STATUS: COMPLETED",
		"live_tree_changes": PackedStringArray(["created: scenes/__missing_outcome_probe__.tscn"])})
	_expect(invalid, "failed", {"changes": "applied", "validation": "failed", "publication": "not_published", "completion": "incomplete"})
	_check(String(invalid["errors"][0]["code"]) == "VALIDATION_FAILED", "validation failure is listed in errors")

	# WorldComposition change: publication is possible but not observed.
	var world := Bridge.build_editor_report(request, {"success": true, "response": "",
		"live_tree_changes": PackedStringArray(["modified: scenes/WorldComposition.tscn"])})
	_expect(world, "applied", {"changes": "applied", "validation": "passed", "publication": "unverified", "completion": "complete"})

	# Hermes declined: nothing changed, validation never ran.
	var blocked := Bridge.build_editor_report(request, {"success": true,
		"response": "STATUS: NOT_COMPLETED\nBLOCKER: refused", "live_tree_changes": PackedStringArray()})
	_expect(blocked, "failed", {"changes": "none", "validation": "not_checked", "publication": "not_published", "completion": "incomplete"})

	# Turn crashed after a partial write: the write is still reported.
	var crashed := Bridge.build_editor_report(request, {"success": false, "error": "exit 1",
		"live_tree_changes": PackedStringArray(["created: scenes/half_written.tscn"])})
	_expect(crashed, "failed", {"changes": "applied", "validation": "not_checked", "publication": "not_published", "completion": "incomplete"})

	_check(Bridge.format_report_for_chatgpt_dragon(invalid).contains(
		"outcome: changes=applied validation=failed publication=not_published completion=incomplete"),
		"relay text carries the outcome line")

	print("EDITOR_REPORT_OUTCOME_TESTS failures=%d" % _failures)
	quit(1 if _failures else 0)


func _expect(report: Dictionary, status: String, outcome: Dictionary) -> void:
	_check(report.get("status") == status, "status=%s (got %s)" % [status, report.get("status")])
	_check(report.get("outcome") == outcome, "outcome=%s (got %s)" % [outcome, report.get("outcome")])


func _check(condition: bool, label: String) -> void:
	if not condition:
		_failures += 1
		print("FAIL: " + label)
