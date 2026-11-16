extends SceneTree

const BALL_SCENE_PATH := "res://scenes/BrightBouncingBall.tscn"
const COMPOSITION_SCENE_PATH := "res://scenes/WorldComposition.tscn"
const EXPECTED_PLACEMENT := Vector3(-7.7, 7.0, -8.6)

var _failures := 0
var _contacted_platform := false
var _contact_body_path := ""


func _init() -> void:
	call_deferred("_run")


func _run() -> void:
	var ball_packed := load(BALL_SCENE_PATH) as PackedScene
	_check(ball_packed != null, "isolated bouncing-ball scene loads")
	if ball_packed == null:
		_finish([])
		return

	var isolated_ball := ball_packed.instantiate() as RigidBody3D
	_check(isolated_ball != null, "isolated scene root is RigidBody3D")
	if isolated_ball == null:
		_finish([])
		return
	_check(isolated_ball.gravity_scale > 0.0, "ball uses gravity")
	_check(isolated_ball.physics_material_override != null, "ball has a PhysicsMaterial override")
	if isolated_ball.physics_material_override != null:
		_check(isolated_ball.physics_material_override.bounce >= 0.9, "ball PhysicsMaterial has high bounce")
	var isolated_mesh := isolated_ball.get_node_or_null("VisibleSphere") as MeshInstance3D
	var isolated_shape := isolated_ball.get_node_or_null("CollisionShape3D") as CollisionShape3D
	_check(isolated_mesh != null and isolated_mesh.mesh is SphereMesh, "ball has a visible SphereMesh")
	_check(isolated_shape != null and isolated_shape.shape is SphereShape3D, "ball has a matching SphereShape3D")
	isolated_ball.free()

	var composition_packed := load(COMPOSITION_SCENE_PATH) as PackedScene
	_check(composition_packed != null, "WorldComposition scene loads")
	if composition_packed == null:
		_finish([])
		return
	var composition := composition_packed.instantiate() as Node3D
	root.add_child(composition)
	await process_frame

	var matching_balls: Array[Node] = []
	for child in composition.get_children():
		if child.scene_file_path == BALL_SCENE_PATH:
			matching_balls.append(child)
	_check(matching_balls.size() == 1, "WorldComposition instances the reusable ball exactly once")
	if matching_balls.size() != 1:
		composition.queue_free()
		_finish([])
		return

	var ball := matching_balls[0] as RigidBody3D
	_check(ball != null, "composed ball remains a RigidBody3D")
	_check(ball.position.is_equal_approx(EXPECTED_PLACEMENT), "ball placement is %s" % EXPECTED_PLACEMENT)
	var mesh := ball.get_node_or_null("VisibleSphere") as MeshInstance3D
	_check(mesh != null and mesh.is_visible_in_tree(), "ball mesh is visible in the runtime tree")
	ball.body_entered.connect(_on_ball_body_entered)

	var positions: Array[float] = [ball.global_position.y]
	var lowest_y := ball.global_position.y
	var rising_after_contact := false
	for frame in range(600):
		await physics_frame
		var current_y := ball.global_position.y
		positions.append(current_y)
		lowest_y = minf(lowest_y, current_y)
		if _contacted_platform and positions.size() >= 2 and current_y > positions[-2] + 0.001:
			rising_after_contact = true
			if current_y > lowest_y + 0.35:
				break

	_check(lowest_y < EXPECTED_PLACEMENT.y - 1.0, "ball falls under gravity")
	_check(_contacted_platform, "ball contacts the existing FirstLightTower solid platform")
	_check(rising_after_contact and positions[-1] > lowest_y + 0.35, "ball subsequently rises after contact")
	print("BOUNCE_OBSERVATION initial_y=%.4f lowest_y=%.4f final_y=%.4f contact_body=%s samples=%d" % [
		positions[0], lowest_y, positions[-1], _contact_body_path, positions.size()
	])

	composition.queue_free()
	_finish(positions)


func _on_ball_body_entered(body: Node) -> void:
	if body is StaticBody3D and String(body.get_path()).contains("FirstLightTower"):
		_contacted_platform = true
		_contact_body_path = String(body.get_path())


func _check(condition: bool, message: String) -> void:
	if condition:
		print("PASS  " + message)
	else:
		_failures += 1
		push_error("FAIL  " + message)


func _finish(_positions: Array) -> void:
	if _failures == 0:
		print("BRIGHT_BOUNCING_BALL: PASS")
		quit(0)
	else:
		push_error("BRIGHT_BOUNCING_BALL: %d failure(s)" % _failures)
		quit(1)
