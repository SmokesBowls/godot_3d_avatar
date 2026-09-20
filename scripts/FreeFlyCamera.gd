extends Camera3D

## Free-fly movement for the default scene camera.
##
## Controls:
##   Arrow keys  -- pan along fixed world compass directions (north/
##                  south/east/west), independent of which way the
##                  camera is currently looking.
##   Right mouse button (held) + mouse move -- rotate look direction.
##   Shift       -- rise (elevation up).
##   Ctrl        -- descend (elevation down).
##
## Does not touch the F1 dragon-sight controls (dragon_sight_rig_13.gd):
## that script only handles InputEventKey for KEY_F1 via _input() and
## consumes it with set_input_as_handled(). This script polls movement
## keys per-frame in _process() (never consumes input events) and only
## reacts to mouse motion while the right mouse button is held, so
## nothing here can intercept F1 or any other existing control.
##
## The camera keeps whatever starting transform the scene already gives
## it -- this script only adds the ability to move it, never repositions
## it on its own.

# World-compass axes. -Z is "north" and +X is "east" -- an arbitrary but
# fixed convention (there's no established in-scene compass elsewhere);
# swap the signs here if the desired north/east should point the other way.
const NORTH := Vector3(0.0, 0.0, -1.0)
const SOUTH := Vector3(0.0, 0.0, 1.0)
const EAST := Vector3(1.0, 0.0, 0.0)
const WEST := Vector3(-1.0, 0.0, 0.0)

@export var move_speed := 6.0
@export var elevation_speed := 6.0
@export var mouse_sensitivity := 0.0025
@export var min_pitch := -1.5
@export var max_pitch := 1.5

var _look_active := false
var _yaw := 0.0
var _pitch := 0.0


func _ready() -> void:
	var basis := global_transform.basis
	_yaw = atan2(-basis.z.x, -basis.z.z)
	_pitch = clamp(asin(clamp(basis.z.y, -1.0, 1.0)), min_pitch, max_pitch)


func _input(event: InputEvent) -> void:
	# Only the active camera responds -- while F1's dragon-sight camera
	# is current, this one is not, and stays put.
	if not current:
		return

	if event is InputEventMouseButton and event.button_index == MOUSE_BUTTON_RIGHT:
		_look_active = event.pressed
		Input.mouse_mode = Input.MOUSE_MODE_CAPTURED if _look_active else Input.MOUSE_MODE_VISIBLE
		return

	if _look_active and event is InputEventMouseMotion:
		var motion := event as InputEventMouseMotion
		_yaw -= motion.relative.x * mouse_sensitivity
		_pitch = clamp(_pitch - motion.relative.y * mouse_sensitivity, min_pitch, max_pitch)
		rotation = Vector3(_pitch, _yaw, 0.0)


func _process(delta: float) -> void:
	if not current:
		return

	var move_dir := Vector3.ZERO
	if Input.is_physical_key_pressed(KEY_UP):
		move_dir += NORTH
	if Input.is_physical_key_pressed(KEY_DOWN):
		move_dir += SOUTH
	if Input.is_physical_key_pressed(KEY_RIGHT):
		move_dir += EAST
	if Input.is_physical_key_pressed(KEY_LEFT):
		move_dir += WEST

	if move_dir.length_squared() > 0.0:
		global_position += move_dir.normalized() * move_speed * delta

	var elevation := 0.0
	if Input.is_physical_key_pressed(KEY_SHIFT):
		elevation += 1.0
	if Input.is_physical_key_pressed(KEY_CTRL):
		elevation -= 1.0

	if elevation != 0.0:
		global_position += Vector3.UP * elevation * elevation_speed * delta
