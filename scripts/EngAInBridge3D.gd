# scripts/EngAInBridge3D.gd
extends Node

signal log_line(kind: String, text: String)
signal dragon_speaking(active: bool)
signal submission_committed(client_request_id: String, submitted_text: String)
signal status_changed(status: String)

const PerceptionCapture := preload("res://scripts/PerceptionCapture3D.gd")
const DragonAudit := preload("res://scripts/DragonAudit.gd")

const PROJECT_ROOT := "/mnt/data-drive/Ob-Scene-EngAIn/godot_engain_3d_avatar"
const MAILBOX_ROOT := "/mnt/data-drive/engain-runtime-mailboxes/dragon3d"
const REQUEST_MAILBOX_PATH := MAILBOX_ROOT + "/request.json"
const RESPONSE_MAILBOX_PATH := MAILBOX_ROOT + "/response.json"
# Display-only channel (hermes_session_adapter.py's own
# _publish_tool_event()) — deliberately separate from
# REQUEST_MAILBOX_PATH/RESPONSE_MAILBOX_PATH's strict, correlation-gated
# contract. Carries no authority: nothing here ever sets _busy, claims a
# dispatch lock, or feeds _validate_correlated_response(). It only ever
# adds a line to the transcript via the same log_line signal a normal
# "user"/"dragon"/"sys" line already uses.
const TOOL_EVENTS_DIR := MAILBOX_ROOT + "/tool_events"
const TOOL_EVENTS_HANDLED_DIR := MAILBOX_ROOT + "/tool_events_handled"
const ADAPTER_PATH := "/mnt/data-drive/Ob-Scene-EngAIn/godot_engain_3d_avatar/hermes_session_adapter.py"
const PYTHON_EXECUTABLE := "/usr/bin/python3"
# Hermes identity (identity extraction step 1, 2026-10-06): read from the
# SAME dragon_identity.json that hermes_session_adapter.py reads, instead of
# being pinned here as literals. One file, one approved identity, no
# defaults: a missing or invalid file leaves _identity empty, and the bridge
# then refuses every submission and rejects every response (fail-closed).
const IDENTITY_PATH := "res://dragon_identity.json"
const IDENTITY_SCHEMA := "engain.dragon_identity.v1"
# Identity v1 is a flat object of strings. Godot JSON.parse is permissive;
# require strict JSON string/object syntax first (no trailing comma, raw
# control character, invalid escape, BOM or trailing non-whitespace data).
const IDENTITY_JSON_SYNTAX := "\\A[ \\t\\r\\n]*\\{[ \\t\\r\\n]*(?:\"(?:[^\"\\\\\\x00-\\x1f]|\\\\(?:[\"\\\\/bfnrt]|u[0-9a-fA-F]{4}))*\"[ \\t\\r\\n]*:[ \\t\\r\\n]*\"(?:[^\"\\\\\\x00-\\x1f]|\\\\(?:[\"\\\\/bfnrt]|u[0-9a-fA-F]{4}))*\"(?:[ \\t\\r\\n]*,[ \\t\\r\\n]*\"(?:[^\"\\\\\\x00-\\x1f]|\\\\(?:[\"\\\\/bfnrt]|u[0-9a-fA-F]{4}))*\"[ \\t\\r\\n]*:[ \\t\\r\\n]*\"(?:[^\"\\\\\\x00-\\x1f]|\\\\(?:[\"\\\\/bfnrt]|u[0-9a-fA-F]{4}))*\")*)?[ \\t\\r\\n]*\\}[ \\t\\r\\n]*\\z"
const IDENTITY_KEYS := [
	"schema", "profile_id", "hermes_profile", "companion_ref", "provider", "model",
	"persisted_session_id", "hermes_executable", "hermes_executable_sha256",
]
const IDENTITY_ID_FIELDS := [
	"profile_id", "hermes_profile", "companion_ref", "provider", "model", "persisted_session_id",
]
# Active provider session (step 2, 2026-10-07): which Hermes session the
# Dragon is on is operational state, written only by the launcher's
# fresh-session rotation (dragon_session_binding.py). No binding file means
# the identity's genesis session; an invalid binding disables the bridge.
const SESSION_BINDING_PATH := "res://.godot/dragon_session_binding.json"
const SESSION_BINDING_SCHEMA := "engain.dragon_session_binding.v1"
const SESSION_BINDING_KEYS := [
	"schema", "profile_id", "provider_session_id", "previous_provider_session_id", "bound_at",
]
# 2026-09-13 correction: this used to be an independent hardcoded 180.0
# — the game's own outermost watchdog on a player turn, numerically
# EQUAL to hermes_session_adapter.py's own local-path Hermes timeout
# (MAX_HERMES_TIMEOUT_SECONDS = 180.0) and, after that day's earlier fix
# widened the continuity-dispatch path's inner budgets to 240s/255s,
# suddenly SHORTER than a real, legitimate in-flight continuity turn —
# live-caught as "Mailbox timeout after 180.0 seconds." immediately
# followed by "stale response claimed and discarded; no active
# lifecycle." once the real response.json finally arrived after this
# watchdog had already cleared the lifecycle. Same "outer must exceed
# inner" rule as that fix, one layer further out — see
# _compute_wait_timeout_sec()'s own doc. Not a const any more:
# OS.get_environment() isn't a compile-time-foldable expression, so this
# is resolved once in _ready(), before any player submission can occur.
# 2026-09-18 correction: the two "Mailbox timeout after 180.0 seconds."
# strings below were themselves still hardcoded literals, disconnected
# from this var's real (dynamically computed) value — fixed to print
# WAIT_TIMEOUT_SEC itself. Same day, hermes_session_adapter.py's local-
# path MAX_HERMES_TIMEOUT_SECONDS default was changed to derive from
# ENGAIN_CONTINUITY_PROVIDER_TIMEOUT_S (240.0) instead of its own
# independent, smaller 180.0 default, for the identical reason this
# fix's own history describes.
var WAIT_TIMEOUT_SEC: float = 180.0
const CALL_LIFETIME_SEC := 185.0
const POLL_INTERVAL_SEC := 0.1
const MAILBOX_BUSY := "MAILBOX_BUSY"
const MAILBOX_STALE := "MAILBOX_STALE"
const LISTENER_ABSENT := "LISTENER_ABSENT"
# hermes_session_adapter.py's --publish-request handler prints this marker,
# followed by a JSON diagnostic, on ListenerAbsentError specifically. This
# HUD only ever reads that marker and renders whatever fields it contains —
# it never decides on its own how the worker should be started; the
# adapter (which lives beside launch_dragon3d.sh and actually owns that
# relationship) is the one computing the recovery/launcher fields.
const LISTENER_ABSENT_DIAGNOSTIC_MARKER := "ENGAIN_LISTENER_ABSENT_DIAGNOSTIC="
const REQUEST_SCHEMA: Array[String] = [
	"call_id",
	"expires_at",
	"player_input",
	"game_state",
	"additional_context",
	"timestamp",
	"request_id",
]
const CONTEXT_SCHEMA: Array[String] = [
	"client_request_id",
	"companion_ref",
	"perception",
]
const ROUTE_CURRENT_PERCEPTION := "current_perception"
const STATUS_IDLE := "IDLE"
const STATUS_LOOKING_INTERNAL := "LOOKING_INTERNAL"
const STATUS_THINKING := "THINKING"
const RESPONSE_SCHEMA: Array[String] = [
	"call_id",
	"request_id",
	"client_request_id",
	"narrative_response",
	"action_type",
	"state_changes",
	"director_analysis",
	"reasoning",
	"entropy_impact",
	"timestamp",
	"provider_session_ref",
	"perception_result",
]
const PROVIDER_SESSION_SCHEMA: Array[String] = [
	"companion_ref",
	"provider",
	"model",
	"session_id",
]
const PERCEPTION_RESULT_SCHEMA: Array[String] = [
	"schema",
	"requested_state",
	"effective_state",
	"capture_id",
	"capture_event",
	"capture_phase",
	"captured_at",
	"metadata_sha256",
	"image_sha256",
	"structured_snapshot_supplied",
	"viewport_image_attached",
	"failure_code",
]
const CAPTURE_RESULT_SCHEMA: Array[String] = [
	"status",
	"client_request_id",
	"capture_id",
	"captured_at",
	"failure_code",
	"perception",
]
const PERCEPTION_SCHEMA: Array[String] = [
	"schema",
	"perception_state",
	"capture_id",
	"capture_event",
	"capture_phase",
	"captured_at",
	"project_id",
	"scene_path",
	"snapshot",
	"viewport",
	"unavailable_reason",
]
const VIEWPORT_SCHEMA: Array[String] = [
	"availability",
	"image_path",
	"image_sha256",
	"media_type",
	"width",
	"height",
	"reason",
]
const SNAPSHOT_SCHEMA: Array[String] = [
	"metadata_path",
	"metadata_sha256",
	"metadata",
]
const SNAPSHOT_METADATA_SCHEMA: Array[String] = [
	"schema",
	"capture_id",
	"client_request_id",
	"capture_event",
	"capture_phase",
	"captured_at",
	"project_id",
	"scene_path",
	"runtime",
	"viewport",
]
const RUNTIME_SCHEMA: Array[String] = [
	"fps",
	"current_location",
	"inventory",
	"player_position",
]

var user_name: String = "You"
var dragon_name: String = "Dragon"
var lore_name: String = "Mr. Lore"
var provider_execution_count: int = 0
var lifecycle_status: String = STATUS_IDLE

var _busy: bool = false
var _capture_pending: bool = false
var _dragon_speaking_active: bool = false
var _lifecycle_generation: int = 0
var _active_request_id: String = ""
var _active_call_id: String = ""
var _active_client_request_id: String = ""
var _active_capture_id: String = ""
var _active_started_msec: int = 0
var _poll_accumulator_sec: float = 0.0
var _submission_counter: int = 0
var _crypto := Crypto.new()
var _capture_producer: Node = null
var _identity: Dictionary = {}
var _identity_error: String = ""
var _active_session_id: String = ""


func _init() -> void:
	var loaded := load_identity(IDENTITY_PATH)
	_identity = loaded["identity"]
	_identity_error = loaded["error"]
	if not _identity.is_empty():
		var active := load_active_session(_identity, SESSION_BINDING_PATH)
		if active["error"] != "":
			# Fail closed through the same guards as a bad identity.
			_identity = {}
			_identity_error = active["error"]
		else:
			_active_session_id = active["session_id"]


## Loads and validates dragon_identity.json with the same rules as the
## Python loader (dragon_identity.py). Returns {"identity": Dictionary,
## "error": String}; identity is empty whenever error is non-empty.
## Resolves the active provider session with the same rules as
## dragon_session_binding.py: no binding file means the genesis session from
## the identity; a binding must be a strict JSON object of strings for this
## profile. Returns {"session_id": String, "error": String}.
static func load_active_session(identity: Dictionary, path: String) -> Dictionary:
	if identity.is_empty():
		return {"session_id": "", "error": "dragon identity unavailable"}
	if not FileAccess.file_exists(path):
		return {"session_id": String(identity["persisted_session_id"]), "error": ""}
	var file := FileAccess.open(path, FileAccess.READ)
	if file == null:
		return {"session_id": "", "error": "dragon session binding unreadable: %s" % path}
	var text := file.get_as_text()
	file.close()
	var syntax := RegEx.new()
	if syntax.compile(IDENTITY_JSON_SYNTAX) != OK or syntax.search(text) == null:
		return {"session_id": "", "error": "dragon session binding unreadable: expected strict JSON object of strings"}
	var parser := JSON.new()
	if parser.parse(text) != OK:
		return {"session_id": "", "error": "dragon session binding unreadable: %s" % parser.get_error_message()}
	var data: Variant = parser.data
	if typeof(data) != TYPE_DICTIONARY:
		return {"session_id": "", "error": "dragon session binding must be a JSON object"}
	var keys: Array = data.keys()
	keys.sort()
	var expected: Array = SESSION_BINDING_KEYS.duplicate()
	expected.sort()
	if keys != expected:
		return {"session_id": "", "error": "dragon session binding keys mismatch"}
	if data["schema"] != SESSION_BINDING_SCHEMA:
		return {"session_id": "", "error": "dragon session binding schema must be %s" % SESSION_BINDING_SCHEMA}
	if data["profile_id"] != identity["profile_id"]:
		return {"session_id": "", "error": "dragon session binding belongs to another profile"}
	var safe := RegEx.new()
	safe.compile("^[A-Za-z0-9_.:-]{1,128}\\z")
	var session: Variant = data["provider_session_id"]
	if typeof(session) != TYPE_STRING or safe.search(session) == null:
		return {"session_id": "", "error": "dragon session binding provider_session_id is not a safe identifier"}
	var previous: Variant = data["previous_provider_session_id"]
	if typeof(previous) != TYPE_STRING or (previous != "" and safe.search(previous) == null):
		return {"session_id": "", "error": "dragon session binding previous_provider_session_id is invalid"}
	if previous == session:
		return {"session_id": "", "error": "dragon session binding previous and active sessions are identical"}
	var stamp := RegEx.new()
	stamp.compile("^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\\z")
	if typeof(data["bound_at"]) != TYPE_STRING or stamp.search(data["bound_at"]) == null:
		return {"session_id": "", "error": "dragon session binding bound_at is invalid"}
	return {"session_id": String(session), "error": ""}


static func load_identity(path: String) -> Dictionary:
	if not FileAccess.file_exists(path):
		return {"identity": {}, "error": "dragon identity file missing: %s" % path}
	var file := FileAccess.open(path, FileAccess.READ)
	if file == null:
		return {"identity": {}, "error": "dragon identity file unreadable: %s" % path}
	var text := file.get_as_text()
	file.close()
	var syntax := RegEx.new()
	if syntax.compile(IDENTITY_JSON_SYNTAX) != OK or syntax.search(text) == null:
		return {"identity": {}, "error": "dragon identity unreadable: expected strict JSON object of strings"}
	var parser := JSON.new()
	if parser.parse(text) != OK:
		return {"identity": {}, "error": "dragon identity unreadable: %s" % parser.get_error_message()}
	var data: Variant = parser.data
	if typeof(data) != TYPE_DICTIONARY:
		return {"identity": {}, "error": "dragon identity must be a JSON object"}
	var keys: Array = data.keys()
	keys.sort()
	var expected: Array = IDENTITY_KEYS.duplicate()
	expected.sort()
	if keys != expected:
		return {"identity": {}, "error": "dragon identity keys mismatch"}
	if data["schema"] != IDENTITY_SCHEMA:
		return {"identity": {}, "error": "dragon identity schema must be %s" % IDENTITY_SCHEMA}
	var safe := RegEx.new()
	safe.compile("^[A-Za-z0-9_.:-]{1,128}\\z")
	for key in IDENTITY_ID_FIELDS:
		var value: Variant = data[key]
		if typeof(value) != TYPE_STRING or safe.search(value) == null:
			return {"identity": {}, "error": "dragon identity %s is not a safe identifier" % key}
	var executable: Variant = data["hermes_executable"]
	if typeof(executable) != TYPE_STRING or not String(executable).begins_with("/"):
		return {"identity": {}, "error": "dragon identity hermes_executable must be an absolute path"}
	var sha := RegEx.new()
	sha.compile("^[0-9a-f]{64}\\z")
	var digest: Variant = data["hermes_executable_sha256"]
	if typeof(digest) != TYPE_STRING or sha.search(digest) == null:
		return {"identity": {}, "error": "dragon identity hermes_executable_sha256 must be 64 lowercase hex chars"}
	return {"identity": data, "error": ""}


func _ready() -> void:
	WAIT_TIMEOUT_SEC = _compute_wait_timeout_sec()
	if _identity.is_empty():
		set_process(false)
		_emit_err("Mailbox bridge disabled: %s" % _identity_error)
		return
	_capture_producer = PerceptionCapture.new()
	add_child(_capture_producer)
	_emit_sys("Mailbox bridge ready. session_id=%s" % _active_session_id)


## Derives the outermost mailbox/lifecycle watchdog from the SAME
## authoritative timeouts the underlying dispatch chain already uses,
## rather than an independent literal. This process is normally launched
## as a sibling of the Python worker from the same shell
## (launch_dragon3d.sh), so the same env vars it reads are visible here
## too (OS.get_environment() is already used elsewhere in this codebase
## — see addons/hermes_editor/hermes_bridge.gd's own HOME lookup).
##
## Must be at least as large as whichever underlying budget a real
## player turn might actually be waiting on, plus margin — the local
## (non-continuity) path bottoms out at hermes_session_adapter.py's own
## MAX_HERMES_TIMEOUT_SECONDS (env ENGAIN_HERMES_TIMEOUT, default 180.0);
## the continuity-dispatch path bottoms out at engain_continuity_client
## .py's own client timeout (env ENGAIN_CONTINUITY_PROVIDER_TIMEOUT_S +
## ENGAIN_CONTINUITY_TIMEOUT_MARGIN_S, default 240.0+15.0=255.0). Takes
## whichever is larger — correct regardless of which mode is actually
## configured, without this script needing to know which one — then adds
## the SAME 15.0 margin already established for this exact chain rather
## than inventing a new number.
static func _compute_wait_timeout_sec() -> float:
	var local_timeout := 180.0
	if OS.has_environment("ENGAIN_HERMES_TIMEOUT"):
		local_timeout = float(OS.get_environment("ENGAIN_HERMES_TIMEOUT"))
	var provider_timeout := 240.0
	if OS.has_environment("ENGAIN_CONTINUITY_PROVIDER_TIMEOUT_S"):
		provider_timeout = float(OS.get_environment("ENGAIN_CONTINUITY_PROVIDER_TIMEOUT_S"))
	var timeout_margin := 15.0
	if OS.has_environment("ENGAIN_CONTINUITY_TIMEOUT_MARGIN_S"):
		timeout_margin = float(OS.get_environment("ENGAIN_CONTINUITY_TIMEOUT_MARGIN_S"))
	var continuity_client_timeout := provider_timeout + timeout_margin
	return max(local_timeout, continuity_client_timeout) + timeout_margin


func _exit_tree() -> void:
	_end_active_lifecycle()


func _process(delta: float) -> void:
	_poll_accumulator_sec += delta
	if _capture_pending:
		var capture_elapsed_sec := float(Time.get_ticks_msec() - _active_started_msec) / 1000.0
		if _busy and capture_elapsed_sec >= WAIT_TIMEOUT_SEC:
			_end_active_lifecycle()
			_emit_err("Mailbox timeout after %.1f seconds." % WAIT_TIMEOUT_SEC)
		return
	if _busy:
		var elapsed_sec := float(Time.get_ticks_msec() - _active_started_msec) / 1000.0
		if elapsed_sec >= WAIT_TIMEOUT_SEC:
			_end_active_lifecycle()
			_emit_err("Mailbox timeout after %.1f seconds." % WAIT_TIMEOUT_SEC)
	if _poll_accumulator_sec < POLL_INTERVAL_SEC:
		return
	_poll_accumulator_sec = fmod(_poll_accumulator_sec, POLL_INTERVAL_SEC)
	_poll_response_mailbox()
	_poll_tool_events()


func submit(text: String) -> void:
	var msg := text.strip_edges()
	if msg == "":
		return
	if _identity.is_empty():
		if not _capture_pending:
			_emit_err("Dragon identity unavailable; refusing to submit: %s" % _identity_error)
		return
	if _capture_pending:
		return
	if _busy:
		_reject_busy("one request is already active.")
		return
	if FileAccess.file_exists(RESPONSE_MAILBOX_PATH):
		_reject_busy("engain_response.json is unread.")
		return

	_submission_counter += 1
	var client_request_id := "dragon3d_%s_%d" % [_random_hex_16(), _submission_counter]
	if not _matches_pattern(client_request_id, "^dragon3d_[0-9a-f]{32}_[1-9][0-9]*$"):
		_emit_err("Client request identity allocation failed.")
		return
	_lifecycle_generation += 1
	var lifecycle_generation := _lifecycle_generation
	_busy = true
	_active_client_request_id = client_request_id
	_active_started_msec = Time.get_ticks_msec()
	_capture_pending = true
	_set_lifecycle_status("LOOKING_INTERNAL")
	var capture_result: Variant = await _capture_producer.capture_for_submission(client_request_id)
	if lifecycle_generation != _lifecycle_generation:
		return
	if not _busy or _active_client_request_id != client_request_id:
		return
	if typeof(capture_result) != TYPE_DICTIONARY:
		_end_active_lifecycle()
		_emit_err("Live capture returned a non-object result.")
		return
	var capture_status: Variant = capture_result.get("status")
	if capture_status not in ["full", "unavailable"]:
		_end_active_lifecycle()
		_emit_err("Live capture returned an invalid status.")
		return
	if not _validate_live_capture_result(capture_result as Dictionary, client_request_id):
		_end_active_lifecycle()
		_emit_err("Live capture failed its frozen result contract.")
		return
	if capture_status != "full":
		_end_active_lifecycle()
		_emit_err("Live viewport capture is unavailable; Runtime Dragon was not invoked.")
		return
	var capture_id: String = capture_result["capture_id"]
	var perception: Dictionary = capture_result["perception"]
	var request_id := "req_" + _random_hex_16()
	if not _matches_pattern(request_id, "^req_[0-9a-f]{32}$"):
		_end_active_lifecycle()
		_emit_err("Mailbox request identity allocation failed.")
		return
	var timestamp := Time.get_unix_time_from_system()
	var capture_age := timestamp - float(perception["captured_at"])
	if capture_age < 0.0 or capture_age > 5.0:
		_end_active_lifecycle()
		_emit_err("Live capture became stale before mailbox publication.")
		return
	var payload := _build_mailbox_request(msg, request_id, client_request_id, perception, timestamp)
	if not _has_exact_keys(payload, REQUEST_SCHEMA):
		_end_active_lifecycle()
		_emit_err("Generated request failed frozen request schema.")
		return
	var context: Variant = payload.get("additional_context")
	if typeof(context) != TYPE_DICTIONARY or not _has_exact_keys(context, CONTEXT_SCHEMA):
		_end_active_lifecycle()
		_emit_err("Generated request context failed frozen schema.")
		return

	var temporary_path := PROJECT_ROOT + "/.engain_request.%s.tmp" % request_id
	if FileAccess.file_exists(temporary_path):
		_end_active_lifecycle()
		_emit_err(MAILBOX_BUSY + ": exact request temporary already exists.")
		return
	var temporary := FileAccess.open(temporary_path, FileAccess.WRITE)
	if temporary == null:
		_end_active_lifecycle()
		_emit_err("Request temporary creation failed: %s" % error_string(FileAccess.get_open_error()))
		return
	temporary.store_string(JSON.stringify(payload))
	temporary.flush()
	temporary = null

	var publication := _execute_adapter(PackedStringArray(["--publish-request", temporary_path]))
	if publication["code"] != 0 or not publication["output"].contains("ENGAIN_REQUEST_PUBLISHED=1"):
		_end_active_lifecycle()
		_emit_err(_render_publication_failure(publication["output"]))
		return

	_active_request_id = request_id
	_active_call_id = request_id
	_active_client_request_id = client_request_id
	_active_capture_id = capture_id
	_capture_pending = false
	_emit_user(msg)
	emit_signal("submission_committed", client_request_id, msg)
	_set_lifecycle_status("THINKING")
	_dragon_speaking_active = true
	emit_signal("dragon_speaking", true)


func _build_mailbox_request(
	msg: String,
	request_id: String,
	client_request_id: String,
	perception: Dictionary,
	timestamp: float
) -> Dictionary:
	if _identity.is_empty():
		return {}
	return {
		"call_id": request_id,
		"expires_at": timestamp + CALL_LIFETIME_SEC,
		"player_input": msg,
		"game_state": {},
		"additional_context": {
			"client_request_id": client_request_id,
			"companion_ref": _identity["companion_ref"],
			"perception": perception,
		},
		"timestamp": timestamp,
		"request_id": request_id,
	}


func _classify_route(_text: String) -> String:
	return ROUTE_CURRENT_PERCEPTION


func _validate_live_capture_result(value: Dictionary, client_request_id: String) -> bool:
	if not _has_exact_keys(value, CAPTURE_RESULT_SCHEMA):
		return false
	if value.get("client_request_id") != client_request_id:
		return false
	var capture_id: Variant = value.get("capture_id")
	if typeof(capture_id) != TYPE_STRING or not _matches_pattern(
		capture_id,
		"^cap_[0-9a-f]{32}_[1-9][0-9]*$"
	):
		return false
	var captured_at: Variant = value.get("captured_at")
	if typeof(captured_at) != TYPE_FLOAT and typeof(captured_at) != TYPE_INT:
		return false
	if not is_finite(float(captured_at)) or float(captured_at) <= 0.0:
		return false
	var perception_value: Variant = value.get("perception")
	if typeof(perception_value) != TYPE_DICTIONARY:
		return false
	var perception: Dictionary = perception_value
	if not _has_exact_keys(perception, PERCEPTION_SCHEMA):
		return false
	var perception_captured_at: Variant = perception.get("captured_at")
	if typeof(perception_captured_at) != TYPE_FLOAT and typeof(perception_captured_at) != TYPE_INT:
		return false
	if (
		perception.get("schema") != "engain.runtime_perception.v1"
		or perception.get("capture_id") != capture_id
		or perception.get("capture_event") != "message_received"
		or perception.get("capture_phase") != "pre_dispatch_player_view.v1"
		or float(perception_captured_at) != float(captured_at)
		or perception.get("project_id") != "godot_3d_avatar"
		or perception.get("scene_path") != "res://scenes/Main.tscn"
	):
		return false
	var viewport_value: Variant = perception.get("viewport")
	if typeof(viewport_value) != TYPE_DICTIONARY:
		return false
	var viewport: Dictionary = viewport_value
	if not _has_exact_keys(viewport, VIEWPORT_SCHEMA):
		return false
	var status: String = value["status"]
	if status == "full":
		return (
			value.get("failure_code") == null
			and perception.get("perception_state") == "full"
			and perception.get("unavailable_reason") == null
			and _validate_full_perception(
				perception,
				viewport,
				capture_id,
				client_request_id,
				float(captured_at)
			)
		)
	var failure_code: Variant = value.get("failure_code")
	return (
		typeof(failure_code) == TYPE_STRING
		and not failure_code.is_empty()
		and perception.get("perception_state") == "unavailable"
		and perception.get("snapshot") == null
		and perception.get("unavailable_reason") == "capture_failed"
		and viewport.get("availability") == "unavailable"
		and viewport.get("image_path") == null
		and viewport.get("image_sha256") == null
		and viewport.get("media_type") == null
		and viewport.get("width") == null
		and viewport.get("height") == null
		and viewport.get("reason") == "capture_failed"
	)


func _validate_full_perception(
	perception: Dictionary,
	viewport: Dictionary,
	capture_id: String,
	client_request_id: String,
	captured_at: float
) -> bool:
	if (
		viewport.get("availability") != "available"
		or viewport.get("image_path") != "snapshots/perception_%s.png" % capture_id
		or not _matches_pattern(str(viewport.get("image_sha256", "")), "^[0-9a-f]{64}$")
		or viewport.get("media_type") != "image/png"
		or typeof(viewport.get("width")) != TYPE_INT
		or typeof(viewport.get("height")) != TYPE_INT
		or int(viewport.get("width")) < 1
		or int(viewport.get("width")) > 8192
		or int(viewport.get("height")) < 1
		or int(viewport.get("height")) > 8192
		or viewport.get("reason") != null
	):
		return false
	var snapshot_value: Variant = perception.get("snapshot")
	if typeof(snapshot_value) != TYPE_DICTIONARY:
		return false
	var snapshot: Dictionary = snapshot_value
	if not _has_exact_keys(snapshot, SNAPSHOT_SCHEMA):
		return false
	if (
		snapshot.get("metadata_path") != "snapshots/perception_%s.json" % capture_id
		or not _matches_pattern(str(snapshot.get("metadata_sha256", "")), "^[0-9a-f]{64}$")
	):
		return false
	var metadata_value: Variant = snapshot.get("metadata")
	if typeof(metadata_value) != TYPE_DICTIONARY:
		return false
	var metadata: Dictionary = metadata_value
	if not _has_exact_keys(metadata, SNAPSHOT_METADATA_SCHEMA):
		return false
	var metadata_captured_at: Variant = metadata.get("captured_at")
	if typeof(metadata_captured_at) != TYPE_FLOAT and typeof(metadata_captured_at) != TYPE_INT:
		return false
	if (
		metadata.get("schema") != "engain.runtime_snapshot.v1"
		or metadata.get("capture_id") != capture_id
		or metadata.get("client_request_id") != client_request_id
		or metadata.get("capture_event") != "message_received"
		or metadata.get("capture_phase") != "pre_dispatch_player_view.v1"
		or float(metadata_captured_at) != captured_at
		or metadata.get("project_id") != "godot_3d_avatar"
		or metadata.get("scene_path") != "res://scenes/Main.tscn"
		or metadata.get("viewport") != viewport
	):
		return false
	var runtime_value: Variant = metadata.get("runtime")
	if typeof(runtime_value) != TYPE_DICTIONARY:
		return false
	var runtime: Dictionary = runtime_value
	if not _has_exact_keys(runtime, RUNTIME_SCHEMA):
		return false
	var fps: Variant = runtime.get("fps")
	var player_position_value: Variant = runtime.get("player_position")
	return (
		(typeof(fps) == TYPE_FLOAT or typeof(fps) == TYPE_INT)
		and is_finite(float(fps))
		and float(fps) >= 0.0
		and float(fps) <= 1000.0
		and typeof(runtime.get("current_location")) == TYPE_STRING
		and typeof(runtime.get("inventory")) == TYPE_ARRAY
		and (typeof(player_position_value) == TYPE_STRING or player_position_value == null)
	)


func _poll_response_mailbox() -> void:
	if not FileAccess.file_exists(RESPONSE_MAILBOX_PATH):
		return
	var claim := _execute_adapter(PackedStringArray(["--claim-response", RESPONSE_MAILBOX_PATH]))
	if claim["code"] != 0:
		_emit_err("Response claim failed: " + claim["output"])
		return
	var parsed: Variant = _decode_claimed_response(claim["output"])
	if parsed == null:
		_emit_err("Claimed response is malformed; active lifecycle continues.")
		return
	_accept_correlated_response(parsed)


func _accept_correlated_response(parsed: Dictionary) -> bool:
	if not _busy or _active_request_id == "":
		_emit_err("stale response claimed and discarded; no active lifecycle.")
		return false
	if not _validate_correlated_response(parsed):
		_emit_err("Response rejected as malformed, mismatched, or stale; waiting continues.")
		return false

	var narrative: String = parsed["narrative_response"].strip_edges()
	var context := _audit_context()
	context["worker_session_id"] = parsed["provider_session_ref"]["session_id"]
	if OS.get_environment("ENGAIN_CONTINUITY_DISPATCH") != "1" or OS.get_environment("ENGAIN_CONTINUITY_PROVIDER_SESSION_ID").is_empty():
		context["session_id"] = parsed["provider_session_ref"]["session_id"]
	context["diagnostic"] = parsed["perception_result"].get("failure_code") != null
	DragonAudit.record("response_accepted", context, {}, parsed["narrative_response"])
	_end_active_lifecycle()
	_emit_dragon(narrative)
	return true


func _decode_claimed_response(output: String) -> Variant:
	var marker := "ENGAIN_RESPONSE_JSON_BASE64="
	var encoded := ""
	for line in output.split("\n", false):
		if line.begins_with(marker):
			encoded = line.substr(marker.length()).strip_edges()
			break
	if encoded == "":
		return null
	var raw := Marshalls.base64_to_raw(encoded)
	if raw.is_empty():
		return null
	var parser := JSON.new()
	var parse_result := parser.parse(raw.get_string_from_utf8())
	if parse_result != OK:
		_emit_err("Claimed response JSON error: %s" % parser.get_error_message())
		return null
	var parsed: Variant = parser.data
	if typeof(parsed) != TYPE_DICTIONARY:
		return null
	return parsed


func _validate_correlated_response(value: Dictionary) -> bool:
	var response_schema := RESPONSE_SCHEMA.duplicate()
	if _active_call_id == "":
		response_schema.erase("call_id")
	if not _has_exact_keys(value, response_schema):
		return false
	if _active_call_id != "" and value.get("call_id") != _active_call_id:
		return false
	var request_id: Variant = value.get("request_id")
	if request_id != _active_request_id:
		return false
	var client_request_id: Variant = value.get("client_request_id")
	if client_request_id != _active_client_request_id:
		return false
	if typeof(value.get("narrative_response")) != TYPE_STRING:
		return false
	if value["narrative_response"].strip_edges() == "":
		return false
	if typeof(value.get("director_analysis")) != TYPE_STRING:
		return false
	if typeof(value.get("reasoning")) != TYPE_STRING:
		return false
	if value.get("action_type") != "OBSERVATION":
		return false
	if typeof(value.get("state_changes")) != TYPE_DICTIONARY or value["state_changes"].size() != 0:
		return false
	var entropy: Variant = value.get("entropy_impact")
	if typeof(entropy) != TYPE_FLOAT and typeof(entropy) != TYPE_INT:
		return false
	if not is_finite(float(entropy)) or float(entropy) != 0.0:
		return false
	var response_timestamp: Variant = value.get("timestamp")
	if typeof(response_timestamp) != TYPE_FLOAT and typeof(response_timestamp) != TYPE_INT:
		return false
	if not is_finite(float(response_timestamp)):
		return false
	if not _validate_provider_session(value.get("provider_session_ref")):
		return false
	return _validate_perception_result(value.get("perception_result"))


func _validate_provider_session(value: Variant) -> bool:
	if typeof(value) != TYPE_DICTIONARY or not _has_exact_keys(value, PROVIDER_SESSION_SCHEMA):
		return false
	if _identity.is_empty():
		return false
	return (
		value.get("companion_ref") == _identity["companion_ref"]
		and value.get("provider") == _identity["provider"]
		and value.get("model") == _identity["model"]
		and value.get("session_id") == _active_session_id
	)


func _validate_perception_result(value: Variant) -> bool:
	if typeof(value) != TYPE_DICTIONARY or not _has_exact_keys(value, PERCEPTION_RESULT_SCHEMA):
		return false
	if value.get("schema") != "engain.runtime_perception_result.v1":
		return false
	if value.get("requested_state") not in ["full", "structured_only", "unavailable", "not_requested"]:
		return false
	if value.get("effective_state") not in ["full", "structured_only", "unavailable", "rejected", "not_requested"]:
		return false
	if typeof(value.get("structured_snapshot_supplied")) != TYPE_BOOL:
		return false
	if typeof(value.get("viewport_image_attached")) != TYPE_BOOL:
		return false
	var originating_text_only := _active_capture_id == ""
	if value.get("requested_state") == "not_requested" or value.get("effective_state") == "not_requested":
		return (
			originating_text_only
			and value.get("requested_state") == "not_requested"
			and value.get("effective_state") == "not_requested"
			and value.get("capture_id") == null
			and value.get("capture_event") == null
			and value.get("capture_phase") == null
			and value.get("captured_at") == null
			and value.get("metadata_sha256") == null
			and value.get("image_sha256") == null
			and value.get("structured_snapshot_supplied") == false
			and value.get("viewport_image_attached") == false
			and value.get("failure_code") == null
		)
	if originating_text_only:
		return false
	if value.get("effective_state") == "rejected":
		return true
	return (
		value.get("capture_id") == _active_capture_id
		and value.get("capture_event") == "message_received"
		and value.get("capture_phase") == "pre_dispatch_player_view.v1"
	)


func _has_exact_keys(value: Dictionary, schema: Array[String]) -> bool:
	var keys := value.keys()
	if keys.size() != schema.size():
		return false
	for key in keys:
		if key not in schema:
			return false
	return true


func _matches_pattern(value: String, pattern: String) -> bool:
	var expression := RegEx.new()
	if expression.compile(pattern) != OK:
		return false
	return expression.search(value) != null


func _execute_adapter(arguments: PackedStringArray) -> Dictionary:
	var output: Array = []
	var args := PackedStringArray([ADAPTER_PATH])
	args.append_array(arguments)
	var code := OS.execute(PYTHON_EXECUTABLE, args, output, true)
	var combined := ""
	for item in output:
		combined += str(item)
	return {"code": code, "output": combined.strip_edges()}


func _render_publication_failure(output: String) -> String:
	# The adapter's diagnostic line, if present, always sits alongside its
	# existing plain-text "request publication rejected: ..." line in the
	# same captured output — look for it, but fall back to the raw output
	# verbatim (unchanged from before this diagnostic existed) for any
	# failure this HUD doesn't specifically know how to explain.
	for line in output.split("\n"):
		if not line.begins_with(LISTENER_ABSENT_DIAGNOSTIC_MARKER):
			continue
		var payload := line.substr(LISTENER_ABSENT_DIAGNOSTIC_MARKER.length())
		var parser := JSON.new()
		if parser.parse(payload) != OK:
			continue
		var parsed: Variant = parser.data
		if typeof(parsed) == TYPE_DICTIONARY and parsed.has("code") and parsed.has("recovery_action"):
			return (
				"[%s] no live mailbox worker for '%s'.\n" % [parsed.get("code"), parsed.get("agent_id", "?")]
				+ "Mailbox: %s\n" % parsed.get("mailbox_path", "?")
				+ "Presence lease: %s\n" % parsed.get("presence_state", "?")
				+ "To fix: %s" % parsed.get("recovery_action", "?")
			)
	return "Request publication failed: " + output


func _set_lifecycle_status(status: String) -> void:
	if status not in [STATUS_IDLE, STATUS_LOOKING_INTERNAL, STATUS_THINKING]:
		return
	if lifecycle_status == status:
		return
	lifecycle_status = status
	emit_signal("status_changed", status)


func _end_active_lifecycle() -> void:
	var was_speaking := _dragon_speaking_active
	_lifecycle_generation += 1
	_busy = false
	_capture_pending = false
	_dragon_speaking_active = false
	_active_request_id = ""
	_active_call_id = ""
	_active_client_request_id = ""
	_active_capture_id = ""
	_active_started_msec = 0
	_set_lifecycle_status("IDLE") # Clear LOOKING_INTERNAL or THINKING.
	if was_speaking:
		emit_signal("dragon_speaking", false)


func _reject_busy(detail: String) -> void:
	_emit_err(MAILBOX_BUSY + ": " + detail)


func _random_hex_16() -> String:
	var random_bytes := _crypto.generate_random_bytes(16)
	return random_bytes.hex_encode()


func _emit_user(text: String) -> void:
	emit_signal("log_line", "user", text)


func _emit_dragon(text: String) -> void:
	emit_signal("log_line", "dragon", text)


func _emit_lore(text: String) -> void:
	emit_signal("log_line", "lore", text)


func _emit_sys(text: String) -> void:
	DragonAudit.record("runtime_diagnostic", _audit_context(), {"message": text})
	emit_signal("log_line", "sys", text)


## Discovers every pending tool_events_dir file (oldest first), re-emits
## each one through the same log_line signal a "user"/"dragon"/"sys" line
## already uses, and relocates it to TOOL_EVENTS_HANDLED_DIR so it is
## never rendered twice. This is purely a transcript feed — it never
## touches _busy/_active_request_id or anything
## _validate_correlated_response() owns; see this file's own doc on
## TOOL_EVENTS_DIR for why that separation matters. A malformed entry is
## silently relocated without emitting anything, the same "don't destroy
## evidence, don't crash the poll, don't render garbage" convention this
## project already applies to a malformed coordination-request sidecar.
func _poll_tool_events() -> void:
	var dir := DirAccess.open(TOOL_EVENTS_DIR)
	if dir == null:
		return
	dir.list_dir_begin()
	var names: PackedStringArray = []
	var entry_name := dir.get_next()
	while entry_name != "":
		if not dir.current_is_dir() and entry_name.ends_with(".json"):
			names.append(entry_name)
		entry_name = dir.get_next()
	dir.list_dir_end()
	names.sort()
	for name in names:
		_consume_tool_event(TOOL_EVENTS_DIR.path_join(name))


func _consume_tool_event(path: String) -> void:
	var reader := FileAccess.open(path, FileAccess.READ)
	if reader != null:
		var text := reader.get_as_text()
		reader.close()
		var parsed: Variant = JSON.parse_string(text)
		if typeof(parsed) == TYPE_DICTIONARY:
			var kind: Variant = parsed.get("kind")
			var event_text: Variant = parsed.get("text")
			if typeof(kind) == TYPE_STRING and not kind.is_empty() and typeof(event_text) == TYPE_STRING:
				var context := _audit_context()
				context["event_id"] = path.get_file()
				if typeof(parsed.get("audit_context")) == TYPE_DICTIONARY:
					context.merge(parsed["audit_context"], true)
				if kind == "dragon":
					DragonAudit.record("response_accepted", context, {}, event_text)
				else:
					DragonAudit.record("tool_event", context, {"message": event_text, "status": kind})
				emit_signal("log_line", kind, event_text)
	_relocate_handled_tool_event(path)


func _relocate_handled_tool_event(path: String) -> void:
	if not DirAccess.dir_exists_absolute(TOOL_EVENTS_HANDLED_DIR):
		DirAccess.make_dir_recursive_absolute(TOOL_EVENTS_HANDLED_DIR)
	var dest := TOOL_EVENTS_HANDLED_DIR.path_join(path.get_file())
	if FileAccess.file_exists(dest):
		dest = TOOL_EVENTS_HANDLED_DIR.path_join(
			"%s.%d.json" % [dest.get_basename().get_file(), Time.get_unix_time_from_system()]
		)
	DirAccess.rename_absolute(path, dest)


func _emit_err(text: String) -> void:
	DragonAudit.record("runtime_error", _audit_context(), {"error": text})
	emit_signal("log_line", "err", text)


func _audit_context() -> Dictionary:
	var context := {"session_id": _active_session_id, "request_id": _active_request_id,
		"client_request_id": _active_client_request_id, "source": "godot"}
	if OS.get_environment("ENGAIN_CONTINUITY_DISPATCH") == "1":
		context["shared_session_id"] = OS.get_environment("ENGAIN_CONTINUITY_SHARED_SESSION_ID")
		if not OS.get_environment("ENGAIN_CONTINUITY_PROVIDER_SESSION_ID").is_empty():
			context["session_id"] = OS.get_environment("ENGAIN_CONTINUITY_PROVIDER_SESSION_ID")
	return context