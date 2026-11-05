extends SceneTree

const Dock := preload("res://addons/hermes_editor/hermes_dock.gd")
const Mailbox := "/mnt/data-drive/engain-runtime-mailboxes/dragon3d"

func _init() -> void:
	if OS.get_environment("DRAGON_AUDIT_SANDBOX") != "1":
		print("FAIL: this proof requires the isolated mailbox mount")
		quit(1)
		return
	var dock := Dock.new()
	# Build UI only: no plugin activation, scratch setup, session or tool call.
	dock._build_ui()
	var request := {"message_id": "dragonreq_audit_dock", "parent_message_id": "client_dock", "body": "Fixture request"}
	var outbox := Mailbox.path_join("coordination/outbox")
	DirAccess.make_dir_recursive_absolute(outbox)
	var request_path := outbox.path_join("dragonreq_audit_dock.json")
	var writer := FileAccess.open(request_path, FileAccess.WRITE)
	writer.store_string(JSON.stringify(request))
	writer.close()
	dock._pending_dragon_request = request
	dock._pending_dragon_request_path = request_path
	dock._on_turn_finished({"success": true, "session_id": "editor-audit-fixture", "response": "Actual fixture result: intentional exit 7.", "mode": "SAFE_REVIEW", "live_tree_changes": PackedStringArray(), "safety_check_available": true})
	if dock._busy or not dock._pending_dragon_request.is_empty():
		print("FAIL: report audit changed existing completion behavior")
		dock.free()
		quit(1)
		return
	dock.free()
	print("PASS: existing dock report filing path exercised")
	quit(0)
