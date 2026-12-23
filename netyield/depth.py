"""How much of a concentrated pool's fees a full-range deposit gets, read from the pool accounts.

In a concentrated pool (Orca Whirlpool, Raydium CLMM, Meteora DLMM) fee APY = fees / TVL is what the average position
earns, and most positions are narrow. A full-range deposit of the same value holds far less liquidity at the current
price, so it gets a smaller part of the fees. With s the square root of the raw price:

  liquidity if the whole TVL were full range   L_full = (vault0 x s^2 + vault1) / (2 s)
  factor = min(1, L_full / active liquidity)

Fees x factor and the full-range impermanent loss then describe the same position. The active liquidity is today's
value, held constant over the window. DLMM has bins instead of one liquidity number and is not covered.

A Meteora DAMM v2 pool can have its own price limits. Without them every position is full range (factor 1); with them
the full-range impermanent loss is not what its LPs get, so the pool has no factor and no comparison.
"""
import struct

from .fees import ORCA, RAY_CLMM, RAY_AMM_V4, RAY_CPMM, PUMPSWAP, DAMM_V2, b58encode

FULL_RANGE = {RAY_AMM_V4, RAY_CPMM, PUMPSWAP}  # every position earns the pool average
CONCENTRATED_DEXES = {"orca", "raydium-clmm", "meteora", "meteora-damm-v2"}  # CoinGecko ids
# pool account: liquidity u128, sqrt_price u128 (x 2^64), vault0, vault1
LAYOUT = {ORCA: (49, 65, 133, 213), RAY_CLMM: (237, 253, 137, 169)}

DAMM_SQRT = (424, 440, 456)  # DAMM v2 pool account: lowest, highest and current sqrt price, u128
WIDE = 100  # limits 100x away in sqrt price (10,000x in price) are as good as none


def _u128(d, o):
    return int.from_bytes(d[o:o + 16], "little")


def average_is_full_range(p):
    """False for concentrated pools and for DEXes we do not decode (fee taken from CoinGecko)."""
    return p["dex"] not in CONCENTRATED_DEXES and not (p.get("fee_source") or "").startswith("coingecko")


def factor(liquidity, s, bal0, bal1):
    if liquidity <= 0 or s <= 0 or bal0 * s * s + bal1 <= 0:
        return None
    return min(1.0, (bal0 * s * s + bal1) / (2 * s) / liquidity)


def full_range_factors(addresses, rpc, accounts=None):
    """{pool: factor} for the Orca, Raydium CLMM and DAMM v2 pools among the addresses.
    Left out: a pool that cannot be read, a DAMM v2 pool with price limits."""
    accounts = accounts or rpc.accounts(list(addresses))
    pools, out = {}, {}
    for a, (owner, d) in accounts.items():
        if owner == DAMM_V2 and len(d) >= 472:
            lo, hi, now = (_u128(d, o) for o in DAMM_SQRT)
            if now and lo * WIDE <= now and hi >= now * WIDE:
                out[a] = 1.0
        if owner in LAYOUT and len(d) >= 245:
            o_l, o_s, o0, o1 = LAYOUT[owner]
            pools[a] = (_u128(d, o_l), _u128(d, o_s) / 2 ** 64, b58encode(d[o0:o0 + 32]), b58encode(d[o1:o1 + 32]))
    vaults = rpc.accounts([v for p in pools.values() for v in p[2:]]) if pools else {}
    for a, (liquidity, s, v0, v1) in pools.items():
        if v0 in vaults and v1 in vaults:
            f = factor(liquidity, s, *(struct.unpack_from("<Q", vaults[v][1], 64)[0] for v in (v0, v1)))
            if f is not None:
                out[a] = f
    return out
