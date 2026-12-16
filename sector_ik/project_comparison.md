# Three IK implementations in QMLR

The three directories contain **two ways to pose the inverse problem**. The sector circuit takes a Cartesian position and computes a pair of joint-angle prefixes. The planar and spatial Grover circuits start with candidate joint vectors, compute an endpoint for each candidate, and amplify the vectors whose endpoints satisfy a target tolerance. The first approach exploits an explicit inverse for one arm. The other two can reuse the search procedure when the forward geometry changes.

## What each implementation computes

| | `sector_ik` | `robot_2d` | `robot_3d` |
| --- | --- | --- | --- |
| Robot model | A unit riser, unit radial yaw link, and unit pitching tip link | A chain of $N$ planar unit links with relative joint angles | Configurable spatial chains, including standard or modified Denavit–Hartenberg (DH) geometry and a nominal seven-joint Panda |
| Position encoding | Signed two’s-complement $(x,y,z)$ input | Offset-binary Cartesian $(x,y)$ or polar radius and azimuth as FK output | Offset-binary Cartesian $(x,y,z)$ or spherical radius, azimuth, and inclination as FK output |
| What the oracle does | Writes each angle bit by an integer comparison against the dividing ray for the current prefix | Phase-marks encoded endpoints inside a decoded Cartesian target disk | Phase-marks encoded endpoints inside a decoded Cartesian target ball |
| Multiple answers | One computed prefix per joint and target. Optional free suffixes sample fine-grid positions in that bin. | All marked joint vectors are amplified, including distinct elbow branches. | All marked joint vectors are amplified, including branches and redundant configurations on the grid. |
| What one shot means | With a prepared target and zero free bits, the ideal angle words are deterministic. Physical accuracy is checked by FK. | One candidate pose. Conditioning on an accepted endpoint gives an inverse branch for that encoded endpoint. | One candidate pose. The report also checks which accepted poses satisfy the tolerance under unrounded FK. |

In both Grover projects the forward map is reversible in the compiled circuit. A host first evaluates the discrete FK table, then turns it into controlled gate operations implementing $\lvert a,p\rangle\mapsto\lvert a,p\mathbin{\mathrm{XOR}}{\rm FK}(a)\rangle$. It also scans for the number of accepted configurations to select the iteration count. Each search iteration marks endpoints, uncomputes FK, diffuses the angle amplitudes, and recomputes FK. Reversible execution therefore coexists with classical table construction. The sector circuit instead builds its arithmetic from robot geometry and angular resolution, independently of which target will be supplied to its input wires. [Planar search implementation](../robot_2d/inverse_kinematics.py) · [Spatial search implementation](../robot_3d/quantum_ik_3d.py) · [Sector arithmetic](arm.py)

## Matching the robots before comparing costs

The two default spatial examples have different workspaces. The two-joint `robot_3d` chain has a vertical unit link followed by a unit link pitching from vertical. Its tip sweeps a sphere centered at $(0,0,1)$. The sector arm’s pitch pivot is one unit radially outward at height 1, and its tip sweeps a torus. The default spatial target $(1,0,1)$ is reachable on the sphere and sits **one full link unit** from the torus. A comparison using both defaults would attribute a geometry difference to the solver. [Default spatial robot](../robot_3d/robots/unit_yaw_pitch.json) · [Sector arm geometry](README.md#which-arm-is-being-inverted)

The configurable DH model permits two controlled comparisons. Each uses Cartesian spacing 1 and two angle bits per joint, giving the same 16 candidate poses for the two solvers in each pair. We checked the matched FK endpoints across all 16 poses. The success criterion below is an **unconditional** probability that the measured pose has true endpoint error at most $10^{-8}$ link units. In these runs every rounded-position match in the searches also satisfies that physical criterion. The sector circuit has no free angle bits.

| Geometry and target | Circuit | Valid poses on grid | Grover iterations | Ideal physical success | Logical qubits | Compiled CNOTs | Compiled depth |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Planar unit 2R, $(1,1)$ | `robot_2d` | 2 | 2 | 94.53125% | 10 | 5,036 | 11,882 |
| Same arm embedded at $z=0$ | `robot_3d` | 2 | 2 | 94.53125% | 13 | 7,204 | 17,180 |
| Sector yaw–pitch arm, $(0,1,2)$ | `robot_3d` | 1 | 3 | 96.13190% | 13 | 14,472 | 35,254 |
| Same arm and target | `sector_ik`, saved Cuccaro backend | 1 | 0 | 100% | 33 | 2,008 | 2,855 |

**On the planar arm**, both searches recover $(0^\circ,90^\circ)$ and $(90^\circ,270^\circ)$. Given acceptance, either branch has probability one half. The 3D encoding carries an extra coordinate, and the compiled netlist has more gates. The accepted set and amplification probability are identical.

**On the yaw–pitch arm**, the only valid grid pose is $(90^\circ,90^\circ)$. The Cuccaro direct inverse uses 20 additional qubits for arithmetic and cuts the CNOT count from 14,472 to 2,008. Grover must amplify one pose among 16 and still has a 3.87% chance of returning another. This example uses exactly representable coordinates and only the quadrant bits of each angle. Finer sector resolutions introduce additional controlled comparisons. Unreachable targets can produce deterministic prefixes with substantial endpoint error. The earlier result of 100% applies to this particular pose.

All four circuits include measurement and went through the **same** Qiskit 2.5.2 compiler, with gate basis `rz, sx, x, cx`, all-to-all connectivity, optimization level 1, seed 7, and `qubits_initially_zero=False`. Depth is a count of compiled gate layers. Physical routing, calibration errors, and elapsed device time would require a specific backend. The spatial and planar search probabilities use the exact FK-correlated simulation. Full Qiskit statevectors independently reproduced the planar search and the spatial yaw–pitch search probabilities to about $10^{-12}$. The sector result was checked by running its reversible gates and evaluating FK at the measured angles.

<details>
<summary>Reproduce the gate-count table</summary>

Run this Python snippet from the QMLR root. Standard DH rows below use the project’s $(a,d,\alpha_{\rm degrees},\mathrm{angle\ offset}_{\rm degrees})$ order. Both base and tool transforms are identity.

```python
import sys
sys.path.insert(0, "robot_3d")
from robot_2d import inverse_kinematics as planar
import quantum_ik_3d as spatial
from robot_models import RobotSpec
from sector_ik.circuit import Format, build_circuit

settings = dict(angle_bits=2, fraction_bits=0, tolerance=1e-8)

def dh_problem(rows, target):
    robot = RobotSpec.from_dict(dict(kind="dh", convention="standard", rows=rows))
    return spatial.Problem(robot=robot, target=target, **settings)

plane = dh_problem([[1, 0, 0, 0], [1, 0, 0, 0]], (1, 1, 0))
yaw_pitch = dh_problem([[1, 1, 90, 0], [1, 0, 0, 0]], (0, 1, 2))
circuits = [
    planar.build_circuit(planar.Problem(target=(1, 1), **settings)),
    spatial.build_circuit(plane),
    spatial.build_circuit(yaw_pitch),
    build_circuit(Format(width=3, fraction=0, prefix=2), (0, 1, 2), arithmetic="cuccaro").circuit,
]
for circuit in circuits:
    compiled = spatial.lower_to_basis(circuit)
    print(compiled.num_qubits, compiled.count_ops()["cx"], compiled.depth())
```

</details>

## Where the differences matter

**Returning alternative configurations.** A tolerance search is useful when several complete joint vectors are acceptable and a controller needs alternatives. It keeps the joints of each candidate together. At the folded sector-arm point $(0,0,1)$, all yaws with pitch $180^\circ$ reach the same position. A full-grid search on that geometry can return any marked yaw. The sector circuit selects a conventional zero yaw prefix. Free suffix bits vary the low-order digits of a chosen prefix and have no information about alternative branches.

**Increasing resolution.** For $J$ joints and $b$ angle bits per joint, the two lookup solvers have $K=2^{Jb}$ candidate vectors. Their current setup evaluates FK across that grid and counts the $M$ accepted candidates. When $M>0$, ideal Grover search needs on the order of $\sqrt{K/M}$ oracle queries, and each query includes FK and its inverse. The compressed simulators store $K$ amplitudes and $K$ position labels. They reproduce complete Grover-step probabilities without evolving the full statevector. The sector shot simulator propagates sampled inputs through the logical arithmetic. For the default Gidney backend it checks the carry-measurement and feedback sequence and sums over both outcomes. The circuit avoids configuration enumeration but its explicit ray tree still contains $2^{k-2}-1$ first-quadrant cuts per joint for $k\ge3$ computed bits. These scaling costs come from different operations. [Planar simulator](../robot_2d/README.md) · [Spatial simulator](../robot_3d/README.md) · [Sector sampler](simulator.py)

**Zooming and bit-by-bit refinement.** The optional planar zoom variant runs another whole Grover search on a narrower angle grid. A classical controller chooses the next range from two frequently measured, accepted *joint pairs*. It can lose another branch or widen the position tolerance to obtain enough candidates. The saved $(0.2,1.8)$ example used five searches and achieved a best true error of 0.1362 against a requested 0.1. Sector refinement uses the earlier angle bits as coherent controls inside one circuit. The Gidney backend measures temporary arithmetic carries while the angle registers remain coherent. [Planar zoom implementation](../robot_2d/ik_cartesian_zoom_2r.py) · [Saved zoom run](../robot_2d/output/cartesian_zoom_2r/results.json)

**Changing the arm or the encoding.** The spatial search already handles the nominal seven-joint Franka Panda through DH rows. Its saved compressed runs considered 16,384 angle vectors with a 0.1 m endpoint tolerance. Cartesian encoding marked 72 poses, all within the true tolerance. Spherical encoding marked 80, eight of which missed it. The spherical run’s encoded success was 99.858%, while its probability of measuring an accepted pose that also met the true tolerance was 89.872%. These are position-only simulations with joint limits disabled. The sector pitch identity is specific to its two-link geometry. Using that circuit for a Panda would require a new inverse or a coupled constraint search. [Saved spatial results](../robot_3d/output/examples_summary.json) · [Panda model and assumptions](../robot_3d/robots/franka_panda.json)

For a **known classical target on the sector arm**, the closed-form CPU inverse remains the practical baseline. For **coherent Cartesian input on that same arm**, the sector circuit computes angles that later gates can use. For **multiple planar branches**, the planar Grover experiment exposes how the solution probability divides among valid poses. For **a new spatial chain described by FK**, the spatial implementation already supports changing the model and checking true endpoint error. The available results establish these differences in capability and resource use. Quantum hardware speedup remains unmeasured. [Classical comparison and numerical examples](proposal_and_classical_ik.md)
