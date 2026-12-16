# Quantum FK/Grover IK for configurable 3D arms

This project implements the same corrected coherent IK search as `robot_2d`,
using **three-dimensional endpoint positions**. Every joint has exactly one
revolute DOF. Angles cover a full turn, with no joint-angle limits imposed.

The two entry points are:

- `ik_cartesian_3d.py`: endpoint registers `(x,y,z)`.
- `ik_spherical_3d.py`: endpoint registers `(radius,azimuth,inclination)`, the
  three-dimensional extension of polar coordinates.

The well-commented `quantum_ik_3d.py` contains both encodings, reversible FK,
position marking, angle diffusion, the actual Qiskit circuit, measurement,
compressed and full-statevector simulators. `robot_models.py` handles geometry.
Neither project imports the other; these two entry points share a local engine.

## Live 3D arm viewer

The [robot IK viewer](../sphere/README.md) opens with a MuJoCo preview of the
default spatial unit arm. From the workspace root, start its server with
`sphere\.venv\Scripts\python.exe sphere\serve.py --port 12783`, open the
printed URL, and click **Start Simulation**. In a second terminal run:

```powershell
py -3.13 robot_3d/ik_cartesian_3d.py --joints 3 --angle-bits 2 --target 0 2 1 --iterations 1 --shots 64 --visualize --no-export-circuit --output-dir tmp/spatial-default-live
```

The viewer streams the actual joint distribution at preparation and each
Grover step. **Pause after each step** and **Next step** let you inspect it.
Spatial runs use the arm view for any supported joint count, including two;
the torus is a visualization of two planar joint angles. Use
`--visualization-url` when the server prints a port other than 12783.

## General robot geometry

The default is a unit-link chain of any positive joint count N:

1. Joint 1 rotates side to side about base +z (yaw). Link 1 remains vertical.
2. Each upper joint pitches about its local +y axis relative to its parent.
   Positive pitch bends the local +z link towards +x before applying base yaw.
3. All links have length 1; fixed base/tool transforms can be configured.

For yaw `q1` and accumulated upper pitches `psi_j=q2+...+qj`:

```text
rho = sum_{j=2..N} L_j sin(psi_j)
z   = L_1 + sum_{j=2..N} L_j cos(psi_j)
x   = rho cos(q1),   y = rho sin(q1)
```

`rho` is signed. A negative value is valid and gives a second yaw/pitch branch.
This arm has spatial motion, unlike parallel pitch-only hinges. With two DOFs
it reaches a surface, rather than arbitrary points in a 3D volume. With one
joint, yaw changes orientation but its vertical link endpoint stays fixed.

For other arms, use a JSON robot specification. General one-DOF revolute chains
support either **standard or modified DH** parameters, joint angle offsets,
and fixed base/tool poses. Each row is `[a,d,alpha_deg,angle_offset_deg]`.

```text
Modified DH: Tx(a) Rx(alpha) Rz(q+offset) Tz(d)
Standard DH: Rz(q+offset) Tz(d) Tx(a) Rx(alpha)
Fixed pose:  T(xyz) Rz(yaw) Ry(pitch) Rx(roll)
```

Rotations are right-handed and use column vectors. All geometric values share
one length unit. Set `base_xyz`, `base_rpy_deg`, `tool_xyz`, `tool_rpy_deg` in
JSON. Values named `*_deg` use degrees; Python FK inputs use radians.

The supplied `robots/franka_panda.json` is a **nominal seven-joint Panda model**
with its unequal offsets and alternating joint axes. Its 107 mm flange and
103 mm tool translation plus -45° tool yaw follow the
[published Robotics Toolbox DH model](https://github.com/petercorke/robotics-toolbox-python/blob/main/src/roboticstoolbox/models/DH/Panda.py),
checked on 23 October 2026. It is an example of the general geometry API, not
the default unit-length arm, a calibrated real robot, or an FR3 model. Set
`tool_xyz` to `[0,0,0]` if the flange rather than that nominal tool is the target.
At zero joint angles the supplied tool position is `(0.088,0,0.823)` metres.

Python use is also independent of any Franka model:

```python
from robot_models import RobotSpec
from quantum_ik_3d import Problem, build_circuit, simulate

robot = RobotSpec.unit_arm(3)  # Or RobotSpec.from_file("robots/my_arm.json")
problem = Problem(robot=robot, target=(0,2,1), coordinates="cartesian")
state, report = simulate(problem)  # Exact compressed representation
circuit = build_circuit(problem)  # Actual Qiskit circuit, within size guards
print(report["success_probability"], report["verified_accepted_probability"])
```

## Run

```powershell
Set-Location 'C:\Users\parsa\Documents\ChatGPT\QMLR\robot_3d'
py -3.13 -m pip install -r requirements.txt
py -3.13 ik_cartesian_3d.py
py -3.13 ik_spherical_3d.py
py -3.13 ik_cartesian_3d.py --joints 4
py -3.13 ik_cartesian_3d.py --target 0 1 1
py -3.13 ik_cartesian_3d.py --robot-file robots/franka_panda.json
py -3.13 ik_spherical_3d.py --robot-file robots/franka_panda.json
py -3.13 -m unittest -v test_spatial_ik.py
```

The default two-unit-link target `(1,0,1)` has K=16, M=2 and two Grover
iterations: success `121/128=0.9453125`. The accepted angle pairs are
`(yaw,pitch)=(0°,90°)` and `(180°,270°)`. Other default geometries use the
zero-angle pose as a reachable reference target. `--target X Y Z` always takes
Cartesian coordinates, including for spherical encoding.

Small **gate-level** examples, including compiled measured OpenQASM 3:

```powershell
py -3.13 ik_cartesian_3d.py --fraction-bits 0 --simulator qiskit --export-qasm --output-dir output/unit_cartesian_gate
py -3.13 ik_spherical_3d.py --azimuth-bits 2 --inclination-bits 2 --simulator qiskit --export-qasm --output-dir output/unit_spherical_gate
```

Full simulation uses actual compiled gates and is limited to 20 logical
qubits; it can still be slow near that limit. Higher-precision and Panda
examples use the default **compressed simulator**, which represents exactly
the FK-correlated subspace at complete Grover-step boundaries. It cannot model
arbitrary operations outside that subspace or noise. It uses K amplitudes
and K labels, rather than a full `2^Q` amplitude array. Tests compare its full
amplitudes and position projection to the actual gate circuit on small cases.

The CLI defaults to one fractional bit for the built-in unit chain and four
for a supplied JSON robot. `--joints` chooses N only for the built-in chain;
with a robot file it must agree with the file's joint count. `--angle-bits`,
`--fraction-bits`, `--azimuth-bits`, `--inclination-bits`, `--tolerance`,
`--iterations`, `--shots`, `--seed`, `--output-dir` control the experiment.
`--inclination-bits e` means `2^e` intervals on `[0,pi]`, requiring **e+1**
register bits to include both poles. Automatic angular precision scales with
the geometry's conservative position bound.

The default search limit is K<=1,048,576. Actual FK lookup circuit construction
has an additional 4,096-configuration guard. These can be explicitly raised
with `--max-configurations` and `--max-circuit-configurations`. Compiled QASM
export has a 20-qubit guard. Automatic circuit-text export occurs only within
the small search/register limits; larger runs still save a register diagram
and mark `circuit_exported=false` in their JSON. Candidate enumeration for a
position oracle has its own limit; `--no-export-circuit` allows compressed
search without synthesizing that potentially huge position-code lookup.

## Circuit and readout

```text
H_angles -> U_FK -> [O_target(position) -> U_FK† -> D_angles -> U_FK]^R
         -> measure position -> measure angles

U_FK |a>|p> = |a>|p XOR f(a)>
D_angles = 2|uniform><uniform| - I
```

FK preserves all angle labels and is a full XOR permutation, including for
nonzero position inputs. FK itself creates the angle/position correlation.
Uncompute FK before angle diffusion and recompute afterward. Diffusing the
position register alone does not perform this search correctly. An accepted
position measurement restricts the subsequent angles to its FK preimages.
One shot returns one configuration; unsuccessful outcomes are possible.

Both representations mark the **same kind of Euclidean ball** after decoding.
Spherical azimuth wraps modulo `2*pi`; inclination includes both poles. Origin
and pole azimuths have canonical zero labels. Invalid/unallocated codes are
unmarked. These position coordinates do not add joint DOFs. IK here constrains
position only: tool orientation, collision avoidance and dynamics are future
extensions even though FK can also return a complete tool transform.

## Precision, memory and complexity

Let A=N*b, K=2^A, P be position bits, Q=A+P and M the marked configurations.
At fixed precision, geometry table generation costs O(NK), and counting M
costs O(K). Grover uses approximately O(sqrt(K/M)) iterations. Each has FK
uncomputation, position marking, angle diffusion and FK recomputation.
The lookup implementations therefore establish **no end-to-end speedup**.

For geometry radius bound B and S=2^f, let C=ceil(B*S):

```text
Cartesian: 3 * bit_length(2*C) position qubits
Spherical: bit_length(C) + azimuth_bits + inclination_bits + 1

Cartesian rounding bound: sqrt(3)/(2*S)
Spherical rounding bound:
  1/(2*S) + 2*B*sin(pi/(2*2^a)) + 2*B*sin(pi/(4*2^e))
```

The default unit example uses 16 Cartesian or 19 spherical logical qubits.
Full complex128 payloads would be 1 MiB and 8 MiB respectively. Both compressed
core payloads are 24*K=384 bytes, plus the 24*K-byte Cartesian FK table,
boolean masks, scratch arrays, circuit objects and Python/library overhead.
An actual quantum processor stores Q logical qubits, not a classical amplitude
array; physical error correction would require additional physical qubits.

At matched accepted angle sets the Grover query count is identical. Precision
and geometry can change the accepted set. Smaller registers alone are not a
fair accuracy comparison. An accepted rounded position can have true error
up to `tolerance + rounding_bound`. JSON reports true errors for listed
solutions, the actual table rounding error and a conservative bound.
`success_probability` and `successful_shots` describe the decoded-position
predicate. `verified_accepted_probability`, `verified_true_ik_shots` and
`marked_false_positive_count` separately check actual FK against the target.
For example, the supplied coarse Panda spherical run admits eight rounded
false positives at a 0.1 m threshold. This verification exposes them instead
of counting them as physically valid IK answers.
For guaranteed true accuracy epsilon use a suitable guard band or verify true
FK after readout. Angle-grid resolution is another independent error source.

Full statevector CPU simulation costs O(G*2^Q) time and O(2^Q) amplitudes for
primitive gate count G. Compressed simulation costs O(R*K) amplitude work and
O(K) core storage after setup. Both remain exponential in A; CPU wall times
are not quantum hardware timings. The scalable next steps remain reversible
arithmetic FK, unknown-count amplitude amplification, and geometry/constraint
pruning with strong classical IK baselines.

Each run saves `results.json`, `circuit.png`, and `solutions.png` under the
project's `output/`. Small runs also save the actual measured `circuit.txt`;
`--export-qasm` additionally writes compiled `circuit.qasm`. The 3D plot shows
kinematic frame origins, not robot collision meshes.
