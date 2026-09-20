extends Node3D

const TREE_COUNT := 18
const STAR_COUNT := 36
const CLUSTER_CENTERS: Array[Vector2] = [
	Vector2(-6.2, 0.5),
	Vector2(-3.8, -1.2),
	Vector2(-1.2, 1.4),
	Vector2(1.8, -0.7),
	Vector2(4.7, 1.0),
	Vector2(6.1, -2.0),
	Vector2(0.2, 3.0),
	Vector2(-4.8, 3.1),
]

@onready var _blue_collective: MultiMeshInstance3D = $NephorettiAssembly/BlueCollective
@onready var _green_collective: MultiMeshInstance3D = $NephorettiAssembly/GreenCollective
@onready var _purple_collective: MultiMeshInstance3D = $NephorettiAssembly/PurpleCollective
@onready var _tree_trunks: MultiMeshInstance3D = $Environment/TreeLine/TreeTrunks
@onready var _tree_canopies: MultiMeshInstance3D = $Environment/TreeLine/TreeCanopies
@onready var _stars: MultiMeshInstance3D = $Environment/Starfield


func _ready() -> void:
	_populate_collective(_blue_collective, 0, 67)
	_populate_collective(_green_collective, 67, 66)
	_populate_collective(_purple_collective, 133, 66)
	_populate_tree_line()
	_populate_starfield()


func _populate_collective(target: MultiMeshInstance3D, start_index: int, count: int) -> void:
	var multimesh := target.multimesh
	multimesh.transform_format = MultiMesh.TRANSFORM_3D
	multimesh.instance_count = count
	for local_index in range(count):
		var global_index := start_index + local_index
		var cluster_index := global_index % CLUSTER_CENTERS.size()
		var radial_band := floori(float(global_index) / float(CLUSTER_CENTERS.size())) % 9
		var angle := deg_to_rad(float((global_index * 137 + cluster_index * 23) % 360))
		var radius := 0.32 + float(radial_band) * 0.22
		var center := CLUSTER_CENTERS[cluster_index]
		var width_scale := 0.82 + float(global_index % 5) * 0.035
		var height_scale := 0.78 + float(global_index % 7) * 0.045
		var position_2d := center + Vector2(cos(angle), sin(angle)) * radius
		var basis := Basis().scaled(Vector3(width_scale, height_scale, width_scale))
		var origin := Vector3(position_2d.x, 0.43 * height_scale, position_2d.y)
		multimesh.set_instance_transform(local_index, Transform3D(basis, origin))


func _populate_tree_line() -> void:
	var trunk_multimesh := _tree_trunks.multimesh
	var canopy_multimesh := _tree_canopies.multimesh
	trunk_multimesh.transform_format = MultiMesh.TRANSFORM_3D
	canopy_multimesh.transform_format = MultiMesh.TRANSFORM_3D
	trunk_multimesh.instance_count = TREE_COUNT
	canopy_multimesh.instance_count = TREE_COUNT
	for index in range(TREE_COUNT):
		var x := -13.0 + float(index) * 26.0 / float(TREE_COUNT - 1)
		var z := -7.35 - float(index % 3) * 0.32
		var trunk_height := 2.0 + float(index % 5) * 0.18
		var trunk_scale := 0.78 + float(index % 4) * 0.08
		var trunk_basis := Basis().scaled(Vector3(trunk_scale, trunk_height, trunk_scale))
		trunk_multimesh.set_instance_transform(
			index,
			Transform3D(trunk_basis, Vector3(x, trunk_height * 0.5, z))
		)
		var canopy_scale := 0.9 + float((index * 3) % 5) * 0.08
		var canopy_basis := Basis().scaled(Vector3(canopy_scale, canopy_scale, canopy_scale))
		canopy_multimesh.set_instance_transform(
			index,
			Transform3D(canopy_basis, Vector3(x, trunk_height + 0.85 * canopy_scale, z))
		)


func _populate_starfield() -> void:
	var multimesh := _stars.multimesh
	multimesh.transform_format = MultiMesh.TRANSFORM_3D
	multimesh.instance_count = STAR_COUNT
	for index in range(STAR_COUNT):
		var x := -13.0 + float((index * 11) % STAR_COUNT) * 26.0 / float(STAR_COUNT - 1)
		var z := -8.0 + float((index * 17) % STAR_COUNT) * 16.0 / float(STAR_COUNT - 1)
		var y := 8.0 + float(index % 6) * 0.55
		var scale_value := 0.55 + float(index % 4) * 0.12
		var basis := Basis().scaled(Vector3.ONE * scale_value)
		multimesh.set_instance_transform(index, Transform3D(basis, Vector3(x, y, z)))
