"""Build the static NetYield page from a scan: site/index.html + site/scan.json.

Usage: python tools/build_site.py data/scan.json site
The page is one file with no build step; it loads scan.json next to it.
"""
import json, os, shutil, sys

KEEP = ["address", "name", "dex", "tvl_usd", "volume_24h_usd", "pool_created_at", "swap_fee", "lp_share", "fee_source",
        "dlmm_fee_now", "fee_apy_pct", "fee_apy_7d_pct", "vol_avg_7d_usd", "price_ratio_7d", "il_7d_pct", "il_apy_pct",
        "net_apy_pct", "net_window_pct", "net_per_day_pct", "window", "window_days", "young", "risk", "risk_reasons", "token",
        "base", "quote", "insufficient_7d", "full_range_fee_factor"]


def main(src="data/scan.json", out="site"):
    scan = json.load(open(src))
    pools = [{k: p.get(k) for k in KEEP} for p in scan["pools"] if p.get("swap_fee") is not None]
    os.makedirs(out, exist_ok=True)
    json.dump({k: scan[k] for k in ("generated_at", "provenance", "mode", "source", "pool_list") if k in scan} | {"pools": pools},
              open(os.path.join(out, "scan.json"), "w"), separators=(",", ":"))
    shutil.copy(os.path.join(os.path.dirname(__file__), "page.html"), os.path.join(out, "index.html"))
    assets = os.path.join(os.path.dirname(__file__), "assets")
    for f in os.listdir(assets):  # logo and favicon
        shutil.copy(os.path.join(assets, f), os.path.join(out, f))
    lps = os.path.join(os.path.dirname(src), "lps.json")
    if os.path.exists(lps):  # LP wallets per pool, from python -m netyield.lps
        shutil.copy(lps, os.path.join(out, "lps.json"))
    print(f"{len(pools)} pools -> {out}/")


if __name__ == "__main__":
    main(*sys.argv[1:])
