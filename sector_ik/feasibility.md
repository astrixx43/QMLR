# Feasibility and extension to larger arms

The circuit solves a position-only inverse for a specific two-revolute-joint arm. A downstream quantum circuit can use the computed joint-angle prefixes while the coordinates are still coherent. For a single classical target, a laptop can evaluate the same inverse using two calls to `atan2` and a few arithmetic operations.

## What delayed measurement costs

Suppose the three coordinate registers each have $w$ qubits. Hadamards give every encoded target probability $2^{-3w}$. Computing both angles reversibly leaves those probabilities unchanged. Measuring the angles and coordinates together gives one correlated sample. To select a *particular* target after running the uniform circuit, repeated independent shots require an average of $2^{3w}$ shots for one match. Eight bits per coordinate gives 16,777,216 shots on average. For a set of $L$ acceptable coordinate triples the probability is $L/2^{3w}$. A simulator that evaluates a chosen conditional branch sidesteps this sampling cost on its host.

For a known target, load its binary coordinate words into the input qubits. Every ideal shot then has the requested coordinates. An upstream quantum calculation could instead supply a superposition whose amplitudes concentrate on useful targets. Reading out all its angle results still requires repeated state preparation and measurement.

With one marked value, the two possible one-qubit equality phase oracles are $Z$ and $-Z$. Applied to the equal superposition, either produces $|-\rangle$ up to sign. The single-qubit Grover diffuser $X$ leaves the two measurement probabilities at one half. If the marked value depends on a coherent coordinate register, the relative signs may affect that register. The angle qubit still factors out. Writing the computed comparison bit by a reversible XOR gives the desired output correlation directly.

## Which targets the two-joint geometry can reach

Write $r=\sqrt{x^2+y^2}$ and $s=z-1$ in unit-link lengths. A reachable point satisfies

$$
(r-1)^2+s^2=1,\qquad r=1+\cos B,\qquad s=\sin B.
$$

The endpoint sweeps a surface in three-dimensional space. For a target and a freely rotating yaw, its exact Euclidean distance to that surface is

$$
d_{\rm surface}=\left|\sqrt{(r-1)^2+s^2}-1\right|.
$$

To obtain the distance, choose the target's azimuth and find the nearest point on the unit circle centered at $(1,0)$ in the radial-height plane. Rotating this circle about the vertical axis generates the entire workspace. The distance remains valid on the axis, where any azimuth can be used.

On the surface, $r^2+s^2-2=2\cos B$. This identity saves a square root in the gate circuit. Away from the surface, taking the direction of $(r^2+s^2-2,\,2s)$ defines an angle without establishing reachability or minimizing endpoint error. At $(1,1,1)$ both components vanish, although the coordinate lies $2-\sqrt{2}$ from the surface. At the reachable point $(0,0,1)$ the pitch is $\pi$ and every yaw is valid. Returning a conventional zero yaw there gives a reproducible output. Close to this point, small coordinate changes can produce large changes in yaw. A robot tracking a trajectory may need to preserve its previous yaw through this singularity.

With nearest rounding and coordinate spacing $h$, a continuous target and its encoded representative can differ by up to $\sqrt{3}\,h/2$, assuming both are in range. A rounded sample farther than this bound from the surface cannot represent a reachable original target under this encoding. To check whether a particular measured pose meets an endpoint tolerance, evaluate its forward position and compare it with the requested target.

A future coherent validity bit for *exactly on-surface grid points* could compare $U^2+V^2$ against $4D^4$, using the pitch words and coordinate scale defined in the circuit guide. Equality is equivalent to the workspace equation here because $r\ge0$ and $1+\cos B\ge0$. Strict equality would reject many rounded reachable targets. For a physical tolerance, specify the admissible endpoint distance and bound the effect of coordinate rounding before synthesizing the predicate.

## Precision, free angle bits, and obstacles

| Source | Observable effect |
| --- | --- |
| Coordinate rounding | A nearby integer vector can lie across a sector boundary. The supplied decimal pair has azimuth $112.500428^\circ$. Rounding to eight fractional bits gives $(-98,237)/256$, whose azimuth is $112.465198^\circ$. A floor-encoded angle can move one bin. |
| Sector coefficients | $53/128$ gives a ray at $22.492612^\circ$, about $0.007388^\circ$ below $\pi/8$. With $P$ fractional coefficient bits, nearest rounding of a reduced slope in $[0,1]$ shifts its ray by at most $2^{-P-1}$ radians because the derivative of $\arctan$ is at most one. |
| Angle prefix and free suffix | With $k$ computed prefix bits, a coarse sector spans $\Delta=2\pi/2^k$. With $p$ free bits, a measurement adds one of $2^p$ equally spaced offsets from zero through $(1-2^{-p})\Delta$ to its lower edge. Increasing $p$ adds sample positions within that sector. |

Free suffix qubits remain independent of each other, the coordinates, and obstacle geometry. Their distribution is uniform over fine-grid positions inside a coarse sector, so near an edge it generally has a nonzero mean offset from the requested angle. For the unit model a yaw error $\delta A$ moves the endpoint at local speed $r\le 2$ per radian, and a pitch error $\delta B$ moves it at unit speed per radian. These two velocity directions are orthogonal. Integrating along a straight path in joint angles bounds endpoint displacement by $\sqrt{4(\delta A)^2+(\delta B)^2}$ for errors in radians. A candidate within endpoint tolerance can still put an intermediate link inside an obstacle. Obstacle avoidance needs an explicit link-clearance predicate, joint limits, and, for a moving arm, a check on the path between poses. Measurement with rejection or amplitude amplification can then select among candidates that pass.

## Gate cost and hardware

The saved Cuccaro decimal-target circuit uses 174 logical qubits and 5,334 Toffolis for five decided bits per joint at seven fractional coordinate bits. It also uses 10,212 CNOTs. A direct six-CNOT decomposition of each Toffoli gives 42,216 CNOTs before cancellations or routing. The default Gidney circuit uses 201 qubits, 900 full Toffolis, and 2,217 temporary ANDs. Each AND uses four T gates to compute and one mid-circuit measurement with classical feed-forward to erase. The isolated two-bit yaw experiment occupies nine qubits. On a bidirectional line it compiles to 126 CNOTs at depth 168. It offers a way to measure how often a device returns the correct quadrant conditioned on the measured coordinates. [Cuccaro OpenQASM](legacy_cuccaro/examples/two_joint.qasm) · [Gidney OpenQASM](examples/two_joint.qasm) · [Nine-qubit quadrant OpenQASM](examples/quadrant.qasm)

The input and output alone occupy $3w+2(k+p)$ qubits for equal-width coordinates and equal joint resolutions. Reversible products, carries, signed comparisons, and scratch for uncomputation add qubits and depth. Squaring a $w$-bit word by elementary bit products already has a quadratic number of bit pairs before accumulation. Exact three-qubit Toffoli gates on a backend with only one- and two-qubit native gates need a decomposition. Routing distant qubits can increase the cost again.

Reusing rotated first-quadrant comparisons removes duplicate cuts in the other quadrants. For $k\ge3$ prefix bits, a fully unrolled first-quadrant decision tree still has $2^{k-2}-1$ internal rays. A basis input follows one branch, while a gate circuit supporting coherent inputs must implement all the controlled alternatives in that design. At higher precision, a reversible vectoring CORDIC with a sequence of shifts, additions, and sign decisions is a candidate to benchmark. Its internal precision, approximation error, and cleanup cost must be included in a comparison.

A gate count or ideal simulation gives no device success rate. For deployment, compare routed two-qubit count and depth for a named device, its usable qubit count and error rates, and measured joint probabilities and endpoint errors. Fast classical simulation of a basis input is possible because the arithmetic uses classical reversible gates. It provides a practical verification method. A claim of practical IK acceleration would require matched endpoint tolerances, success probabilities, constraints, and total runtime across classical and quantum implementations.

## Beyond two joints

The yaw-pitch construction works because the geometry supplies two explicit directions, one for each joint. A general serial chain couples the joints. For example, a planar two-unit-link arm can reach $(1,1)$ with $(0,\pi/2)$ or $(\pi/2,-\pi/2)$. Combining the shoulder of the first solution with the elbow of the second yields $(1,-1)$. A circuit returning multiple inverse solutions must preserve the correlation between **whole joint vectors**. Independent bit or joint choices can generate invalid poses.

For a seven-joint Franka arm, position alone generically leaves four local degrees of freedom at rank three. A full position-and-orientation target generically leaves one at rank six. Joint limits, obstacles, singularities, and a preferred posture change the feasible set. Three coordinate words cannot specify a desired tool orientation. Options for extending the circuit depend on the intended task.

| Task | Construction and comparison |
| --- | --- |
| An arm with a known analytic inverse | Implement the geometric identities reversibly, keep an explicit branch register where there are several solutions, and check joint limits and FK residuals. Benchmark against the same analytic inverse on a CPU. |
| A redundant arm following a trajectory | Specify posture or continuity objectives, joint limits, and if needed an orientation input. Damped least-squares Jacobian IK or constrained numerical optimization with the previous posture as a seed gives a practical classical baseline. |
| A coherent search with coupled constraints | Put candidate **joint vectors** in superposition, compute forward kinematics and link constraints reversibly, mark candidates within tolerance, and uncompute scratch. With $N$ grid candidates and $M>0$ acceptable candidates, ideal amplitude amplification has query cost of order $\sqrt{N/M}$ under suitable iteration selection. Each query still pays for arithmetic and uncomputation. Compare end-to-end cost with analytic, numerical, and structured classical search. A grid with $b$ bits on each of $J$ joints has $N=2^{bJ}$. |
