# What the sector circuit contributes to two-joint IK

The part of the proposal that carries over most directly is the **geometric question for each angle bit**. Once the circuit knows the current angular sector, it can ask which side of the next dividing ray contains the target. For a robot controlled from one known Cartesian target, the classical inverse returns continuous angles with one distance calculation and two angle calculations. The reason to implement the sector calculation on qubits is to make those joint-angle bits available *inside* a larger quantum calculation.

## What it does well

**It calculates both joints from numerical coordinates.** The implemented arm has a unit vertical base riser, a unit horizontal link that yaws through angle $A$, and a final unit link that pitches through $B$. Write $r=\sqrt{x^2+y^2}$ and $s=z-1$. Its forward equations give $r=1+\cos B$ and $s=\sin B$. On the reachable surface, $x^2+y^2+s^2-2=2\cos B$. The circuit can therefore extract yaw from the direction $(x,y)$ and pitch from $(x^2+y^2+s^2-2,\,2s)$. The same sector routine handles both joints. Squaring, shifting, and comparing fixed-point integers avoid a square root or trigonometric evaluation on quantum data. The compiler calculates the dividing rays once per precision setting. [Arm geometry](arm.py) · [Sector construction](sectors.py)

**It preserves a useful quantum state.** Suppose an earlier calculation prepares two targets in superposition. This solver can attach the corresponding yaw and pitch to each target, erase its temporary arithmetic, and leave both branches available to subsequent gates. The Gidney backend measures carry ancillas and uses the outcomes to correct their phases on the data. A later circuit could mark a branch whose pitch exceeds a joint limit. Erasing the angles after that mark would require a logical uncomputation designed for dynamic circuits, or the adjoint of the saved unitary Cuccaro evaluator. Reading out the current simulator gives one target–angle sample. A benefit from interference would require implementing and evaluating that later computation.

**Its output is reproducible at a specified precision.** Axis and diagonal decisions are exact. Each rational dividing ray has an explicit tie rule. For a known target with zero free low bits, every ideal shot gives the same two angle words. The tests compare both words against an independent full-circle sector calculation for all 4,096 triples on a four-bit coordinate grid. That checks the bit logic, input preservation, and cleanup even for inputs outside the robot’s workspace. Physical endpoint accuracy is a separate quantity measured with forward kinematics. [Verification tests](test_sector_ik.py)

## How it differs from your proposal

| Your proposal | Behavior of the implemented circuit |
| --- | --- |
| Prepare each angle bit with H and use a one-qubit Grover oracle to choose its value. | The two intended phase marks for a single bit are $Z$ and $-Z$. Starting from $\lvert+\rangle$, the usual one-qubit Grover step leaves both measurement probabilities at one half. The implemented circuit initializes decided bits to zero, computes the geometric predicate, and XORs it into the next bit. |
| Split each region using coordinate signs, magnitudes, and a simple slope such as $53/128$. | The earlier bits select the midpoint ray. After rotating into a common quadrant with coordinates $(a,b)$, one half uses $128b\ge53a$ and the other uses $53b\ge128a$. This preserves your integer approximation and handles the mirrored sector, axes, and ties. |
| Leave the numerical encoding of $\chi$ open and measure a chosen target after preparing all positions with H. | Each coordinate is a signed binary number with a fixed scale. A known target can be prepared directly. Uniform preparation produces a random target with correlated angles. Selecting one specified triple afterwards succeeds with probability $2^{-3w}$ per shot for $w$ bits per coordinate. At the ten-bit width of the worked example, one hit takes about 1.07 billion shots on average. |
| Leave trailing angle bits free for possible obstacle avoidance. | This feature is retained. Each joint can sample uniformly among fine-grid values within its reported coarse bin. A clearance calculation would have to examine those candidates and their link positions for this to favor collision-free poses. |

The choice of a radial–vertical pitch plane is an explicit modeling assumption. It rotates with yaw and coincides with world $yz$ at $A=90^\circ$. It supplies the geometry needed to turn the proposal’s single-angle example into a complete two-joint inverse. [Original circuit analysis and schematic](README.md)

## What classical IK returns for the same arm

A CPU can evaluate yaw and pitch directly from the horizontal radius $r$ and height offset $s$, wrapping both angles to $[0,2\pi)$.

$$
A=\operatorname{atan2}(y,x),\qquad
B=\operatorname{atan2}(s,r-1).
$$

On a reachable target the vector $(r-1,s)$ has length one and points in the pitch direction. For an unreachable target, using that same direction projects onto the nearest point of the unit circle in the radial–height plane. The minimum possible endpoint error is $\big|\sqrt{(r-1)^2+s^2}-1\big|$. At $r=0$ yaw is arbitrary. At $(r,s)=(1,0)$ every pitch is equally close. These formulas describe this yaw–pitch mechanism. The common planar two-link arm has two parallel joint axes and generally admits two elbow branches.

There are two useful precision comparisons. A CPU can evaluate the continuous inverse and round its output to the same angular grid. Alternatively, it can run the circuit’s **identical** integer pitch formula, rational rays, tie rules, and bit order. The latter reproduces every ideal decided bit, including on unreachable inputs. The continuous inverse and the circuit can give different bins because their pitch formulas agree on the reachable surface and the circuit approximates some ray angles.

### Your target under both methods

For $(-0.3827,0.9239,2)$, five decided bits give $11.25^\circ$ bins. The circuit used seven fractional slope bits and zero free angle bits. All errors below are Euclidean distances from the FK of the returned angles to the **original decimal target**, in unit-link lengths.

| Method | Yaw | Pitch | Endpoint error |
| --- | ---: | ---: | ---: |
| Continuous classical inverse on the supplied decimals | 112.500428° | 89.998553° | $3.19\times10^{-10}$ |
| Circuit with seven fractional coordinate bits | 112.5° | 90° | 0.00002633 |
| Circuit with eight fractional coordinate bits | 101.25° | 78.75° | 0.290432 |

At seven fractional bits the decoded $x,y$ are $(-49,118)/128$. The continuous inverse on those *same coordinates* gives $(112.550875^\circ,90.103256^\circ)$. At eight bits the pair is $(-98,237)/256$, giving $(112.465198^\circ,89.896493^\circ)$. Flooring those two continuous answers to the circuit’s $11.25^\circ$ grid reproduces both circuit rows. The large jump in endpoint error occurs because **both angles cross bin boundaries**. It occurs in a classical implementation of this rounding policy too.

The example is unusually close to two boundaries. For an interior reachable target generated at $(37^\circ,52^\circ)$, the continuous inverse recovers the generating angles to floating-point precision. At seven fractional coordinate bits, both the circuit and the classical inverse floored on the same decoded input give $(33.75^\circ,45^\circ)$, with endpoint error 0.154206. For the exactly encodable **unreachable** position $(1,0,1.5)$ the distinction is geometric. The classical nearest pose has pitch $90^\circ$ and error 0.5. The circuit gives pitch $123.75^\circ$ and error 0.646939. A deterministic angle word therefore still needs an endpoint-tolerance check.

## Computational cost and practical use

On the laptop, the continuous inverse took a median **0.529 microseconds per target** in a batched Python benchmark. The seven trial averages ranged from 0.502 to 1.714 microseconds. On Windows with CPython 3.13.7, each trial solved 4,096 reachable positions 64 times, with one warm-up batch. The generating yaw and pitch were independently spaced at the 64 midpoint angles of a full turn. The timed function used one `math.hypot` and two `math.atan2` calls, wrapped the angles, and stored the returned pairs. Target generation and imports occurred before timing.

For the seven-fractional-bit decimal example, the saved Cuccaro backend uses **174 logical qubits, 5,334 Toffolis, and 10,212 CNOTs** before native-gate decomposition. Its logical depth is 10,965 including preparation and measurement. The Gidney backend uses 201 qubits, 900 full Toffolis, and 2,217 four-T temporary ANDs with measured erasure. These are ideal circuit resources. No device runtime was measured, so the CPU time and gate counts answer different questions. [Circuit resource table](README.md#measured-examples-and-checks)

The CPU can also use your sector method directly. With the ray constants prepared, it follows one branch per bit, using $O(k)$ comparisons for a $k$-bit angle. The implemented coherent circuit contains the alternatives for every prefix, totaling $2^{k-2}-1$ first-quadrant ray comparisons per joint for $k\ge3$, in addition to quadrant logic and arithmetic. For a single classical target the closed form already supplies a high-accuracy pose without a search or a lookup table. For a target already held in quantum registers, the sector circuit leaves each candidate coherently paired with its pose for a later operation.
