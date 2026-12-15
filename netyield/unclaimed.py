"""Fees a position has earned and not collected yet, read from Solana (no transaction is simulated).

Concentrated liquidity (Orca Whirlpool, Raydium CLMM): fee growth inside the range = global growth minus the
growth outside the two boundary ticks (read from their tick arrays); owed = fees already booked on the position
+ liquidity x (growth inside - the position's checkpoint) / 2^64.
Meteora DLMM: per bin, pending + (shares / 2^64) x (bin fee per share - the position's checkpoint) / 2^64.
Every read is checked (account owner and size, array start index, growth never going backwards); when a check
fails the function returns None for that position and nothing is added: never a guess.
"""
import struct

from .fees import ORCA, DLMM

M128 = (1 << 128) - 1
ORCA_TICKS, ORCA_TICK, ORCA_ARRAY = 88, 113, 9988
RAY_TICKS, RAY_TICK, RAY_ARRAY = 60, 168, 10240
ORCA_DYNAMIC = bytes.fromhex("11d8f68ee1c7da38")  # account discriminator of DynamicTickArray


def u128(d, o):
    return int.from_bytes(d[o:o + 16], "little")


def array_start(tick, spacing, per_array):
    return (tick // (spacing * per_array)) * spacing * per_array


def tick_array_seed(prog, start):
    return str(start).encode() if prog == ORCA else struct.pack(">i", start)


def clmm_layout(prog, pool_data, pos_data):
    """(spacing, tick_current, global0, global1, tick_lower, tick_upper, liquidity, check0, check1, owed0, owed1)"""
    if prog == ORCA:
        return (struct.unpack_from("<H", pool_data, 41)[0], struct.unpack_from("<i", pool_data, 81)[0],
                u128(pool_data, 165), u128(pool_data, 245), *struct.unpack_from("<ii", pos_data, 88),
                u128(pos_data, 72), u128(pos_data, 96), u128(pos_data, 120),
                struct.unpack_from("<Q", pos_data, 112)[0], struct.unpack_from("<Q", pos_data, 136)[0])
    return (struct.unpack_from("<H", pool_data, 235)[0], struct.unpack_from("<i", pool_data, 269)[0],
            u128(pool_data, 277), u128(pool_data, 293), *struct.unpack_from("<ii", pos_data, 73),
            u128(pos_data, 81), u128(pos_data, 97), u128(pos_data, 113),
            *struct.unpack_from("<QQ", pos_data, 129))


def tick_outside(prog, array, tick, spacing):
    """(fee_growth_outside_0, fee_growth_outside_1) of an initialised tick, or None when the read does not check out."""
    if array is None or array[0] != prog:
        return None
    d = array[1]
    if prog == ORCA:
        if d[:8] == ORCA_DYNAMIC:
            # DynamicTickArray: start i32 @8, whirlpool @12, bitmap u128 @44, then 88 ticks of 1 byte
            # (not initialised) or 1 + 112 bytes (initialised)
            start = struct.unpack_from("<i", d, 8)[0]
            i = (tick - start) // spacing
            if start != array_start(tick, spacing, ORCA_TICKS) or not 0 <= i < ORCA_TICKS \
                    or (len(d) - 148) % 112 or (len(d) - 148) // 112 != bin(u128(d, 44)).count("1"):
                return None
            o = 60
            for _ in range(i):
                o += 113 if d[o] == 1 else 1
            return (u128(d, o + 33), u128(d, o + 49)) if d[o] == 1 else None
        if len(d) != ORCA_ARRAY:
            return None
        start = struct.unpack_from("<i", d, 8)[0]
        i = (tick - start) // spacing
        if start != array_start(tick, spacing, ORCA_TICKS) or not 0 <= i < ORCA_TICKS:
            return None
        o = 12 + ORCA_TICK * i
        return (u128(d, o + 33), u128(d, o + 49)) if d[o] == 1 else None
    if len(d) != RAY_ARRAY:
        return None
    start = struct.unpack_from("<i", d, 40)[0]
    i = (tick - start) // spacing
    if start != array_start(tick, spacing, RAY_TICKS) or not 0 <= i < RAY_TICKS:
        return None
    o = 44 + RAY_TICK * i
    if struct.unpack_from("<i", d, o)[0] != tick or u128(d, o + 20) == 0:
        return None
    return u128(d, o + 36), u128(d, o + 52)


def clmm_unclaimed(prog, pool_data, pos_data, lower_array, upper_array):
    """Uncollected fees (raw token0, raw token1) of one Orca / Raydium CLMM position, or None."""
    spacing, cur, g0, g1, tl, tu, liq, c0, c1, owed0, owed1 = clmm_layout(prog, pool_data, pos_data)
    lo, up = tick_outside(prog, lower_array, tl, spacing), tick_outside(prog, upper_array, tu, spacing)
    if lo is None or up is None:
        return None
    out = []
    for g, lo_o, up_o, check, owed in ((g0, lo[0], up[0], c0, owed0), (g1, lo[1], up[1], c1, owed1)):
        below = lo_o if cur >= tl else (g - lo_o) & M128
        above = up_o if cur < tu else (g - up_o) & M128
        inside = (g - below - above) & M128
        delta = (inside - check) & M128
        if delta >> 100:  # growth went "backwards" by wrap-around: a layout mismatch, not a fee
            return None
        out.append(owed + ((liq * delta) >> 64))
    return tuple(out)


def dlmm_unclaimed(pos_data, lower, shares, bin_of, base=8):
    """Uncollected fees (raw x, raw y) of one DLMM position. pos_data starts at account offset `base`;
    bin_of(bin_id) -> the 144-byte bin or None."""
    fx = fy = 0
    for i, sh in enumerate(shares):
        if i < 70:
            o = 4552 - base + 48 * i
        else:
            o = 8120 - base + 112 * (i - 70) + 64
        if o + 48 > len(pos_data):
            return None
        cx, cy = u128(pos_data, o), u128(pos_data, o + 16)
        px, py = struct.unpack_from("<QQ", pos_data, o + 32)
        fx, fy = fx + px, fy + py
        if not sh:
            continue
        b = bin_of(lower + i)
        if b is None:
            return None
        sx, sy = u128(b, 80), u128(b, 96)
        if sx < cx or sy < cy:
            return None
        fx += ((sh >> 64) * (sx - cx)) >> 64
        fy += ((sh >> 64) * (sy - cy)) >> 64
    return fx, fy


__all__ = ["clmm_unclaimed", "dlmm_unclaimed", "array_start", "tick_array_seed", "ORCA_TICKS", "RAY_TICKS", "DLMM"]
