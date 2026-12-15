import struct
from netyield.apy import fee_apy, full_range_il
from netyield import fees


def test_fee_apy():
    assert abs(fee_apy(500_000, 0.01, 100_000) - 1825.0) < 1e-9
    assert fee_apy(0, 0.01, 1) is None and fee_apy(1, None, 1) is None and fee_apy(1, 0.01, 0) is None


def test_il():
    assert full_range_il(1) == 0
    assert abs(full_range_il(4) - (-0.2)) < 1e-12


def test_orca_layout():
    b = bytearray(653); struct.pack_into("<H", b, 45, 400); struct.pack_into("<H", b, 47, 1300)
    assert fees.orca_fee(bytes(b)) == 0.0004 and abs(fees.orca_lp_share(bytes(b)) - 0.87) < 1e-12


def test_dlmm_layout():
    b = bytearray(904); struct.pack_into("<H", b, 8, 10000); struct.pack_into("<H", b, 80, 4); struct.pack_into("<H", b, 32, 1000)
    assert abs(fees.dlmm_base_fee(bytes(b)) - 0.0004) < 1e-12 and abs(fees.dlmm_lp_share(bytes(b)) - 0.9) < 1e-12


def test_clmm_config_layout():
    b = bytearray(117)
    struct.pack_into("<I", b, 43, 120000); struct.pack_into("<I", b, 47, 400); struct.pack_into("<I", b, 53, 40000)
    assert fees.clmm_config_fee(bytes(b)) == 0.0004 and abs(fees.clmm_lp_share(bytes(b)) - 0.84) < 1e-12


def test_b58():
    assert fees.b58encode(bytes(32)) == "1" * 32


def test_dlmm_dynamic_fee():
    b = bytearray(904)
    struct.pack_into("<H", b, 8, 10000); struct.pack_into("<H", b, 80, 10)  # base 0.1%
    assert fees.dlmm_dynamic_fee(bytes(b)) == (0.001, 0.001, 0.0)
    struct.pack_into("<I", b, 16, 7500); struct.pack_into("<I", b, 40, 200000)  # vfc, volatility acc
    tot, base, var = fees.dlmm_dynamic_fee(bytes(b))
    assert abs(var - 0.0003) < 1e-12 and abs(tot - 0.0013) < 1e-12


def test_net_apy():
    from netyield.apy import il_apy, net_apy
    assert abs(il_apy(-0.01, 7) - (-52.142857142857146)) < 1e-9
    assert net_apy(100.0, -52.0) == 48.0 and net_apy(None, 1) is None


class FakeCG:
    def get(self, path, **kw):
        day = 86400
        if kw["currency"] == "usd":
            rows = [[8 * day - i * day, 0, 0, 0, 1, 1000.0 * (i + 1)] for i in range(8)]
        else:
            rows = [[8 * day - i * day, 0, 0, 0, 4.0 if i == 0 else 1.0, 0] for i in range(8)]
        return {"data": {"attributes": {"ohlcv_list": rows}}}


def test_pool_history():
    from netyield.history import pool_history
    h = pool_history(FakeCG(), "x", 7)
    assert h["vol_avg_usd"] == sum(1000.0 * (i + 1) for i in range(1, 8)) / 7
    assert h["price_ratio"] == 4.0 and abs(h["il_fraction"] + 0.2) < 1e-12 and h["il_span_days"] == 7


def test_pump_fee_tiers():
    b = bytearray(69 + 40 * 2)
    struct.pack_into("<3Q", b, 41, 25, 5, 0)
    struct.pack_into("<I", b, 65, 2)
    b[69:85] = (0).to_bytes(16, "little"); struct.pack_into("<3Q", b, 85, 2, 93, 30)
    b[109:125] = (420 * 10**9).to_bytes(16, "little"); struct.pack_into("<3Q", b, 125, 20, 5, 95)
    cfg = fees.pump_fee_config(bytes(b))
    assert cfg[0] == (25, 5, 0) and len(cfg[1]) == 2
    assert fees.pump_fees_for(cfg, False) == (25, 5, 0)
    assert fees.pump_fees_for(cfg, True, 10 * 10**9) == (2, 93, 30)
    assert fees.pump_fees_for(cfg, True, 500 * 10**9) == (20, 5, 95)
    assert fees.pump_fees_for(cfg, True) == (20, 5, 95)


def test_damm_v2_layout():
    b = bytearray(1112)
    struct.pack_into("<QB", b, 8, 2_500_000, 0); b[48] = 20
    assert fees.damm_v2_fee(bytes(b)) == 0.0025 and abs(fees.damm_v2_lp_share(bytes(b)) - 0.8) < 1e-12
    struct.pack_into("<QB", b, 8, 500_000_000, 0); struct.pack_into("<H", b, 22, 100); struct.pack_into("<Q", b, 32, 4_975_000)
    assert abs(fees.damm_v2_fee(bytes(b)) - 0.0025) < 1e-12  # linear schedule 50% -> 0.25%


def test_risk():
    import datetime as dt
    from netyield.risk import assess
    now = dt.datetime(2026, 12, 10, tzinfo=dt.timezone.utc)
    tok = {"type": "token", "attributes": {"address": "X", "symbol": "X", "mint_authority": "no", "freeze_authority": "no",
                                           "holders": {"count": 9, "distribution_percentage": {"top_10": "12"}}, "gt_score": 80}}
    sol = {"type": "token", "attributes": {"address": "So11111111111111111111111111111111111111112", "symbol": "SOL",
                                           "holders": {"distribution_percentage": {"top_10": "99"}}}}
    assert assess([tok, sol], 100_000, "2026-11-01T00:00:00Z", now)[0] == "LOW"
    tok["attributes"]["freeze_authority"] = "yes"
    lvl, why, _ = assess([tok, sol], 100_000, "2026-12-09T20:00:00Z", now)
    assert lvl == "HIGH" and any("freeze" in w for w in why) and any("hours old" in w for w in why)


def test_clmm_value_ranges():
    from netyield.lps import clmm_value
    # price 1 (sqrt 1): in-range position holds both tokens, below/above range holds one
    v_in, inr = clmm_value(1e6, -100, 100, 1.0)
    assert inr and v_in > 0
    v_lo, inr_lo = clmm_value(1e6, 100, 200, 1.0)   # range above price: all token0
    v_hi, inr_hi = clmm_value(1e6, -200, -100, 1.0)  # range below price: all token1
    assert not inr_lo and not inr_hi and v_lo > 0 and v_hi > 0
    assert clmm_value(1e6, 10**9, 10**9 + 1, 1.0) == (0.0, False)  # junk ticks are ignored


def test_u128():
    from netyield.lps import u128
    b = (5).to_bytes(8, "little") + (1).to_bytes(8, "little")
    assert u128(b, 0) == 5 + (1 << 64)


def test_pda_and_curve():
    from netyield.lookup import position_pda, b58decode
    from netyield.fees import ORCA, RAY_CLMM, DAMM_V2, b58encode
    # real mainnet positions (checked 2026-12-08): PDA("position", nft_mint)
    assert position_pda(ORCA, "C4hKN5dcaQXrThRVEcZ2tDqWHPe58PFjUZkbpmEEL8sd") == "19r8Jmiq9iPTPQjw27khEVbBd8jKHP5qecHKye7pHac"
    assert position_pda(RAY_CLMM, "84Zg7QJzMcHmrcfbCe2K23hzArzQbLx8fieNLgEYc5Dv") == "6ReyyXGTSqVxhCCNYcGSXZtWy2hJJn8vk1s6qxhCe8xH"
    assert position_pda(DAMM_V2, "CdzNeW8JXvyzATsgzV1pJcD17PfZVoadWVktW1RyPu7i") == "2cYu2LQwGhxGt9K4VToWWxgm2rzz2gZLTfaYF5zYt8CX"
    a = "45ADcnEoJHRWQxHJ7gWr4xqDtAemvrM6DszrsLkZaPa9"
    assert b58encode(b58decode(a)) == a


def test_sim_value_full_range_is_two_sqrt_p():
    from netyield.sim import _value
    x, y = _value(1.0, 1e-30, 1e30, 3.0)  # sqrt price 3 -> price 9
    assert abs(x * 9 + y - 6.0) < 1e-9  # 2 * L * sqrt(p)


def test_history30_running_net():
    from netyield.sim import history30

    class FakeCG:
        def get(self, path, **kw):
            day = 86400
            if kw["currency"] == "usd":
                rows = [[day * i, 0, 0, 0, 0, 1000.0] for i in range(3)]
            else:
                rows = [[0, 1.0, 0, 0, 1.0, 0], [day, 0, 0, 0, 4.0, 0], [2 * day, 0, 0, 0, 4.0, 0]]
            return {"data": {"attributes": {"ohlcv_list": rows[::-1]}}}

    h = history30(FakeCG(), "pool", lp_fee=0.01, tvl_usd=1000.0)
    assert [r["fees_pct"] for r in h] == [1.0, 2.0, 3.0]
    assert abs(h[1]["il_pct"] - (2 * 2 / 5 - 1) * 100) < 1e-3  # price x4 -> IL -20%
    assert h[-1]["partial"] and h[-1]["fee_apy_pct"] is None


def _pool(window_days, created="2026-05-01T00:00:00Z"):
    return {"window_days": window_days, "pool_created_at": created, "fee_apy_7d_pct": 592.7, "il_7d_pct": -1.8,
            "il_apy_pct": -3.5, "net_apy_pct": 589.2, "net_window_pct": 11.0, "net_per_day_pct": 1.6, "young": False}


def test_window_longer_than_7_days_is_insufficient():
    import datetime as dt
    from netyield.scan import check_window
    now = dt.datetime(2026, 12, 13, tzinfo=dt.timezone.utc)
    p = check_window(_pool(190.0), now=now)  # Punch / SOL: 8 daily candles spread over 190 days
    assert p["insufficient_7d"] and p["net_apy_pct"] is None and p["fee_apy_7d_pct"] is None and not p["young"]


def test_old_pool_with_short_window_is_insufficient_not_new():
    import datetime as dt
    from netyield.scan import check_window
    now = dt.datetime(2026, 12, 13, tzinfo=dt.timezone.utc)
    p = check_window(dict(_pool(3.0), young=True, net_apy_pct=None), now=now)
    assert p["insufficient_7d"] and not p["young"] and p["net_window_pct"] is None


def test_matching_window_and_new_pool_are_kept():
    import datetime as dt
    from netyield.scan import check_window
    now = dt.datetime(2026, 12, 13, tzinfo=dt.timezone.utc)
    assert "insufficient_7d" not in check_window(_pool(7.0), now=now)
    assert "insufficient_7d" not in check_window(_pool(7.4), now=now)
    young = check_window(dict(_pool(3.0, created="2026-12-10T00:00:00Z"), young=True, net_apy_pct=None), now=now)
    assert "insufficient_7d" not in young and young["net_window_pct"] == 11.0


def test_damm_v2_fee_modes():
    import struct
    from netyield.fees import damm_v2_fee

    def acct(cliff, mode, nper, red):
        d = bytearray(64)
        struct.pack_into("<QB", d, 8, cliff, mode)
        struct.pack_into("<H", d, 22, nper)
        struct.pack_into("<Q", d, 32, red)
        return bytes(d)

    assert damm_v2_fee(acct(10_000_000, 0, 0, 0)) == 0.01
    assert damm_v2_fee(acct(10_000_000, 0, 100, 75_000)) == 0.0025  # linear by time
    # market-cap linear schedule (mode 3): was read as exponential and gave 1.9e79
    assert damm_v2_fee(acct(10_000_000, 3, 100, 75_000)) == 0.0025
    assert abs(damm_v2_fee(acct(10_000_000, 1, 10, 1_000)) - 0.01 * 0.9 ** 10) < 1e-12
    assert damm_v2_fee(acct(10_000_000, 2, 100, 75_000)) == 0.01  # rate limiter: base fee is the cliff
    assert 0 <= damm_v2_fee(acct(10_000_000, 4, 100, 75_000)) <= 0.01  # never above the cliff


def test_pnl_flows_and_prices():
    from netyield.pnl import tx_flow, price_at, position_pnl, WSOL
    W, TOK = "wallet", "TokenMint"
    tb = lambda mint, owner, amt, dec: {"mint": mint, "owner": owner, "uiTokenAmount": {"amount": str(amt), "decimals": dec}}
    tx = {"transaction": {"message": {"accountKeys": [{"pubkey": W}, {"pubkey": "pool"}]}},
          "meta": {"err": None, "fee": 5000, "preBalances": [3_000_000_000, 0], "postBalances": [1_999_995_000, 0],
                   "preTokenBalances": [tb(TOK, W, 500_000_000, 6), tb(TOK, "other", 9, 6)],
                   "postTokenBalances": [tb(TOK, W, 100_000_000, 6)]}}
    f = tx_flow(tx, W, [TOK, WSOL])
    assert abs(f[TOK] + 400) < 1e-9 and abs(f[WSOL] + 1.0) < 1e-9  # 400 tokens and 1 SOL went in; the fee is not a deposit
    assert tx_flow({**tx, "meta": {**tx["meta"], "err": {"x": 1}}}, W, [TOK]) is None  # failed tx: nothing moved

    day = 86400
    series = [(10 * day, 2.0), (11 * day, 3.0), (12 * day, 4.0)]
    assert price_at(series, 11 * day + 100) == 3.0
    assert price_at(series, 12 * day + 2 * day, now_price=5.0) == 5.0  # after the last candle: today's price
    assert price_at(series, 1 * day) is None  # long before the history starts: unknown, never guessed
    assert price_at([], 5) is None

    # deposit 400 TOK at $2 + 1 SOL at $100 = $900; later claim 10 TOK at $3; now worth $1000, TOK $2.5, SOL $90
    flows = [(10 * day, {TOK: -400.0, WSOL: -1.0}), (11 * day, {TOK: 10.0, WSOL: 0.0})]
    sol = [(10 * day, 100.0), (11 * day, 95.0)]
    r = position_pnl(flows, TOK, WSOL, 1000.0, 2.5, 90.0, series, sol)
    assert r["deposited_usd"] == 900.0 and r["withdrawn_usd"] == 30.0 and r["pnl_usd"] == 130.0
    assert r["hold_now_usd"] == 390 * 2.5 + 90 and r["vs_hold_usd"] == round(1000 - (390 * 2.5 + 90), 2)
    # deposit older than the price history: no USD PnL, the comparison with holding still stands
    r = position_pnl([(1 * day, {TOK: -400.0, WSOL: -1.0})], TOK, WSOL, 1000.0, 2.5, 90.0, series, sol)
    assert "pnl_usd" not in r and "vs_hold_usd" in r and "note" in r
    # position worth far more than what the wallet put in: flows incomplete, no claim at all
    r = position_pnl([(10 * day, {TOK: -1.0, WSOL: 0.0})], TOK, WSOL, 1000.0, 2.5, 90.0, series, sol)
    assert "pnl_usd" not in r and "vs_hold_usd" not in r


def test_unclaimed_fees_clmm_and_dlmm():
    import struct
    from netyield.fees import ORCA, RAY_CLMM
    from netyield.unclaimed import clmm_unclaimed, dlmm_unclaimed, ORCA_DYNAMIC
    put = lambda d, o, v, n=16: d.__setitem__(slice(o, o + n), v.to_bytes(n, "little"))
    Q = 1 << 64
    # Raydium CLMM: spacing 10, price at tick 55 inside [20, 100]; global growth 9, 2 outside below, 3 outside above
    pool = bytearray(1544); struct.pack_into("<H", pool, 235, 10); struct.pack_into("<i", pool, 269, 55)
    put(pool, 277, 9 * Q); put(pool, 293, 90 * Q)
    pos = bytearray(281); struct.pack_into("<ii", pos, 73, 20, 100); put(pos, 81, 1000)
    put(pos, 97, 1 * Q); put(pos, 113, 10 * Q); struct.pack_into("<QQ", pos, 129, 7, 70)
    arr = bytearray(10240); struct.pack_into("<i", arr, 40, 0)
    for tick, o0, o1 in ((20, 2, 20), (100, 3, 30)):
        o = 44 + 168 * (tick // 10)
        struct.pack_into("<i", arr, o, tick); put(arr, o + 20, 5); put(arr, o + 36, o0 * Q); put(arr, o + 52, o1 * Q)
    a = (RAY_CLMM, bytes(arr))
    # inside = 9 - 2 - 3 = 4; since the checkpoint 1 -> 3 per unit x 1000 liquidity + 7 already owed
    assert clmm_unclaimed(RAY_CLMM, bytes(pool), bytes(pos), a, a) == (3007, 30070)
    assert clmm_unclaimed(RAY_CLMM, bytes(pool), bytes(pos), None, a) is None  # tick array missing: no guess
    assert clmm_unclaimed(RAY_CLMM, bytes(pool), bytes(pos), (ORCA, bytes(arr)), a) is None  # wrong owner
    # Orca dynamic tick array: same numbers, ticks 2 and 10 of the array initialised
    wp = bytearray(653); struct.pack_into("<H", wp, 41, 10); struct.pack_into("<i", wp, 81, 55)
    put(wp, 165, 9 * Q); put(wp, 245, 90 * Q)
    op = bytearray(216); put(op, 72, 1000); struct.pack_into("<ii", op, 88, 20, 100)
    put(op, 96, 1 * Q); struct.pack_into("<Q", op, 112, 7); put(op, 120, 10 * Q); struct.pack_into("<Q", op, 136, 70)
    body = bytearray()
    for i in range(88):
        if i in (2, 10):
            tk = bytearray(113); tk[0] = 1
            put(tk, 33, (2 if i == 2 else 3) * Q); put(tk, 49, (20 if i == 2 else 30) * Q)
            body += tk
        else:
            body += b"\0"
    dyn = ORCA_DYNAMIC + struct.pack("<i", 0) + bytes(32) + ((1 << 2) | (1 << 10)).to_bytes(16, "little") + bytes(body)
    assert clmm_unclaimed(ORCA, bytes(wp), bytes(op), (ORCA, dyn), (ORCA, dyn)) == (3007, 30070)
    # out of range above: growth inside stopped, only what is already owed plus the old growth
    struct.pack_into("<i", wp, 81, 150)
    assert clmm_unclaimed(ORCA, bytes(wp), bytes(op), (ORCA, dyn), (ORCA, dyn)) == (7 + 0 * 1000, 70 + 0)
    # DLMM: one bin, 5 << 64 shares, fee per share grew by 3 (x) and 4 (y), 11 and 12 already pending
    d = bytearray(8120 - 8); o = 4552 - 8
    put(d, o, 1 * Q); put(d, o + 16, 2 * Q); struct.pack_into("<QQ", d, o + 32, 11, 12)
    b = bytearray(144); put(b, 80, 4 * Q); put(b, 96, 6 * Q)
    shares = [5 << 64] + [0] * 69
    assert dlmm_unclaimed(bytes(d), 100, shares, lambda i: bytes(b) if i == 100 else None) == (11 + 15, 12 + 20)
    assert dlmm_unclaimed(bytes(d), 100, shares, lambda i: None) is None
