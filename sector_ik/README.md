# A reversible sector circuit for inverse kinematics

This Qiskit circuit takes three signed Cartesian numbers and writes one yaw and one pitch angle. Each new angle bit answers a geometric question about the target and the preceding bits. The default circuit implements its integer adders and comparators with Gidney temporary logical ANDs and measurement-assisted carry cleanup. It evaluates the geometry directly from the coordinate registers.

For the supplied $x=-0.3827,\ y=0.9239$, choose $z=2$ and the unit arm below. At seven fractional coordinate bits and five computed angle bits, the simulator returns **yaw `01010` ($5\pi/8$) and pitch `01000` ($\pi/2$)**. The forward endpoint of those angles is within $2.64\times10^{-5}$ link units of the supplied decimal target. The input lies close enough to two sector boundaries that changing the coordinate precision changes both words.

For a comparison with the original bit-by-bit proposal and an analytic CPU inverse, see [What the sector circuit contributes to two-joint IK](proposal_and_classical_ik.md). The [comparison of all three project implementations](project_comparison.md) tests the sector, planar, and spatial circuits on matched robot geometries.

## Run a simulation

From the repository root in PowerShell, use a Python environment with Qiskit 2.x. These runs were checked with Python 3.13 and Qiskit 2.5.2.

```powershell
python -m pip install -r .\sector_ik\requirements.txt
python -m sector_ik target --target -0.3827 0.9239 2 --fraction-bits 7 --prefix-bits 5
```

The default tail length is zero, so every ideal shot gives the same two words. For a simpler case on the coordinate grid, `python -m sector_ik target` prepares $(0,1,2)$ and returns $90^\circ$ for each joint. To compare against the saved Cuccaro circuit, run the same command with `--arithmetic cuccaro`. The original simulator also runs independently as `python -m sector_ik.legacy_cuccaro target`. [Saved implementation](legacy_cuccaro/arithmetic.py)

To try delayed measurement and leave one free low bit **on each angle**, run the following smaller circuit.

```powershell
python -m sector_ik delayed --coord-bits 3 --fraction-bits 0 --prefix-bits 3 --tail-bits 1 --postselect 0 1 2 --shots 8192 --seed 7
```

Here each exact position has probability $1/512$. This seeded run retained 14 shots. Both measured angles always started with `010` at the selected position, and all four pairs of tail bits occurred. Omit `--postselect` to see unfiltered joint samples. The code prints FK distances in link units, including the distance to the original target when the binary encoding changed it.

To export a measured circuit for a different input or resolution, append `--qasm my_circuit.qasm` to its command. The default full export includes the four-T gate definition, mid-circuit measurements, and conditional phase and reset corrections. Its execution requires a backend that supports this classical feedback. The Cuccaro export uses unitary arithmetic and terminal measurements. [Gidney full circuit](examples/two_joint.qasm) · [Saved Cuccaro full circuit](legacy_cuccaro/examples/two_joint.qasm) · [Nine-qubit quadrant example](examples/quadrant.qasm)

### Webpage and MuJoCo animation

Open `sphere/Start-Sphere.cmd` (after `sphere/Setup-MuJoCo.cmd` on a new machine),
open the printed URL, and click **Start Simulation**. Add `--visualize` to a
command above; use `--visualization-url http://127.0.0.1:PORT/` if needed.
For example:

```powershell
py -3.13 -m sector_ik target --target -0.3827 0.9239 2 --fraction-bits 7 --prefix-bits 5 --visualize
```

The page shows actual sampler checkpoints at preparation, completed yaw
extraction, and completed pitch extraction/cleanup. These are sector stages;
this circuit does not run Grover amplification. The MuJoCo arm uses the
yaw–pitch geometry below, preserves the requested Cartesian target, and shows
FK error. Its movable **Most frequent pose** panel ranks sampled frequencies,
with the lowest basis index resolving tied counts. Drag the heading to move
it; double-click or press Home while focused to restore its placement.

Enable **Pause after each step** before starting for manual progression.
**Next step** releases the current checkpoint; **Skip to end** removes pauses
and display pacing. Both arithmetic implementations support this. Target mode
with no free tail gives a deterministic final pair. Delayed mode shows sampled
angle marginals, conditioned on `--postselect` when supplied, with retained-shot
counts. Unconditioned runs have no target marker; zero retained shots show no
arm pose. Displayed sample frequencies are not exact statevector probabilities.

The optional page supports 1–6 total bits per angle (`prefix + tail`) and
accepts `--visualization-delay` and `--visualization-timeout`. Offline runs and
QASM gate sequences are unchanged. See the [webpage instructions](../sphere/README.md#reversible-sector-test-ik).

## Which arm is being inverted

The three unit distances alone leave the joint axes and zero poses open. Here the base-to-A link is a fixed vertical riser. Joint A rotates the horizontal A-to-B link about world $+z$, with absolute azimuth $\alpha$ measured from $+x$. Joint B pitches the final unit link upward in the radial–vertical plane, with $\beta=0$ pointing radially outward. Its plane coincides with world $yz$ when $\alpha=\pi/2$ and rotates with A. If mechanical yaw zero points along $+y$, subtract $\pi/2$ from the reported azimuth. Both joints have full travel. This is a two-degree-of-freedom arm in 3D.

![Unit-arm geometry and reversible IK register circuit](figures/architecture.png)

Writing $r$ for horizontal radius gives the forward equations

$$
r=1+\cos\beta,\qquad (x,y,z)=(r\cos\alpha,\ r\sin\alpha,\ 1+\sin\beta).
$$

Since $r\ge0$, $(x,y)$ directly supplies the yaw direction wherever $r>0$. For pitch let $s=z-1$. On the reachable surface,

$$
x^2+y^2+s^2=(1+\cos\beta)^2+\sin^2\beta=2+2\cos\beta .
$$

Thus the circuit can obtain a second direction proportional to $(\cos\beta,\sin\beta)$ using three squares, additions, and shifts. The same sector extractor operates on both directions. At the folded point $(0,0,1)$ any yaw is valid. The computed yaw prefix is set to zero there.

There are also unreachable inputs in the coordinate registers. For example $(1,1,1)$ is $2-\sqrt2$ link units from the workspace, yet its pitch direction computed below is $(0,0)$. The circuit assigns that direction angle zero. An output word alone cannot certify a solution. The simulator reports the reachability distance of the supplied or selected position and the FK error of the measured angles as **classical diagnostics**. Reachability and collision flags are outside this circuit. [Workspace, tolerances and singularities](feasibility.md)

## Numerical encoding

For each of $x,y,z$, use $w$ binary qubits, $F$ fractional bits, and scale $D=2^F$. If $q_0$ is the least significant qubit, the encoded physical coordinate is

$$
\frac{-2^{w-1}q_{w-1}+\sum_{j=0}^{w-2}2^j q_j}{D}.
$$

This signed two's-complement encoding gives a sign wire, exact comparisons, and equal physical units for all three axes. Numerical zero is unique. The CLI rounds a supplied coordinate to the nearest signed integer $X=\mathrm{round}(Dx)$, using ties to even, and rejects a supplied value outside the representable range. Loading a known classical word takes one X per set bit. An upstream circuit holding the same binary quantity can supply those wires directly. The default $w=F+3$ covers $[-4,4-1/D]$, including every endpoint of this arm. More fractional bits narrow the position cells independently of the number of angle bits.

From the three integer words $X,Y,Z$, the actual reversible pitch calculation forms

$$
T=Z-D,\qquad U=X^2+Y^2+T^2-2D^2,\qquad V=2DT .
$$

For an encoded position exactly on the arm surface, $(U,V)=2D^2(\cos\beta,\sin\beta)$. The common positive scale cancels in every sector test. The pitch calculation uses integer squares, additions and shifts. Mid-circuit measurements erase carry ancillas while the position and angle registers stay coherent. The height is sign-extended before subtraction. The cosine accumulator reserves a sign bit above its maximum positive magnitude. For $L=2^{w-1}$ its lower bound is $-2D^2$ and its upper bound is $2L^2+(L+D)^2-2D^2$. The sine word includes one extra height bit and $F+1$ low zeroes for the shift.

For either angle, read the displayed word from **most significant to least significant**. A word with $k$ decided bits and $p$ free low bits represents

$$
\theta=\sum_{j=0}^{k+p-1}b_j\frac{\pi}{2^j}
       =\frac{2\pi}{2^{k+p}}\,\mathrm{int}(b_0 b_1\ldots b_{k+p-1}).
$$

Thus the first decision has weight $\pi$, the next $\pi/2$, and so on. `01010` reads the same in reverse and conceals an ordering mismatch. For example `10000` means $\pi$ in the displayed convention. Qiskit wire 0 is the least significant physical wire of each register. `build_circuit` passes the high angle wires to the extractor in decision order and leaves the low $p$ wires in $|+\rangle$. With no tail, the reported angle is the nominal lower edge of its sector.

## Checking the proposed oracles

In the proposed diagonal matrices, `-Power[1, condition]` equals $-1$ on either truth value, which gives $-I$. Even with the intended $(-1)^{\rm condition}$, marking one of two possible answers gives $Z$ or $-Z$. They differ only by a global sign for fixed coordinates. Acting on $|+\rangle$ followed by the one-qubit Grover diffuser $2|+\rangle\langle+|-I=X$ leaves probabilities $(1/2,1/2)$ for either answer. If the marked answer depends coherently on the coordinates, that sign can become a coordinate-dependent phase, but the angle bit still has the same distribution. The regression suite runs both one-qubit cases in a statevector simulator.

Instead, compute the sector test $f$ reversibly and XOR its result into an angle bit prepared in $|0\rangle$. A phase formulation of the same operation is $H Z^{f} H |0\rangle=|f\rangle$. The first $H$ would put the output in $|+\rangle$ and the second would decode the conditional phase. The implementation compiles the equivalent controlled X directly into the arithmetic. Applying a controlled X to a digit already in $|+\rangle$ leaves it in $|+\rangle$.

For the geometric tests, let $(u,v)$ be the signed input direction, let $\phi=\operatorname{atan2}(v,u)\bmod 2\pi$, and use sectors closed on the lower edge and open on the upper edge. The zero direction receives all-zero decided bits. For a **nonzero** direction, after $j$ bits with prefix value $i$, the current sector starts at $2\pi i/2^j$ and its midpoint is $\gamma=(2i+1)\pi/2^j$. For $j\ge1$ the next bit is one on the counterclockwise side of that ray, including the midpoint. The cross product is $v\cos\gamma-u\sin\gamma$. Its sign identifies the side **within this prefix**. Dividing by $\cos\gamma$ reverses the inequality for negative cosine and is undefined for vertical rays. The implementation avoids division.

| Decision | Test used by the circuit |
| --- | --- |
| $b_0$, weight $\pi$ | One when $v<0$ or when $v=0$ and $u<0$. This includes the negative horizontal axis at $\pi$. |
| $b_1$, weight $\pi/2$ | $[u<0]\mathbin{\mathrm{XOR}} b_0\mathbin{\mathrm{XOR}} [u=0\ \mathrm{and}\ v>0]$. An $x$-sign test alone would mislabel the lower half-plane. |
| $b_2$, weight $\pi/4$ | Rotate the point back by its quadrant. For even quadrant number use $(a,b)=(\lvert u\rvert,\lvert v\rvert)$, and for odd quadrant number swap the two magnitudes. Write $[b\ge a]$. This gives the correct sense of the diagonal in each quadrant. |
| $b_3$, weight $\pi/8$ | With coefficient precision $P=7$, use $[128b\ge53a]$ when $b_2=0$, or $[53b\ge128a]$ when $b_2=1$. These are the two different midpoint rays of the normalized quadrant. |
| Later bits | The previously computed local prefix selects a new pair $(C,S)$ and the circuit writes $[Cb\ge Sa]$. At the next level the four rays in order are $(128,25),(64,43),(43,64),(25,128)$ for $P=7$. |

Square brackets in this table denote Boolean values. For the exact direction $5\pi/8$ the first five decisions are `0, 1, 0, 1, 0`. The successive nominal intervals in degrees are $[0,180)$, $[90,180)$, $[90,135)$, $[112.5,135)$, and $[112.5,123.75)$. The exact direction lies on the lower edge of the last two intervals. A point exactly on an implemented rational ray goes to its counterclockwise child.

![First-quadrant rays and the saved Cuccaro comparator](figures/sector_oracle.png)

The sector boundaries in the figure apply to both implementations. The lower gate diagram depicts the saved Cuccaro majority ripple. The default comparator uses the carry construction below.

### How the oracle becomes gates

* **Select the ray.** Quadrant signs, zero tests, and a controlled swap bring the vector into the first quadrant. Only the first-quadrant refinements require slope constants. To synthesize a non-diagonal ray, reflect its angle across $\pi/4$ when needed, round $2^P\tan\gamma_{\rm folded}$, and restore the reflection by exchanging components. Common factors of two are removed. This compile-time list depends only on angle and coefficient resolution. The circuit supports superposed targets with the same gates and the same constants. It rejects a precision at which adjacent cuts coincide or cross.
* **Build the products.** The diagonal uses the magnitudes directly. For other cuts one coefficient is a power of two, so that side is a wiring shift with zero padding. For the other side, `53` for example is `32 + 16 + 4 + 1`. CNOT copies one shifted word and ripple adders accumulate the other terms into a clean register.
* **Write the digit.** For unsigned equally wide products $L=Cb$ and $R=Sa$, the default comparator ripples the carry of $\overline L+R$ with carry-in zero. The carry-out is one exactly when $R>L$. Its complement therefore flips the output for $L\ge R$, including equality, when the prefix matches. The operands and temporary products are restored after the digit is written.
* **Compute both joints.** Extract yaw from $(X,Y)$. Compute $(U,V)$ using signed schoolbook squares, ripple addition, and a shift. Extract pitch, then subtract the square contributions and restore the scratch. The squared bit products, controlled swaps and prefix logic also contribute ordinary Toffolis to the complete circuit.

### How the carry measurement works

For two input bits $a,b$ and incoming carry $c$, the outgoing carry is $c\mathbin{\oplus}[(a\mathbin{\oplus}c)\mathbin{\land}(b\mathbin{\oplus}c)]$. A clean ancilla stores the AND using four T or T-dagger gates and Clifford gates. A CNOT supplies the final XOR. An $n$-bit modular sum needs $n-1$ such stages. The comparator needs $n$ because it uses the carry out of the most significant bit.

When a carry is no longer needed, the circuit restores its AND form $t=u\mathbin{\land}v$ and measures $t$ in the X basis. Outcome $m$ is uniformly random and contributes phase $(-1)^{muv}$. For $m=1$ a classically controlled CZ on $u,v$ cancels that phase and a classically controlled X resets the measured wire. For $m=0$ the wire is already zero. Each branch implements the same logical arithmetic on the data. All erasures share a single classical result bit. [Gidney, *Halving the cost of quantum addition*](https://doi.org/10.22331/q-2018-06-18-74) · [Temporary AND gates](gidney.py)

The $53/128$ cut is at $22.492612^\circ$, about $0.007388^\circ$ below $22.5^\circ$. Its mirror is at $67.507388^\circ$. Across all cuts at $k=5,P=7$, the largest angular displacement is $0.198543^\circ$. With a common slope denominator $2^P$, the rounded cut displacement is bounded by $2^{-P-1}$ radians up to floating-point error in synthesizing constants. Away from those boundary neighborhoods the prefix agrees with the ideal-sector floor for the **encoded** vector. With $P=7$, the rays remain distinct through $k=9$ and the compiler rejects $k=10$. At high resolution this explicit tree grows exponentially in the number of prefix bits. [Hardware and scaling](feasibility.md)

## What measuring the registers does

Write $F_A(c),F_B(c)$ for the two computed prefixes of coordinate word triple $c$. For a uniform input and $p$ free bits per joint, the ideal data state immediately before terminal readout, after the carry corrections and suppressing the clean scratch, is

$$
2^{-(3w+2p)/2}\sum_{c,t_A,t_B}
 |c\rangle\,|F_A(c)\,t_A\rangle\,|F_B(c)\,t_B\rangle .
$$

The $t$ strings concatenate onto their respective prefixes. Measuring the coordinates samples a random $c$. Conditional on that result, measuring the angles returns precisely those two prefixes and independent, uniform suffixes. The coordinate and angle measurements commute, so reading all five registers in one shot gives the same joint distribution. Selecting a chosen target from this experiment is postselection. For a known target, preparing its three code words in the first place makes its readout probability one. Neither preparation requires a physical action propagating back through time.

The free tails define positions inside the *reported nominal bin*. When a real-valued cut has been approximated, that bin's nominal boundary can differ slightly from the implemented decision boundary. No obstacle or preference enters the suffix distribution.

## How the simulator runs the circuit

| File | Responsibility |
| --- | --- |
| [circuit.py](circuit.py) | Fixed-point encoding, coordinate and angle registers, target or uniform preparation, call to the IK evaluator, and terminal measurements. |
| [arithmetic.py](arithmetic.py) | Gidney ripple addition/subtraction, unsigned comparison, constant adders, clean ancilla pools, and many-control toggles. |
| [gidney.py](gidney.py) | Four-T temporary AND and its X-basis measurement with two conditional Clifford corrections. |
| [sectors.py](sectors.py) | Ray constants, quadrant logic, prefix controls, shift-and-add products, comparison carry, and uncomputation. `append_angle` can also be used on its own. |
| [arm.py](arm.py) | Reversible integer pitch geometry, two angle extractions, and independent classical FK and reachability diagnostics. |
| [simulator.py](simulator.py) | Executes the emitted Qiskit instruction stream for many shots. One Python integer stores the values of one wire across all shots. XOR implements X and CNOT updates, and AND followed by XOR implements Toffoli. |
| [__main__.py](__main__.py) | Command-line modes, joint outcome counts, optional postselection, resource counts, endpoint errors, and OpenQASM export. |
| [test_sector_ik.py](test_sector_ik.py) | Hand-solvable poses, entire small signed grid, boundary and symmetry tests, delayed correlations, QASM readback, and independent Qiskit statevector tests. |
| [test_gidney.py](test_gidney.py) | Independent statevector evolution and projection through the explicit measurement branches of the AND, add/subtract, increment/decrement and comparator. |

The shot simulator samples each H on a fresh zero wire at preparation and propagates the emitted integer logic through the resulting basis paths. For a temporary AND it checks the gate definition and clean target. At erasure it checks the AND relation and the exact H, measurement, and classical corrections. Since both possible records produce identical data, it sums over the unobserved records analytically. The sampler returns the ideal **joint coordinate and angle distribution**, with finite-shot fluctuations, and checks that scratch is zero at readout. Independent small statevector tests evolve each native measurement branch with its actual phase and compare the surviving amplitudes to ideal arithmetic for superposed inputs. [Shot sampler](simulator.py) · [Branch tests](test_gidney.py)

## Measured examples and checks

Both circuits have identical target, precision, output convention and zero free bits for each pair of rows. Each temporary AND in this table also incurs one mid-circuit measurement. The T/T-dagger estimate charges seven gates per exact CCX and four per temporary AND under the stated Clifford+T decompositions. Feedback operations are Clifford. The instruction depth counts one layer for a composite instruction when schedulable, with Qiskit accounting for wire and classical dependencies. Device measurement, feedback latency and routing require a hardware schedule.

| Target and $(w,F,k)$, $P=7$ | Arithmetic | Logical qubits | Exact CCX | Temporary AND | Estimated T/T-dagger | Instruction depth |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| $(0,1,2)$, $(3,0,2)$ | Cuccaro | 33 | 272 | 0 | 1,904 | 495 |
| | Gidney | 38 | 104 | 84 | 1,064 | 739 |
| $(0,1,2)$, $(4,1,4)$ | Cuccaro | 82 | 1,104 | 0 | 7,728 | 2,285 |
| | Gidney | 97 | 202 | 451 | 3,218 | 3,893 |
| $(-0.3827,0.9239,2)$, $(10,7,5)$ | Cuccaro | 174 | 5,334 | 0 | 37,338 | 10,965 |
| | Gidney | 201 | 900 | 2,217 | 15,168 | 19,581 |
| Same decimal target, $(11,8,5)$ | Cuccaro | 189 | 6,010 | 0 | 42,070 | 12,266 |
| | Gidney | 218 | 1,054 | 2,478 | 17,290 | 21,920 |

For the seven-fractional-bit example, even counting each temporary AND as one nonlinear operation gives $900+2{,}217=3{,}117$ such operations versus 5,334 exact Toffolis. The estimated T count drops 59.4%, with 27 additional logical qubits, 2,217 carry measurements and two conditional operations per measurement. Re-run the Cuccaro or Gidney CLI with the matching parameters to inspect each circuit.

Both versions return yaw/pitch `01`/`01` and `0100`/`0100` on the two $(0,1,2)$ cases. The decimal target gives `01010`/`01000` at $F=7$ and `01001`/`00111` at $F=8$. The encoded XY numerator pair changes from $(-49,118)$ to $(-98,237)$, crossing the synthesized yaw cut near $112.5^\circ$. The decoded horizontal radius also moves just above 1, taking the pitch below $90^\circ$.

The nine-qubit export isolates the first two yaw bits on an equal superposition of two signed two-bit coordinates. It has six data/output wires and three scratch wires. With Qiskit 2.5.2, optimization level 1, seed 7, and the `rz, sx, x, cx` basis, it compiles to 51 CNOTs and depth 83 on all-to-all connectivity. On a bidirectional nine-qubit line it takes 126 CNOTs and depth 168. Both figures include readout of the six data/output wires. The example provides a smaller hardware experiment for checking the measured coordinate–quadrant correlations. These are compiler and ideal-simulator results. [Nine-qubit circuit](examples/quadrant.qasm) · [Gate-by-gate drawing](figures/quadrant_gates.txt)

```powershell
python -m unittest -v sector_ik.test_sector_ik sector_ik.test_gidney
```

For workspace errors, lack of a demonstrated speedup, moving obstacles, and the different inverse problem posed by a seven-joint Franka, see the [separate feasibility report](feasibility.md).
