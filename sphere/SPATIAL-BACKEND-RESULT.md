# Spatial backend result

Implemented explicit `spatial_chain` and `robotDimension:3` validation, metadata propagation into pose history, and `/api/robot/default-frame`. The preview endpoint accepts no parameters, renders a trusted 3-joint spatial pose at final frame 15, hides its target, and does not create/alter a simulation.

`robot_3d/web_visualization.py` now streams the true spatial solver marginal through the shared pacing/control transport. `quantum_ik_3d.simulate(..., step_callback=...)` reports each actual stage, and the spatial CLI accepts `--visualize/--no-visualize`, `--visualization-url`, `--visualization-delay`, `--visualization-timeout`. The unit yaw/pitch chain maps to spatial_chain. The exact supplied nominal Panda geometry maps to franka_panda; other arbitrary DH or custom links are rejected clearly for visualization rather than shown using incorrect FK. Offline behavior stays unchanged.

The protocol sample `sphere/send_simulation.py` now defaults to three spatial joint angles. `--planar` keeps its original torus example. This remains an explicitly labeled protocol sample, not a Grover computation.

Validation completed: 6/6 new spatial bridge tests pass, including actual two- and three-joint solver results unchanged by callbacks, correct 3D targets, complete vectors, real manual step pause/release, and unsupported model rejection. Existing spatial geometry/circuit tests pass 10/10. Server/pose/API tests pass 54/54, including the new preview isolation and spatial two-angle routing tests. CLI --help verifies all visualization flags. No video/EXE/demo-data artifacts were rewritten.

To run a real default 3D solver from the workspace root, after Start Simulation:

```powershell
py -3.13 robot_3d/ik_cartesian_3d.py --joints 3 --angle-bits 2 --target 0 2 1 --iterations 1 --shots 64 --visualize --no-export-circuit --output-dir tmp/spatial-default-live
```

The supported spatial default is RobotSpec.unit_arm(N), not the old sector model. Unit yaw/pitch and sector yaw/pitch are different geometries and retain distinct model names. Legacy packets without model metadata keep their planar interpretation; the webpage landing default is independently 3D. Spatial target coordinates retain true z. Both 2-angle and N-angle state vectors route through full pose metadata and the same >1% candidate browsing API.
