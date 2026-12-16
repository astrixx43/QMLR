# MuJoCo renderer result

Implemented and validated in `robot_renderer.py` and `test_robot_renderer.py`.

- `render(pose, frame)` supports `model=planar_chain` with complete `angles`, `fromAngles`, optional `targetAngles`, and `numJoints` (1–32).
- `model=franka_panda` supports 1–7 supplied arm angles. All seven actual Panda joints remain present; unused joints/fingers are held at Menagerie's home keyframe. This is a clearly marked angle preview for planar Grover data; the backend should send `solverModel=planar_unit` and `showTarget=false`.
- Actual Panda meshes load from the user's Menagerie directory. `QMLR_FRANKA_MODEL` accepts panda.xml, Panda folder, or Menagerie root; `MUJOCO_MENAGERIE` also works.
- Generic views render 960×640 PNGs; old 2-angle views retain 480×320.
- Generic camera framing follows the complete arm bounds, keeping folded long chains and the smaller Panda model readable in the expanded panel. All joints remain in view; Panda uses a transparent ground reference so unrestricted register angles below z=0 remain visible.
- All coordinates, source coordinates, targets, joint count and model participate in cache identity. Missing Panda assets fail only that request, leaving planar/sector views working.

Validation: all 17 renderer tests passed with real MuJoCo and Pillow. This includes prior planar/sector behavior, shortest-path interpolation of all seven coordinates, complete-coordinate/model cache keys, 3- and 7-joint planar FK, Panda FK matching the project's nominal Panda DH model, three/seven joint actual Panda PNGs, unused-joint home positions, and recovery from missing external model assets. Source PNGs were visually inspected and show unobstructed arms.

Preview files: `tmp/pose-renderer/franka-three.png`, `franka-seven.png`, `chain-three.png` (all 960×640).

No production files outside renderer/tests were edited. No external Menagerie files were modified or copied. No dependencies were installed. No video/executable artifacts regenerated for this request.
