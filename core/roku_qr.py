"""Minimal QR code encoder (byte mode, error correction level M, versions 1-10).

Only Pillow is needed, so Roku builds can show scannable links without extra packages.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

# version: (ec codewords per block, [(block count, data codewords per block), ...]) for level M.
_EC_M = {
    1: (10, [(1, 16)]),
    2: (16, [(1, 28)]),
    3: (26, [(1, 44)]),
    4: (18, [(2, 32)]),
    5: (24, [(2, 43)]),
    6: (16, [(4, 27)]),
    7: (18, [(4, 31)]),
    8: (22, [(2, 38), (2, 39)]),
    9: (22, [(3, 36), (2, 37)]),
    10: (26, [(4, 43), (1, 44)]),
}
_ALIGNMENT = {
    1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34],
    7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46], 10: [6, 28, 50],
}
_MASKS = (
    lambda x, y: (x + y) % 2 == 0,
    lambda x, y: y % 2 == 0,
    lambda x, y: x % 3 == 0,
    lambda x, y: (x + y) % 3 == 0,
    lambda x, y: (x // 3 + y // 2) % 2 == 0,
    lambda x, y: x * y % 2 + x * y % 3 == 0,
    lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
    lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
)

_EXP = [0] * 512
_LOG = [0] * 256
_value = 1
for _i in range(255):
    _EXP[_i] = _value
    _LOG[_value] = _i
    _value <<= 1
    if _value & 0x100:
        _value ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    return 0 if a == 0 or b == 0 else _EXP[_LOG[a] + _LOG[b]]


def _rs_remainder(data: list[int], degree: int) -> list[int]:
    generator = [1]
    for i in range(degree):
        generator = [
            (generator[j] if j < len(generator) else 0) ^ (_gf_mul(generator[j - 1], _EXP[i]) if j > 0 else 0)
            for j in range(len(generator) + 1)
        ]
    remainder = [0] * degree
    for byte in data:
        factor = byte ^ remainder[0]
        remainder = remainder[1:] + [0]
        for j in range(degree):
            remainder[j] ^= _gf_mul(generator[j + 1], factor)
    return remainder


def _bch(value: int, poly: int, shift: int) -> int:
    rem = value << shift
    top = poly.bit_length() - 1
    for bit in range(rem.bit_length() - 1, top - 1, -1):
        if rem >> bit & 1:
            rem ^= poly << (bit - top)
    return (value << shift) | rem


def _codewords(payload: bytes) -> tuple[int, list[int]]:
    for version, (ec_len, groups) in _EC_M.items():
        capacity = sum(count * size for count, size in groups)
        count_bits = 8 if version < 10 else 16
        if 4 + count_bits + len(payload) * 8 <= capacity * 8:
            break
    else:
        raise ValueError("Text is too long for a QR code on the Roku screen.")
    bits = [0, 1, 0, 0] + [len(payload) >> i & 1 for i in range(count_bits - 1, -1, -1)]
    for byte in payload:
        bits += [byte >> i & 1 for i in range(7, -1, -1)]
    bits += [0] * min(4, capacity * 8 - len(bits))
    bits += [0] * (-len(bits) % 8)
    data = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    pad = 0xEC
    while len(data) < capacity:
        data.append(pad)
        pad ^= 0xEC ^ 0x11

    blocks, offset = [], 0
    for count, size in groups:
        for _ in range(count):
            blocks.append(data[offset:offset + size])
            offset += size
    ec_blocks = [_rs_remainder(block, ec_len) for block in blocks]
    result = []
    for i in range(max(len(b) for b in blocks)):
        result += [b[i] for b in blocks if i < len(b)]
    for i in range(ec_len):
        result += [b[i] for b in ec_blocks]
    return version, result


def qr_matrix(text: str, mask: int | None = None) -> list[list[bool]]:
    """Return the QR modules as rows of booleans (True is dark), without the quiet zone."""
    version, codewords = _codewords(text.encode("utf-8"))
    size = version * 4 + 17
    grid = [[False] * size for _ in range(size)]
    fixed = [[False] * size for _ in range(size)]

    def put(x: int, y: int, dark: bool) -> None:
        grid[y][x] = dark
        fixed[y][x] = True

    for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                x, y = cx + dx, cy + dy
                if 0 <= x < size and 0 <= y < size:
                    ring = max(abs(dx), abs(dy))
                    put(x, y, ring not in (2, 4))
    for i in range(size):
        if not fixed[6][i]:
            put(i, 6, i % 2 == 0)
        if not fixed[i][6]:
            put(6, i, i % 2 == 0)
    centers = _ALIGNMENT[version]
    last = len(centers) - 1
    for row, cy in enumerate(centers):
        for col, cx in enumerate(centers):
            if (row, col) in ((0, 0), (0, last), (last, 0)):
                continue
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    put(cx + dx, cy + dy, max(abs(dx), abs(dy)) != 1)
    # Reserve the format and version areas before placing data.
    for i in range(9):
        fixed[8][i] = fixed[i][8] = True
    for i in range(8):
        fixed[8][size - 1 - i] = fixed[size - 1 - i][8] = True
    if version >= 7:
        for i in range(18):
            fixed[i // 3][size - 11 + i % 3] = fixed[size - 11 + i % 3][i // 3] = True
    put(8, size - 8, True)

    bit_index, total = 0, len(codewords) * 8
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5
        for vert in range(size):
            for j in range(2):
                x = right - j
                y = size - 1 - vert if (right + 1) & 2 == 0 else vert
                if not fixed[y][x] and bit_index < total:
                    grid[y][x] = bool(codewords[bit_index >> 3] >> (7 - (bit_index & 7)) & 1)
                    bit_index += 1
        right -= 2

    def finish(mask_id: int) -> list[list[bool]]:
        out = [row[:] for row in grid]
        test = _MASKS[mask_id]
        for y in range(size):
            for x in range(size):
                if not fixed[y][x] and test(x, y):
                    out[y][x] = not out[y][x]
        fmt = _bch(mask_id, 0x537, 10) ^ 0x5412  # level M is 0b00.
        bit = [bool(fmt >> i & 1) for i in range(15)]
        for i in range(6):
            out[i][8] = bit[i]
        out[7][8], out[8][8], out[8][7] = bit[6], bit[7], bit[8]
        for i in range(9, 15):
            out[8][14 - i] = bit[i]
        for i in range(8):
            out[8][size - 1 - i] = bit[i]
        for i in range(8, 15):
            out[size - 15 + i][8] = bit[i]
        if version >= 7:
            info = _bch(version, 0x1F25, 12)
            for i in range(18):
                dark = bool(info >> i & 1)
                out[i // 3][size - 11 + i % 3] = dark
                out[size - 11 + i % 3][i // 3] = dark
        return out

    if mask is not None:
        return finish(mask)
    return min((finish(m) for m in range(8)), key=_penalty)


def _penalty(grid: list[list[bool]]) -> int:
    size = len(grid)
    score = 0
    lines = grid + [list(col) for col in zip(*grid)]
    finder = (True, False, True, True, True, False, True)
    for line in lines:
        run, prev = 0, None
        for cell in line:
            if cell == prev:
                run += 1
            else:
                if run >= 5:
                    score += run - 2
                run, prev = 1, cell
        if run >= 5:
            score += run - 2
        padded = [False] * 4 + line + [False] * 4
        for i in range(len(padded) - 10):
            window = tuple(padded[i:i + 11])
            if window[:7] == finder and not any(window[7:]) or window[4:] == finder and not any(window[:4]):
                score += 40
    for y in range(size - 1):
        for x in range(size - 1):
            if grid[y][x] == grid[y][x + 1] == grid[y + 1][x] == grid[y + 1][x + 1]:
                score += 3
    dark = sum(map(sum, grid))
    score += abs(dark * 20 - size * size * 10) // (size * size) * 10
    return score


def write_qr_png(path: Path, text: str, scale: int = 6, border: int = 3) -> None:
    matrix = qr_matrix(text)
    size = (len(matrix) + border * 2) * scale
    image = Image.new("L", (size, size), 255)
    pixels = image.load()
    for y, row in enumerate(matrix):
        for x, dark in enumerate(row):
            if dark:
                for py in range((y + border) * scale, (y + border + 1) * scale):
                    for px in range((x + border) * scale, (x + border + 1) * scale):
                        pixels[px, py] = 0
    image.save(path, format="PNG", optimize=True)
