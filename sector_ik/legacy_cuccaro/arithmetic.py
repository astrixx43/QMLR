"""Clean, little-endian reversible arithmetic using only X, CX and CCX."""

from qiskit import AncillaRegister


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


def add_register(circuit, source, target, carry, *, subtract=False):
    """Cuccaro ripple addition mod 2**n. Restore source and the clean carry.

    Conjugating the target by bitwise complement changes addition to
    subtraction: ~(~t + s) = t - s (mod 2**n).
    """
    n = len(target)
    if not n or len(source) != n:
        raise ValueError("use two nonempty equal-width words")
    if subtract:
        circuit.x(target)
    previous = [carry, *source[:-1]]
    for i in range(n - 1):
        a, b, c = source[i], target[i], previous[i]
        circuit.cx(a, b)
        circuit.cx(a, c)
        circuit.ccx(c, b, a)
    circuit.cx(source[-1], target[-1])
    if n > 1:
        circuit.cx(previous[-1], target[-1])
    for i in reversed(range(n - 1)):
        a, b, c = source[i], target[i], previous[i]
        circuit.ccx(c, b, a)
        circuit.cx(a, c)
        circuit.cx(c, b)
    if subtract:
        circuit.x(target)


def _increment(circuit, target, controls, scratch):
    """Ripple enable AND all lower bits, then erase carries before each flip."""
    n = len(target)
    chain = scratch[n-1:]
    first = [*controls, target[0]]
    toggle(circuit, first, scratch[0], chain)
    for i in range(1, n - 1):
        circuit.ccx(scratch[i-1], target[i], scratch[i])
    circuit.cx(scratch[n-2], target[-1])
    for i in reversed(range(1, n - 1)):
        circuit.ccx(scratch[i-1], target[i], scratch[i])
        circuit.cx(scratch[i-1], target[i])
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
