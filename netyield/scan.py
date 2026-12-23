"""NetYield scan: every top Solana pool by volume, with its fee APY for LPs.

Usage: python -m netyield.scan --pages 10 --out data/scan.json
"""
import argparse, datetime as dt, itertools, json, os, time
from concurrent.futures import ThreadPoolExecutor
from .cg import CoinGecko
from .depth import CONCENTRATED_DEXES, average_is_full_range, full_range_factors
from .fees import pool_fees
from .apy import fee_apy, il_apy, net_apy
from .history import pool_history, young_pool_history, unix
from .lps import Rpc
from .risk import assess


MIN_APY_DAYS = 6.5
MAX_WINDOW_EXTRA_DAYS = 1.01  # the window starts at the open of day -7, so it is 7 to 8 days long

# venues where outsiders cannot add liquidity, so there is no LP APY to show
# The four DEX families the page has buttons for, by CoinGecko dex id. Every pool of these
# DEXes above the floors is listed (not just the top by volume). Pump.fun bonding curves
# have no LPs, so Pump.fun means PumpSwap, its AMM.
MAIN_DEXES = ["pumpswap", "meteora", "meteora-damm-v2", "orca", "raydium", "raydium-clmm"]
NO_PUBLIC_LP = {"humidifi", "manifest", "solfi", "tessera", "goonfi", "zerofi", "obric", "phoenix", "openbook"}


def f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def pool_row(row):
    """One CoinGecko pool object -> our pool dict."""
    a = row["attributes"]
    return {
        "address": a["address"],
        "name": a["name"],
        "dex": row["relationships"]["dex"]["data"]["id"],
        "tvl_usd": f(a.get("reserve_in_usd")),
        "volume_24h_usd": f((a.get("volume_usd") or {}).get("h24")),
        "price_change_24h": f((a.get("price_change_percentage") or {}).get("h24")),
        "pool_created_at": a.get("pool_created_at"),
        "cg_fee_pct": f(a.get("pool_fee_percentage")),
        "fdv_usd": f(a.get("fdv_usd")),
        "base_price_native": f(a.get("base_token_price_native_currency")),
        "base_price_usd": f(a.get("base_token_price_usd")),
        "quote_price_usd": f(a.get("quote_token_price_usd")),
        "base": _tok(row, "base_token"),
        "quote": _tok(row, "quote_token"),
    }


def _tok(row, k):
    """Token address from a CoinGecko relationship id like 'solana_<mint>'."""
    i = (((row.get("relationships") or {}).get(k) or {}).get("data") or {}).get("id") or ""
    return i.split("_", 1)[1] if "_" in i else None


def apply_fee(p, fees):
    """Set swap_fee, lp_share, fee_source and 24h fee APY from pool_fees() output (or CoinGecko's fee)."""
    if p["address"] in fees:
        fee, share, method = fees[p["address"]]
    elif p["cg_fee_pct"] is not None:
        fee, share, method = p["cg_fee_pct"] / 100, 1.0, "coingecko:pool_fee_percentage"
    elif p["dex"] in NO_PUBLIC_LP:
        fee, share, method = None, None, "no public LP (prop AMM / order book)"
    else:
        fee, share, method = None, None, "unknown"
    if fee is not None and not (0 <= fee <= 0.5 and 0 <= (share or 0) <= 1):
        # a decoder that misreads an account must never reach the ranking
        fee, share, method = None, None, f"rejected: implausible fee from {method}"
    p.update(swap_fee=fee, lp_share=share, fee_source=method)
    if p["address"] in getattr(pool_fees, "dlmm_fee_now", {}):
        p["dlmm_fee_now"] = pool_fees.dlmm_fee_now[p["address"]]
    p["fee_apy_pct"] = fee_apy(p["volume_24h_usd"], fee * share if fee is not None else None, p["tvl_usd"])


def add_history(cg, p, days=7):
    """7-day (or since-launch) fees, IL and net for one pool with a known fee; updates p."""
    created = unix(p.get("pool_created_at"))
    try:
        h = pool_history(cg, p["address"], days, created)
        p["window"] = f"{days}d"
        if h["price_ratio"] is None or not h["days_used"]:
            h = young_pool_history(cg, p["address"], created=created)
            p["window"] = "since launch (<1d, hourly)"
    except Exception as e:  # one bad pool must not stop the scan
        p["history_error"] = type(e).__name__
        return
    lp_fee = p["swap_fee"] * p["lp_share"]
    p["vol_avg_7d_usd"] = h["vol_avg_usd"]
    p["fee_apy_7d_pct"] = fee_apy(h["vol_avg_usd"], lp_fee, p["tvl_usd"])
    p["price_ratio_7d"] = h["price_ratio"]
    p["il_7d_pct"] = h["il_fraction"] * 100 if h["il_fraction"] is not None else None
    span = h.get("il_span_days")
    p["window_days"] = round(span, 3) if span else None
    p["il_apy_pct"] = il_apy(h["il_fraction"], span)
    # What a full-range LP who joined at the start of the window got against holding: its fees plus its IL.
    fee_fr = full_range_fee_apy(p)
    if fee_fr is not None and h["il_fraction"] is not None and span:
        fee_window = fee_fr / 365 * span
        p["net_window_pct"] = fee_window + h["il_fraction"] * 100
        p["net_per_day_pct"] = p["net_window_pct"] / span
    # Annualising a few hours or days of a new pool gives silly numbers, so the APY needs ~a week.
    p["young"] = not span or span < MIN_APY_DAYS
    p["net_apy_pct"] = None if p["young"] else net_apy(fee_fr, p["il_apy_pct"])
    check_window(p, days)


def full_range_fee_apy(p):
    """Fee APY a full-range deposit got. In a pool that can be concentrated that is the pool average x full_range_fee_factor
    (netyield/depth.py); None where the factor is not known: narrow fees with a full-range IL are nobody's result."""
    if p["fee_apy_7d_pct"] is None or average_is_full_range(p):
        return p["fee_apy_7d_pct"]
    k = p.get("full_range_fee_factor")
    return None if k is None else p["fee_apy_7d_pct"] * k


def check_window(p, days=7, now=None):
    """Drop 7-day numbers whose candles do not cover the last `days` days.

    CoinGecko skips days without trades. A pool older than a week whose first candle inside the window is only a few
    days old is not new, it has gaps. Such pools get insufficient_7d and no
    7-day figures, so they are left out of the 7-day ranking and the new-pool list.
    """
    span = p.get("window_days")
    if span is None:
        return p
    age = None
    if p.get("pool_created_at"):
        now = now or dt.datetime.now(dt.timezone.utc)
        created = dt.datetime.fromisoformat(p["pool_created_at"].replace("Z", "+00:00"))
        age = (now - created).total_seconds() / 86400
    too_long = span > days + MAX_WINDOW_EXTRA_DAYS
    gaps_in_old_pool = span < MIN_APY_DAYS and age is not None and age >= days
    if too_long or gaps_in_old_pool:
        p["insufficient_7d"] = True
        p["young"] = False
        for k in ("vol_avg_7d_usd", "fee_apy_7d_pct", "il_7d_pct", "il_apy_pct", "net_apy_pct", "net_window_pct", "net_per_day_pct"):
            p[k] = None
    return p


def add_risk(cg, p):
    """Risk level from the CoinGecko pool info endpoint; updates p."""
    try:
        info = cg.get(f"/networks/solana/pools/{p['address']}/info").get("data") or []
        # candles with gaps can reach back months: such a price change is not a 7-day one
        in_window = (p.get("window_days") or 0) <= 7 + MAX_WINDOW_EXTRA_DAYS
        p["risk"], p["risk_reasons"], p["token"] = assess(info, p["tvl_usd"], p["pool_created_at"],
                                                          price_ratio=p.get("price_ratio_7d") if in_window else None)
    except Exception:
        p["risk"], p["risk_reasons"] = "UNKNOWN", ["token data could not be read"]
        p["risk_unread"] = True


def looks_fake(p):
    """A pool whose TVL is a made-up price times a token almost nobody holds."""
    holders = (p.get("token") or {}).get("holders")
    return holders is not None and holders < 100 and (p["tvl_usd"] or 0) > 100_000 \
        and (p["volume_24h_usd"] or 0) < 0.01 * p["tvl_usd"]


def scan(pages=10, min_tvl=10_000, cg=None, rpc=None, history_top=150, days=7, dex_min_volume=1_000, workers=6):
    cg = cg or CoinGecko()
    pools = []
    if cg.key:
        # top pools of every DEX by volume, then every pool of the main DEXes with some trading
        rows = itertools.chain(cg.megafilter(max_pages=pages, reserve_min=min_tvl),
                               *(cg.megafilter(max_pages=200, reserve_min=min_tvl, volume_min=dex_min_volume, dexes=d)
                                 for d in MAIN_DEXES))
    else:
        rows = cg.top_pools(pages=pages)
    seen = set()
    for row in rows:
        if row["attributes"]["address"] in seen:
            continue
        seen.add(row["attributes"]["address"])
        pools.append(pool_row(row))
    pools = [p for p in pools if (p["tvl_usd"] or 0) >= min_tvl]
    src = "megafilter" if cg.key else "top_pools"
    # market cap in lamports for PumpSwap fee tiers: FDV in USD -> SOL via the base token's SOL price
    mcap = {}
    for p in pools:
        if p["fdv_usd"] and p["base_price_native"] and p["base_price_usd"]:
            mcap[p["address"]] = int(p["fdv_usd"] * p["base_price_native"] / p["base_price_usd"] * 1e9)
    fees = pool_fees([p["address"] for p in pools], rpc=rpc, mcap_lamports=mcap)
    # one RPC request per 100 accounts; without it Orca and Raydium CLMM pools simply get no net
    factors = full_range_factors([p["address"] for p in pools if p["dex"] in CONCENTRATED_DEXES], rpc or Rpc())
    for p in pools:
        apply_fee(p, fees)
        p["full_range_fee_factor"] = factors.get(p["address"])
    # 7-day view for the pools with a known fee, highest 24h volume first (2 OHLCV calls each)
    ranked = sorted((p for p in pools if p["swap_fee"] is not None), key=lambda p: p["volume_24h_usd"] or 0, reverse=True)
    # risk flags for every pool with a fee (1 pool-info call each)
    with ThreadPoolExecutor(workers) as ex:  # the client's lock keeps the shared rate limit
        list(ex.map(lambda p: (add_history(cg, p, days), add_risk(cg, p)), ranked[:history_top]))
    pools = [p for p in pools if not looks_fake(p)]
    pools.sort(key=lambda p: (p.get("net_apy_pct") is not None, p.get("net_apy_pct") or p["fee_apy_pct"] or -1e9), reverse=True)
    return {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "provenance": "live", "source": "CoinGecko onchain API + Solana mainnet accounts",
            "coingecko_calls": cg.calls, "pool_list": src, "pools": pools}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", type=int, default=40)
    ap.add_argument("--min-tvl", type=float, default=10_000)
    ap.add_argument("--out", default="data/scan.json")
    ap.add_argument("--history-top", type=int, default=5000)
    ap.add_argument("--min-volume", type=float, default=1_000, help="24h volume floor for the per-DEX lists")
    args = ap.parse_args()
    res = scan(args.pages, args.min_tvl, history_top=args.history_top, dex_min_volume=args.min_volume)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    json.dump(res, open(args.out, "w"), indent=1)
    known = [p for p in res["pools"] if p["fee_apy_pct"] is not None]
    print(f"{len(res['pools'])} pools, {len(known)} with fee, {res['coingecko_calls']} CoinGecko calls")
    young = [p for p in res["pools"] if p.get("young") and p.get("net_per_day_pct") is not None]
    print(f"{len(young)} young pools (<{MIN_APY_DAYS} days of history): net per day, best first")
    for p in sorted(young, key=lambda p: p["net_per_day_pct"], reverse=True)[:8]:
        print(f"  {p['net_per_day_pct']:8.1f}%/day over {p['window_days']*24:5.1f}h  IL {p['il_7d_pct']:7.1f}%  {p['name'][:20]:20} tvl ${p['tvl_usd']:,.0f}")
    for p in [p for p in res["pools"] if p.get("net_apy_pct") is not None][:20]:
        print(f"net {p['net_apy_pct']:9.1f}%  fee7d {p['fee_apy_7d_pct'] or 0:8.1f}%  IL {p['il_apy_pct']:9.1f}%  {p['name'][:20]:20} {p['dex']:15} fee {p['swap_fee']*100:.3f}% tvl ${p['tvl_usd']:,.0f}")


if __name__ == "__main__":
    main()
