"""Little-endian arithmetic with Gidney temporary-AND carries."""

from qiskit import AncillaRegister

from .gidney import compute_and, erase_and


def workspace(circuit, name, count):
    """Grow and reuse a named ancilla pool. Each caller returns its pool clean."""
    pool = []
    by_name = {register.name: register for register in circuit.qregs}
    part = 0
    while len(pool) < count:
        label = name if part == 0 else f"{name}_{part}"
        if label in by_name:
            register = by_name[label]
            if not isinstance(register, AncillaRegister):
                raise ValueError(f"workspace name {label} already names a data register")
        else:
            register = AncillaRegister(count - len(pool), label)
            circuit.add_register(register)
        pool.extend(register)
        part += 1
    return pool[:count]


def toggle(circuit, controls, target, scratch=()):
    """Flip target when all controls are one. Clean work cost is max(0,k-2)."""
    k = len(controls)
    if k == 0:
        circuit.x(target)
    elif k == 1:
        circuit.cx(controls[0], target)
    elif k == 2:
        circuit.ccx(*controls, target)
    else:
        if len(scratch) < k - 2:
            raise ValueError("insufficient clean scratch for controlled toggle")
        circuit.ccx(controls[0], controls[1], scratch[0])
        for i in range(2, k - 1):
            circuit.ccx(scratch[i - 2], controls[i], scratch[i - 1])
        circuit.ccx(scratch[k - 3], controls[-1], target)
        for i in reversed(range(2, k - 1)):
            circuit.ccx(scratch[i - 2], controls[i], scratch[i - 1])
        circuit.ccx(controls[0], controls[1], scratch[0])


def _carry_stages(circuit, left, right, first_carry, count):
    """Use one clean carry per stage, reusing a shared pool across operations."""
    carries = [first_carry, *workspace(circuit, "gidney_carry", count - 1)]
    return list(zip(left, right, [None, *carries[:-1]], carries))


def _compute_carries(circuit, stages):
    """MAJ(a,b,c) = c XOR ((a XOR c) AND (b XOR c)), with c initially 0."""
    for a, b, incoming, outgoing in stages:
        if incoming is not None:
            circuit.cx(incoming, a)
            circuit.cx(incoming, b)
        compute_and(circuit, a, b, outgoing)
        if incoming is not None:
            circuit.cx(incoming, outgoing)


def _erase_carries(circuit, stages, *, write_sum):
    """Measure each temporary AND while its two controls still hold its factors."""
    for a, b, incoming, outgoing in reversed(stages):
        if incoming is not None:
            circuit.cx(incoming, outgoing)
        erase_and(circuit, a, b, outgoing)
        if incoming is not None:
            circuit.cx(incoming, a)
            if not write_sum:
                circuit.cx(incoming, b)
        if write_sum:
            # b still holds b_original XOR incoming.
            circuit.cx(a, b)


def add_register(circuit, source, target, carry, *, subtract=False):
    """Gidney ripple addition mod 2**n. Restore source and the clean carry.

    Conjugating the target by bitwise complement changes addition to
    subtraction: ~(~t + s) = t - s (mod 2**n).
    """
    n = len(target)
    if not n or len(source) != n:
        raise ValueError("use two nonempty equal-width words")
    if subtract:
        circuit.x(target)
    circuit.cx(source[-1], target[-1])
    if n > 1:
        stages = _carry_stages(circuit, source, target, carry, n - 1)
        _compute_carries(circuit, stages)
        circuit.cx(stages[-1][-1], target[-1])
        _erase_carries(circuit, stages, write_sum=True)
    if subtract:
        circuit.x(target)


def compare_ge(circuit, left, right, prefix, out, scratch):
    """Toggle a selected output on unsigned left >= right, restoring operands."""
    if not left or len(left) != len(right):
        raise ValueError("use two nonempty equal-width words")
    # ~left + right has a carry out exactly when right > left.
    circuit.x(left)
    stages = _carry_stages(circuit, left, right, scratch[0], len(left))
    _compute_carries(circuit, stages)
    last = stages[-1][-1]
    circuit.x(last)
    toggle(circuit, [*prefix, last], out, scratch[1:])
    circuit.x(last)
    _erase_carries(circuit, stages, write_sum=False)
    circuit.x(left)


def _increment(circuit, target, controls, scratch):
    """Ripple enable AND all lower bits, then erase carries before each flip."""
    n = len(target)
    chain = scratch[n-1:]
    first = [*controls, target[0]]
    if len(first) == 2:
        compute_and(circuit, *first, scratch[0])
    else:
        toggle(circuit, first, scratch[0], chain)
    for i in range(1, n - 1):
        compute_and(circuit, scratch[i-1], target[i], scratch[i])
    circuit.cx(scratch[n-2], target[-1])
    for i in reversed(range(1, n - 1)):
        erase_and(circuit, scratch[i-1], target[i], scratch[i])
        circuit.cx(scratch[i-1], target[i])
    if len(first) == 2:
        erase_and(circuit, *first, scratch[0])
    else:
        toggle(circuit, first, scratch[0], chain)
    toggle(circuit, controls, target[0], chain)


def add_constant(circuit, target, value, controls=(), *, scratch):
    """Conditionally add a signed compile-time integer modulo the target width.

    The temporary addend and carry/AND-chain use at most
    len(target) + max(1,len(controls)-2) clean scratch qubits.
    """
    residue = value % (1 << len(target))
    if not residue:
        return
    # A multiple of 2**shift leaves the target's lower bits untouched.
    shift = (residue & -residue).bit_length() - 1
    target = target[shift:]
    residue >>= shift
    n = len(target)
    if len(scratch) < n + max(1, len(controls) - 2):
        raise ValueError("insufficient clean scratch for constant addition")
    if n == 1:
        toggle(circuit, controls, target[0], scratch)
        return
    if residue in (1, (1 << n) - 1):
        decrement = residue != 1
        if decrement:
            circuit.x(target[:-1])
        _increment(circuit, target, controls, scratch)
        if decrement:
            circuit.x(target[:-1])
        return
    addend = scratch[:n]
    carry_and_chain = scratch[n:]
    # Prefer the representation with fewer set bits for addend preparation.
    opposite = (-residue) % (1 << n)
    subtract = opposite.bit_count() < residue.bit_count()
    weight = opposite if subtract else residue
    for i in range(n):
        if (weight >> i) & 1:
            toggle(circuit, controls, addend[i], carry_and_chain)
    add_register(circuit, addend, target, carry_and_chain[0], subtract=subtract)
    for i in range(n):
        if (weight >> i) & 1:
            toggle(circuit, controls, addend[i], carry_and_chain)
