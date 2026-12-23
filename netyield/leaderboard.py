"""Real PnL of the largest LP wallets: site/pnl.json for the "Best LPs by real PnL" tab.

Runs wallet_pnl (netyield/pnl.py) on the biggest wallets of site/lps.json, largest first, until the time budget
is used. Read-only. `python -m netyield.leaderboard site/lps.json --out site/pnl.json --minutes 25`
"""
import argparse, json, os, sys, time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as Timeout

from .cg import CoinGecko
from .lps import Rpc
from .pnl import wallet_pnl


def row(address, r):
    t = r["total"]
    return {"a": address, "value_usd": t["value_usd"], "deposited_usd": t["deposited_usd"],
            "withdrawn_usd": t["withdrawn_usd"], "pnl_usd": t["pnl_usd"], "pnl_pct": t["pnl_pct"],
            "vs_hold_usd": t["vs_hold_usd"], "positions": t["positions"], "with_pnl": t["with_pnl"],
            "no_pnl_usd": t["no_pnl_usd"], "complete": t["with_pnl"] == t["positions"],
            "top": max(r["positions"], key=lambda p: p.get("usd") or 0)["name"] if r["positions"] else None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("lps", nargs="?", default="site/lps.json")
    ap.add_argument("--out", default="site/pnl.json")
    ap.add_argument("--minutes", type=float, default=20)
    ap.add_argument("--wallet-seconds", type=float, default=75, help="give up on a wallet after this long")
    ap.add_argument("--max", type=int, default=250)
    ap.add_argument("--min-usd", type=float, default=5000)
    args = ap.parse_args()
    wallets = json.load(open(args.lps))["wallets"]
    todo = sorted((a for a, w in wallets.items() if w.get("kind") == "wallet" and w.get("usd", 0) >= args.min_usd),
                  key=lambda a: -wallets[a]["usd"])[:args.max]
    cg, t0, rows, failed = CoinGecko(min_interval=0.05), time.time(), [], 0
    ex = ThreadPoolExecutor(4)  # one wallet at a time; a wallet whose read hangs is left behind, not waited for
    for a in todo:
        if time.time() - t0 > args.minutes * 60:
            break
        try:
            r = ex.submit(wallet_pnl, a, cg, Rpc(min_interval=0.02)).result(timeout=args.wallet_seconds)
        except Timeout:
            failed += 1
            print("timeout", a[:6], flush=True)
            continue
        except Exception as e:
            failed += 1
            print("skip", a[:6], str(e)[:80], flush=True)
            continue
        if r["total"]["with_pnl"]:
            rows.append(row(a, r))
    if len(rows) < 10:
        print(f"only {len(rows)} wallets with a PnL: keeping the old file", flush=True)
        os._exit(1)
    out = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "provenance": "live",
           "source": "each wallet's own Solana transactions on its open LP positions; USD at CoinGecko daily closes; "
                     "value now = pool share x CoinGecko TVL, unclaimed fees as far as they are read",
           "wallets_tried": len(todo), "failed": failed, "wallets": rows}
    json.dump(out, open(args.out, "w"), separators=(",", ":"))
    print(f"{len(rows)} wallets with PnL of {len(todo)} tried, {failed} failed, {time.time() - t0:.0f}s -> {args.out}")
    sys.stdout.flush()
    os._exit(0)  # do not wait for a read that is still hanging


if __name__ == "__main__":
    main()
