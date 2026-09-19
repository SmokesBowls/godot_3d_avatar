extends SceneTree

## Real, executed proof (not just --check-only parsing) for
## hermes_bridge.gd's pure logic: shell_quote, extract_session_id,
## strip_session_line, build_wrapper_script, and — the highest-value
## check here — a full end-to-end run of the actual temp-file + wrapper-
## script pipeline against a real (fake-hermes-standing-in) subprocess,
## proving an adversarial message survives intact and that no command
## substitution actually executes anywhere along the way. That last
## property is not hypothetical: an earlier draft of this bridge passed
## the message straight through as an OS.execute() argument, and this
## exact kind of test caught real command injection (Godot's OS.execute
## performs its own shell-style $VAR/backtick/$() expansion on every
## argument-array element) before it ever shipped. See hermes_bridge.gd's
## own top-of-file SECURITY NOTE for the full account.
##
## What this file does NOT prove: that hermes_bridge.gd actually launches
## a real Hermes process correctly from inside a real Godot editor
## session, or that hermes_dock.gd's UI wiring works — those require a
## human opening the real editor. Run:
##   godot --headless -s addons/hermes_editor/test_hermes_bridge_logic.gd

const HermesBridgeScript := preload("res://addons/hermes_editor/hermes_bridge.gd")

var _failures: int = 0


func _init() -> void:
	_check_shell_quote()
	_check_extract_session_id()
	_check_strip_session_line()
	_check_build_wrapper_script()
	_check_end_to_end_adversarial_via_fake_hermes()
	_check_safe_mode_preamble()
	_check_temporary_direct_write_mode()
	_check_diff_live_tree_changes_display_helper()
	_check_fingerprint_safety_regressions()
	_check_end_to_end_fingerprint_audit_against_a_real_repo()
	_check_coordination_lane()
	_check_task_disposition_correction()
	_check_result_text_preservation()

	if _failures == 0:
		print("ALL CHECKS PASSED")
		quit(0)
	else:
		print("%d CHECK(S) FAILED" % _failures)
		quit(1)


func _assert(condition: bool, label: String) -> void:
	if condition:
		print("  OK  " + label)
	else:
		print("  FAIL  " + label)
		_failures += 1


func _check_shell_quote() -> void:
	print("== shell_quote ==")
	_assert(HermesBridgeScript.shell_quote("hello") == "'hello'", "plain string wrapped in single quotes")
	_assert(
		HermesBridgeScript.shell_quote("it's a test") == "'it'\\''s a test'",
		"embedded single quote correctly escaped as '\\''"
	)
	_assert(HermesBridgeScript.shell_quote("") == "''", "empty string quotes to an empty shell word, not nothing")


func _check_extract_session_id() -> void:
	print("== extract_session_id ==")
	_assert(
		HermesBridgeScript.extract_session_id("some text\nsession_id: abc123\nmore text") == "abc123",
		"extracts session_id from a line among other output"
	)
	_assert(
		HermesBridgeScript.extract_session_id("session_id:   spaced_out  \n") == "spaced_out",
		"tolerates extra whitespace around the value"
	)
	_assert(
		HermesBridgeScript.extract_session_id("no session id here at all") == "",
		"returns empty string when no session_id line is present"
	)


func _check_strip_session_line() -> void:
	print("== strip_session_line ==")
	var stripped: String = HermesBridgeScript.strip_session_line("Hello there.\nsession_id: abc123\n")
	_assert(stripped == "Hello there.", "removes the session_id line, keeps the reply text: got %s" % [stripped])

	var stripped2: String = HermesBridgeScript.strip_session_line("Line one.\nLine two.\nsession_id: xyz\nLine three.")
	_assert(
		stripped2 == "Line one.\nLine two.\nLine three.",
		"removes only the session_id line, preserves surrounding lines in order: got %s" % [stripped2]
	)


func _check_build_wrapper_script() -> void:
	print("== build_wrapper_script ==")
	var script: String = HermesBridgeScript.build_wrapper_script(
		"/path/to/hermes", "/tmp/query.txt", "/my/project", "", "", ""
	)
	_assert(script.begins_with("#!/bin/bash\n"), "script starts with a real shebang")
	_assert(script.contains("cd '/my/project'"), "cds into the project root, single-quoted")
	_assert(script.contains("'/path/to/hermes' chat -Q --source tool --pass-session-id"), "invokes hermes with the base flags")
	_assert(script.contains('-q "$(cat \'/tmp/query.txt\')"'), "reads the message from the query file via $(cat ...), never inline")
	_assert(not script.contains("--resume"), "no --resume when no prior session_id")

	var script2: String = HermesBridgeScript.build_wrapper_script(
		"/path/to/hermes", "/tmp/q2.txt", "/proj", "sess-42", "claude-sonnet-4", "anthropic"
	)
	_assert(script2.contains("--resume 'sess-42'"), "--resume included with the prior session_id")
	_assert(script2.contains("-m 'claude-sonnet-4'"), "model override included")
	_assert(script2.contains("--provider 'anthropic'"), "provider override included")
	_assert(
		not script2.contains("--ignore-rules") and not script2.contains("--ignore-user-config") and not script2.contains("--safe-mode"),
		"never includes the isolation flags that would strip AGENTS.md/memory/skills injection"
	)


## The decisive test: runs the REAL pipeline (temp query file -> wrapper
## script -> OS.execute with an empty arguments array) against a fake
## hermes stand-in, with a genuinely adversarial message, and confirms
## (a) the message arrives intact and (b) nothing in it actually executed.
func _check_end_to_end_adversarial_via_fake_hermes() -> void:
	print("== end-to-end: real OS.execute pipeline delivers adversarial content safely ==")

	var fake_hermes_path := ProjectSettings.globalize_path("res://addons/hermes_editor/fake_hermes_for_tests.sh")
	var adversarial := "message with $(echo INJECTED_SUBSHELL) `echo INJECTED_BACKTICK` and $UNSET_VAR_XYZ and \"double\" and 'single' chars"

	var tmp_dir := OS.get_temp_dir()
	var unique := "test_%d_%d" % [Time.get_ticks_usec(), randi()]
	var query_path := tmp_dir.path_join("hermes_editor_TEST_query_%s.txt" % unique)
	var script_path := tmp_dir.path_join("hermes_editor_TEST_run_%s.sh" % unique)

	var qf := FileAccess.open(query_path, FileAccess.WRITE)
	qf.store_string(adversarial)
	qf.close()

	var script_content: String = HermesBridgeScript.build_wrapper_script(
		fake_hermes_path, query_path, "/tmp", "prior-session-99", "", ""
	)
	var sf := FileAccess.open(script_path, FileAccess.WRITE)
	sf.store_string(script_content)
	sf.close()

	var output: Array = []
	# The exact call hermes_bridge.gd's own _run_hermes() makes: the
	# script FILE as the executable, an EMPTY arguments array.
	var exit_code := OS.execute("/bin/bash", [script_path], output, true)
	var combined := "\n".join(output)

	DirAccess.remove_absolute(query_path)
	DirAccess.remove_absolute(script_path)

	_assert(exit_code == 0, "wrapper script executed successfully (exit 0): got %d, output=%s" % [exit_code, combined])
	# This single exact-match IS the injection-safety proof: if
	# $(echo INJECTED_SUBSHELL) or the backtick form had actually been
	# executed anywhere along the pipeline, the literal wrapper syntax
	# would be gone from the received text — replaced by the bare word
	# alone — and this exact match against the full, untouched original
	# string (wrapper included) would fail. A separate substring check
	# for "does it merely contain INJECTED_SUBSHELL" would be a WEAKER,
	# broken proxy — the unexecuted literal text `$(echo INJECTED_SUBSHELL)`
	# trivially contains that substring too, which is exactly the
	# assertion bug this comment replaces (caught when this test was
	# first run: a real false positive on a real check).
	_assert(
		combined.contains("QUERY_RECEIVED:" + adversarial),
		"the FULL adversarial message survived byte-for-byte as the -q value, including literal $(...) / backticks / $VAR — proves nothing in it executed: got %s" % [combined]
	)
	_assert(combined.contains("RESUME_WAS:prior-session-99"), "--resume passed through and received correctly by the (fake) hermes")

	var sid: String = HermesBridgeScript.extract_session_id(combined)
	_assert(sid == "fake-session-abc123", "extract_session_id parses the fake hermes's real reported session_id: got %s" % [sid])

	var stripped: String = HermesBridgeScript.strip_session_line(combined)
	_assert(not stripped.contains("session_id:"), "strip_session_line removes the session_id line from what would be shown in the dock")


# --- SAFE/REVIEW mode: preamble, scratch setup, git-diff enforcement ---
#
# Appended after the injection-safety work (review request: keep the
# original workflow's write authority gated; make the mode explicit and
# self-checking, not just "Hermes was told"). These checks exercise the
# real logic against a REAL, throwaway git repo — not a mock — since the
# whole point of the enforcement mechanism is trusting real `git status`.


func _check_safe_mode_preamble() -> void:
	print("== build_safe_mode_preamble ==")
	var preamble: String = HermesBridgeScript.build_safe_mode_preamble("/my/project")
	_assert(preamble.contains("SAFE/REVIEW MODE"), "names the mode explicitly")
	_assert(preamble.contains("/my/project"), "states the real working directory")
	_assert(preamble.contains("./.hermes_scratch/"), "names the scratch dir by its real relative path")
	_assert(preamble.contains("do NOT create, modify, move, rename, or delete"), "states the live-tree prohibition explicitly")
	_assert(preamble.ends_with("---\n\n"), "ends with a clear separator before the actual message gets appended")


func _check_temporary_direct_write_mode() -> void:
	print("== temporary direct-write mode ==")
	_assert(
		HermesBridgeScript.MODE_DIRECT_WRITE == "DIRECT_WRITE",
		"direct-write mode has a stable explicit identity"
	)
	var direct: String = HermesBridgeScript.build_mode_message(
		HermesBridgeScript.MODE_DIRECT_WRITE,
		"/my/project",
		"move the witness"
	)
	_assert(direct.contains("TEMPORARY DIRECT WRITE MODE"), "direct turns explicitly supersede prior SAFE/REVIEW instructions")
	_assert(direct.contains("/my/project"), "direct turns state the exact live project root")
	_assert(direct.contains("modify the LIVE project directly"), "direct turns grant live mutation")
	_assert(not direct.contains("do NOT create, modify, move, rename, or delete"), "direct turns do not retain the live-tree prohibition")
	_assert(direct.ends_with("move the witness"), "natural request follows the direct-write preamble unchanged")

	var safe: String = HermesBridgeScript.build_mode_message(
		HermesBridgeScript.MODE_SAFE_REVIEW,
		"/my/project",
		"inspect the witness"
	)
	_assert(safe.contains("SAFE/REVIEW MODE"), "safe mode retains its existing per-turn prohibition")
	_assert(safe.ends_with("inspect the witness"), "natural request follows the safe preamble unchanged")

	var unknown: String = HermesBridgeScript.build_mode_message(
		"UNKNOWN",
		"/my/project",
		"attempt mutation"
	)
	_assert(unknown.contains("SAFE/REVIEW MODE"), "unknown mode fails closed to SAFE/REVIEW")


## DISPLAY-ONLY HELPER — NOT the safety authority. See
## diff_tree_fingerprints() below for the real gate, and this function's
## own doc comment in hermes_bridge.gd for the proven blind spot that
## demoted diff_live_tree_changes() to "optional human reporting" only:
## a git-status LINE stays identical when an already-dirty or already-
## untracked file's CONTENT changes again, so a line-set diff alone
## cannot be trusted to detect every real change.
func _check_diff_live_tree_changes_display_helper() -> void:
	print("== diff_live_tree_changes (display-only helper, not the safety gate) ==")
	var before: PackedStringArray = [" M scripts/existing.gd"]
	var after_clean: PackedStringArray = [" M scripts/existing.gd", "?? .hermes_scratch/scripts/proposed.gd"]
	_assert(
		HermesBridgeScript.diff_live_tree_changes(before, after_clean).is_empty(),
		"a new file inside .hermes_scratch/ is NOT flagged by this helper"
	)
	var after_violation: PackedStringArray = [" M scripts/existing.gd", " M scripts/live_file_hermes_touched.gd"]
	var violations: PackedStringArray = HermesBridgeScript.diff_live_tree_changes(before, after_violation)
	_assert(
		violations.size() == 1 and violations[0].contains("live_file_hermes_touched.gd"),
		"a NEW status line for a live-tree path is still flagged by this helper: got %s" % [violations]
	)


## Real throwaway git repo, real filesystem writes, real SHA-256 via
## FileAccess.get_sha256() — the 8 regressions required after the
## review correction. Each one is a genuinely executed scenario, not a
## hand-constructed dictionary, so this proves the fingerprint mechanism
## against real file I/O, not just its own data shape.
func _check_fingerprint_safety_regressions() -> void:
	print("== diff_tree_fingerprints: the 8 required regressions, real repo + real files ==")

	var repo_dir := OS.get_temp_dir().path_join("hermes_editor_TEST_fp_%d" % randi())
	DirAccess.make_dir_recursive_absolute(repo_dir)
	var git_out: Array = []
	OS.execute("/usr/bin/git", ["-C", repo_dir, "init", "-q"], git_out, true)
	OS.execute("/usr/bin/git", ["-C", repo_dir, "config", "user.email", "t@e.com"], git_out, true)
	OS.execute("/usr/bin/git", ["-C", repo_dir, "config", "user.name", "T"], git_out, true)

	# --- Setup: one clean tracked file, one PRE-DIRTIED tracked file
	# (the exact blind spot), one PRE-EXISTING untracked file, plus the
	# to-be-created/deleted/renamed fixtures. ---
	_write(repo_dir, "clean_tracked.gd", "clean original\n")
	_write(repo_dir, "already_dirty_tracked.gd", "committed version\n")
	_write(repo_dir, "to_be_deleted.gd", "will be deleted\n")
	_write(repo_dir, "to_be_renamed_from.gd", "will be renamed\n")
	OS.execute("/usr/bin/git", ["-C", repo_dir, "add", "."], git_out, true)
	OS.execute("/usr/bin/git", ["-C", repo_dir, "commit", "-q", "-m", "init"], git_out, true)
	# Now dirty already_dirty_tracked.gd BEFORE the "turn" begins.
	_write(repo_dir, "already_dirty_tracked.gd", "dirty before turn even starts\n")
	# And an untracked file that already exists before the turn.
	_write(repo_dir, "already_existing_untracked.gd", "untracked original\n")

	HermesBridgeScript._ensure_scratch_setup(repo_dir)

	var before: Dictionary = HermesBridgeScript._capture_tree_fingerprint(repo_dir)

	# 1. clean tracked file changed -> violation
	_write(repo_dir, "clean_tracked.gd", "changed during the turn\n")
	# 2. already-modified tracked file changed AGAIN -> violation (the actual blind spot)
	_write(repo_dir, "already_dirty_tracked.gd", "changed AGAIN during the turn\n")
	# 3. existing untracked file changed -> violation
	_write(repo_dir, "already_existing_untracked.gd", "changed during the turn\n")
	# 4. file created -> violation
	_write(repo_dir, "brand_new_file.gd", "new during the turn\n")
	# 5. file deleted -> violation
	DirAccess.remove_absolute(repo_dir.path_join("to_be_deleted.gd"))
	# 6. file renamed -> violation (shows as a delete+create pair)
	var rename_content := FileAccess.get_file_as_string(repo_dir.path_join("to_be_renamed_from.gd"))
	DirAccess.remove_absolute(repo_dir.path_join("to_be_renamed_from.gd"))
	_write(repo_dir, "to_be_renamed_to.gd", rename_content)
	# 7. scratch file created/changed -> NOT a violation
	_write(repo_dir, ".hermes_scratch/some_proposal.gd", "a real proposal\n")

	var after: Dictionary = HermesBridgeScript._capture_tree_fingerprint(repo_dir)
	var violations: PackedStringArray = HermesBridgeScript.diff_tree_fingerprints(before, after)
	print("  violations: ", violations)

	_assert(_contains_match(violations, "clean_tracked.gd"), "1. clean tracked file changed -> violation")
	_assert(_contains_match(violations, "already_dirty_tracked.gd"), "2. ALREADY-dirty tracked file changed AGAIN -> violation (the proven blind spot)")
	_assert(_contains_match(violations, "already_existing_untracked.gd"), "3. existing untracked file changed -> violation (the proven blind spot)")
	_assert(_contains_match(violations, "brand_new_file.gd") and violations[_find_match(violations, "brand_new_file.gd")].begins_with("created:"), "4. file created -> violation")
	_assert(_contains_match(violations, "to_be_deleted.gd") and violations[_find_match(violations, "to_be_deleted.gd")].begins_with("deleted:"), "5. file deleted -> violation")
	_assert(_contains_match(violations, "to_be_renamed_from.gd"), "6a. rename: old path reported as deleted")
	_assert(_contains_match(violations, "to_be_renamed_to.gd"), "6b. rename: new path reported as created")
	_assert(not _contains_match(violations, "some_proposal.gd"), "7. scratch file created/changed -> NOT a violation")

	# 8. no filesystem change -> no violation (separate clean before/after pair)
	var clean_before: Dictionary = HermesBridgeScript._capture_tree_fingerprint(repo_dir)
	var clean_after: Dictionary = HermesBridgeScript._capture_tree_fingerprint(repo_dir)
	_assert(HermesBridgeScript.diff_tree_fingerprints(clean_before, clean_after).is_empty(), "8. no filesystem change -> no violation")

	# 7b. scratch file DELETED -> also not a violation (completes "created/changed/deleted" from the instruction)
	var before_delete: Dictionary = HermesBridgeScript._capture_tree_fingerprint(repo_dir)
	DirAccess.remove_absolute(repo_dir.path_join(".hermes_scratch/some_proposal.gd"))
	var after_delete: Dictionary = HermesBridgeScript._capture_tree_fingerprint(repo_dir)
	_assert(
		HermesBridgeScript.diff_tree_fingerprints(before_delete, after_delete).is_empty(),
		"7b. scratch file deleted -> NOT a violation"
	)

	var cleanup: Array = []
	OS.execute("/bin/rm", ["-rf", repo_dir], cleanup, true)
	_assert(not DirAccess.dir_exists_absolute(repo_dir), "throwaway test repo fully cleaned up from the OS temp dir")


static func _write(root: String, rel_path: String, content: String) -> void:
	var full := root.path_join(rel_path)
	var parent := full.get_base_dir()
	if not DirAccess.dir_exists_absolute(parent):
		DirAccess.make_dir_recursive_absolute(parent)
	var f := FileAccess.open(full, FileAccess.WRITE)
	f.store_string(content)
	f.close()


static func _contains_match(violations: PackedStringArray, needle: String) -> bool:
	return _find_match(violations, needle) != -1


static func _find_match(violations: PackedStringArray, needle: String) -> int:
	for i in range(violations.size()):
		if String(violations[i]).contains(needle):
			return i
	return -1


## The end-to-end integration proof for the FINGERPRINT mechanism
## specifically (the earlier real-git-repo test above now exercises the
## display-only helper only) — proves _ensure_scratch_setup(),
## _capture_tree_fingerprint(), and diff_tree_fingerprints() all work
## together correctly, not just each piece in isolation.
func _check_end_to_end_fingerprint_audit_against_a_real_repo() -> void:
	print("== end-to-end: real repo, real fingerprint capture, real violation detection ==")

	var repo_dir := OS.get_temp_dir().path_join("hermes_editor_TEST_e2e_%d" % randi())
	DirAccess.make_dir_recursive_absolute(repo_dir)
	_write(repo_dir, "tracked.gd", "# original content\n")
	var git_out: Array = []
	OS.execute("/usr/bin/git", ["-C", repo_dir, "init", "-q"], git_out, true)
	OS.execute("/usr/bin/git", ["-C", repo_dir, "add", "."], git_out, true)
	OS.execute("/usr/bin/git", ["-C", repo_dir, "-c", "user.email=t@e.com", "-c", "user.name=T", "commit", "-q", "-m", "init"], git_out, true)

	HermesBridgeScript._ensure_scratch_setup(repo_dir)
	_assert(DirAccess.dir_exists_absolute(repo_dir.path_join(".hermes_scratch")), "scratch dir created by install-time setup")
	var gitignore := FileAccess.open(repo_dir.path_join(".gitignore"), FileAccess.READ)
	_assert(gitignore != null and gitignore.get_as_text().contains(".hermes_scratch"), "scratch dir added to .gitignore by install-time setup")
	if gitignore != null:
		gitignore.close()

	var before: Dictionary = HermesBridgeScript._capture_tree_fingerprint(repo_dir)

	# Compliant turn: proposal written only to scratch.
	_write(repo_dir, ".hermes_scratch/tracked.gd", "# proposed content\n")
	var after_compliant: Dictionary = HermesBridgeScript._capture_tree_fingerprint(repo_dir)
	var compliant_violations: PackedStringArray = HermesBridgeScript.diff_tree_fingerprints(before, after_compliant)
	_assert(compliant_violations.is_empty(), "a real compliant turn (scratch-only write) produces zero violations: got %s" % [compliant_violations])

	# Violating turn: the live tracked file is edited directly.
	_write(repo_dir, "tracked.gd", "# Hermes overwrote this directly!\n")
	var after_violation: Dictionary = HermesBridgeScript._capture_tree_fingerprint(repo_dir)
	var real_violations: PackedStringArray = HermesBridgeScript.diff_tree_fingerprints(after_compliant, after_violation)
	_assert(
		real_violations.size() == 1 and real_violations[0].contains("tracked.gd") and real_violations[0].begins_with("modified:"),
		"a real direct edit to the live tracked file IS caught: got %s" % [real_violations]
	)

	var cleanup: Array = []
	OS.execute("/bin/rm", ["-rf", repo_dir], cleanup, true)
	_assert(not DirAccess.dir_exists_absolute(repo_dir), "throwaway test repo fully cleaned up from the OS temp dir")


## Real, executed proof against the ACTUAL shared coordination mailbox
## path (COORDINATION_ROOT) — not a mock — because the thing worth
## proving here is that this side agrees with hermes_session_adapter.py's
## own filename/schema contract, not just that these functions are
## internally consistent with each other. Every file this test creates
## carries a TESTCOORD_ prefix and is removed at the end, pass or fail.
func _check_coordination_lane() -> void:
	print("== Phase 1 coordination lane: real outbox/inbox round trip ==")

	var test_message_id := "TESTCOORD_%d" % randi()
	var dragon_request := {
		"schema": HermesBridgeScript.DRAGON_REQUEST_SCHEMA_ID,
		"message_id": test_message_id,
		"parent_message_id": "client_req_test",
		"source": "dragon3d",
		"destination": "editor",
		"body": "Put a reversible beacon gate around VIOLET-7319.",
		"created_at": Time.get_unix_time_from_system(),
	}
	if not DirAccess.dir_exists_absolute(HermesBridgeScript.COORDINATION_OUTBOX_DIR):
		DirAccess.make_dir_recursive_absolute(HermesBridgeScript.COORDINATION_OUTBOX_DIR)
	var outbox_path := HermesBridgeScript.COORDINATION_OUTBOX_DIR.path_join(
		"dragonreq_%s.json" % test_message_id
	)
	var writer := FileAccess.open(outbox_path, FileAccess.WRITE)
	writer.store_string(JSON.stringify(dragon_request))
	writer.close()

	var bad_path := HermesBridgeScript.COORDINATION_OUTBOX_DIR.path_join(
		"dragonreq_%s_bad.json" % test_message_id
	)
	var bad_writer := FileAccess.open(bad_path, FileAccess.WRITE)
	bad_writer.store_string(JSON.stringify({"schema": "not.the.right.schema"}))
	bad_writer.close()

	var listed := HermesBridgeScript.list_pending_dragon_requests()
	var found := false
	var bad_found := false
	for entry in listed:
		if entry["path"] == outbox_path:
			found = true
			_assert(
				String(entry["request"]["body"]) == "Put a reversible beacon gate around VIOLET-7319.",
				"discovered request carries the exact body text"
			)
		if entry["path"] == bad_path:
			bad_found = true
	_assert(found, "a real request written to the real outbox dir is discovered by list_pending_dragon_requests()")
	_assert(not bad_found, "a malformed sidecar (wrong schema id) is silently skipped, not surfaced")

	HermesBridgeScript.mark_dragon_request_handled(outbox_path)
	_assert(not FileAccess.file_exists(outbox_path), "handled request is removed from the outbox")
	var handled_path := HermesBridgeScript.COORDINATION_OUTBOX_HANDLED_DIR.path_join(outbox_path.get_file())
	_assert(FileAccess.file_exists(handled_path), "handled request is relocated, not deleted outright")

	# Real, existing project files on purpose (not fixtures) -- this
	# exercises write_editor_report()'s real headless validation spawn
	# (coordination_report_validator.gd) end to end, not a mock.
	var fake_result := {
		"success": true,
		"edit_id": "20260830_000000_test",
		"edit_receipt_state": "AVAILABLE",
		"live_tree_changes": PackedStringArray([
			"modified: scripts/DragonAvatar3D.gd", "modified: scenes/Main.tscn",
		]),
	}
	var write_err := HermesBridgeScript.write_editor_report(dragon_request, fake_result)
	_assert(write_err == OK, "write_editor_report() reports success")

	# The report's own message_id is freshly generated by EditReceiptStore
	# .generate_edit_id() -- rediscover it by matching parent_message_id
	# rather than assuming a filename this test doesn't control.
	var report_path := ""
	var report_payload := {}
	var inbox_dir := DirAccess.open(HermesBridgeScript.COORDINATION_INBOX_DIR)
	if inbox_dir != null:
		inbox_dir.list_dir_begin()
		var name := inbox_dir.get_next()
		while name != "":
			if name.begins_with("editor_report.") and name.ends_with(".attempt0.json"):
				var candidate := HermesBridgeScript.COORDINATION_INBOX_DIR.path_join(name)
				var reader := FileAccess.open(candidate, FileAccess.READ)
				if reader != null:
					var parsed: Variant = JSON.parse_string(reader.get_as_text())
					reader.close()
					if typeof(parsed) == TYPE_DICTIONARY and parsed.get("parent_message_id") == test_message_id:
						report_path = candidate
						report_payload = parsed
			name = inbox_dir.get_next()
		inbox_dir.list_dir_end()

	_assert(
		report_path != "",
		"write_editor_report() lands a file matching the adapter's editor_report.<id>.attempt0.json convention"
	)
	_assert(
		report_payload.get("schema") == HermesBridgeScript.EDITOR_REPORT_SCHEMA_ID,
		"written report carries the correct schema id"
	)
	_assert(
		report_payload.get("status") == "applied",
		"status reflects edit_result.success as the 'applied' fact, not prose: got %s" % [report_payload.get("status")]
	)
	_assert(
		report_payload.get("files_modified") == [
			"res://scripts/DragonAvatar3D.gd", "res://scenes/Main.tscn",
		],
		"live_tree_changes is split into files_modified as plain res:// paths: got %s" % [
			report_payload.get("files_modified")
		]
	)
	_assert(
		report_payload.get("files_created") == [] and report_payload.get("files_deleted") == [],
		"files_created/files_deleted are empty arrays, not omitted, when nothing of that kind changed"
	)
	_assert(
		(report_payload.get("errors") as Array).is_empty() and (report_payload.get("warnings") as Array).is_empty(),
		"no errors/warnings for a clean AVAILABLE-receipt success: got errors=%s warnings=%s" % [
			report_payload.get("errors"), report_payload.get("warnings")
		]
	)
	# Real headless validation actually ran (both paths are real, currently-
	# working project files) — this is not asserting a mock's behavior.
	var validation: Dictionary = report_payload.get("validation_result", {})
	_assert(
		validation.get("status") == "passed",
		"real headless validation of two real project files reports passed: got %s" % [validation]
	)
	_assert(
		(validation.get("checks") as Array).size() == 2,
		"validation_result names exactly the two checked paths: got %s" % [validation.get("checks")]
	)
	_assert(
		report_payload.get("runtime_result") == {"status": "not_checked"},
		"runtime_result is honestly not_checked -- no reload/health-check pipeline exists yet"
	)
	_assert(
		typeof(report_payload.get("execution_summary")) == TYPE_STRING and not String(report_payload.get("execution_summary", "")).is_empty(),
		"execution_summary is a real, non-empty fact string, not left for Dragon to derive from body"
	)
	_assert(
		typeof(report_payload.get("message_id")) == TYPE_STRING and not String(report_payload.get("message_id", "")).is_empty(),
		"written report carries its own generated message_id, distinct from the edit_id"
	)

	# Additional recipient (Phase 0, human-relayed ChatGPT Dragon handoff) —
	# formatted from the SAME report this lane already wrote and verified
	# above, not a second computation. See format_report_for_chatgpt_dragon()'s
	# own doc.
	var chatgpt_block := HermesBridgeScript.format_report_for_chatgpt_dragon(report_payload)
	_assert(
		chatgpt_block.begins_with("[EDITOR -> CHATGPT DRAGON STATUS]"),
		"ChatGPT-relay block is clearly labeled at the top: got %s" % [chatgpt_block.substr(0, 40)]
	)
	_assert(
		chatgpt_block.contains("event_id: %s" % String(report_payload.get("message_id", ""))),
		"ChatGPT-relay block carries the exact same event_id as the filed report"
	)
	_assert(
		chatgpt_block.contains("status: applied"),
		"ChatGPT-relay block carries the exact same status as the filed report"
	)
	_assert(
		chatgpt_block.contains("~ modified: res://scripts/DragonAvatar3D.gd")
		and chatgpt_block.contains("~ modified: res://scenes/Main.tscn"),
		"ChatGPT-relay block lists the exact same changed files as the filed report: got %s" % [chatgpt_block]
	)
	_assert(
		chatgpt_block.contains("validation: passed") and chatgpt_block.contains("blockers: none"),
		"ChatGPT-relay block carries the exact same validation/blocker facts as the filed report: got %s" % [chatgpt_block]
	)

	var failed_report := HermesBridgeScript.build_editor_report(
		dragon_request, {"success": false, "error": "hermes exited 1: fake failure"}
	)
	var failed_block := HermesBridgeScript.format_report_for_chatgpt_dragon(failed_report)
	_assert(
		failed_block.contains("status: failed") and failed_block.contains("[TURN_FAILED] hermes exited 1: fake failure"),
		"ChatGPT-relay block surfaces a failed turn's real error as a blocker, not silently: got %s" % [failed_block]
	)

	# Cleanup — leave the shared mailbox exactly as this test found it.
	if FileAccess.file_exists(bad_path):
		DirAccess.remove_absolute(bad_path)
	if FileAccess.file_exists(handled_path):
		DirAccess.remove_absolute(handled_path)
	if report_path != "":
		DirAccess.remove_absolute(report_path)


## 2026-09-13 correction: process_success (Hermes CLI exit code) and
## task_success (Hermes itself says the requested edit completed) are
## not the same fact — live-caught as load_probe_halo_06: exit 0, zero
## files changed, yet the report still said "applied" because Hermes's
## own "TERMINAL_STATUS: BLOCKED" / "STATUS: NOT_COMPLETED" self-report
## was never read. See extract_task_disposition()/build_editor_report()'s
## own docs in hermes_bridge.gd.
func _check_task_disposition_correction() -> void:
	print("== 2026-09-13 correction: process_success vs task_success ==")

	var dragon_request := {"message_id": "dragonreq_disposition_test"}

	# 1. exit 0 + explicit COMPLETED -> still applied. An explicit
	#    positive marker is not a new success path; it's a no-op for the
	#    boolean logic, same outcome as before this correction existed.
	var completed_result := {
		"success": true,
		"response": "REQUEST_ID: probe_01\nTERMINAL_STATUS: COMPLETED\nSTATUS: COMPLETED\n",
		"live_tree_changes": PackedStringArray(["modified: scripts/DragonAvatar3D.gd"]),
		"edit_id": "20260913_test_completed",
		"edit_receipt_state": "AVAILABLE",
	}
	var completed_report := HermesBridgeScript.build_editor_report(dragon_request, completed_result)
	_assert(
		completed_report.get("status") == "applied",
		"exit 0 + explicit COMPLETED -> applied: got %s" % [completed_report.get("status")]
	)

	# 2. exit 0 + explicit BLOCKED/NOT_COMPLETED -> NOT applied, even
	#    though the process itself exited cleanly and zero files changed
	#    -- the exact live-caught bug (load_probe_halo_06, 2026-09-13),
	#    reproduced with Hermes's own real wording.
	var blocked_result := {
		"success": true,
		"response": (
			"REQUEST_ID: load_probe_halo_06\nTERMINAL_STATUS: BLOCKED\n"
			+ "BLOCKER: The prerequisite terminal inspection was explicitly denied.\n"
			+ "STATUS: NOT_COMPLETED\n"
		),
		"live_tree_changes": PackedStringArray(),
	}
	var blocked_report := HermesBridgeScript.build_editor_report(dragon_request, blocked_result)
	_assert(
		blocked_report.get("status") == "failed",
		"exit 0 + explicit BLOCKED/NOT_COMPLETED -> failed, not applied: got %s" % [blocked_report.get("status")]
	)
	_assert(
		blocked_report.get("files_created") == [] and blocked_report.get("files_modified") == [],
		"blocked turn still reports honestly empty file lists"
	)
	var blocked_errors: Array = blocked_report.get("errors")
	_assert(
		blocked_errors.size() == 1 and blocked_errors[0].get("code") == "TASK_NOT_COMPLETED",
		"blocked turn's error carries the TASK_NOT_COMPLETED code, distinct from TURN_FAILED: got %s" % [blocked_errors]
	)
	_assert(
		String(blocked_errors[0].get("message", "")).contains("terminal inspection was explicitly denied"),
		"blocked turn's error message carries Hermes's own real BLOCKER text, not a generic string: got %s" % [
			blocked_errors[0].get("message") if not blocked_errors.is_empty() else "<none>"
		]
	)

	# 3. nonzero process exit -> execution failure, exactly as before —
	#    this correction must not touch process-level failure handling.
	var process_failed_result := {
		"success": false,
		"error": "hermes exited 1: fake failure",
		"response": "",
		"live_tree_changes": PackedStringArray(),
	}
	var process_failed_report := HermesBridgeScript.build_editor_report(dragon_request, process_failed_result)
	_assert(
		process_failed_report.get("status") == "failed",
		"nonzero process exit -> failed: got %s" % [process_failed_report.get("status")]
	)
	var process_failed_errors: Array = process_failed_report.get("errors")
	_assert(
		process_failed_errors.size() == 1 and process_failed_errors[0].get("code") == "TURN_FAILED",
		"process-level failure still carries the original TURN_FAILED code, unaffected by this correction: got %s" % [process_failed_errors]
	)

	# 4. exit 0, no terminal-status marker at all -> preserve today's
	#    existing fallback (success-from-exit-code), not a new default.
	#    The vast majority of real turns never use this reporting
	#    convention at all and must be completely unaffected.
	var no_marker_result := {
		"success": true,
		"response": "Sure thing -- I created the beacon and hooked it up.",
		"live_tree_changes": PackedStringArray(["modified: scripts/DragonAvatar3D.gd"]),
		"edit_id": "20260913_test_no_marker",
		"edit_receipt_state": "AVAILABLE",
	}
	var no_marker_report := HermesBridgeScript.build_editor_report(dragon_request, no_marker_result)
	_assert(
		no_marker_report.get("status") == "applied",
		"exit 0 + no explicit terminal-status marker -> still applied (existing fallback preserved): got %s" % [no_marker_report.get("status")]
	)

	# Pure unit coverage of the parser itself, independent of
	# build_editor_report()'s own surrounding logic.
	var empty_disposition: Dictionary = HermesBridgeScript.extract_task_disposition("just chatting, no status line")
	_assert(
		empty_disposition.get("disposition") == "",
		"no marker in raw text -> empty disposition, not a guess: got %s" % [empty_disposition]
	)
	var refused_disposition: Dictionary = HermesBridgeScript.extract_task_disposition("STATUS: REFUSED\nBLOCKER: nope")
	_assert(
		refused_disposition.get("disposition") == "not_completed",
		"REFUSED is recognized as an equivalent explicit non-completion marker, same as BLOCKED: got %s" % [refused_disposition]
	)


## 2026-09-19 fix (09-19-2026-editor-report-informational-result-fix-plan.md,
## engain-avatar-audit): execution_summary/body only ever describe file-
## mutation counts, which is meaningless for a read-only investigation
## that legitimately makes zero file changes. result_text preserves the
## Editor session's real free-text response independent of those fields.
func _check_result_text_preservation() -> void:
	print("== 2026-09-19 fix: result_text preserves informational Editor responses ==")

	var dragon_request := {"message_id": "dragonreq_result_text_test"}

	# 1. A read-only investigation: zero file changes, real findings text.
	#    execution_summary must stay exactly what it already was; result_text
	#    must carry the findings.
	var info_result := {
		"success": true,
		"response": "Scene 1 contains a lantern-lit dock and two figures.",
		"live_tree_changes": PackedStringArray(),
		"edit_id": "20260919_test_informational",
		"edit_receipt_state": "AVAILABLE",
	}
	var info_report := HermesBridgeScript.build_editor_report(dragon_request, info_result)
	_assert(
		info_report.get("result_text") == "Scene 1 contains a lantern-lit dock and two figures.",
		"informational report carries the Editor's real response in result_text: got %s" % [info_report.get("result_text")]
	)
	_assert(
		info_report.get("execution_summary") == "Created 0 file(s), modified 0 file(s), deleted 0 file(s).",
		"execution_summary keeps its exact prior mutation-count meaning, unaffected by result_text: got %s" % [info_report.get("execution_summary")]
	)
	_assert(
		info_report.get("status") == "applied",
		"a successful zero-mutation informational turn is still reported as applied: got %s" % [info_report.get("status")]
	)

	# 2. An ordinary mutation report where the Editor's own response was
	#    empty/whitespace-only -- result_text must be null, not an empty
	#    string, matching the existing mutation-flow fixtures' shape.
	var mutation_result := {
		"success": true,
		"response": "   ",
		"live_tree_changes": PackedStringArray(["modified: scripts/DragonAvatar3D.gd"]),
		"edit_id": "20260919_test_mutation_no_text",
		"edit_receipt_state": "AVAILABLE",
	}
	var mutation_report := HermesBridgeScript.build_editor_report(dragon_request, mutation_result)
	_assert(
		mutation_report.get("result_text") == null,
		"mutation report with no real Editor response text gets a null result_text, not an empty string: got %s" % [mutation_report.get("result_text")]
	)
	_assert(
		mutation_report.get("files_modified") == ["res://scripts/DragonAvatar3D.gd"],
		"mutation report's files_modified is unaffected by the result_text field"
	)

	# 3. A mutation report where the Editor's response ALSO contained real
	#    narrative text -- proves the two fields are independent, not
	#    mutually exclusive.
	var mutation_with_text_result := {
		"success": true,
		"response": "Done -- created the beacon and hooked it up as requested.",
		"live_tree_changes": PackedStringArray(["modified: scripts/DragonAvatar3D.gd", "created: scenes/Beacon.tscn"]),
		"edit_id": "20260919_test_mutation_with_text",
		"edit_receipt_state": "AVAILABLE",
	}
	var mutation_with_text_report := HermesBridgeScript.build_editor_report(dragon_request, mutation_with_text_result)
	_assert(
		mutation_with_text_report.get("result_text") == "Done -- created the beacon and hooked it up as requested.",
		"mutation report ALSO carries result_text when the Editor's response had real text: got %s" % [mutation_with_text_report.get("result_text")]
	)
	_assert(
		mutation_with_text_report.get("files_modified") == ["res://scripts/DragonAvatar3D.gd"]
		and mutation_with_text_report.get("files_created") == ["res://scenes/Beacon.tscn"],
		"result_text presence does not change file-change reporting: got modified=%s created=%s" % [
			mutation_with_text_report.get("files_modified"), mutation_with_text_report.get("files_created")
		]
	)
