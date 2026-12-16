"""Four-T temporary logical AND and measurement-assisted erasure.

The target must start in |0> and contain the AND of the two current controls
when erased. Gidney, Quantum 2, 74 (2018), doi:10.22331/q-2018-06-18-74.
"""

from qiskit import ClassicalRegister, QuantumCircuit
from qiskit.circuit.library import RCCXGate


def _temporary_and_gate():
    definition = QuantumCircuit(3, name="temporary_and")
    # RCCX attaches +i only to the |11,0> input on the clean-target
    # subspace. S-dagger on the computed target cancels this phase.
    definition.compose(RCCXGate().definition, inplace=True)
    definition.sdg(2)
    return definition.to_gate()


TEMPORARY_AND = _temporary_and_gate()


def compute_and(circuit, a, b, target):
    """Compute a & b into a clean target, with identical phase on each input."""
    circuit.append(TEMPORARY_AND, [a, b, target])


def erase_and(circuit, a, b, target):
    """Restore a clean target and preserve all logical amplitudes on each branch."""
    result = next((reg for reg in circuit.cregs if reg.name == "and_result"), None)
    if result is None:
        result = ClassicalRegister(1, "and_result")
        circuit.add_register(result)
    if len(result) != 1:
        raise ValueError("and_result is reserved for the one-bit temporary-AND measurement")
    circuit.h(target)
    circuit.measure(target, result[0])
    # For outcome m, the surviving data phase is (-1)**(m*a*b).
    # Keep the two conditions separate for compatibility with OpenQASM 2.
    with circuit.if_test((result, 1)):
        circuit.cz(a, b)
    with circuit.if_test((result, 1)):
        circuit.x(target)
