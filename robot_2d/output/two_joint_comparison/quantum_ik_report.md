# Quantum inverse kinematics: two unit-length links

23 October 2026

## 1. Quantum inverse kinematics

Two unit-length links | Cartesian and polar circuits | 23 October 2026

> Both coherent circuits work on the stated discrete example. Neither lookup-based implementation demonstrates an end-to-end advantage over classical inverse kinematics.

The experiment prepares 16 joint-angle configurations, computes their positions coherently, marks positions near (1,1), and uses two Grover iterations. Both encodings reach ideal success probability 121/128 = 94.53125%. An accepted position measurement leaves equal conditional probabilities for (0°,90°) and (90°,270°). A run returns one configuration; it does not reveal every solution.

![Figure 1. The two exact arm configurations and the independently verified Grover success probabilities.](figures/solutions_and_success.png)

Figure 1. The two exact arm configurations and the independently verified Grover success probabilities.

| Default experiment | Cartesian | Polar |
| --- | --- | --- |
| Angle / position / total qubits | 4 / 10 / 14 | 4 / 10 / 14 |
| Full statevector payload | 256 KiB | 256 KiB |
| Actual maximum FK encoding error | < 5 × 10⁻¹⁶ | 0.0857864 |
| Compiled CX / circuit depth | 5,148 / 12,865 | 5,408 / 13,143 |

### What this report establishes

The files implement a reversible finite-precision FK oracle, the correct amplitude-amplification reflection, and position-then-angle readout. Resource measurements describe a noiseless Qiskit simulation on a local CPU. The most useful next experiment is to replace exponential lookups with reversible arithmetic, then evaluate structured constrained IK against strong classical solvers.

The attached paper [1] uses qubit posture/expectation-value FK with classical coordinate summation and classical COBYLA optimization (pp. 4-5). That method is distinct from the coherent binary FK oracle needed here. Its hardware results do not validate this new Grover construction or establish its speedup.

## 2. The corrected circuit

Reversible FK preserves angle labels; interference acts on configurations

A single arbitrary qubit is insufficient for two independently readable joint angles at chosen precision. Here |θ⟩ is a four-qubit binary register: two bits per relative angle. The position register |p⟩ is ten qubits. All registers begin in |0⟩. The finite grid is θj = 2πkj/4, kj ∈ {0,1,2,3}.

x = cos θ₁ + cos(θ₁ + θ₂)       y = sin θ₁ + sin(θ₁ + θ₂)

U_FK |a⟩|p⟩ = |a⟩|p ⊕ f(a)⟩       O_t |p⟩ = (−1)^g(p) |p⟩

f(a) is a rounded binary position label. Keeping a makes many-to-one FK reversible; XOR defines a valid unitary even for nonzero position inputs. The predicate g accepts a decoded position within Euclidean tolerance 0.1 of (1,1). Computing FK already creates angle-position correlations, so no additional entangling step is required.

![Figure 2. Time flows left to right. Each shaded block is O_t → FK† → Dθ → FK. The position measurement precedes angle measurement.](figures/corrected_circuit.png)

Figure 2. Time flows left to right. Each shaded block is O_t → FK† → Dθ → FK. The position measurement precedes angle measurement.

|s⟩ = K^(-1/2) Σa |a⟩       D_θ = 2|s⟩⟨s| − I

After FK† the position is |0⟩, so Dθ performs the usual inversion about the mean on angle amplitudes. Recomputing FK restores the correlations. Equivalently, this reflects about U_FK(|s⟩|0⟩) on the reachable subspace. Ordinary position-only diffusion reflects about a different state and generally breaks the intended search, since FK labels have unequal numbers of preimages.

### Success and conditional readout

α = asin √(M/K)       P_R = sin²((2R + 1)α)

K=16 and M=2 give R=2. The good amplitudes become 11/16 and the other 14 amplitudes become −1/16. Their probabilities sum to 121/128 for the good set. Measuring an accepted position code restricts the subsequent angle measurement to configurations with that code. Unaccepted outcomes remain possible (5.46875%) and must be rejected or verified before use.

Both programs exhaustively count M to select R because this is a small demonstration. A deployable search must remove that counting step, for example with BBHT unknown-count search [3]. The full FK permutation, phase signs, diffusion, final amplitudes and explicit target-position projection are tested independently.

## 3. Encoding and geometric accuracy

Equal qubit count does not imply equal Cartesian error

| Representation | Cartesian | Polar |
| --- | --- | --- |
| Linear grid, S=4 | x,y: round(Sv)+2S | r: round(Sr) |
| Register widths | x=5, y=5 bits | r=4, φ=6 bits |
| Domain / angular step | [−2,2] for each axis | r ∈ [0,2]; Δφ=2π/64 |
| Decoded target label | (1,1), exact | r=1.5, φ=π/4 |
| Decoded polar point | - | (1.0606602,1.0606602) |
| Conservative rounding bound δ | √2/(2S) = 0.176777 | 1/(2S)+4 sin(π/128) = 0.223165 |

Both use the same Euclidean predicate after decoding, rather than comparing radius and azimuth with unrelated tolerances. Polar azimuth wraps modulo 2π. At rounded radius zero, φ is canonically zero because direction is undefined. The bounds above cover all positions in the radius-2 workspace, not just the 16 FK outputs.

### Rounding and angle discretization are different errors

For the chosen 90° angle grid, Cartesian FK points lie exactly on its coordinate grid up to floating-point roundoff. Polar rounds √2 to 1.5; its maximum table error is 1.5−√2 = 0.0857864. Both accepted configurations truly reach (1,1) in this example. For another target, acceptance of a rounded point does not guarantee the same tolerance on the true point.

‖p_true − t‖ ≤ ‖p_decoded − t‖ + δ ≤ tolerance + δ

A conservative sound predicate for required true error ε uses decoded distance ≤ ε−δ, provided ε>δ; a surrounding guard band can identify ambiguous cases for higher-precision verification. Including FK arithmetic error requires adding its bound to δ. For N unit links and angle-grid step Δθ, rounding each relative angle contributes a conservative N(N+1)Δθ/4 position bound, since early joint errors rotate multiple downstream links.

### A calculated accuracy-matched design

| Rounding guarantee < 0.1 | Cartesian | Polar |
| --- | --- | --- |
| Chosen parameters | fraction bits=3 | fraction bits=3, azimuth bits=8 |
| Conservative bound δ | 0.0883883 | 0.0870435 |
| Total logical qubits | 16 | 17 |
| Statevector payload | 1 MiB | 2 MiB |

These are register/error calculations, not additional circuit benchmarks. They control coordinate rounding alone and do not guarantee a 0.1 true-error acceptance test or target availability on the angle grid. Other range assumptions or nonuniform encodings can change which representation uses fewer bits.

## 4. Measured resources and simulation

Reproducible local measurements; no physical quantum runtime inferred

![Figure 3. More compiled CX gates can coexist with slightly shorter CPU simulation time; the three-run timing variation does not establish a representation advantage.](figures/measured_resources.png)

Figure 3. More compiled CX gates can coexist with slightly shorter CPU simulation time; the three-run timing variation does not establish a representation advantage.

| Measured quantity | Cartesian | Polar |
| --- | --- | --- |
| Compiled RZ / SX / X | 7,666 / 1,676 / 136 | 8,034 / 1,748 / 98 |
| Build median (s) | 0.01148 | 0.01230 |
| Compile median (s) | 0.12776 | 0.07298 |
| Statevector median (s) | 3.96264 | 3.75498 |
| Statevector range (s) | 3.74709-4.06978 | 3.28641-3.91573 |
| 4,096-shot sampling median (s) | 0.14758 | 0.13522 |
| Accepted samples (seed=7) | 3,884 / 4,096 | 3,876 / 4,096 |
| Process-lifetime peak working set | 144.88 MiB | 146.04 MiB |

Each file ran sequentially with three build/compile/simulation/sampling repetitions. Python 3.13.7, Qiskit 2.5.2, NumPy 2.3.3, Windows 11; all-to-all logical connectivity; basis RZ/SX/X/CX; optimization level 1; transpiler seed 7; qubits_initially_zero=False to preserve full reusable FK unitaries. No noise, routing, calibration, gate duration or fault-tolerant synthesis is included.

### Memory quantities measure different objects

The complex128 statevector holds 2¹⁴ amplitudes: 16×2¹⁴ = 262,144 bytes (256 KiB). The uint64 FK labels occupy 8×16 = 128 bytes. A compressed reference needs 16×16 bytes of amplitudes plus those labels, or 384 bytes of core payload. Boolean masks, scratch arrays, circuit objects and interpreter/library memory are additional. The Windows working-set figures are process-lifetime peaks, not incremental statevector peaks.

A physical device stores this state in 14 logical qubits, rather than allocating a classical amplitude array. A quantum computer would need further scratch qubits for an arithmetic FK implementation and many physical qubits if fault tolerance is used. These measurements describe only the present lookup circuits.

## 5. Complexity and classical baselines

Search-query advantage requires an inexpensive coherent oracle

Let N be the joint count, b angle bits per joint, A=Nb, K=2ᴬ configurations, P position bits, Q=A+P logical qubits, M marked configurations and R=Θ(√(K/M)) iterations for nonzero M. Let C_FK, C_O and C_D be primitive gate costs of FK, position marking and angle diffusion; g_MCX(c) denotes the selected c-control decomposition cost.

G ≈ A + (2R + 1)C_FK + R(C_O + C_D)

| Component / method | Time / gate cost | Core memory |
| --- | --- | --- |
| FK-table setup (general N) | O(NK) fixed-precision work | O(KP) label bits |
| Current lookup FK circuit | O(K[A + P g_MCX(A)]) | Circuit description grows with K |
| Position-code scan; L marked codes | O(2ᴾ) setup; O(L[P+g_MCX(P−1)]) gates | O(LP) code-list bits |
| Angle diffusion | O(A+g_MCX(A−1)) gates | Depends on MCX ancillas |
| Full statevector simulation | O(G · 2^Q) CPU time | O(2^Q) complex numbers |
| Compressed reference simulation | O(RK) amplitude work after setup | O(K) amplitudes/labels |
| Arithmetic-oracle quantum search | poly(N,b,precision) × √(K/M) | Q + arithmetic scratch qubits |
| Classical random search (uniform grid) | Expected O((K/M) C_classical_FK) | O(N) streaming state |
| Analytic unconstrained 2R IK | O(1) scalar functions at fixed precision | O(1) workspace |

Lookup generation and exhaustive M counting already inspect every configuration. The lookup FK is also invoked 2R+1 times, so the demonstrated end-to-end construction has no asymptotic search advantage. A reusable prebuilt table may amortize setup over many targets, but its expensive lookup circuit remains; assumed QRAM needs its own loading and hardware cost model.

### The strongest baseline for this example is analytic

c₂ = (x² + y² − 2)/2       θ₂ = ±acos(c₂)

θ₁ = atan2(y,x) − atan2(sin θ₂, 1 + cos θ₂)

Reachability is x²+y²≤4. At the origin θ₁ is arbitrary and θ₂=π; the code chooses a representative. Five batches of 10,000 analytic calls measured approximately 1.50-1.79 microseconds per target here. This continuous solver and the discrete quantum demonstration have different feasible sets; for (1,1) they produce the same branches. CPU simulator/analytic timing ratios are not quantum-hardware comparisons. O(1) counts scalar functions at fixed precision, not constant bit complexity as precision grows.

For higher DOF, compare matched accuracy and constraints against damped Jacobian solvers, FABRIK [2], multistart optimization and global branch-and-bound/constraint solvers. Redundancy alone does not establish exponential classical difficulty. A single feasible answer and exhaustive enumeration of all answers are different tasks.

## 6. Cartesian versus polar

The best encoding depends on oracle arithmetic and acceptance geometry

| Criterion | Cartesian | Polar |
| --- | --- | --- |
| Advantages | Direct sin/cos accumulation for N links. Uniform axis spacing. Euclidean squared-distance predicate needs no square root. | One nonnegative radius; natural annulus/azimuth constraints. Special equal-link 2R FK factorization can reduce arithmetic. |
| Drawbacks | Signed or biased coordinates; some codes unused. Two coordinate widths include negative and positive ranges. | Nonuniform Cartesian error, cyclic angle, undefined angle at origin. Generic N-link conversion can add sqrt/atan2 cost. |
| Generic FK | x=Σ cos(Σθ), y=Σ sin(Σθ) | Often first compute x,y, then convert; direct specialized constructions can differ. |
| Point-distance test | (x−xt)²+(y−yt)² ≤ ε² | r²+rt²−2rrt cos(φ−φt) ≤ ε² |
| Default lookup result | 14 qubits; 5,148 CX; exact table points | 14 qubits; 5,408 CX; max error 0.0857864 |

Independent bounds on radius and azimuth describe a sector/annulus region, not the same Euclidean ball. Equal accepted configuration sets have the same Grover query count regardless of coordinate representation. If rounding changes M, different iteration counts can reflect a different search problem rather than greater efficiency.

### Qubit scaling at matched absolute precision

w_C = ceil log₂(2NS + 1)       w_R = ceil log₂(NS + 1)

Q_C = Nb + 2w_C       Q_P = Nb + w_R + a

S=2ᶠ is the linear scale and a the azimuth bit count. The general rounding bounds are δ_C≤√2/(2S) and δ_P≤1/(2S)+2N sin(π/2ᵃ⁺¹). To keep angular position error O(ε) at radius N, polar needs a=O(log(N/ε)). Both position registers therefore scale as O(log(N/ε)) per planar component; polar has no general asymptotic qubit advantage. Arithmetic scratch and trig synthesis can dominate the small difference in output bits.

### A useful specialized polar oracle for equal-link 2R

r = 2|cos(θ₂/2)|

φ = θ₁ + θ₂/2 + π · 1[cos(θ₂/2)<0]  mod 2π

This identity avoids generic sqrt/atan2 conversion: compute a half-angle cosine, absolute value and modular azimuth addition; handle r=0 canonically. The current lookup programs do not exploit it. A reversible arithmetic implementation must retain guard/sign bits and clean its scratch registers before diffusion. It is a promising engineering comparison, but unconstrained 2R analytic IK remains an exceptionally cheap classical baseline.

## 7. Search alternatives and error control

Structure may help; a coordinate change does not correct physical errors

| Method | Potential benefit | Requirement / limitation |
| --- | --- | --- |
| BBHT unknown-count search [3] | Expected O(√(K/M)) queries without exhaustive M counting. | Randomized iteration schedules; verify candidates. No asymptotic gain over Grover with known M. |
| Fixed-point search [4] | Avoid overshooting a success target; O(log(1/η)/√λ) queries for failure η. | Needs a justified lower bound λ on the initial good fraction. Not quantum error correction. |
| Quantum minimum finding [5] | O(√K) expected evaluation queries for a finite cost function. | Coherent costs/comparisons and fresh thresholds; compare with classical optimization that exploits smoothness. |
| Quantum backtracking [6] | Potential square-root improvement in explored tree size T, with polynomial factors. | A reversible cheap pruning predicate and a useful classical tree. Returning a solution costs more than simple detection. |
| Warm-start amplitude amplification | If initial good mass p increases, query count falls to O(1/√p). | Count preparation A and inverse A†. Classical warm starts must receive the same information. |
| QAOA / quantum annealing | Alternative constrained-optimization heuristics to explore. | No general proven IK advantage; training, penalties, embedding and sampling count in cost. |

Grover is already optimal in the generic unstructured oracle model [7]. A better worst-case exponent requires using problem structure or changing the promise/model. Smooth continuous IK is often far easier classically than searching every angle-grid point, so an oracle-query bound alone is insufficient.

### Numerical error, search robustness and hardware errors

- Coordinate/planar encoding controls representation and precision; it is not a quantum error-correcting code. Use verified rounding bounds, guard bits and final classical FK checking to handle numerical classification errors.
- Fixed-point search addresses inaccurate iteration selection. It does not repair decoherence, faulty gates or biased FK arithmetic.
- Surface codes [9], color codes and quantum LDPC codes [10] protect logical information and have different physical/routing overheads. None reduces Grover's query lower bound. Lower-overhead alternatives require architecture-specific analysis; memory savings alone do not establish computational latency savings.
- For a fault-tolerant gate volume V and total failure budget η, a rough union-bound target is p_logical ≤ η/V per relevant operation. Also count non-Clifford synthesis, magic-state factories, routing and logical cycle time. NISQ mitigation does not supply a generic scalable guarantee for thousands of coherent gates.

## 8. Research roadmap and decision criteria

Target difficult constrained IK; build a costed oracle before claiming advantage

| Stage | Concrete experiment | Evidence needed to continue |
| --- | --- | --- |
| 1. Match the task | Specify joint limits, obstacles, end-effector error, desired orientation, one solution vs best solution and success probability. Benchmark 2R analytic and higher-DOF classical solvers. | A reproducible family that is difficult for strong classical methods, with equal precision and constraints. |
| 2. Remove exponential setup | Build reversible fixed-point FK and a reversible distance/constraint predicate. Start with the 2R polar identity, then N-link Cartesian cumulative-angle arithmetic [8]. | Clean compute/mark/uncompute, no full K-row lookup, bounded numerical error and measured qubit/T-count scaling. |
| 3. Remove M enumeration | Implement randomized BBHT trials with candidate verification; consider fixed-point amplification if a lower bound is known. | Correct success/failure behavior for sparse solutions, M=0 and unknown M without classically solving IK first. |
| 4. Exploit constraints | Create a partial-angle backtracking tree. Prune unreachable targets, joint-limit violations and certified collisions; implement predicates reversibly. | Compare classical tree size T and predicate cost with quantum-walk/backtracking bounds; include path/solution recovery. |
| 5. Cost physical execution | Estimate Clifford/T counts, T-depth, ancilla lifetimes, routing, code distance, state preparation, shots and output verification. | A credible end-to-end crossover against measured classical latency, with assumptions and uncertainty ranges. |
| 6. Evaluate many targets | Amortize immutable robot/obstacle preprocessing over a stated workload; test warm starts and adaptive precision. | Compare against classical caches, analytic subchains, warm starts and batched/GPU solvers using the same workload. |

### Reachability pruning worth implementing first

For a partial chain ending at q with m remaining unit links, distance ‖t−q‖>m certifies infeasibility. Tighter interval bounds can incorporate joint limits. A collision can only prune a whole branch when every completion violates the constraint; otherwise pruning may discard valid solutions. A tree with T visited nodes and depth/variable bound n can admit the detection bound O(√T n^(3/2) log n) from [6], under its model; it is not simply O(√T) hardware time.

### Measure the crossover, not just iteration count

T_Q = T_setup + T_prepare + R·T_iteration + T_readout + T_verify

Each iteration includes FK uncomputation/recomputation and any preparation inverse. Compare expected verified time-to-solution at the same success probability. Reject an advantage claim if classical setup enumerates K states, if precision differs, or if the benchmark is only exhaustive classical search when geometry/pruning works well. The goal is a demonstrated constrained-instance crossover; no generic superiority over traditional IK is established here.

## 9. Reading list

Read the classical baseline and coherent-oracle work before hardware optimization

**[1] Otani, Takanishi, Hara, Takita & Kimura (2025). Quantum computation for robot posture optimization. Scientific Reports 15, 28508.**

<https://doi.org/10.1038/s41598-025-12109-0>

The attached source. Read pp. 4-5 for the distinction between expectation-value FK, classical summation/COBYLA and the binary coherent oracle used here.

**[2] Aristidou & Lasenby (2011). FABRIK: A fast, iterative solver for the inverse kinematics problem. Graphical Models 73(5), 243-260.**

<https://doi.org/10.1016/j.gmod.2011.05.003>

An essential fast iterative classical baseline. Also read Aristidou et al. (2018), Inverse Kinematics Techniques in Computer Graphics: A Survey, Computer Graphics Forum 37(6), 35-58; DOI 10.1111/cgf.13310.

**[3] Boyer, Brassard, Høyer & Tapp (1998; preprint 1996). Tight bounds on quantum searching. Fortschritte der Physik 46, 493-505.**

<https://arxiv.org/abs/quant-ph/9605034>

Replace exhaustive marked-state counting with unknown-count search. Includes exact Grover success behavior and randomized trial schedules.

**[4] Yoder, Low & Chuang (2014). Fixed-point quantum search with an optimal number of queries. Physical Review Letters 113, 210501.**

<https://arxiv.org/abs/1409.3305>

Useful when a lower bound on initial solution probability is available and overshoot must be controlled. It addresses search robustness, not physical error correction.

**[5] Dürr & Høyer (1996; revised 1999). A Quantum Algorithm for Finding the Minimum.**

<https://arxiv.org/abs/quant-ph/9607014>

Use for minimum-error or minimum-energy discrete IK, after costing the reversible objective and comparison oracle.

## 10. Reading list, continued

Structured search, lower bounds, arithmetic and physical resources

**[6] Montanaro (2015 preprint; published 2018). Quantum walk speedup of backtracking algorithms. Theory of Computing 14(15), 1-24.**

<https://arxiv.org/abs/1509.02374>

Most relevant when constraints create a small pruned search tree. Study detection versus solution recovery and the polynomial depth factors.

**[7] Bennett, Bernstein, Brassard & Vazirani (1997). Strengths and Weaknesses of Quantum Computing. SIAM Journal on Computing 26(5), 1510-1523.**

<https://arxiv.org/abs/quant-ph/9701001>

Understand oracle lower bounds. These limit unstructured search; they do not rule out exploiting specific IK structure.

**[8] Häner, Roetteler & Svore (2018). Optimizing Quantum Circuits for Arithmetic.**

<https://arxiv.org/abs/1805.12445>

A practical starting point for computational-basis arithmetic and sine/cosine evaluation. Such circuits are needed for a scalable coherent FK oracle.

**[9] Fowler, Mariantoni, Martinis & Cleland (2012). Surface codes: Towards practical large-scale quantum computation. Physical Review A 86, 032324.**

<https://arxiv.org/abs/1208.0928>

Use when translating logical gate/qubit requirements into physical error rates, code distances and architecture overhead.

**[10] Bravyi, Cross, Gambetta, Maslov, Rall & Yoder (2024). High-threshold and low-overhead fault-tolerant quantum memory. Nature 627, 778-782.**

<https://arxiv.org/abs/2308.07915>

A concrete quantum LDPC alternative with lower memory overhead under stated connectivity/noise assumptions. Evaluate logical gates, routing and latency separately before applying its memory results to an IK processor.

Reading order: [1] and [2] for scope/baselines; [8] for the oracle; [3] and [4] for search; [6] and [5] for constrained feasibility/optimization; [7] for limits; [9] and [10] for physical resources. The bibliography links identify the papers; only the attached source's relevant pages, arXiv metadata/abstracts and the FABRIK/survey author publication entries were inspected for this report.

## 11. Reproduce and extend the experiments

Two independent programs; exact circuit artifacts and six scientific checks

ik_cartesian_2r.py and ik_polar_2r.py are standalone programs. Each imports only the standard library, NumPy and Qiskit, contains extensive explanations, builds a measured circuit, performs noiseless statevector simulation, samples it and saves JSON/text/OpenQASM 3 outputs. Both use unit links and relative joint angles; --target always takes Cartesian x y, including in the polar file.

```powershell
py -3.13 -m pip install -r requirements.txt
py -3.13 ik_cartesian_2r.py
py -3.13 ik_polar_2r.py
py -3.13 -m unittest -v test_two_joint_files.py
```

| CLI option | Meaning / default |
| --- | --- |
| --angle-bits | Bits per joint, 1-4; default 2 (90° grid). |
| --fraction-bits | Linear fixed-point fractional bits, 0-4; default 2. |
| --azimuth-bits (polar only) | Cyclic angle bits, 1-8; default 6. |
| --target X Y / --tolerance | Cartesian target (1,1); decoded-distance tolerance 0.1. |
| --shots / --seed | 4,096 / 7; sampling reproducibility. |
| --timing-repeats / --output-dir | 3 repetitions; encoding-specific output folder. |

The configuration guard limits the full-statevector examples to 20 logical qubits. This protects only the statevector size; more angle bits also increase lookup synthesis sharply. A target absent from the discrete/rounded accepted set raises a clear error. The existing inverse_kinematics.py remains the separate N-joint simulator; these new files deliberately focus on the requested 2R case.

### Generated artifacts

- output/two_joint_comparison/cartesian/ and polar/: results.json, circuit.txt, circuit.qasm and a high-level circuit.png diagram. QASM contains the compiled measured gates; PNGs show register bundles.
- output/two_joint_comparison/quantum_ik_report.md: editable report; comparison.json: machine-readable resource summary; figures/: report plots.
- output/pdf/quantum_ik_report.pdf: rendered, visually inspected report. Timings in the JSON files are the reproducible local measurements described on page 4.

### Verification completed

All six unittest methods passed: FK XOR action/inverse on random superpositions with nonzero position inputs; oracle signs and diffuser action; full Grover amplitudes/theory and explicit target projection; origin/boundary/unreachable targets and analytic IK; polar wrap/canonical origin/quantization; and the specialized equal-link polar identity. Both default experiments independently matched the compressed amplitude model to 10⁻⁹ tolerance. The model checks phases as well as probabilities.

> Recommended next implementation: a reversible arithmetic FK + squared-distance predicate, with clean scratch uncomputation and unknown-count search. Then benchmark constrained higher-DOF instances at matched geometric accuracy and verified success probability.
