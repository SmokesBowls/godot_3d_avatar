@tool
extends RefCounted

## Observation-only helper. JSON travels over a private pipe, never shell arguments
## or temporary raw-response files. Python owns sanitizing and durable appends.
static var _printed: Dictionary = {}

static func record(event_type: String, context: Dictionary, details: Dictionary = {}, text: String = "") -> Dictionary:
	var event := {"event_type": event_type, "context": context, "details": details, "text": text}
	var process := OS.execute_with_pipe("/usr/bin/python3", PackedStringArray([
		ProjectSettings.globalize_path("res://dragon_audit.py"), "--stdin"
	]), true)
	if process.is_empty():
		push_warning("DRAGON_AUDIT_WARNING: audit helper unavailable; conversation unchanged")
		return {}
	var pipe: FileAccess = process["stdio"]
	pipe.store_line(JSON.stringify(event))
	pipe.flush()
	# Blocking pipe IO preserves full UTF-8, including responses larger than
	# a pipe buffer. The sink bounds lock waits and never invokes a provider.
	var output := pipe.get_line()
	pipe.close()
	process["stderr"].close()
	var result: Variant = JSON.parse_string(output)
	if typeof(result) != TYPE_DICTIONARY:
		push_warning("DRAGON_AUDIT_WARNING: audit helper failed; conversation unchanged")
		return {}
	if not result.get("ok", false):
		push_warning("DRAGON_AUDIT_WARNING: audit write failed; conversation unchanged")
	if event_type == "response_accepted":
		var clean: String = result.get("clean_text", "")
		var identity := JSON.stringify(context)
		if not clean.is_empty() and not _printed.has(identity):
			if result.get("new_response", false) or not result.get("ok", false):
				print("[DRAGON_RESPONSE] " + clean)
			_printed[identity] = true
	return result
