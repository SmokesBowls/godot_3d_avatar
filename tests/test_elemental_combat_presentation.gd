extends SceneTree

## Passive-consumer proof for the hand-authored elemental combat result contract.
## This test instantiates the real avatar scenes off-tree so the Hermes bridge never
## starts, then verifies that presentation changes do not mutate combat or identity state.
##
## Run: godot --headless --path . --script tests/test_elemental_combat_presentation.gd

const PRESENTER_PATH := "res://scripts/ElementalCombatPresentation3D.gd"
const PRIMARY_SCENE := "res://scenes/DragonAvatar3D.tscn"
const CLONE_SCENE := "res://scenes/DragonCombatAvatar02.tscn"

func _fail(message: String) -> void:
	print("FAIL: " + message)
	quit(1)


func _init() -> void:
	var presenter_script: Variant = load(PRESENTER_PATH)
	if presenter_script == null:
		_fail("missing passive elemental presentation consumer at " + PRESENTER_PATH)
		return

	var primary_packed: Variant = load(PRIMARY_SCENE)
	var clone_packed: Variant = load(CLONE_SCENE)
	if not (primary_packed is PackedScene) or not (clone_packed is PackedScene):
		_fail("real Dragon avatar scenes did not load")
		return

	var primary: Node3D = (primary_packed as PackedScene).instantiate()
	var clone: Node3D = (clone_packed as PackedScene).instantiate()
	primary.set_meta("entity_id", "combat_probe.dragon_avatar_01")
	primary.set_meta("health", 71.0)
	clone.set_meta("health", 83.0)

	if primary.get_node_or_null("EngAInBridge") == null:
		_fail("primary avatar lost its existing Hermes bridge")
		return
	if clone.get_node_or_null("EngAInBridge") != null:
		_fail("sessionless combat clone unexpectedly gained a Hermes bridge")
		return

	var presenter: Node = presenter_script.new()
	if not presenter.bind_avatar("combat_probe.dragon_avatar_01", primary):
		_fail("primary combat entity did not bind")
		return
	if not presenter.bind_avatar("combat_probe.dragon_avatar_02", clone):
		_fail("clone combat entity did not bind")
		return
	var clone_sprite := clone.get_node_or_null("AnimatedSprite3D") as AnimatedSprite3D
	if clone_sprite == null:
		_fail("clone has no AnimatedSprite3D presentation surface")
		return
	var clone_baseline_tint := clone_sprite.modulate

	var turn := {
		"cycle": 1,
		"actor": "combat_probe.dragon_avatar_01",
		"turn": "proof_water_fire",
		"alerts": [],
		"hits": [{
			"target": "combat_probe.dragon_avatar_02",
			"form": "fire",
			"primary": true,
			"damage": 12.5,
		}],
		"chains": {
			"combat_probe.dragon_avatar_02": {
				"elements": ["water", "fire"],
				"state": "Boil",
				"closed": false,
				"ongoing": 3.0,
			},
		},
	}
	var result: Dictionary = presenter.present_turn(turn)
	if result.get("presented") != 1 or result.get("rejected") != 0:
		_fail("valid authored-result turn was not presented: %s" % [result])
		return

	var label := clone.get_node_or_null("ElementalCombatPresentation") as Label3D
	if label == null:
		_fail("clone did not receive its presentation-only Label3D")
		return
	if "-12.50 fire" not in label.text or "Boil" not in label.text:
		_fail("presentation omitted authoritative result fields: " + label.text)
		return

	if clone_sprite.modulate == Color.WHITE:
		_fail("element result did not produce a visible presentation tint")
		return

	# The consumer may present supplied values, but it must not calculate or own HP.
	if float(primary.get_meta("health")) != 71.0 or float(clone.get_meta("health")) != 83.0:
		_fail("presentation consumer mutated combat health")
		return
	if primary.get_node_or_null("EngAInBridge") == null or clone.get_node_or_null("EngAInBridge") != null:
		_fail("presentation consumer crossed the identity/session boundary")
		return

	# A derived impact form is not necessarily the element the target carries.
	# Plasma remains visible in the label/signal, while persistent tint follows
	# the authoritative chain's carried Fire element.
	var plasma := turn.duplicate(true)
	plasma["turn"] = "proof_plasma_jump"
	plasma["hits"][0]["form"] = "plasma"
	plasma["hits"][0]["primary"] = false
	plasma["chains"]["combat_probe.dragon_avatar_02"] = {
		"elements": ["fire"],
		"state": null,
		"closed": false,
		"ongoing": 0.0,
	}
	result = presenter.present_turn(plasma)
	if result.get("presented") != 1 or "plasma" not in label.text:
		_fail("derived Plasma impact was not presented: %s / %s" % [result, label.text])
		return
	if clone_sprite.modulate != Color(1.0, 0.4, 0.1):
		_fail("persistent tint did not settle to carried Fire: %s" % [clone_sprite.modulate])
		return

	# An event without a chain entry means "no chain update", not "clear the
	# carried element". Preserve the last authoritative chain and make the
	# absence of new chain data visible.
	var no_chain_update := plasma.duplicate(true)
	no_chain_update["turn"] = "proof_missing_chain_update"
	no_chain_update["hits"][0]["form"] = "water"
	no_chain_update["chains"] = {}
	result = presenter.present_turn(no_chain_update)
	if result.get("presented") != 1 or clone_sprite.modulate != Color(1.0, 0.4, 0.1):
		_fail("missing chain update erased the last carried Fire: %s / %s" % [result, clone_sprite.modulate])
		return
	if "NO_CHAIN_UPDATE" not in label.text or "fire" not in label.text:
		_fail("missing chain update was not distinguished in the label: " + label.text)
		return

	# An explicitly empty chain is new authoritative information and does clear
	# the carried-element tint back to the avatar's captured baseline.
	var explicit_empty := plasma.duplicate(true)
	explicit_empty["turn"] = "proof_explicit_empty_chain"
	explicit_empty["chains"]["combat_probe.dragon_avatar_02"] = {
		"elements": [],
		"state": null,
		"closed": false,
		"ongoing": 0.0,
	}
	result = presenter.present_turn(explicit_empty)
	if result.get("presented") != 1 or clone_sprite.modulate != clone_baseline_tint:
		_fail("explicit empty chain did not clear to baseline: %s / %s" % [result, clone_sprite.modulate])
		return
	# Restore a carried Fire state for the lifecycle/rebinding proof below.
	presenter.present_turn(plasma)

	# An unresolved form remains explicit instead of silently becoming a known element.
	var unresolved := turn.duplicate(true)
	unresolved["turn"] = "proof_open_mechanic"
	unresolved["hits"][0]["form"] = "open_mechanic"
	result = presenter.present_turn(unresolved)
	if result.get("presented") != 1 or "UNRESOLVED_FORM" not in label.text:
		_fail("unresolved form was not kept visible: %s / %s" % [result, label.text])
		return

	# Unknown targets fail closed at the presentation binding boundary.
	var unknown := turn.duplicate(true)
	unknown["hits"][0]["target"] = "not_bound"
	result = presenter.present_turn(unknown)
	if result.get("presented") != 0 or result.get("rejected") != 1:
		_fail("unknown presentation target did not fail closed: %s" % [result])
		return

	# bind_avatar() itself must recognize a freed binding and permit a replacement
	# under the same simulation entity ID. The last known chain should follow the
	# entity onto its replacement presentation node.
	clone.free()
	var replacement: Node3D = (clone_packed as PackedScene).instantiate()
	if not presenter.bind_avatar("combat_probe.dragon_avatar_02", replacement):
		_fail("freed avatar binding blocked replacement under the same entity ID")
		return
	var replacement_sprite := replacement.get_node_or_null("AnimatedSprite3D") as AnimatedSprite3D
	if replacement_sprite == null or replacement_sprite.modulate != Color(1.0, 0.4, 0.1):
		_fail("replacement avatar did not inherit last carried Fire presentation")
		return
	result = presenter.present_turn(turn)
	if result.get("presented") != 1 or result.get("rejected") != 0:
		_fail("replacement avatar did not accept the next resolved turn: %s" % [result])
		return

	# Scene removal with no immediate replacement remains a normal rejected
	# result, never a stale-object crash.
	var stale_only: Node3D = (clone_packed as PackedScene).instantiate()
	if not presenter.bind_avatar("stale_only", stale_only):
		_fail("stale-only lifecycle fixture did not bind")
		return
	stale_only.free()
	var stale_turn := turn.duplicate(true)
	stale_turn["hits"][0]["target"] = "stale_only"
	stale_turn["chains"]["stale_only"] = stale_turn["chains"]["combat_probe.dragon_avatar_02"]
	stale_turn["chains"].erase("combat_probe.dragon_avatar_02")
	result = presenter.present_turn(stale_turn)
	if result.get("presented") != 0 or result.get("rejected") != 1:
		_fail("removed avatar did not reject cleanly: %s" % [result])
		return
	if "stale_target:stale_only" not in result.get("reasons", []):
		_fail("removed avatar rejection was not identified as stale: %s" % [result])
		return

	primary.free()
	replacement.free()
	presenter.free()
	print("OK passive_elemental_presentation real_avatars=2 health_unchanged=true identity_unchanged=true unresolved_visible=true stale_rejected=true stale_rebind=true carried_tint=true missing_chain_preserved=true explicit_empty_clears=true")
	quit(0)
