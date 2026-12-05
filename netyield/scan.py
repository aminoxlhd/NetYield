"""NetYield scan: every top Solana pool by volume, with its fee APY for LPs.

Usage: python -m netyield.scan --pages 10 --out data/scan.json
"""
import argparse, json, os, time
from .cg import CoinGecko
from .fees import pool_fees
from .apy import fee_apy


def f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def scan(pages=10, min_tvl=10_000, cg=None, rpc=None):
    cg = cg or CoinGecko()
    pools = []
    for row in cg.top_pools(pages=pages):
        a = row["attributes"]
        pools.append({
            "address": a["address"],
            "name": a["name"],
            "dex": row["relationships"]["dex"]["data"]["id"],
            "tvl_usd": f(a.get("reserve_in_usd")),
            "volume_24h_usd": f((a.get("volume_usd") or {}).get("h24")),
            "price_change_24h": f((a.get("price_change_percentage") or {}).get("h24")),
            "pool_created_at": a.get("pool_created_at"),
            "cg_fee_pct": f(a.get("pool_fee_percentage")),
        })
    pools = [p for p in pools if (p["tvl_usd"] or 0) >= min_tvl]
    fees = pool_fees([p["address"] for p in pools], rpc=rpc)
    for p in pools:
        if p["address"] in fees:
            fee, share, method = fees[p["address"]]
        elif p["cg_fee_pct"] is not None:
            fee, share, method = p["cg_fee_pct"] / 100, 1.0, "coingecko:pool_fee_percentage"
        else:
            fee, share, method = None, None, "unknown"
        p.update(swap_fee=fee, lp_share=share, fee_source=method)
        p["fee_apy_pct"] = fee_apy(p["volume_24h_usd"], fee * share if fee is not None else None, p["tvl_usd"])
    pools.sort(key=lambda p: p["fee_apy_pct"] or -1, reverse=True)
    return {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "provenance": "live", "source": "CoinGecko onchain API + Solana mainnet accounts",
            "coingecko_calls": cg.calls, "pools": pools}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", type=int, default=10)
    ap.add_argument("--min-tvl", type=float, default=10_000)
    ap.add_argument("--out", default="data/scan.json")
    args = ap.parse_args()
    res = scan(args.pages, args.min_tvl)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    json.dump(res, open(args.out, "w"), indent=1)
    known = [p for p in res["pools"] if p["fee_apy_pct"] is not None]
    print(f"{len(res['pools'])} pools, {len(known)} with fee, {res['coingecko_calls']} CoinGecko calls")
    for p in known[:15]:
        print(f"{p['fee_apy_pct']:10.1f}%  {p['name'][:22]:22} {p['dex']:16} fee {p['swap_fee']*100:.3f}% tvl ${p['tvl_usd']:,.0f} vol ${p['volume_24h_usd']:,.0f}")


if __name__ == "__main__":
    main()
