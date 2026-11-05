extends Node
class_name ElementalCombatPresentation3D

## Passive presentation adapter for already-resolved elemental combat turns.
##
## Authority boundary:
## - This node does not execute elemental rules.
## - This node does not calculate or mutate health, alive, turns, chains, or identity.
## - Input must come from a trusted resolved-event producer (the current standalone
##   prototype fixture today; EngAInRuntime snapshot/events after later integration).
## - Unknown forms and incomplete chain data remain visibly unresolved.

signal hit_presented(entity_id: String, form: String, damage: float, chain: Dictionary)

const FORM_COLORS := {
	"earth": Color(0.55, 0.38, 0.20),
	"water": Color(0.20, 0.45, 1.00),
	"fire": Color(1.00, 0.40, 0.10),
	"lightning": Color(1.00, 0.95, 0.20),
	"ice": Color(0.60, 0.90, 1.00),
	"moon": Color(0.80, 0.80, 0.90),
	"shadow": Color(0.35, 0.10, 0.50),
	"spirit": Color(1.00, 1.00, 1.00),
	# Plasma is a derived presentation form, not a chain element.
	"plasma": Color(1.00, 0.20, 0.90),
}

var _avatars: Dictionary = {}
var _baseline_tints: Dictionary = {}
var _last_chains: Dictionary = {}


func bind_avatar(entity_id: String, avatar: Node3D) -> bool:
	if entity_id.is_empty() or avatar == null:
		return false
	if _avatars.has(entity_id):
		if is_instance_valid(_avatars[entity_id]):
			return false
		_avatars.erase(entity_id)
		_baseline_tints.erase(entity_id)
	_avatars[entity_id] = avatar
	var sprite := avatar.get_node_or_null("AnimatedSprite3D") as AnimatedSprite3D
	if sprite != null:
		_baseline_tints[entity_id] = sprite.modulate
	_ensure_label(avatar)
	if _last_chains.has(entity_id):
		_apply_persistent_tint(avatar, entity_id, _last_chains[entity_id])
	return true


func present_turn(turn: Dictionary) -> Dictionary:
	var hits_value: Variant = turn.get("hits")
	var chains_value: Variant = turn.get("chains")
	if typeof(hits_value) != TYPE_ARRAY or typeof(chains_value) != TYPE_DICTIONARY:
		return {"presented": 0, "rejected": 1, "reasons": ["invalid_turn_contract"]}

	var presented := 0
	var rejected := 0
	var reasons: Array[String] = []
	var chains: Dictionary = chains_value

	for hit_value in hits_value:
		if typeof(hit_value) != TYPE_DICTIONARY:
			rejected += 1
			reasons.append("invalid_hit_contract")
			continue
		var hit: Dictionary = hit_value
		var target_value: Variant = hit.get("target")
		var form_value: Variant = hit.get("form")
		var damage_value: Variant = hit.get("damage")
		var primary_value: Variant = hit.get("primary")
		if (
			typeof(target_value) != TYPE_STRING
			or String(target_value).is_empty()
			or typeof(form_value) != TYPE_STRING
			or String(form_value).is_empty()
			or typeof(damage_value) not in [TYPE_INT, TYPE_FLOAT]
			or typeof(primary_value) != TYPE_BOOL
		):
			rejected += 1
			reasons.append("invalid_hit_contract")
			continue

		var target := String(target_value)
		if not _avatars.has(target):
			rejected += 1
			reasons.append("unbound_target:" + target)
			continue
		var avatar_value: Variant = _avatars[target]
		if not is_instance_valid(avatar_value):
			_avatars.erase(target)
			_baseline_tints.erase(target)
			rejected += 1
			reasons.append("stale_target:" + target)
			continue

		var chain_supplied := chains.has(target)
		var chain: Dictionary = {}
		if chain_supplied:
			var chain_value: Variant = chains[target]
			if typeof(chain_value) != TYPE_DICTIONARY:
				rejected += 1
				reasons.append("invalid_chain_contract:" + target)
				continue
			chain = chain_value
			_last_chains[target] = chain.duplicate(true)
		elif _last_chains.has(target):
			chain = _last_chains[target]
		_present_hit(avatar_value as Node3D, target, String(form_value), float(damage_value), chain, chain_supplied)
		presented += 1

	return {"presented": presented, "rejected": rejected, "reasons": reasons}


func _present_hit(
	avatar: Node3D,
	entity_id: String,
	form: String,
	damage: float,
	chain: Dictionary,
	chain_supplied: bool
) -> void:
	var label := _ensure_label(avatar)
	var known_form := FORM_COLORS.has(form)
	var form_text := form if known_form else "UNRESOLVED_FORM(%s)" % form
	var chain_text := _chain_text(chain)
	if not chain_supplied:
		chain_text += " [NO_CHAIN_UPDATE]"
	label.text = "%s\n-%.2f %s\nchain=%s" % [entity_id, damage, form_text, chain_text]

	_apply_persistent_tint(avatar, entity_id, chain)

	hit_presented.emit(entity_id, form, damage, chain.duplicate(true))


func _ensure_label(avatar: Node3D) -> Label3D:
	var existing := avatar.get_node_or_null("ElementalCombatPresentation") as Label3D
	if existing != null:
		return existing
	var label := Label3D.new()
	label.name = "ElementalCombatPresentation"
	label.billboard = BaseMaterial3D.BILLBOARD_ENABLED
	label.font_size = 32
	label.pixel_size = 0.006
	label.outline_size = 6
	label.position = Vector3(0.0, 1.2, 0.0)
	label.text = "awaiting resolved elemental result"
	avatar.add_child(label)
	return label


func _chain_text(chain: Dictionary) -> String:
	if chain.is_empty():
		return "UNRESOLVED_CHAIN"
	var elements_value: Variant = chain.get("elements")
	if typeof(elements_value) != TYPE_ARRAY:
		return "UNRESOLVED_CHAIN"
	var names: Array[String] = []
	for element in elements_value:
		names.append(String(element))
	var text := ">".join(names) if not names.is_empty() else "-"
	var state_value: Variant = chain.get("state")
	if state_value != null:
		text += " [%s]" % String(state_value)
	if chain.get("closed") is bool and bool(chain.get("closed")):
		text += " (ended)"
	return text


func _carried_form(chain: Dictionary) -> String:
	var elements_value: Variant = chain.get("elements")
	if typeof(elements_value) != TYPE_ARRAY or elements_value.is_empty():
		return ""
	return String(elements_value[-1])


func _apply_persistent_tint(avatar: Node3D, entity_id: String, chain: Dictionary) -> void:
	var sprite := avatar.get_node_or_null("AnimatedSprite3D") as AnimatedSprite3D
	if sprite == null:
		return
	var carried_form := _carried_form(chain)
	if not carried_form.is_empty() and carried_form != "plasma" and FORM_COLORS.has(carried_form):
		sprite.modulate = FORM_COLORS[carried_form]
	elif _baseline_tints.has(entity_id):
		sprite.modulate = _baseline_tints[entity_id]
