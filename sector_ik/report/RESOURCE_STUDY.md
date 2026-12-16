# Reproducing the report additions

Run commands from the QMLR repository root. The experiments use Python 3.13.7,
Qiskit 2.5.2, Matplotlib 3.10.6 and Microsoft QDK 1.35.0. The physical estimator
is local and does not require an Azure account or submit a quantum job.

```powershell
python -m unittest -v sector_ik.test_sector_ik sector_ik.test_gidney
python -m sector_ik.report.generate_geometry_figures
python -m sector_ik.report.resource_study --logical-only
```

For physical estimates, install `qdk==1.35.0` in the selected Python environment
and run:

```powershell
python -m sector_ik.report.resource_study
```

Alternatively install QDK in a local dependency directory and pass that path:

```powershell
python -m pip install --target tmp/resource_deps qdk==1.35.0
python -m sector_ik.report.resource_study --estimator-path tmp/resource_deps
```

`generate_geometry_figures.py` verifies all 16 signed two-bit operand pairs,
input preservation and ancilla cleanup before emitting the primitive oracle.
Both new geometry/circuit figures remain editable TikZ files in `figures/`.

`data/logical_scaling.csv` contains 54 built-circuit observations (27 parameter
settings, each with both Cuccaro and Gidney arithmetic). All use zero prepared
coordinates and no free suffix. The sweeps are:

- Coordinate width `w=4..12`, with `F=w-3`, `k=5`, `P=7`.
- Computed joint bits `k=2..9`, with `w=10`, `F=P=7`.
- Rational-slope precision `P=3..12`, with `w=10`, `F=7`, `k=5`.

The plotted qubits are allocated circuit qubits, not surface-code physical
qubits. Full Toffolis and temporary ANDs are distinct. Their sum is provided
as a nonlinear-operation count; the T cost is `7*CCX + 4*AND`.

`data/surface_code_estimates.json` retains the complete Microsoft estimator
outputs and parameters. `data/surface_code_summary.csv` supplies the table
values. Each physical run concerns one `w=10,F=7,k=5,P=7,p=0` IK evaluation,
including 40 terminal measurements, using the aggregate `LogicalCounts`
PSSPC estimator. Inputs are `(Q,T,M)=(174,37338,40)` for Cuccaro and
`(201,15168,2257)` for Gidney. Full Toffolis have already been decomposed
into T gates; CCZ counts are zero to prevent double counting.

The two gate-based models `qubit_gate_ns_e3` and `qubit_gate_ns_e4` use the
surface code, 50 ns one-/two-qubit gates, 100 ns measurements, and uniform
physical-error parameters of 0.001 and 0.0001. The total 0.01 failure budget
is split 0.005/0.005 between logical and magic-state errors. Factory counts
and distances are selected by the estimator (up to three distillation
rounds, no imposed space or factory cap). All returned cases use one round.

This is **not a scheduled physical compilation** of Qiskit dynamic gates.
PSSPC aggregates Clifford operations and assumes efficient classical
feedback, independent noise and smooth T-state demand. It cannot predict
the latency of a particular controller. Whole-planner resources, arbitrary
state preparation and repeated IK calls are outside these estimates.

The report's larger-resolution ray counts (k=12 and k=20) are analytic
projections, not results of building those circuits. `P=7,k=10` is rejected
by the strict ray-order check; a larger `P` is required before extension.
