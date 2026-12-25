"""Small scan for the free CoinGecko Demo key (10,000 calls a month): the most traded pools, once a day.

The Demo key has no megafilter and no liquidity events, so this scan
- keeps a watch list of pools by 24h volume (state/small.json), refreshed with page 1 of each DEX's pool list,
- reads every watched pool with the multi endpoint (30 pools per call),
- keeps the first `size` pools by volume that are not high risk and have a full 7 days of candles,
- spends one daily-candle call per pool, plus one hourly call for the pools the range simulator covers,
- reads a pool's token data again only after 4 to 10 days, and leaves a high-risk pool alone for HIGH_DAYS days.
That is about 270 calls a day once the watch list is filled; MAX_CALLS keeps a month under 10,000.

The API functions then answer from netyield/small.json (class Stored) and make no CoinGecko call at all, so visitors
cannot use up the monthly calls. That file is what switches them to this mode; without it they read CoinGecko live.

Volume: one call returns candles in the quote token. Its dollar value is the quote amount x the quote's dollar price in
the same candle (average of open, high, low and close). USDC and USDT count as $1, SOL is read once from SOL/USDC; a pool
quoted in anything else costs a second call.

Usage: COINGECKO_DEMO_KEY=... python -m netyield.small --out data/scan.json
"""
import argparse, calendar, json, os, time, zlib

from .cg import CoinGecko, Unavailable
from .depth import CONCENTRATED_DEXES, full_range_factors
from .fees import pool_fees
from .lps import Rpc
from .history import unix
from .risk import assess
from .scan import MAIN_DEXES, MAX_WINDOW_EXTRA_DAYS, add_history, apply_fee, looks_fake, pool_row

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
FILE = os.path.join(ROOT, "netyield", "small.json")
STATE = os.path.join(ROOT, "state", "small.json")
SOL = "So11111111111111111111111111111111111111112"
STABLE = {"EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"}
SOL_USDC = "Czfq3xZZDmsdGdUyrNLtRhGc47cXcZtLG4crryfu44zE"  # Orca SOL/USDC, base SOL
SIMULATED = ("orca", "raydium-clmm")
LIMIT = {"day": 31, "hour": 169}
WATCH, HIGH_DAYS, MIN_AGE_DAYS = 400, 28, 8
MAX_CALLS, FIRST_CALLS = 320, 600  # per scan; the first one has every pool's token data to read
INFO_KEYS = ("symbol", "address", "mint_authority", "freeze_authority", "is_honeypot", "holders", "coingecko_coin_id",
             "developer_holding_percentage", "gt_score")


class Stored:
    """Answers the two candle questions of history.py and sim.py from the last small scan. Never calls CoinGecko."""
    calls = 0

    def __init__(self, data):
        self.rows = {p["address"]: p for p in data["pools"]}
        self.candles, self.now, self.generated_at = data["candles"], data["now"], data["generated_at"]

    def get(self, path, **params):
        part = path.split("/")  # /networks/solana/pools/<address>/ohlcv/<timeframe>
        rows = self.candles.get(part[4], {}).get(part[6]) if len(part) == 7 and part[5] == "ohlcv" else None
        if rows is None:
            raise Unavailable("not in the stored scan")
        usd = params["currency"] == "usd"
        out = [[t, None, None, None, c_usd, v] if usd else [t, o, None, None, c, None] for t, o, c, c_usd, v in rows]
        return {"data": {"attributes": {"ohlcv_list": out[:params["limit"]]}}}


def stored(path=FILE):
    """The last small scan, or None when the site runs on a full scan."""
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return Stored(json.load(f))


def candles(cg, address, timeframe, currency):
    d = cg.get(f"/networks/solana/pools/{address}/ohlcv/{timeframe}", aggregate=1, limit=LIMIT[timeframe], currency=currency)
    return [[int(r[0])] + [float(x or 0) for x in r[1:6]] for r in d["data"]["attributes"]["ohlcv_list"] or []]


def in_usd(rows, close_usd, mean_usd):
    """Quote-token candles -> [t, open, close, close in USD, volume in USD], newest first. A candle without a dollar price
    of its quote token is an error: leaving it out would read as a day without trades."""
    return [[t, o, c, c * close_usd(t), v * mean_usd(t)] for t, o, h, lo, c, v in rows]


def pool_candles(cg, p, timeframe, sol):
    rows = candles(cg, p["address"], timeframe, "token")
    if p["quote"] in STABLE:
        return in_usd(rows, lambda t: 1.0, lambda t: 1.0)
    if p["quote"] == SOL:
        return in_usd(rows, lambda t: sol[timeframe][t][3], lambda t: sum(sol[timeframe][t][:4]) / 4)
    usd = {r[0]: r for r in candles(cg, p["address"], timeframe, "usd")}
    return [[r[0], r[1], r[4], usd[r[0]][4], usd[r[0]][5]] for r in rows]


def candidates(cg, watch, high=()):
    """Pool dicts of the watch list and of page 1 of each DEX, most 24h volume first, without the pools in `high`."""
    found = dict.fromkeys(watch)
    for path in ["/networks/solana/pools"] + [f"/networks/solana/dexes/{d}/pools" for d in MAIN_DEXES]:
        for r in cg.get(path, page=1, sort="h24_volume_usd_desc").get("data") or []:
            found[r["attributes"]["address"]] = None
    found, out = [a for a in found if a not in high], []
    for i in range(0, len(found), 30):
        rows = cg.get("/networks/solana/pools/multi/" + ",".join(found[i:i + 30]), include="dex").get("data") or []
        out += [pool_row(r) for r in rows]
    return sorted(out, key=lambda p: -(p["volume_24h_usd"] or 0))


def token_info(cg, address, info, now):
    """Token data of a pool, from the state while it is fresh: 4 to 10 days by address, so the reads spread over the week."""
    old = info.get(address)
    if not old or now - old["at"] >= (4 + zlib.crc32(address.encode()) % 7) * 86400:
        rows = cg.get(f"/networks/solana/pools/{address}/info").get("data") or []
        old = info[address] = {"at": int(now), "rows": [
            {"type": r.get("type"), "attributes": {k: r["attributes"].get(k) for k in INFO_KEYS}} for r in rows]}
    return old["rows"]


def scan(cg, rpc, state, size=150, min_tvl=50_000, max_calls=MAX_CALLS, now=None):
    """-> (scan like netyield.scan.scan, candles by pool, new state)."""
    now = now or time.time()
    info = dict(state.get("info") or {})
    high = {a: t for a, t in (state.get("high") or {}).items() if now - t < HIGH_DAYS * 86400}
    cands = candidates(cg, state.get("watch") or [], high)
    # a pool without its first full week cannot be ranked: no call is spent on it, it only stays on the watch list
    pools = [p for p in cands if (p["tvl_usd"] or 0) >= min_tvl
             and now - (unix(p["pool_created_at"]) or 0) >= MIN_AGE_DAYS * 86400]
    mcap = {p["address"]: int(p["fdv_usd"] * p["base_price_native"] / p["base_price_usd"] * 1e9)
            for p in pools if p["fdv_usd"] and p["base_price_native"] and p["base_price_usd"]}
    fees = pool_fees([p["address"] for p in pools], rpc=rpc, mcap_lamports=mcap)
    factors = full_range_factors([p["address"] for p in pools if p["dex"] in CONCENTRATED_DEXES], rpc)
    sol = {tf: {r[0]: r[1:] for r in candles(cg, SOL_USDC, tf, "usd")} for tf in LIMIT}
    out, stored_candles, unread = [], {}, 0
    for p in pools:
        if len(out) == size or cg.calls > max_calls - 4:  # one pool costs 4 calls at most
            break
        apply_fee(p, fees)
        p["full_range_fee_factor"] = factors.get(p["address"])
        if p["swap_fee"] is None:
            continue
        try:
            rows = token_info(cg, p["address"], info, now)
            level = assess(rows, p["tvl_usd"], p["pool_created_at"])[0]
            if level == "HIGH":
                high[p["address"]] = int(now)
            if level in ("HIGH", "UNKNOWN"):
                continue
            mine = {"day": pool_candles(cg, p, "day", sol)}
            add_history(Stored({"pools": [], "candles": {p["address"]: mine}, "now": now, "generated_at": None}), p)
            if p.get("young") or p.get("insufficient_7d") or p.get("fee_apy_7d_pct") is None:
                continue
            in_window = p["window_days"] <= 7 + MAX_WINDOW_EXTRA_DAYS
            p["risk"], p["risk_reasons"], p["token"] = assess(rows, p["tvl_usd"], p["pool_created_at"],
                                                              price_ratio=p["price_ratio_7d"] if in_window else None)
            if p["risk"] == "HIGH" or looks_fake(p):
                continue
            if p["dex"] in SIMULATED:
                mine["hour"] = pool_candles(cg, p, "hour", sol)
        except (Unavailable, LookupError, TypeError, ValueError) as e:  # one bad pool must not stop the scan
            unread += 1
            print(f"  not read: {p['name']} {p['dex']}: {type(e).__name__}")
            continue
        out.append(p)
        stored_candles[p["address"]] = mine
    watch = [p["address"] for p in cands if p["address"] not in high][:WATCH]
    state = {"watch": watch, "info": {a: info[a] for a in watch if a in info}, "high": high}
    out.sort(key=lambda p: (p.get("net_apy_pct") is not None, p.get("net_apy_pct") or p["fee_apy_pct"] or -1e9), reverse=True)
    return {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)), "provenance": "live", "mode": "small",
            "source": "CoinGecko onchain API + Solana mainnet accounts", "coingecko_calls": cg.calls, "not_read": unread,
            "pool_list": f"{size} most traded pools with 7 days of history, not high risk", "pools": out}, stored_candles, state


def due(path=os.path.join(ROOT, "site", "scan.json"), hours=20, now=None):
    """False when the published scan is a small one made less than `hours` ago: GitHub starts the job four times a day."""
    try:
        with open(path) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return True
    made = time.strptime(d["generated_at"], "%Y-%m-%dT%H:%M:%SZ")
    return d.get("mode") != "small" or (now or time.time()) - calendar.timegm(made) >= hours * 3600


def load_state(path=STATE):
    """The saved watch list; the first time, the pools of the published full scan that are not high risk."""
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    with open(os.path.join(ROOT, "site", "scan.json")) as f:
        pools = json.load(f)["pools"]
    pools.sort(key=lambda p: -(p["volume_24h_usd"] or 0))
    return {"watch": [p["address"] for p in pools if p.get("risk") in ("LOW", "MED") and (p["tvl_usd"] or 0) >= 50_000][:WATCH],
            "info": {}, "high": {}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/scan.json")
    ap.add_argument("--size", type=int, default=150)
    ap.add_argument("--max-calls", type=int, default=None)
    args = ap.parse_args()
    now, state = time.time(), load_state()
    limit = args.max_calls or (MAX_CALLS if state["info"] else FIRST_CALLS)
    res, by_pool, state = scan(CoinGecko(), Rpc(), state, args.size, max_calls=limit, now=now)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(args.out, "w") as f:
        json.dump(res, f, indent=1)
    if len(res["pools"]) < 0.8 * args.size:
        raise SystemExit(f"only {len(res['pools'])} pools, keeping the old data")
    with open(STATE, "w") as f:
        json.dump(state, f, separators=(",", ":"))
    with open(FILE, "w") as f:
        json.dump({"generated_at": res["generated_at"], "now": now, "pools": res["pools"], "candles": by_pool}, f,
                  separators=(",", ":"))
    print(f"{len(res['pools'])} pools, {sum(p['net_apy_pct'] is not None for p in res['pools'])} compared with holding, "
          f"{res['not_read']} not read, {res['coingecko_calls']} CoinGecko calls")


if __name__ == "__main__":
    main()
