# Quantum robot inverse kinematics

The workspace contains three IK simulators.

- [robot_2d](robot_2d/README.md): the original planar N-joint simulator, separate
  Cartesian/polar two-link examples, tests, and the complete comparison report.
- [robot_3d](robot_3d/README.md): configurable spatial arms with one unrestricted
  revolute DOF per joint, Cartesian/spherical position encodings, a base-yaw
  unit-link example, and a nominal Franka Panda DH configuration.
- [sector_ik](sector_ik/README.md) computes joint-angle bits directly from
  signed Cartesian coordinates with reversible arithmetic. Its yaw-pitch arm
  has a unit base offset and two moving unit links. See the run guide for
  chosen-target and delayed-measurement simulations.

Run the `sector_ik` module from this folder. Run the `robot_2d` and
`robot_3d` scripts and tests from their respective project folders.
Those two projects each have a `requirements.txt`, `output/`, and README, and use the coherent
sequence `H -> FK -> [O_position -> FK† -> D_angles -> FK]^R -> measurements`.
The lookup simulators demonstrate correctness, not end-to-end quantum speedup.

The [robot IK viewer](sphere/README.md) opens with a 3D MuJoCo arm. It displays
spatial Grover searches using the default base-yaw, upper-pitch unit arm and
planar Grover searches using the matching planar chain. A two-joint planar
run uses the torus; spatial runs and larger planar searches expand the arm.
The pose panel can browse all configurations above 1% probability, and the
torus color scale stays fixed at 0–100%. Start its server on port 12783, open
the page, click **Start Simulation**, and add `--visualize` to a supported
`robot_3d` or `robot_2d` solver command. Visualization is optional and off by
default.

All original planar outputs and report sources moved into `robot_2d/`. Source
files were hash-checked during the move; the planar README's working directory
was updated afterward. The Git repository remains at the workspace root.
