"""Reversible two-joint geometry in integer Cartesian coordinates.

One unit separates the base from the yaw pivot vertically. A unit radial link
reaches the pitch pivot, and a unit final link moves in its radial/vertical
plane. Both joints have a full turn of travel. For targets on this surface,
the pitch inputs below are exactly proportional to its cosine and sine.
Off the surface they still define a deterministic pair of integers, but their
angle need not minimize Cartesian error. Reachability is diagnosed separately.
"""

from __future__ import annotations

import math

from .arithmetic import add_constant, add_register, workspace
from .sectors import append_angle


def forward_kinematics(yaw, pitch):
    """Classical FK in link-length units, used for diagnostics and tests."""
    radius = 1 + math.cos(pitch)
    return (radius * math.cos(yaw), radius * math.sin(yaw), 1 + math.sin(pitch))


def reachability_distance(x, y, z):
    """Exact Cartesian distance to the arm's surface in link-length units.

    With nearest-grid input rounding, a reachable target can move by at most
    sqrt(3)/(2*2**fractional_bits). Distance above that bound excludes the
    entire quantization cell from the surface. Distance below it is only a
    necessary test for the cell to intersect the surface.
    """
    return abs(math.hypot(math.hypot(x, y) - 1, z - 1) - 1)


def pitch_inputs(x_code, y_code, z_code, fractional_bits):
    """Classical integer reference for the two values computed in the circuit."""
    scale = 1 << fractional_bits
    height = z_code - scale
    cosine = x_code**2 + y_code**2 + height**2 - 2 * scale**2
    sine = 2 * scale * height
    return cosine, sine


def _cosine_width(coordinate_bits, scale):
    # Each signed position lies in [-a, a-1]. The height lies in
    # [-a-scale, a-1-scale]. Retain the sign even at either extreme.
    a = 1 << (coordinate_bits - 1)
    upper = 2 * a**2 + (a + scale)**2 - 2 * scale**2
    lower = -2 * scale**2
    return 1 + max(upper.bit_length(), (~lower).bit_length())


def _write_height(circuit, z, height):
    """XOR the sign-extended coordinate into a width+1 accumulator."""
    for source, destination in zip(z, height):
        circuit.cx(source, destination)
    circuit.cx(z[-1], height[-1])


def _accumulate_square(circuit, source, target, row, carry, *, subtract):
    """Add or subtract signed source squared, modulo the target word.

    The diagonal contribution for source bit i is b_i*2**(2i). Cross
    products with all higher bits contribute a signed row starting two
    places above the diagonal. Each row uses one ripple addition.
    """
    for i, bit in enumerate(source):
        offset = 2 * i
        length = len(target) - offset
        if length <= 0:
            break
        if i == len(source) - 1:
            # Squaring the negative sign-bit weight gives a positive diagonal.
            add_constant(circuit, target[offset:], -1 if subtract else 1,
                         controls=[bit], scratch=row + [carry])
            break

        circuit.cx(bit, row[0])
        # row[1] stays zero. The top physical source bit gives the sign of
        # the cross terms. Make one Toffoli product, then sign-extend by CX.
        products = min(len(source) - 1 - i, length - 2)
        for j in range(max(0, products)):
            circuit.ccx(bit, source[i + 1 + j], row[2 + j])
        sign_index = len(source) - i
        for k in range(sign_index + 1, length):
            circuit.cx(row[sign_index], row[k])

        add_register(circuit, row[:length], target[offset:], carry,
                     subtract=subtract)

        for k in reversed(range(sign_index + 1, length)):
            circuit.cx(row[sign_index], row[k])
        for j in reversed(range(max(0, products))):
            circuit.ccx(bit, source[i + 1 + j], row[2 + j])
        circuit.cx(bit, row[0])


def append_ik(circuit, x, y, z, yaw_bits, pitch_bits, fractional_bits, precision=7,
              stage_callback=None):
    """Append the coherent map for this arm, returning all work qubits to zero.

    x, y and z are equal-width little-endian two's-complement words, scaled by
    2**(-fractional_bits). The two distinct output words are supplied in
    most-significant-first order with each computed bit initially zero. Caller
    prepares the input state and any trailing superposed angle bits.
    """
    width = len(x)
    if width != len(y) or width != len(z) or width < 2:
        raise ValueError("Use three equal-width signed coordinate words of at least two bits")
    if not 0 <= fractional_bits < width:
        raise ValueError("Fractional bit count must lie in [0, coordinate width)")
    scale = 1 << fractional_bits
    append_angle(circuit, x, y, yaw_bits, precision=precision)
    if stage_callback is not None:
        stage_callback('Yaw sectors computed')

    cosine_width = _cosine_width(width, scale)
    shift = fractional_bits + 1
    sine_width = width + 1 + shift
    work = workspace(circuit, "pitch_work", cosine_width + sine_width)
    cosine = work[:cosine_width]
    sine = work[cosine_width:]
    # The addend and carry return to zero between squares and before either
    # angle extractor runs, so both subcircuits can use these physical wires.
    constant_scratch = workspace(circuit, "sector_work", cosine_width + 1)
    row, carry = constant_scratch[:-1], constant_scratch[-1]
    # sine = 2*scale*(Z-scale). Its low 'shift' bits remain exactly zero.
    height = sine[shift:]
    _write_height(circuit, z, height)
    add_constant(circuit, height, -scale, scratch=constant_scratch)

    add_constant(circuit, cosine, -2 * scale**2, scratch=constant_scratch)
    for source in (x, y, height):
        _accumulate_square(circuit, source, cosine, row, carry, subtract=False)

    append_angle(circuit, cosine, sine, pitch_bits, precision=precision)

    for source in (height, y, x):
        _accumulate_square(circuit, source, cosine, row, carry, subtract=True)
    add_constant(circuit, cosine, 2 * scale**2, scratch=constant_scratch)
    add_constant(circuit, height, scale, scratch=constant_scratch)
    _write_height(circuit, z, height)
