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
            rows = [[8 * day - i * day, 1, 0, 0, 1, 1000.0 * (i + 1)] for i in range(8)]
        else:
            rows = [[8 * day - i * day, 1.0, 0, 0, 4.0 if i == 0 else 1.0, 0] for i in range(8)]
        return {"data": {"attributes": {"ohlcv_list": rows}}}


def test_pool_history():
    from netyield.history import pool_history
    # 12:00 on day 8: the window is the open of day 1 to now, 7.5 days, and the volume is that of the same candles
    h = pool_history(FakeCG(), "x", 7, now=8.5 * 86400)
    assert h["vol_avg_usd"] == sum(1000.0 * (i + 1) for i in range(8)) / 7.5
    assert h["price_ratio"] == 4.0 and abs(h["il_fraction"] + 0.2) < 1e-12 and h["il_span_days"] == 7.5


class Candles:
    """rows: {day: (open, close, volume)}; days without trades are simply missing, as at CoinGecko."""
    def __init__(self, rows, step=86400):
        self.rows, self.step = rows, step

    def get(self, path, limit=1000, **kw):
        step = 3600 if path.endswith("/hour") else 86400
        rows = [[d * step, o, 0, 0, c, v] for d, (o, c, v) in sorted(self.rows.items(), reverse=True)]
        return {"data": {"attributes": {"ohlcv_list": rows[:limit]}}}


def test_history_counts_a_crash_on_the_first_day():
    from netyield.history import pool_history
    day, base = 86400, {d: (0.5, 0.5, 100.0) for d in range(94, 101)}
    first = pool_history(Candles({**base, 93: (1.0, 0.5, 5000.0)}), "x", now=100.25 * day)
    assert first["price_ratio"] == 0.5 and first["il_fraction"] < -0.05  # its volume and its price fall both count


def test_history_days_without_trades_are_zero_volume_not_older_candles():
    from netyield.history import pool_history
    day = 86400
    rows = {d: (1.0, 1.0, 100.0) for d in (60, 70, 80, 93, 96, 100)}
    h = pool_history(Candles(rows), "x", now=100.5 * day)
    assert h["il_span_days"] == 7.5 and h["vol_avg_usd"] == 300 / 7.5


def test_history_age_is_the_real_one():
    from netyield.history import pool_history
    day = 86400
    rows = {99: (1.0, 2.0, 50.0), 100: (2.0, 2.0, 50.0)}  # born 1.1 hours ago, across midnight
    now = 100 * day + 1800
    h = pool_history(Candles(rows), "x", created=now - 3960, now=now)
    assert abs(h["il_span_days"] - 3960 / day) < 1e-9 and abs(h["vol_avg_usd"] - 100 / (3960 / day)) < 1e-6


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
                                           "holders": {"count": 900, "distribution_percentage": {"top_10": "12"}}, "gt_score": 80}}
    sol = {"type": "token", "attributes": {"address": "So11111111111111111111111111111111111111112", "symbol": "SOL",
                                           "holders": {"distribution_percentage": {"top_10": "99"}}}}
    assert assess([tok, sol], 100_000, "2026-11-01T00:00:00Z", now)[0] == "LOW"
    tok["attributes"]["holders"]["count"] = 9
    lvl, why, _ = assess([tok, sol], 100_000, "2026-11-01T00:00:00Z", now)
    assert lvl == "HIGH" and why == ["X: only 9 holders"]
    tok["attributes"]["holders"]["count"], tok["attributes"]["mint_authority"] = 900, None
    lvl, why, _ = assess([tok, sol], 100_000, "2026-11-01T00:00:00Z", now)
    assert lvl == "MED" and "not known" in why[0]  # missing data is a reason, never "safe"
    assert assess([], 100_000, "2026-11-01T00:00:00Z", now)[0] == "UNKNOWN"
    tok["attributes"]["freeze_authority"] = "yes"
    lvl, why, _ = assess([tok, sol], 100_000, "2026-12-09T20:00:00Z", now)
    assert lvl == "HIGH" and any("freeze" in w for w in why) and any("hours old" in w for w in why)


def test_risk_price_jump():
    from netyield.scan import add_risk
    tok = {"type": "token", "attributes": {"address": "X", "symbol": "X", "mint_authority": "no", "freeze_authority": "no",
                                           "holders": {"count": 2000, "distribution_percentage": {"top_10": "1"}}, "gt_score": 80}}

    class CG:
        def get(self, path):
            return {"data": [tok]}

    def risk(ratio, window):
        p = {"address": "P", "tvl_usd": 1_000_000, "pool_created_at": "2026-01-01T00:00:00Z", "price_ratio_7d": ratio, "window_days": window}
        add_risk(CG(), p)
        return p["risk"], p["risk_reasons"]
    assert risk(16_600, 3.9) == ("HIGH", ["price up 16,600x within 7 days"])
    assert risk(99, 3.9)[0] == "LOW" and risk(None, None)[0] == "LOW"
    assert risk(16_600, 190)[0] == "LOW"  # months of gaps, not a 7-day jump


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

    h = history30(FakeCG(), "pool", lp_fee=0.01, tvl_usd=1000.0, now=2.5 * 86400)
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
    assert price_at([], 5) is None and price_at(None, 5) is None
    assert price_at([(1 * day, 9.0), (12 * day, 4.0)], 11 * day) is None  # 10 days without a candle: no old price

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


def test_pnl_keeps_ruined_positions():
    from netyield.pnl import position_pnl
    day = 86400
    q = [(d * day, 1.0) for d in range(100)]
    flows = [(90 * day, {"B": 0.0, "Q": -1000.0})]
    r = position_pnl(flows, "B", "Q", 69.0, 0.05, 1.0, q, q, liquidity_now=69.0)
    assert r["pnl_usd"] == -931.0
    r = position_pnl([(90 * day, {"B": -1000.0, "Q": 0.0})], "B", "Q", 0.0, 0.0005, 1.0, q, q, liquidity_now=0.0)
    assert r["pnl_usd"] == -1000.0  # the token itself is worth nothing now
    r = position_pnl([(90 * day, {"B": 0.0, "Q": -100.0})], "B", "Q", 5000.0, 1.0, 1.0, q, q, liquidity_now=5000.0)
    assert "pnl_usd" not in r  # received by transfer: still no claim


def _tx(calls, truncated=False):
    """calls: [(program, instruction name, accounts, depth)] in execution order -> a parsed transaction."""
    top, inner, logs = [], {}, []
    for prog, name, accs, depth in calls:
        ix = {"programId": prog, "accounts": accs, "data": "1"}
        if depth == 1:
            top.append(ix)
        else:
            inner.setdefault(len(top) - 1, []).append(ix)
        logs += [f"Program {prog} invoke [{depth}]", f"Program log: Instruction: {name}", f"Program {prog} success"]
    if truncated:
        logs = logs[:1] + ["Log truncated"]
    return {"transaction": {"message": {"instructions": top}},
            "meta": {"logMessages": logs, "innerInstructions": [{"index": i, "instructions": x} for i, x in inner.items()]}}


def test_lp_instructions_take_only_the_accounts_of_the_add_or_remove():
    from netyield.fees import ORCA, RAY_AMM_V4, b58encode
    from netyield.pnl import lp_instructions
    tx = _tx([("Router", "Route", ["r"], 1), (ORCA, "Swap", ["other_pool"], 2), (ORCA, "IncreaseLiquidityV2", ["my_pool"], 1)])
    assert lp_instructions(tx) == [("IncreaseLiquidityV2", ["my_pool"])]
    assert lp_instructions(_tx([(ORCA, "IncreaseLiquidity", ["p"], 1)], truncated=True)) is None
    v4 = {"transaction": {"message": {"instructions": [
        {"programId": RAY_AMM_V4, "accounts": ["amm"], "data": b58encode(bytes([4, 1, 2]))},
        {"programId": RAY_AMM_V4, "accounts": ["x"], "data": b58encode(bytes([9, 1, 2]))}]}}, "meta": {}}
    assert lp_instructions(v4) == [("Withdraw", ["amm"])]


def test_concentrated_pool_net_uses_full_range_fees():
    from netyield.depth import factor
    from netyield.scan import full_range_fee_apy
    # price 1, 1,000 of each token: full-range liquidity 1,000; the pool holds 16 times that at the price
    assert factor(16_000, 1.0, 1000, 1000) == 1 / 16 and factor(10, 1.0, 1000, 1000) == 1.0
    assert factor(0, 1.0, 1000, 1000) is None
    p = {"dex": "orca", "fee_apy_7d_pct": 80.0, "full_range_fee_factor": 1 / 16, "fee_source": "onchain:orca"}
    assert full_range_fee_apy(p) == 5.0
    assert full_range_fee_apy({**p, "dex": "meteora", "full_range_fee_factor": None}) is None
    assert full_range_fee_apy({**p, "dex": "pumpswap", "full_range_fee_factor": None}) == 80.0
    assert full_range_fee_apy({**p, "dex": "new-dex", "fee_source": "coingecko:pool_fee_percentage",
                               "full_range_fee_factor": None}) is None


def test_raydium_supply_is_the_pools_own_count():
    from netyield.fees import RAY_AMM_V4, RAY_CPMM
    from netyield.lps import raydium_lp_supply
    v4, cp = bytearray(752), bytearray(637)
    struct.pack_into("<Q", v4, 720, 123); struct.pack_into("<Q", cp, 333, 456)
    assert raydium_lp_supply(RAY_AMM_V4, bytes(v4)) == 123 and raydium_lp_supply(RAY_CPMM, bytes(cp)) == 456


def test_only_a_404_means_not_tracked():
    import pytest
    from netyield.cg import NotFound, Unavailable
    from netyield.lookup import cg_pools

    class CG:
        def __init__(self, e):
            self.e = e

        def get(self, *a, **k):
            raise self.e

    assert cg_pools(CG(NotFound("x")), ["a"]) == {}
    with pytest.raises(Unavailable):
        cg_pools(CG(Unavailable("401")), ["a"])


def test_scan_runs_end_to_end(monkeypatch):
    """The whole scan on canned answers: one Orca pool and one fake pool nobody holds."""
    import time
    from netyield import scan
    from netyield.cg import CoinGecko
    now, day = time.time(), 86400

    def row(address, dex, tvl, volume):
        rel = {"dex": {"data": {"id": dex}}, "base_token": {"data": {"id": "solana_B"}}, "quote_token": {"data": {"id": "solana_Q"}}}
        return {"attributes": {"address": address, "name": "B / Q", "reserve_in_usd": tvl, "volume_usd": {"h24": volume},
                               "pool_created_at": "2026-01-01T00:00:00Z"}, "relationships": rel}

    def get(self, path, **kw):
        if path == "/pools/megafilter":
            return {"data": [row("real", "orca", 200_000, 50_000), row("fake", "pumpswap", 4e9, 2_000)]}
        if path.endswith("/info"):
            return {"data": [{"type": "token", "attributes": {"address": "B", "symbol": "B", "mint_authority": "no",
                    "freeze_authority": "no", "holders": {"count": 3 if "fake" in path else 5000}}}]}
        return {"data": {"attributes": {"ohlcv_list": [[now // day * day - i * day, 1, 1, 1, 1, 1000] for i in range(8)]}}}

    monkeypatch.setattr(CoinGecko, "get", get)
    monkeypatch.setattr(scan, "MAIN_DEXES", [])
    monkeypatch.setattr(scan, "pool_fees", lambda a, **k: {x: (0.003, 0.87, "onchain:test") for x in a})
    monkeypatch.setattr(scan, "full_range_factors", lambda a, rpc: {"real": 0.1})
    pools = scan.scan(pages=1, cg=CoinGecko(key="x", min_interval=0), rpc=object())["pools"]
    assert [p["address"] for p in pools] == ["real"]
    assert abs(pools[0]["net_apy_pct"] - pools[0]["fee_apy_7d_pct"] * 0.1) < 1e-9 and pools[0]["risk"] == "LOW"


def test_damm_v2_with_price_limits_has_no_comparison():
    from netyield.depth import full_range_factors
    from netyield.fees import DAMM_V2

    def pool(lo, hi, now):
        d = bytearray(1112)
        for o, v in ((424, lo), (440, hi), (456, now)):
            d[o:o + 16] = v.to_bytes(16, "little")
        return DAMM_V2, bytes(d)

    now = 2 ** 60
    accounts = {"open": pool(4295048016, 79226673521066979257578248091, now), "compounding": pool(0, 2 ** 128 - 1, now),
                "floor": pool(now // 4, 79226673521066979257578248091, now), "ceiling": pool(4295048016, now * 3, now)}

    class R:
        def accounts(self, a):
            return {}
    assert full_range_factors(list(accounts), R(), accounts) == {"open": 1.0, "compounding": 1.0}


def _lp_tx(t, names, flows, accounts, lp=None):
    """A Meteora DLMM transaction with one instruction per name; flows and lp: {mint: change of the wallet W}."""
    from netyield.fees import DLMM
    rows = {**flows, **(lp or {})}

    def side(sign):
        return [{"mint": m, "owner": "W", "uiTokenAmount": {"amount": str(int((10 ** 6 + max(sign * a, 0)) * 10 ** 6)), "decimals": 6}}
                for m, a in rows.items()]
    return {"blockTime": t, "transaction": {"message": {"accountKeys": ["W"], "instructions": [
                {"programId": DLMM, "accounts": acc, "data": "1"} for acc in accounts]}},
            "meta": {"err": None, "fee": 0, "preBalances": [0], "postBalances": [0], "preTokenBalances": side(-1),
                     "postTokenBalances": side(1), "innerInstructions": [], "logMessages": [
                         line for n in names for line in (f"Program {DLMM} invoke [1]", f"Program log: Instruction: {n}",
                                                          f"Program {DLMM} success")]}}


def _fake_chain(monkeypatch, txs, positions=(), prices=None):
    """pnl.py on canned transactions: {signature: (tx, accounts whose history has it)}."""
    from netyield import pnl
    from netyield.fees import DLMM

    def raw(url, method, params):
        if method == "getSignaturesForAddress":
            return [{"signature": s, "err": None, "blockTime": tx["blockTime"]} for s, (tx, of) in txs.items()
                    if params[0] == "W" or params[0] in of]
        if method == "getTransaction":
            return txs[params[0]][0]
        return {"value": [{"owner": DLMM, "space": 904} if a.startswith("POOL") else None for a in params[0]]}

    def info(p):
        return {"address": p, "name": p, "dex": "meteora", "base": "T", "quote": "U", "base_price_usd": 1.0, "quote_price_usd": 1.0}
    monkeypatch.setattr(pnl, "_raw", raw)
    monkeypatch.setattr(pnl, "daily_prices", prices or (lambda cg, pool, token: [(i * 86400, 1.0) for i in range(100)]))
    monkeypatch.setattr(pnl, "cg_pools", lambda cg, ps: {p: info(p) for p in ps})
    monkeypatch.setattr(pnl, "lookup_wallet", lambda *a, **k: {"positions": [
        {"pool": p, "pool_info": info(p), "accounts": ["acc" + p], "usd": usd, "share": 0.1, "in_range": True, "positions": 1,
         "lp_mint": lp} for p, usd, lp in positions]})
    return pnl


class _Net:
    calls, url = 0, "http://test"


def test_open_pnl_makes_no_claim_on_flows_of_several_pools_or_lost_tokens(monkeypatch):
    day = 86400

    def total(positions, txs):
        return _fake_chain(monkeypatch, txs, positions).wallet_pnl("W", _Net(), _Net())["total"]
    add = _lp_tx(10 * day, ["AddLiquidity"], {"U": -1000}, [["POOL_A"]])
    good = total([("POOL_A", 1100, None)], {"a": (add, ["accPOOL_A"])})
    assert good["pnl_usd"] == 100 and good["with_pnl"] == 1
    claim = _lp_tx(20 * day, ["ClaimFee", "ClaimFee"], {"U": 300}, [["POOL_A"], ["POOL_B"]])
    both = total([("POOL_A", 1000, None), ("POOL_B", 1000, None)],
                 {"a": (add, ["accPOOL_A"]), "b": (add, ["accPOOL_B"]), "c": (claim, ["accPOOL_A", "accPOOL_B"])})
    assert both["with_pnl"] == 0  # the 300 would count once per pool
    zap = _lp_tx(20 * day, ["RemoveLiquidity"], {"U": 0}, [["POOL_A"]])
    assert total([("POOL_A", 400, None)], {"a": (add, ["accPOOL_A"]), "z": (zap, ["accPOOL_A"])})["with_pnl"] == 0
    stake = _lp_tx(20 * day, [], {"U": -0.002}, [], lp={"LP": -900})  # the transfer also pays some rent
    assert total([("POOL_A", 100, "LP")], {"a": (add, ["accPOOL_A"]), "s": (stake, ["accPOOL_A"])})["with_pnl"] == 0
    move = _lp_tx(20 * day, ["RemoveLiquidity", "AddLiquidity"], {"U": -5}, [["POOL_A"], ["POOL_A"]])
    assert total([("POOL_A", 1005, None)], {"a": (add, ["accPOOL_A"]), "m": (move, ["accPOOL_A"])})["pnl_usd"] == 0


def test_closed_pnl_has_no_total_when_a_pool_has_no_pnl(monkeypatch):
    day = 86400
    txs = {"a1": (_lp_tx(10 * day, ["AddLiquidity"], {"U": -1000}, [["POOL_A"]]), []),
           "a2": (_lp_tx(12 * day, ["RemoveLiquidity"], {"U": 1010}, [["POOL_A"]]), [])}

    def closed(prices=None):
        return _fake_chain(monkeypatch, txs, (), prices).wallet_closed("W", _Net(), _Net())
    r = closed()
    assert r["total"]["pnl_usd"] == 10 and r["complete"]
    txs["b1"] = (_lp_tx(10 * day, ["AddLiquidity"], {"U": -5000}, [["POOL_B"]]), [])
    txs["b2"] = (_lp_tx(40 * day, ["RemoveLiquidity"], {"T": 9, "U": 40}, [["POOL_B"]]), [])

    def dead_token(cg, pool, token):
        return [(i * day, 1.0) for i in range(20 if (pool, token) == ("POOL_B", "base") else 100)]
    r = closed(dead_token)
    assert r["total"]["pnl_usd"] is None and not r["complete"] and "1 pools have no PnL" in r["missing"]
    assert [p.get("pnl_usd") for p in r["positions"] if p["pool"] == "POOL_A"] == [10]
