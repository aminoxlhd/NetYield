"""Per-pool extras for the pool detail: 30-day daily history and a range simulator.

history30: daily CoinGecko OHLCV (USD volume, pair price) for 30 days. For each day: fee APY that day
(volume x LP fee / today's TVL x 365) and the running result of a full-range LP who joined 30 days ago
(fees so far + impermanent loss so far, % of the deposit, vs just holding the two tokens). In a concentrated pool
the fees are scaled to what a full-range deposit gets (netyield/depth.py); DLMM has no such figure, so no chart.

simulate: replays the last 7 days hour by hour for a concentrated position of `usd` dollars with a range of
+/- `range_pct` around the price 7 days ago, on an Orca Whirlpool or Raydium CLMM pool.
- Pool active liquidity L and sqrt price are read from the pool account; vault balances give the USD value of one
  raw unit of token1 (TVL / (vault0 x price + vault1)), so no decimals or token lists are needed.
- Each hour the position earns hourly volume x LP fee x L_you / (L_pool + L_you) if the price is inside its range.
  L_pool is today's value, held constant over the week (an approximation the page states).
- Result vs holding the tokens deposited: fees, impermanent loss, net, time in range; same for a full-range position.
Read-only.
"""
import math, struct, time
from .apy import full_range_il
from .depth import FULL_RANGE, full_range_factors
from .fees import ORCA, RAY_CLMM, b58encode
from .lps import u128

# pool layout: (liquidity, sqrt_price, mint0, vault0, vault1)
LAYOUT = {ORCA: (49, 65, 101, 133, 213), RAY_CLMM: (237, 253, 73, 137, 169)}


def _ohlcv(cg, pool, timeframe, currency, limit):
    d = cg.get(f"/networks/solana/pools/{pool}/ohlcv/{timeframe}", aggregate=1, limit=limit, currency=currency)
    rows = ((d.get("data") or {}).get("attributes") or {}).get("ohlcv_list") or []
    return {int(r[0]): r for r in rows}


def history30(cg, pool, lp_fee, tvl_usd, days=30, now=None):
    """Daily rows oldest first: t, fee_apy_pct, price (base in quote), net_pct (full-range LP from day 0)."""
    usd = _ohlcv(cg, pool, "day", "usd", days + 1)
    tok = _ohlcv(cg, pool, "day", "token", days + 1)
    start = (now or time.time()) // 86400 * 86400 - days * 86400  # CoinGecko skips days without trades
    ts = sorted(t for t in usd if t in tok and t >= start)
    if len(ts) < 2 or not lp_fee or not tvl_usd:
        return []
    p0 = float(tok[ts[0]][1])  # open of the first day
    out, fees = [], 0.0
    for i, t in enumerate(ts):
        vol = float(usd[t][5] or 0)
        day_fee = vol * lp_fee / tvl_usd  # fraction of TVL earned that day
        partial = i == len(ts) - 1  # today is not over
        fees += day_fee
        price = float(tok[t][4])
        il = full_range_il(price / p0) if p0 > 0 and price > 0 else None
        out.append({"t": t, "fee_apy_pct": None if partial else round(day_fee * 365 * 100, 3), "price": price,
                    "fees_pct": round(fees * 100, 4), "il_pct": None if il is None else round(il * 100, 4),
                    "net_pct": None if il is None else round((fees + il) * 100, 4), "partial": partial})
    return out


def _value(L, sa, sb, s):
    """Raw token amounts (x, y) of liquidity L in sqrt-price range [sa, sb] at sqrt price s."""
    if s <= sa:
        return L * (1 / sa - 1 / sb), 0.0
    if s >= sb:
        return 0.0, L * (sb - sa)
    return L * (1 / s - 1 / sb), L * (s - sa)


def simulate(cg, rpc, pool, pool_row, usd=1000.0, range_pct=10.0, hours=168):
    owner, data = rpc.accounts([pool])[pool]
    if owner not in LAYOUT:
        return {"error": "range simulator covers Orca Whirlpool and Raydium CLMM pools"}
    o_l, o_s, o_m0, o_v0, o_v1 = LAYOUT[owner]
    L_pool = u128(data, o_l)
    s_now = u128(data, o_s) / 2 ** 64
    mint0 = b58encode(data[o_m0:o_m0 + 32])
    v0, v1 = (b58encode(data[o:o + 32]) for o in (o_v0, o_v1))
    vaults = rpc.accounts([v0, v1])
    bal0, bal1 = (struct.unpack_from("<Q", vaults[v][1], 64)[0] for v in (v0, v1))
    p_now = s_now * s_now  # raw token1 per raw token0
    tvl = pool_row.get("tvl_usd")
    if not tvl or L_pool <= 0 or p_now <= 0:
        return {"error": "pool has no active liquidity or TVL"}
    usd_per_raw1_now = tvl / (bal0 * p_now + bal1)
    base_is_0 = pool_row.get("base") == mint0
    lp_fee = (pool_row.get("swap_fee") or 0) * (pool_row.get("lp_share") or 0)

    usd_h = _ohlcv(cg, pool, "hour", "usd", hours + 1)
    tok_h = _ohlcv(cg, pool, "hour", "token", hours + 1)
    start = (getattr(cg, "now", None) or time.time()) // 3600 * 3600 - hours * 3600  # hours without trades have no candle: no older ones instead
    ts = sorted(t for t in usd_h if t in tok_h and t >= start)
    if len(ts) < 24:
        return {"error": "not enough hourly history"}
    c_now = float(tok_h[ts[-1]][4])

    def raw_price(c):  # CoinGecko close (base in quote) -> raw token1 per token0, anchored at today's pool price
        return p_now * (c / c_now if base_is_0 else c_now / c)

    def t1_usd_rel(t):  # token1's USD price at hour t relative to now
        u, k = float(usd_h[t][4]), float(tok_h[t][4])  # base in USD, base in quote
        q = u / k if k else 0  # quote in USD
        u_now, k_now = float(usd_h[ts[-1]][4]), c_now
        return (q / (u_now / k_now)) if base_is_0 else (u / u_now)

    p0 = raw_price(float(tok_h[ts[0]][1]))
    s0 = math.sqrt(p0)
    upr0 = usd_per_raw1_now * t1_usd_rel(ts[0])  # USD per raw token1 at the start
    r = range_pct / 100

    def run(sa, sb):
        x, y = _value(1.0, sa, sb, s0)
        L = usd / upr0 / (x * p0 + y)  # liquidity bought with `usd` at the start
        x0, y0 = x * L, y * L
        fees, inside = 0.0, 0
        for t in ts[1:]:
            s = math.sqrt(raw_price(float(tok_h[t][4])))
            if sa <= s < sb:
                inside += 1
                fees += float(usd_h[t][5] or 0) * lp_fee * L / (L_pool + L)
        s_end = math.sqrt(p_now)
        xe, ye = _value(L, sa, sb, s_end)
        pos = (xe * p_now + ye) * usd_per_raw1_now
        hold = (x0 * p_now + y0) * usd_per_raw1_now
        span_d = (ts[-1] - ts[0]) / 86400
        net = pos - hold + fees
        return {"fees_usd": round(fees, 2), "il_usd": round(pos - hold, 2), "net_usd": round(net, 2),
                "net_pct": round(net / usd * 100, 3), "net_apy_pct": round(net / usd * 365 / span_d * 100, 1),
                "in_range_pct": round(inside / (len(ts) - 1) * 100, 1), "end_value_usd": round(pos + fees, 2),
                "hold_value_usd": round(hold, 2)}

    lo, hi = math.sqrt(p0 * (1 - r)) if r < 1 else 1e-30, math.sqrt(p0 * (1 + r))
    return {"usd": usd, "range_pct": range_pct, "hours": round((ts[-1] - ts[0]) / 3600),
            "start": ts[0], "end": ts[-1], "price_move_pct": round((c_now / float(tok_h[ts[0]][1]) - 1) * 100, 3),
            "range": run(lo, hi), "full_range": run(1e-30, 1e30)}


def pool_extras(address, usd=1000.0, range_pct=10.0, cg=None, rpc=None):
    """30-day history and (for Orca / Raydium CLMM) the range simulation for one pool. Live, read-only."""
    from .cg import live_client
    from .lps import live_rpc
    from .lookup import cg_pools, NOT_LISTED, NOT_TRACKED
    from .scan import apply_fee
    from .fees import pool_fees
    t = time.time()
    cg, rpc = cg or live_client(), rpc or live_rpc()
    p = cg_pools(cg, [address]).get(address)
    if not p:
        return {"error": NOT_LISTED if hasattr(cg, "rows") else NOT_TRACKED}
    if not hasattr(cg, "rows"):
        apply_fee(p, pool_fees([address], rpc=rpc))
    lp_fee = (p["swap_fee"] or 0) * (p["lp_share"] or 0)
    account = rpc.accounts([address])
    owner = account[address][0] if address in account else None
    factor = 1.0 if owner in FULL_RANGE else full_range_factors([address], rpc, account).get(address)
    out = {"address": address, "name": p["name"], "dex": p["dex"], "tvl_usd": p["tvl_usd"], "lp_fee": lp_fee,
           "full_range_fee_factor": factor}
    try:
        if factor is None:
            out["history_error"] = "no full-range figure for this pool: its liquidity is concentrated or has price limits"
        else:
            out["history"] = history30(cg, address, lp_fee * factor, p["tvl_usd"], now=getattr(cg, "now", None))
    except Exception:
        out["history_error"] = "the daily history could not be read, try again in a minute"
        out["partial"] = True
    try:
        out["sim"] = simulate(cg, rpc, address, p, usd, range_pct)
    except Exception:
        out["sim"] = {"error": "the simulation data could not be read, try again in a minute"}
        out["partial"] = True
    out.update(generated_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), provenance="delayed" if hasattr(cg, "rows") else "live",
               prices_at=getattr(cg, "generated_at", None),
               seconds=round(time.time() - t, 1))
    return out
