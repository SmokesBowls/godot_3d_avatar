extends SceneTree

class LocalEventBridge:
	extends "res://scripts/EngAInBridge3D.gd"
	func _relocate_handled_tool_event(path: String) -> void:
		DirAccess.rename_absolute(path, path + ".handled")

func _init() -> void:
	var bridge := LocalEventBridge.new()
	var paths: PackedStringArray = OS.get_environment("DRAGON_AUDIT_TEST_EVENTS").split(";")
	for path in paths:
		bridge._consume_tool_event(path)
	if bridge._busy or bridge._active_request_id != "":
		print("FAIL: display-only audit changed lifecycle")
		bridge.free()
		quit(1)
		return
	bridge.free()
	print("PASS: display-only report reactions audited without session effects")
	quit(0)
