"""Pure-Python QR Code SVG generator (ISO/IEC 18004 Byte Mode, Versions 1-4, EC Level L).

Produces crisp, offline, scannable SVG QR codes for BloodBridge donor digital cards
without requiring external image libraries.
"""

from __future__ import annotations

# GF(256) tables for Reed-Solomon (primitive polynomial 0x11D)
_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _rs_gen_poly(ec_len: int) -> list[int]:
    g = [1]
    for i in range(ec_len):
        ng = [0] * (len(g) + 1)
        factor = _EXP[i]
        for j, coef in enumerate(g):
            ng[j] ^= coef
            ng[j + 1] ^= _gf_mul(coef, factor)
        g = ng
    return g


def _rs_encode(data: list[int], ec_len: int) -> list[int]:
    gen = _rs_gen_poly(ec_len)
    res = list(data) + [0] * ec_len
    for i in range(len(data)):
        coef = res[i]
        if coef != 0:
            for j in range(1, len(gen)):
                res[i + j] ^= _gf_mul(gen[j], coef)
    return res[len(data):]


# Version specs: (version, size, total_data_cw, ec_cw_per_block, align_centers)
_VERSION_SPECS = [
    (1, 21, 19, 7, []),
    (2, 25, 34, 10, [6, 18]),
    (3, 29, 55, 15, [6, 22]),
    (4, 33, 80, 20, [6, 26]),
]

# Precomputed format strings for EC level L (01), mask patterns 0..7
_FORMAT_STRINGS_L = [
    0x77C4, 0x72F3, 0x7DAA, 0x789D, 0x662F, 0x6318, 0x6C41, 0x6976
]


def _pick_version(byte_len: int):
    # Byte mode overhead: 4-bit mode + 8-bit length + 4-bit terminator -> ceil((12+8*n)/8)
    for spec in _VERSION_SPECS:
        data_cap = spec[2]
        if byte_len + 2 <= data_cap:
            return spec
    return _VERSION_SPECS[-1]


def _encode_data_bits(payload: bytes, data_cw: int) -> list[int]:
    max_bytes = data_cw - 2
    payload = payload[:max_bytes]
    bits: list[int] = []

    def add_bits(val: int, length: int):
        for i in range(length - 1, -1, -1):
            bits.append((val >> i) & 1)

    add_bits(0b0100, 4)  # Byte mode
    add_bits(len(payload), 8)
    for b in payload:
        add_bits(b, 8)
    # Terminator
    term = min(4, data_cw * 8 - len(bits))
    add_bits(0, term)
    while len(bits) % 8 != 0:
        bits.append(0)

    cw = []
    for i in range(0, len(bits), 8):
        val = 0
        for b in bits[i : i + 8]:
            val = (val << 1) | b
        cw.append(val)

    pad_bytes = (0xEC, 0x11)
    idx = 0
    while len(cw) < data_cw:
        cw.append(pad_bytes[idx % 2])
        idx += 1
    return cw


def _build_matrix(text: str) -> list[list[int]]:
    data = text.encode("utf-8")
    version, size, data_cw, ec_cw, align = _pick_version(len(data))
    codewords = _encode_data_bits(data, data_cw)
    all_cw = codewords + _rs_encode(codewords, ec_cw)

    # Convert to bit stream
    stream: list[int] = []
    for byte in all_cw:
        for i in range(7, -1, -1):
            stream.append((byte >> i) & 1)

    mat = [[-1] * size for _ in range(size)]
    reserved = [[False] * size for _ in range(size)]

    def set_mod(r: int, c: int, val: int, res: bool = True):
        if 0 <= r < size and 0 <= c < size:
            mat[r][c] = val
            if res:
                reserved[r][c] = True

    def place_finder(top: int, left: int):
        for r in range(-1, 8):
            for c in range(-1, 8):
                rr, cc = top + r, left + c
                if 0 <= rr < size and 0 <= cc < size:
                    in_outer = 0 <= r <= 6 and 0 <= c <= 6
                    if in_outer:
                        dark = (
                            r in (0, 6)
                            or c in (0, 6)
                            or (2 <= r <= 4 and 2 <= c <= 4)
                        )
                        set_mod(rr, cc, 1 if dark else 0, True)
                    else:
                        set_mod(rr, cc, 0, True)

    place_finder(0, 0)
    place_finder(0, size - 7)
    place_finder(size - 7, 0)

    # Alignment patterns
    for ar in align:
        for ac in align:
            if (ar < 9 and ac < 9) or (ar < 9 and ac > size - 9) or (ar > size - 9 and ac < 9):
                continue
            for r in range(-2, 3):
                for c in range(-2, 3):
                    dark = max(abs(r), abs(c)) in (0, 2)
                    set_mod(ar + r, ac + c, 1 if dark else 0, True)

    # Timing patterns
    for i in range(8, size - 8):
        set_mod(6, i, 1 if i % 2 == 0 else 0, True)
        set_mod(i, 6, 1 if i % 2 == 0 else 0, True)

    # Dark module
    set_mod(size - 8, 8, 1, True)

    # Reserve format info strips
    for i in range(9):
        if i != 6:
            reserved[8][i] = True
            reserved[i][8] = True
    for i in range(8):
        reserved[8][size - 1 - i] = True
        reserved[size - 1 - i][8] = True

    # Place data bits (zigzag upwards/downwards)
    bit_idx = 0
    up = True
    col = size - 1
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if up else range(size)
        for r in rows:
            for c in (col, col - 1):
                if not reserved[r][c]:
                    bit = stream[bit_idx] if bit_idx < len(stream) else 0
                    bit_idx += 1
                    # Mask pattern 0: (r + c) % 2 == 0
                    if (r + c) % 2 == 0:
                        bit ^= 1
                    mat[r][c] = bit
        up = not up
        col -= 2

    # Write format info for EC level L, mask 0
    fmt = _FORMAT_STRINGS_L[0]
    fmt_bits = [(fmt >> i) & 1 for i in range(15)]
    coords_a = [
        (8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8),
        (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8),
    ]
    coords_b = [
        (size - 1, 8), (size - 2, 8), (size - 3, 8), (size - 4, 8),
        (size - 5, 8), (size - 6, 8), (size - 7, 8),
        (8, size - 8), (8, size - 7), (8, size - 6), (8, size - 5),
        (8, size - 4), (8, size - 3), (8, size - 2), (8, size - 1),
    ]
    for (r, c), b in zip(coords_a, fmt_bits):
        mat[r][c] = b
    for (r, c), b in zip(coords_b, fmt_bits):
        mat[r][c] = b

    return mat


def generate_qr_svg(data: str, box_size: int = 6, border: int = 3, color: str = "#16243B") -> str:
    """Return an inline SVG string encoding `data` as a scannable QR code."""
    mat = _build_matrix(data)
    n = len(mat)
    dim = (n + border * 2) * box_size
    rects = []
    for r, row in enumerate(mat):
        for c, val in enumerate(row):
            if val == 1:
                x = (c + border) * box_size
                y = (r + border) * box_size
                rects.append(f'<rect x="{x}" y="{y}" width="{box_size}" height="{box_size}"/>')
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" '
        f'width="{dim}" height="{dim}" role="img" aria-label="Donor QR verification code">'
        f'<rect width="{dim}" height="{dim}" fill="#FFFFFF" rx="8"/>'
        f'<g fill="{color}">{"".join(rects)}</g></svg>'
    )
