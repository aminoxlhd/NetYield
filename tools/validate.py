"""Compare NetYield's fee numbers with the venues' own APIs (Raydium v3, Orca v2).

Read-only. Usage: python tools/validate.py data/scan.json > VALIDATION.md
Checks, per pool: fee tier (exact), TVL, and fee APY. Our fee APY is what LPs keep (after the
protocol's cut) on CoinGecko's 24h volume; the venues show gross fee APR on their own volume,
so the APY check also prints the gap explained by those two differences.
"""
import json, statistics, sys, time, urllib.request


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "netyield-validate/0.1"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def raydium(pools):
    rows = []
    for i in range(0, len(pools), 20):
        chunk = pools[i:i + 20]
        data = get("https://api-v3.raydium.io/pools/info/ids?ids=" + ",".join(p["address"] for p in chunk))["data"]
        by_id = {x["id"]: x for x in data if x}
        for p in chunk:
            x = by_id.get(p["address"])
            if x:
                # Raydium's feeRate adds the CPMM creator fee (paid to the pool creator, not to LPs) to the trade fee.
                # LPs earn from the trade fee only, so that is what our onchain read is compared with.
                trade = (x.get("config") or {}).get("tradeFeeRate")
                trade = trade / 1e6 if trade is not None else x["feeRate"]
                rows.append(dict(venue="Raydium", name=p["name"], fee=p["swap_fee"], their_fee=trade,
                                 creator_fee=round(x["feeRate"] - trade, 9),
                                 tvl=p["tvl_usd"], their_tvl=x["tvl"], vol=p["volume_24h_usd"], their_vol=x["day"]["volume"],
                                 apy=p["fee_apy_pct"], share=p["lp_share"], their_apy=x["day"]["feeApr"]))
    return rows


def orca(pools):
    rows = []
    for p in pools:
        x = get(f"https://api.orca.so/v2/solana/pools/{p['address']}")["data"]
        if x.get("tvlUsdc") is None or x.get("yieldOverTvl") is None:  # Orca has no stats for this pool: nothing to compare
            continue
        rows.append(dict(venue="Orca", name=p["name"], fee=p["swap_fee"], their_fee=x["feeRate"] / 1e6,
                         tvl=p["tvl_usd"], their_tvl=float(x["tvlUsdc"]), vol=p["volume_24h_usd"],
                         their_vol=float((x.get("stats") or {}).get("24h", {}).get("volume") or 0) or None,
                         apy=p["fee_apy_pct"], share=p["lp_share"], their_apy=float(x["yieldOverTvl"]) * 365 * 100))
        time.sleep(0.3)
    return rows


def main(path):
    scan = json.load(open(path))
    P = [p for p in scan["pools"] if p.get("fee_apy_pct") and p.get("risk") != "HIGH"]
    rows = raydium([p for p in P if p["dex"].startswith("raydium")][:60]) + orca([p for p in P if p["dex"] == "orca"][:30])
    print(f"# NetYield validation\n\nScan {scan['generated_at']} ({len(scan['pools'])} pools). Pools checked: "
          f"{len(rows)} (non-HIGH-risk Raydium and Orca pools with a fee APY). Run {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}.\n")
    for venue in ("Raydium", "Orca"):
        R = [r for r in rows if r["venue"] == venue]
        if not R:
            continue
        fee_ok = sum(abs(r["fee"] - r["their_fee"]) < 1e-9 for r in R)
        tvl = [abs(r["tvl"] - r["their_tvl"]) / r["their_tvl"] for r in R if r["their_tvl"]]
        raw = [abs(r["apy"] - r["their_apy"]) / r["their_apy"] for r in R if r["their_apy"]]
        # same basis: gross (undo the LP share) and the venue's own volume
        adj = [abs(r["apy"] / r["share"] * (r["their_vol"] / r["vol"]) - r["their_apy"]) / r["their_apy"]
               for r in R if r["their_apy"] and r["their_vol"] and r["vol"]]
        vol = [r["vol"] / r["their_vol"] for r in R if r["their_vol"]]
        print(f"## {venue} ({len(R)} pools)\n")
        print(f"Fee tier read from the chain equals the venue's trade fee rate in {fee_ok} of {len(R)} pools.\n")
        cr = [r for r in R if r.get("creator_fee", 0) > 1e-9]
        if cr:
            print(f"{len(cr)} of these pools also charge a creator fee ({min(r['creator_fee'] for r in cr) * 100:.2f}% to "
                  f"{max(r['creator_fee'] for r in cr) * 100:.2f}%) that goes to the pool creator, not to LPs. The venue's "
                  f"headline fee rate includes it; NetYield's LP fee does not, on purpose.\n")
        print(f"TVL: median gap {statistics.median(tvl) * 100:.1f}%.\n")
        if vol:
            print(f"24h volume: CoinGecko / venue median {statistics.median(vol):.2f}.\n")
        print(f"Fee APY as shown (LP share, CoinGecko volume): within 20% of the venue in {sum(x < .2 for x in raw)} of {len(raw)}, "
              f"median gap {statistics.median(raw) * 100:.0f}%.\n")
        if adj:
            print(f"Same basis (gross fee, venue volume): within 20% in {sum(x < .2 for x in adj)} of {len(adj)}, "
                  f"median gap {statistics.median(adj) * 100:.1f}%.\n")
        print("| Pool | Fee ours / venue | Fee APY ours | Venue fee APR |\n|---|---|---|---|")
        for r in R[:15]:
            print(f"| {r['name']} | {r['fee'] * 100:.3f}% / {r['their_fee'] * 100:.3f}% | {r['apy']:.1f}% | {r['their_apy']:.1f}% |")
        print()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "data/scan.json")
