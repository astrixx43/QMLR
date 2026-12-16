"""Reversibly write the half-open angular sector containing a signed (u,v).

All input words are little endian, at the same fixed-point scale. Output
bits are supplied in angular significance order: pi, pi/2, pi/4, ...
No coordinate or joint-configuration entries are enumerated.
"""

import math

from .arithmetic import add_constant, add_register, toggle, workspace


def sector_coefficients(decided_bits, precision=7):
    """Return ordered (C,S) rays for each cut in the normalized first quadrant.

    Row 0 splits at pi/4, row 1 splits at pi/8 and 3pi/8, etc. The diagonal
    is exact. Other rays approximate the smaller slope by a fraction with
    denominator 2**precision, rounded to nearest, then mirror if needed.
    Reject insufficient precision when a cut touches or crosses its parent.
    """
    if decided_bits < 1 or not 1 <= precision <= 48:
        raise ValueError("use positive decided_bits and precision between 1 and 48")
    scale = 1 << precision
    bounds = [(1, 0), (0, 1)]
    rows = []
    for bit in range(2, decided_bits):
        count = 1 << (bit - 2)
        cuts = []
        next_bounds = [bounds[0]]
        for index in range(count):
            if bit == 2:
                c, s = 1, 1
            else:
                folded = min(index, count - 1 - index)
                angle = (2 * folded + 1) * math.pi / (1 << bit)
                numerator = math.floor(scale * math.tan(angle) + 0.5)
                divisor = math.gcd(numerator, scale)
                c, s = scale // divisor, numerator // divisor
                if index >= count // 2:
                    c, s = s, c
            lo, hi = bounds[index:index + 2]
            if lo[0] * s <= lo[1] * c or c * hi[1] <= s * hi[0]:
                raise ValueError("angular cuts coincide or cross; increase coefficient precision")
            cuts.append((c, s))
            next_bounds.extend(((c, s), hi))
        rows.append(tuple(cuts))
        bounds = next_bounds
    return tuple(rows)


def _toggle_zero(circuit, source, flag, scratch):
    circuit.x(source)
    toggle(circuit, source, flag, scratch)
    circuit.x(source)


def _magnitude(circuit, source, dest, scratch, *, undo):
    """Prepare unsigned abs(source) by conditional complement and increment."""
    sign = source[-1]
    word = dest[:len(source)]
    if undo:
        add_constant(circuit, word, -1, [sign], scratch=scratch)
    for original, out in zip(source[:-1], word):
        circuit.cx(original, out)
        circuit.cx(sign, out)
    if not undo:
        add_constant(circuit, word, 1, [sign], scratch=scratch)


def _swap_if(circuit, selector, first, second):
    for a, b in zip(first, second):
        circuit.cx(a, b)
        circuit.ccx(selector, b, a)
        circuit.cx(a, b)


def _compare_ge(circuit, left, right, prefix, out, scratch):
    """Toggle a selected output using the carry-out of left + ~right + 1."""
    carry = scratch[0]
    previous = [carry, *left[:-1]]
    circuit.x(right)
    circuit.x(carry)
    for a, b, incoming in zip(left, right, previous):
        circuit.cx(a, b)
        circuit.cx(a, incoming)
        circuit.ccx(incoming, b, a)
    toggle(circuit, [*prefix, left[-1]], out, scratch[1:])
    for i in reversed(range(len(left))):
        a, b, incoming = left[i], right[i], previous[i]
        circuit.ccx(incoming, b, a)
        circuit.cx(a, incoming)
        circuit.cx(a, b)
    circuit.x(carry)
    circuit.x(right)


def _product(circuit, source, coeff, acc, scratch, *, undo):
    """Form or erase coeff*source. Copy one term and add each remaining shift."""
    shifts = [i for i in range(coeff.bit_length()) if (coeff >> i) & 1]
    if not undo:
        for bit, target in zip(source, acc[shifts[0]:]):
            circuit.cx(bit, target)
    for shift in shifts[1:]:
        target = acc[shift:]
        extended = source + scratch[:len(target) - len(source)]
        add_register(circuit, extended, target, scratch[-1], subtract=undo)
    if undo:
        for bit, target in zip(source, acc[shifts[0]:]):
            circuit.cx(bit, target)


def _cut(circuit, a, b, c, s, prefix, out, acc, scratch):
    """Toggle out if the active prefix is selected and b*C >= a*S."""
    if c == s == 1:
        _compare_ge(circuit, b, a, prefix, out, scratch)
        return
    # Each direction has a power-of-two coefficient. Only the other product
    # needs an accumulator. Pad with zero wires to shift the power-of-two side.
    lower_cut = c > s
    power, coeff = (c, s) if lower_cut else (s, c)
    shift = power.bit_length() - 1
    acc = acc[:len(a) + shift]
    shifted_source, other = (b, a) if lower_cut else (a, b)
    n_pad = len(acc) - len(a)
    shifted = [*scratch[:shift], *shifted_source, *scratch[shift:n_pad]]
    _product(circuit, other, coeff, acc, scratch, undo=False)
    left, right = (shifted, acc) if lower_cut else (acc, shifted)
    _compare_ge(circuit, left, right, prefix, out, scratch[n_pad:])
    _product(circuit, other, coeff, acc, scratch, undo=True)


def append_angle(circuit, u, v, bits, precision=7):
    """Write atan2(v,u) sector prefix on initially zero bits, preserving inputs.

    Angle is in [0,2*pi). Axes and diagonals are exact. Ties at any synthesized
    ray enter its counterclockwise sector. The origin returns all zeroes.
    Named ancilla registers are reused, and are clean when this call returns.
    """
    u, v, bits = list(u), list(v), list(bits)
    if not u or not v:
        raise ValueError("both coordinates need at least a sign bit")
    rows = sector_coefficients(len(bits), precision)
    if len(bits) == 1:
        # Only the negative horizontal axis needs a correction to sign(v).
        # This smallest circuit needs no magnitude or separate zero flags.
        scratch = workspace(circuit, "sector_work", max(0, len(v) - 1))
        circuit.cx(v[-1], bits[0])
        circuit.x(v)
        toggle(circuit, [u[-1], *v], bits[0], scratch)
        circuit.x(v)
        return
    n = max(len(u), len(v))
    # Each product is nonnegative and bounded by 2**(n-1) * max(C,S).
    max_coeff = max((max(ray) for row in rows for ray in row), default=1)
    acc_width = ((1 << (n - 1)) * max_coeff).bit_length() if len(rows) > 1 else 0
    # Padding for a wired shift, a carry, and the prefix AND chain can be
    # simultaneously live while comparing. Magnitude/zero tests reuse them.
    scratch_width = (max(n + 1, acc_width - n + 1 + max(0, len(bits) - 4))
                     if rows else max(1, n - 2))
    n_flags = 2
    data_width = (2 * n + acc_width) if rows else 0
    work = workspace(circuit, "sector_work", n_flags + data_width + scratch_width)
    scratch = work[n_flags + data_width:]
    vz = work[0]
    _toggle_zero(circuit, v, vz, scratch)
    # Lower half-plane, including the negative x axis and excluding +x.
    circuit.cx(v[-1], bits[0])
    circuit.ccx(vz, u[-1], bits[0])
    uz = work[1]
    _toggle_zero(circuit, u, uz, scratch)
    circuit.cx(u[-1], bits[1])
    circuit.cx(bits[0], bits[1])
    # On +v the angle is exactly pi/2 and belongs to quadrant 1.
    circuit.x(v[-1])
    circuit.x(vz)
    toggle(circuit, [uz, v[-1], vz], bits[1], scratch)
    circuit.x(vz)
    circuit.x(v[-1])

    if rows:
        a = work[n_flags:n_flags + n]
        b = work[n_flags + n:n_flags + 2*n]
        acc = work[n_flags + 2*n:n_flags + data_width]
        _magnitude(circuit, u, a, scratch, undo=False)
        _magnitude(circuit, v, b, scratch, undo=False)
        _swap_if(circuit, bits[1], a, b)
        for level, cuts in enumerate(rows):
            prefix = bits[2:2 + level]
            out = bits[2 + level]
            for index, (c, s) in enumerate(cuts):
                # Open control on a zero prefix bit via X conjugation.
                open_controls = [wire for i, wire in enumerate(prefix)
                                 if not (index >> (level - 1 - i)) & 1]
                if open_controls:
                    circuit.x(open_controls)
                _cut(circuit, a, b, c, s, prefix, out, acc, scratch)
                if open_controls:
                    circuit.x(open_controls)
        # Every cross-product tie takes the upper child, so the origin has
        # followed every upper child. Set its deliberately chosen angle to 0.
        for out in bits[2:]:
            circuit.ccx(uz, vz, out)
        _swap_if(circuit, bits[1], a, b)
        _magnitude(circuit, v, b, scratch, undo=True)
        _magnitude(circuit, u, a, scratch, undo=True)

    _toggle_zero(circuit, u, uz, scratch)
    _toggle_zero(circuit, v, vz, scratch)
