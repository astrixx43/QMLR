# Grover inverse kinematics for N unit-length planar links

The simulator now supports any positive number N of planar revolute joints.
Every link has length 1, all joint angles are relative to the preceding link,
and every joint can rotate through a full turn. This extends the original
planar example; spatial arms require joint axes and a different FK model.

## Model and circuit

Let phi_j = theta_1 + ... + theta_j. Then

    x = sum_j cos(phi_j)
    y = sum_j sin(phi_j)

With b qubits per joint, theta_j = 2*pi*k_j/2^b. There are N*b angle
qubits and K = 2^(N*b) configurations. N denotes the joint count; K is the
search size; M is the number of marked configurations.

`build_fk` constructs a reversible XOR lookup using X and multi-controlled X:

    U_FK |a>|p> = |a>|p XOR f(a)>

It preserves angles, is unitary for arbitrary position inputs, and is its own
inverse. Angle Hadamards followed by FK prepare the entangled state

    (1/sqrt(K)) * sum_a |a>|f(a)>

Each Grover iteration applies, in time order:

    O_target(position) -> FK_dagger -> D_theta(angles) -> FK

Here D_theta = 2|s><s| - I, with |s> uniform over all angle configurations.
The target phase oracle marks decoded positions within a Euclidean tolerance
of a Cartesian target. Its lookup depends on geometry, not inverse solutions.
Uncomputing FK before diffusion and recomputing afterward preserve the
correlation. Position is measured first, followed by angles. Ordinary
position-only diffusion is unsuitable, as shown by the retained counterexample
in the tests.

## Two simulation backends

`--simulator compressed` is the default. It stores the exact state

    sum_a amplitudes[a] * |a>|lookup[a]>

using K amplitudes and K position labels. Every complete Grover iteration
returns to this subspace, so its exact effect there is:

```python
amplitudes[marked] *= -1
amplitudes = 2 * amplitudes.mean() - amplitudes
```

The FK inverse and recomputation are accounted for by the labels. This is an
exact representation of the coherent circuit at complete-step boundaries,
with the correct joint Born probabilities. It cannot represent arbitrary
operations that leave the FK-correlated subspace, and it does not model noise.
The returned `FKGraphState` supports `conditional_angles(position_code)` for
explicit position projection and `to_statevector()` for small full registers.

`--simulator qiskit` evolves the actual gates on a full statevector. It is
limited to 20 logical qubits in this program. Tests compare both backends'
amplitudes for 1, 3, and 4 joints and for Cartesian and polar registers.
The three-joint, two-bits-per-joint example was also evolved gate by gate.

Compressed simulation uses O(K) storage, while the full statevector uses
O(2^(N*b + position_qubits)). Both remain exponential in the angle-register
size. The default limit is 1,048,576 configurations; `--max-configurations`
changes it explicitly. An eight-joint, b=2 example stores 65,536 compressed
amplitudes instead of 67,108,864 full amplitudes (about 1 GiB in complex128).

## Run

Python 3.13 on this machine already has Qiskit, NumPy, and Matplotlib.

```powershell
Set-Location 'C:\Users\parsa\Documents\ChatGPT\QMLR\robot_2d'
py -3.13 inverse_kinematics.py --joints 3 --target 1 0
py -3.13 inverse_kinematics.py --joints 3 --target 1 0 --simulator qiskit
py -3.13 inverse_kinematics.py --joints 3 --target 1 0 --coordinates polar
py -3.13 inverse_kinematics.py --joints 8 --target 1 1
py -3.13 inverse_kinematics.py --joints 3 --angle-bits 3 --fraction-bits 3 --target 1 0 --tolerance 0.1
py -3.13 -m unittest -v test_inverse_kinematics
```

In another environment, first install `requirements.txt` with pip.

```python
from inverse_kinematics import Problem, build_circuit, simulate

problem = Problem(n_joints=6, angle_bits=2, target=(1.0, 1.0))
state, report = simulate(problem, backend="compressed")
print(report["M"], report["success_probability"])
print(report["solutions"])
circuit = build_circuit(problem)
```

Additional options include `--iterations`, `--shots`, `--seed`,
`--polar-angle-bits`, `--max-reported-solutions`, and `--output-dir`.
The default target is (1,0) for odd joint counts and (1,1) for even counts,
which avoids an unreachable parity choice on the default 90-degree grid.
The default joint count remains 2.

Output folders under `output/` identify joint count, encoding, and simulator.
They contain `results.json`, a register circuit diagram, and an arm/amplification
plot. Actual Qiskit circuit text is automatically exported for at most 4096
configurations and 20 logical qubits. `--export-circuit` requests it explicitly;
`--no-export-circuit` skips it. Large gate lookups can be expensive even when
compressed simulation is manageable. Reports show up to 20 configurations
by default and always report the full solution count M. Plots show up to 8.
Earlier two-joint artifacts remain in `output/`.

## Fixed-angle-bit Cartesian zoom for two joints

`ik_cartesian_zoom_2r.py` reruns the Cartesian circuit over progressively
smaller joint-angle ranges, keeping `angle_bits`, the Cartesian register sizes,
and `K=2^(2*angle_bits)` fixed. Run from this folder:

```powershell
py -3.13 ik_cartesian_zoom_2r.py --target 0.2 1.8 --angle-bits 2 --zoom-depth 4 --threshold 0.05
py -3.13 -m unittest -v test_ik_cartesian_zoom_2r
```

The initial grid covers a full turn per joint. After amplification, the two
accepted angle-pair outcomes with the highest measurement frequencies above
`--probability-threshold` (alias `--threshold`, default 0.1) bound the next
grid. Frequencies divide each pair's count by **all shots**, before acceptance
postselection. These are complete angle pairs, not individual qubits. Ties use
the angle index; classical FK error does not rank candidates. A full-circle
range uses the shorter arc across zero when necessary. Restricted ranges
include both endpoints, so selected poses remain available. A shared joint
angle fixes that joint on later grids, without changing its qubit count.

`--zoom-depth N` requests the initial run plus up to N refinements. The program
stops early if fewer than two accepted outcomes exceed the threshold or the
bounds stop shrinking. In particular, the exact `(1,1)` target can stall between
its two IK branches. Zooming is a heuristic and can discard other branches.
Shot sampling can change the selected region; `--shots` and `--seed` control it.
`--selection-source probabilities` uses exact simulator probabilities for
deterministic diagnostics instead of measurement frequencies.

To start on off-grid targets, `--auto-tolerance` is enabled by default. It
minimally widens the decoded-position tolerance only if fewer than two grid
configurations match, then resets to the requested tolerance at the next zoom.
Every round reports the effective tolerance separately. `--no-auto-tolerance`
keeps the requested predicate strict. True FK error and whether the requested
true-position tolerance was met are reported separately; a widened predicate
does not establish that the target was reached. Fixed `--fraction-bits` also
limits the position oracle's precision as the angle spacing improves.

Outputs go to `output/cartesian_zoom_2r/` by default. The top-level
`results.json` records the full history and best diagnostic pose. Each
`zoom_00/`, `zoom_01/`, etc. contains its report, measured circuit text, and QASM.
Use `--output-dir` to keep separate runs.

This uses one bounded search per round to avoid additional branch searches.
Measurement-driven bounds need only a small classical controller and can use
hardware shot counts. The script remains a noiseless Qiskit simulation: FK
lookup construction, automatic solution counting for Grover iterations, and
optional tolerance widening still enumerate configurations classically. An
efficient reversible FK oracle and an unknown-solution-count search are needed
before claiming reduced classical dependence or a quantum speedup.

<a id="optional-webpage-visualization-for-two-joints"></a>

## Optional webpage visualization for planar joints

For three short presentation examples with both compressed and full-gate
commands, see [PRESENTATION_DEMOS.md](PRESENTATION_DEMOS.md). The
`presentation_demos.py` launcher provides two solutions, a folded arm, and
deliberate Grover overshoot, with a separate output folder for each backend.

Visualization is off by default. Add `--visualize` to either standalone
two-link example, or to `inverse_kinematics.py --joints N`. Two joints use the
torus. Larger runs smoothly expand the MuJoCo pane and show the same unit-link
arm with N joints, with full joint-angle vectors. Scroll over the arm or use
the pose arrows to browse every configuration whose probability exceeds 1%.
The torus color legend stays fixed at 0–100% across all steps. An ordinary run
or an explicit `--no-visualize` does not contact the webpage.

From the workspace root, start the local webpage server in one terminal:

```powershell
Set-Location 'C:\Users\parsa\Documents\ChatGPT\QMLR'
py -3.13 sphere/serve.py --no-browser --port 12783
```

Open `http://127.0.0.1:12783/` and click **Start Simulation**. In another
terminal at the workspace root, run either encoding:

```powershell
py -3.13 robot_2d/ik_cartesian_2r.py --visualize
py -3.13 robot_2d/ik_polar_2r.py --visualize
```

Click **Start Simulation** again before each new run. The simulator waits
up to 30 seconds for the page to be ready. Both examples default to two bits
per joint and the Cartesian target `(1,1)`, with two Grover steps. The general
planar simulator can use the same page through:

```powershell
py -3.13 robot_2d/inverse_kinematics.py --joints 2 --visualize
```

For manual playback, select **Pause after each step** on the webpage before
**Start Simulation**. The same CLI command now pauses at preparation (step 0)
and after each nonfinal Grover step. Click **Next step** to release one step,
or **Skip to end** to finish without further pauses or display delays. The
final step completes automatically. You can also toggle the pause option
during a run. Human pauses have no timeout; `--visualization-timeout` still
limits waiting for the page's initial ready session. The callback blocks
before the simulator evolves the next step, so this controls the simulation
itself instead of merely pausing the displayed animation. Automatic playback
remains the default. Restart `sphere/serve.py` after updating the server API
and refresh the webpage before using these controls.

The initial message sends `numBits=b`, `theta=joint 1`, and `phi=relative
joint 2`. Both angles are radians on the wire, including for the polar
endpoint encoding. The torus represents the two joint angles; it does not
represent endpoint polar coordinates. Initial angles are an exact analytic
reference pose that produces the requested Cartesian target. They position
the orange marker and do not determine the quantum oracle's accepted states.
Use `--visualization-angles THETA_DEG PHI_DEG` to choose another reference
pose; it must also produce `--target` for the two unit links.

After preparation (step 0) and every complete Grover step, the simulator
sends every angle pair with a numerically nonzero measurement probability,
including unsuccessful configurations. Probabilities are unconditional,
before position postselection. Grover usually amplifies good configurations
without eliminating bad ones: all 16 pairs remain measurable in the default
run. More opaque dots show higher relative probabilities: opacity is the
point's probability divided by the largest probability in the current
distribution. Initially every outcome is fully opaque. The target reference
stays opaque, and the cross-section uses the same scale. The page reports the
step and total acceptance probability. The default acceptance progresses
from 12.50% to 78.125% to 94.53125%. Completion retains the last distribution.
Reading simulator probabilities does not measure or collapse the simulated
state during the search.

**Probability heatmap** colors cells around the torus to make the distribution
easier to inspect. Its blue/cyan/yellow scale runs from zero to the current
largest unconditional probability, shown by the legend's percentage labels.
Cells correspond to the discrete joint-angle configurations and close at both
angular seams; they do not interpolate additional IK solutions. The dot
opacity rule and persistent target remain available alongside the heatmap.

Optional controls are `--visualization-url http://127.0.0.1:12783/`,
`--visualization-delay 1` (minimum seconds between updates), and
`--visualization-timeout 30` (seconds to wait for Start Simulation). The page
polls every 0.5 seconds; a delay below that can skip visible intermediate
frames even though every frame is sent. The page supports 1 through 6 bits
per joint and exactly two planar joints. Saved `results.json` includes
`visualization.frames`, with each frame's points, probabilities, and progress.
For the standalone scripts, HTTP and pacing time is excluded from the
statevector timing and recorded separately as `visualization_callback_seconds`.
If copying a standalone script elsewhere, include `web_visualization.py`
beside it when using visualization. The helper uses only the standard library.

## Read joint angles without rerunning the simulation

`get_joint_angles.py` prints a readable table from an existing `results.json`.
It needs only Python's standard library, so Qiskit is not loaded and no search
is rerun. The commands below assume the working directory shown above.

```powershell
py -3.13 get_joint_angles.py
py -3.13 get_joint_angles.py --encoding polar
py -3.13 get_joint_angles.py output/n_joints_3_cartesian_compressed/results.json
py -3.13 get_joint_angles.py --encoding polar --save
```

The first two commands read the standalone two-link Cartesian/polar results.
You can also supply a run directory instead of its JSON filename. `--save`
writes `joint_angles.txt` beside the JSON; readable summaries are already
provided for the existing saved planar runs. `--limit 0` prints every saved row.

The table labels every joint, gives angles in degrees, and shows observed shot
counts and the simulator probability conditional on an accepted position.
Planar joint angles are relative to the preceding link; joint 1 is relative to
the base +x direction. Angles cover `[0,360)`; 270 degrees is equivalent to -90.
Rows with zero shots are accepted configurations that were not observed.
If the JSON truncated its solution list, the reader cannot recover omitted
configurations. Increase `--max-reported-solutions` on a future N-joint run
if you need more configurations saved.

For Python callers, these functions do not run IK:

```python
from get_joint_angles import get_joint_angles, load_results, format_joint_angles

path = "output/two_joint_comparison/cartesian/results.json"
angles = get_joint_angles(path)  # [[0.0, 90.0], [90.0, 270.0]], in joint order
observed_angles = get_joint_angles(path, observed_only=True)
print(format_joint_angles(load_results(path)))
```

For the default two-link target `(1,1)`, K=16 configurations and M=2 accepted
configurations give **two Grover steps**, with 94.53125% acceptance probability.
In general, the code chooses `floor(pi/(4*asin(sqrt(M/K))))`, where
`K=2^(N*angle_bits)`. Additional iterations can reduce success after the first
maximum. Counting M by scanning the FK table is a demonstration convenience.

## Verified examples

For three joints, b=2, target (1,0), K=64 and M=9. Cartesian encoding uses
12 logical qubits; default polar encoding uses 13. This target is represented
exactly in both examples.

| Grover iterations | Success probability |
|---|---|
| 0 | 0.140625000 |
| 1 | 0.835510254 |
| 2 | 0.881654978 |

Conditioned on the target, each of the nine inverse configurations has
probability 1/9. Seed 7 and 4096 shots yielded 3633 accepted compressed shots
and 3631 accepted Qiskit shots. Frequencies differ because the samplers use
different basis orderings; exact probabilities agree.

For eight joints, b=2, target (1,1), K=65,536 and M=3920. Three Grover
iterations produced probability 0.975013615 and 3992 accepted shots out of
4096 in compressed simulation.

For M>0, alpha = asin(sqrt(M/K)), and P_r = sin^2((2*r+1)*alpha).
The iteration chooser uses r=floor(pi/(4*alpha)). M is counted classically
in this demonstration. Unknown counts in a larger search require counting
or an adaptive strategy. More iterations can reduce success. A grid with
no marked configurations produces an error for the automatic chooser.

## Cartesian or polar?

**Cartesian is the default recommendation for endpoint inverse kinematics.**
Both encodings contain two independent quantities. They require the same
Grover query count if they mark the same angle configurations.

Cartesian FK directly sums sine and cosine terms. With spacing
Delta=2^(-fraction_bits), encode each coordinate v in [-N,N] as
round(v/Delta)+N/Delta. Each coordinate requires

    q_c = ceil(log2(2*N/Delta + 1))

qubits. The Euclidean quantization bound is sqrt(2)*Delta/2. The default
90-degree joint grid gives integer Cartesian coordinates, which are encoded
exactly apart from floating-point roundoff.

Polar uses radius in [0,N] with spacing Delta and azimuth in [0,2*pi)
with 2^a cyclic bins. Its widths are

    q_r = ceil(log2(N/Delta + 1))
    q_phi = a

At radius r, angular error d_phi creates spatial error approximately
r*abs(d_phi). Uniform accuracy epsilon therefore needs angular spacing
O(epsilon/N), so the azimuth register grows as O(log(N/epsilon)), offsetting
the smaller radial range. Both fixed-width encodings use approximately
2*log2(N/epsilon) position qubits, up to constants and integer rounding.

The code automatically chooses a=ceil(log2(2*pi*N/Delta)), keeping the
worst-case tangential error at radius N below approximately Delta/2.
Its conservative polar quantization bound is

    Delta/2 + 2*N*sin(pi/(2*2^a))

This triangle-inequality bound is conservative. Tighter bounds or different
allocations of radial/angular precision can change small qubit differences.
The origin uses the canonical code (r=0,phi=0), and angles wrap modulo 2*pi.
Integer Cartesian positions need not have exactly representable polar radii.

For N=3 and three fractional bits, both implemented error bounds are below 0.1:

| Encoding | Position register widths | Position qubits | Error bound | FK lookup MCX gates |
|---|---|---|---|---|
| Cartesian | 6 + 6 | 12 | 0.088389 | 180 |
| Polar | 5 + 8 | 13 | 0.099316 | 240 |

The measured logical gate counts are in `output/encoding_comparison.json`.
They precede hardware decomposition and describe this lookup and precision
choice, not a general hardware benchmark or a minimum-qubit proof.

A scalable arithmetic FK oracle naturally accumulates Cartesian coordinates.
Producing full polar coordinates from those sums usually adds magnitude and
angle calculations, such as sqrt(x*x+y*y) and atan2(y,x). A matching Euclidean
position tolerance in polar coordinates satisfies

    d^2 = r^2 + r_target^2 - 2*r*r_target*cos(phi-phi_target) <= epsilon^2

so its reversible comparator can also require more arithmetic. Simple radial
and angular windows can be cheaper but define a different spatial tolerance.
Equality of fixed encoded bins is straightforward in either representation.

Polar can be preferable for naturally radial goals, such as an annulus, or
when an efficient FK oracle already outputs polar coordinates. A radius-only
constraint can compare squared radius and avoid sqrt and azimuth entirely.

## Precision and scope

An accepted decoded position within tolerance epsilon guarantees true FK
error no greater than epsilon plus the reported coordinate quantization
bound. Angle discretization is a separate restriction and can omit a
continuous inverse solution. Exact matching concerns encoded positions;
nonzero tolerance may be needed at higher resolution.

The 11 tests check arbitrary FK inputs and inverse, oracle signs, diffusion,
theory agreement, position projection, the position-only counterexample,
generalized FK, full-versus-compressed states, polar wrapping and origin,
geometric oracle enumeration, quantization, simulation limits, and many solutions.

The attached Otani et al. paper, Quantum computation for robot posture
optimization (Scientific Reports 15, 28508, 2025,
https://doi.org/10.1038/s41598-025-12109-0), obtains coordinates from qubit
expectation values and classical sums and optimizes angles classically.
It does not directly provide this coherent computational-basis oracle.

This code builds its FK lookup classically in O(N*K) work, and the compiled
lookup circuit grows with K. It demonstrates coherent Grover search without
establishing an end-to-end quantum speedup. A scalable quantum implementation
needs efficient reversible FK arithmetic, clean uncomputation, and an
inexpensive reversible position predicate.
