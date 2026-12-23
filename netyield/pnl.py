"""Profit and loss of a wallet's open LP positions, from its own transactions.

For every open position found by lookup_wallet, the history of the position account (or the LP token
account) is read from Solana: each add, remove and fee claim changes the wallet's balance of the pool's
two tokens. Those flows give

  deposited / withdrawn   tokens in and out, valued in USD at the CoinGecko daily price of that day
  value now               share of the pool x CoinGecko TVL + the fees earned and not collected yet
                          (netyield/unclaimed.py: Orca, Raydium CLMM, Meteora DLMM)
  PnL                     value now + withdrawn - deposited
  vs holding              value now - (net tokens put in, at today's CoinGecko price):
                          what providing liquidity added or cost compared with just keeping the tokens

Read-only. Used by the Vercel function api/pnl.py and by `python -m netyield.pnl <wallet>`.
"""
import bisect, json, os, re, sys, time, urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from .cg import live_client, NotFound
from .fees import ORCA, RAY_CLMM, RAY_AMM_V4, RAY_CPMM, DLMM, PUMPSWAP, DAMM_V2
from .lookup import lookup_wallet, cg_pools, b58decode
from .lps import live_rpc

WSOL = "So11111111111111111111111111111111111111112"
MAX_POSITIONS, MAX_SIGS, MAX_TXS = 12, 100, 240
BUDGET_S = float(os.environ.get("NETYIELD_PNL_BUDGET_S", 42))  # seconds of RPC reading per request
MAX_PRICE_AGE = 3 * 86400  # a daily close older than this says nothing about the day of a transaction
THREADS = int(os.environ.get("NETYIELD_PNL_THREADS", 8))  # lower it on a rate-limited public RPC


def tx_flow(tx, wallet, mints):
    """Change of the wallet's balance of each mint in one parsed transaction (UI units).
    Wrapped SOL counts together with native SOL (network fee added back), since LP deposits wrap and unwrap."""
    meta = tx.get("meta") or {}
    if meta.get("err") is not None:
        return None
    out = {m: 0.0 for m in mints}
    for sign, key in ((-1, "preTokenBalances"), (1, "postTokenBalances")):
        for b in meta.get(key) or []:
            if b.get("owner") == wallet and b.get("mint") in out:
                ta = b["uiTokenAmount"]
                out[b["mint"]] += sign * int(ta["amount"]) / 10 ** ta["decimals"]
    if WSOL in out:
        keys = [k["pubkey"] if isinstance(k, dict) else k for k in tx["transaction"]["message"]["accountKeys"]]
        if wallet in keys:
            i = keys.index(wallet)
            lam = meta["postBalances"][i] - meta["preBalances"][i] + (meta.get("fee", 0) if i == 0 else 0)
            out[WSOL] += lam / 1e9
    return out


def _raw(url, method, params):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    for attempt in range(6):
        try:
            req = urllib.request.Request(url, body, {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=20) as r:
                j = json.load(r)
            if "error" in j:
                if j["error"].get("code") == 429:
                    time.sleep(1 + attempt)
                    continue
                return None
            return j["result"]
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500:
                time.sleep(1 + attempt)
                continue
            return None
        except Exception:
            return None
    return None


def daily_prices(cg, pool, token):
    """[(unix day start, close USD)] ascending, for the pool's base or quote token; None when it could not be read."""
    try:
        d = cg.get(f"/networks/solana/pools/{pool}/ohlcv/day", aggregate=1, limit=1000, currency="usd", token=token)
    except NotFound:
        return []
    except Exception:
        return None
    rows = ((d.get("data") or {}).get("attributes") or {}).get("ohlcv_list") or []
    return sorted((int(r[0]), float(r[4])) for r in rows if r[4])


def price_at(series, ts, now_price=None):
    """Close of the daily candle that contains ts (or an earlier one, up to 3 days); today's price for a tx
    after the last candle. None where no price is near enough: never a guess."""
    if not series:
        return None
    i = bisect.bisect_right(series, (ts, float("inf"))) - 1
    if i < 0:
        return series[0][1] if series[0][0] - ts < 2 * 86400 else None
    if ts - series[i][0] > MAX_PRICE_AGE:
        return None
    if i == len(series) - 1 and now_price and ts - series[i][0] > 86400:
        return now_price
    return series[i][1]


def position_pnl(flows, base, quote, value_now, pb_now, pq_now, series_b, series_q, liquidity_now=None):
    """flows: [(unix time, {mint: delta})] for one pool. Returns the PnL dict."""
    dep = wd = 0.0
    net = {base: 0.0, quote: 0.0}
    priced = True
    for ts, f in flows:
        usd = 0.0
        for mint, series, now in ((base, series_b, pb_now), (quote, series_q, pq_now)):
            d = f.get(mint, 0.0)
            if not d:
                continue
            net[mint] -= d
            px = price_at(series, ts, now)
            if px is None:
                priced = False
            else:
                usd += d * px
        if usd < 0:
            dep -= usd
        else:
            wd += usd
    out = {"net_in": {"base": net[base], "quote": net[quote]}, "txs": len(flows),
           "opened": min((t for t, _ in flows), default=None)}
    if pb_now is not None and pq_now is not None and value_now is not None:
        hold = net[base] * pb_now + net[quote] * pq_now
        out["hold_now_usd"] = round(hold, 2)
        out["vs_hold_usd"] = round(value_now - hold, 2)
        out["vs_hold_pct"] = round((value_now - hold) / hold * 100, 2) if hold > 1 else None
    liq = value_now if liquidity_now is None else liquidity_now
    hold = out.get("hold_now_usd")
    if hold is None or liq is None or liq - hold > 0.5 * max(hold, 1):
        # liquidity (before uncollected fees) worth far more than the tokens this wallet put in: funded some other way
        # (LP tokens or a position NFT received by transfer, a deposit from another account): no PnL claim.
        # Worth far less is no reason to stay silent: that is what a ruined position looks like.
        for k in ("hold_now_usd", "vs_hold_usd", "vs_hold_pct"):
            out.pop(k, None)
        out["note"] = "the deposits of this wallet do not explain the position (funded by a transfer?): no PnL"
        return out
    if not priced:
        out["note"] = "no CoinGecko price for the day of a deposit or withdrawal (its daily history covers 6 months): no USD PnL, vs holding only"
    if priced and dep > 0 and value_now is not None:
        out.update(deposited_usd=round(dep, 2), withdrawn_usd=round(wd, 2),
                   pnl_usd=round(value_now + wd - dep, 2), pnl_pct=round((value_now + wd - dep) / dep * 100, 2))
    return out


def wallet_pnl(address, cg=None, rpc=None):
    cg, rpc = cg or live_client(), rpc or live_rpc()
    t0 = time.time()
    w = lookup_wallet(address, cg, rpc, analyse=False)
    pos = [m for m in w["positions"] if m.get("pool_info") and m.get("accounts") and m.get("usd") is not None]
    left_out = [m for m in w["positions"] if m not in pos[:MAX_POSITIONS]]
    pos = pos[:MAX_POSITIONS]
    with ThreadPoolExecutor(THREADS) as ex:
        # 1) signatures of every position account
        jobs = [(m["pool"], a) for m in pos for a in m["accounts"]]
        sigs = {m["pool"]: {} for m in pos}
        partial = set()
        for (pool, _), res in zip(jobs, ex.map(lambda j: _raw(rpc.url, "getSignaturesForAddress",
                                                              [j[1], {"limit": MAX_SIGS}]), jobs)):
            if res is None or len(res) >= MAX_SIGS:
                partial.add(pool)
            for s in res or []:
                if s.get("err") is None:
                    sigs[pool][s["signature"]] = s.get("blockTime") or 0
        # 2) transactions, largest positions first, inside the time and count budget
        todo = []
        for m in pos:
            room = MAX_TXS - len(todo)
            mine = sorted(sigs[m["pool"]].items(), key=lambda x: x[1])
            if len(mine) > room:
                partial.add(m["pool"])
                mine = []
            todo += [(m["pool"], s) for s, _ in mine]

        def get_tx(job):
            if time.time() - t0 > BUDGET_S:
                return None
            return _raw(rpc.url, "getTransaction", [job[1], {"encoding": "jsonParsed",
                                                              "maxSupportedTransactionVersion": 0}])
        txs = list(ex.map(get_tx, todo))
        # 3) daily USD prices of both tokens of every pool (CoinGecko)
        pj = [(m["pool"], t) for m in pos for t in ("base", "quote")]
        series = dict(zip(pj, ex.map(lambda j: daily_prices(cg, *j), pj)))
    rpc.calls += len(jobs) + len(todo)
    flows = {m["pool"]: [] for m in pos}
    unread, moved = set(), set()
    pools_of = Counter(s for by_sig in sigs.values() for s in by_sig)  # one transaction can serve several pools
    lp_mint = {m["pool"]: m.get("lp_mint") for m in pos}
    for (pool, sig), tx in zip(todo, txs):
        if tx is None:
            partial.add(pool)
            unread.add(pool)
            continue
        info = next(m["pool_info"] for m in pos if m["pool"] == pool)
        f = tx_flow(tx, address, [info["base"], info["quote"]])
        if f is None:
            continue
        removal, deposit = removes_and_adds(tx)
        lp_left = lp_mint[pool] and tx_flow(tx, address, [lp_mint[pool]])[lp_mint[pool]] < 0
        if pools_of[sig] > 1 or (lp_left and not removal) or (removal and not deposit and not any(v > 0 for v in f.values())):
            # the wallet's token changes are not the flows of this pool alone: one transaction for several pools,
            # LP tokens staked or sent away, or a removal swapped to a third token
            moved.add(pool)
        elif any(abs(v) > 0 for v in f.values()):
            flows[pool].append((tx.get("blockTime") or 0, f))
    out = []
    for m in pos:
        p = m["pool_info"]
        # value now = liquidity + the fees earned and not collected yet (when they could be read on chain)
        value = round(m["usd"] + (m.get("fees_usd") or 0), 2)
        row = {"pool": m["pool"], "name": p["name"], "dex": p["dex"], "usd": value, "liquidity_usd": m["usd"],
               "unclaimed_usd": m.get("fees_usd"), "share": m["share"],
               "in_range": m["in_range"], "positions": m["positions"]}
        if m["pool"] in moved and m["pool"] not in partial:
            row["note"] = ("a transaction staked or sent the LP tokens, swapped the removed tokens, or served several pools: "
                           "the flows of this pool are not known, no PnL")
        elif m["pool"] in partial or not flows[m["pool"]]:
            row["note"] = ("no deposit found" if m["pool"] not in partial else
                           "transactions could not be read in time (busy RPC): try again" if m["pool"] in unread
                           else "more transactions than one request can read: no PnL")
        elif series[(m["pool"], "base")] is None or series[(m["pool"], "quote")] is None:
            row["note"] = "prices could not be read right now: try again"
            unread.add(m["pool"])
        else:
            row.update(position_pnl(flows[m["pool"]], p["base"], p["quote"], value, p.get("base_price_usd"),
                                    p.get("quote_price_usd"), series[(m["pool"], "base")],
                                    series[(m["pool"], "quote")], liquidity_now=m["usd"]))
        out.append(row)
    done = [r for r in out if "pnl_usd" in r]
    held = [r for r in out if "vs_hold_usd" in r]
    tot = {"positions": len(out) + len(left_out), "with_pnl": len(done),
           "no_pnl_usd": round(sum(r["usd"] for r in out if "pnl_usd" not in r)
                               + sum(m.get("usd") or 0 for m in left_out), 2),
           "value_usd": round(sum(r["usd"] for r in done), 2),
           "unclaimed_usd": round(sum(r.get("unclaimed_usd") or 0 for r in done), 2),
           "deposited_usd": round(sum(r["deposited_usd"] for r in done), 2),
           "withdrawn_usd": round(sum(r["withdrawn_usd"] for r in done), 2),
           "pnl_usd": round(sum(r["pnl_usd"] for r in done), 2),
           "vs_hold_usd": round(sum(r["vs_hold_usd"] for r in held), 2)}
    tot["pnl_pct"] = round(tot["pnl_usd"] / tot["deposited_usd"] * 100, 2) if tot["deposited_usd"] else None
    return {"type": "wallet_pnl", "address": address, "positions": out, "total": tot, "not_read": len(left_out),
            "partial": bool(unread),
            "method": "wallet token flows in each position's own transactions; USD at CoinGecko daily closes; "
                      "value now = pool share x CoinGecko TVL + fees not collected yet (read on chain for Orca, Raydium CLMM "
                      "and Meteora DLMM; LP-token pools keep fees inside the pool; not read for DAMM v2); "
                      "open positions only",
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "provenance": "live",
            "seconds": round(time.time() - t0, 1), "coingecko_calls": cg.calls, "rpc_calls": rpc.calls}


# --- closed positions, from the wallet's own recent history ---
POOL_SPACE = {ORCA: (653, 653), RAY_CLMM: (1544, 1544), DLMM: (904, 904), DAMM_V2: (1112, 1112),
              RAY_CPMM: (637, 637), RAY_AMM_V4: (752, 752), PUMPSWAP: (211, 320)}
LP_IX = re.compile(r"liquidity|position|collect|claim|^deposit|^withdraw", re.I)
HISTORY_TXS, MAX_CLOSED = 200, 12


def lp_instructions(tx):
    """[(instruction name, accounts)] of the liquidity instructions (never swaps) this transaction ran on a DEX we read,
    or None when that cannot be told (the log is cut).

    Instruction names are in the log only. The k-th "Program X invoke" line belongs to the k-th instruction of X in
    execution order: each top-level instruction, then its inner ones. Raydium AMM v4 logs no name; its first data byte
    is 3 for deposit and 4 for withdraw."""
    meta, msg = tx.get("meta") or {}, tx["transaction"]["message"]
    inner = {g["index"]: g.get("instructions") or [] for g in meta.get("innerInstructions") or []}
    order = {}
    for i, ix in enumerate(msg.get("instructions") or []):
        for x in [ix, *inner.get(i, [])]:
            order.setdefault(x.get("programId"), []).append(x)
    out = [({3: "Deposit", 4: "Withdraw"}[b58decode(x["data"])[0]], x.get("accounts") or [])
           for x in order.get(RAY_AMM_V4, []) if x.get("data") and b58decode(x["data"])[:1] in (b"\3", b"\4")]
    if not any(p in POOL_SPACE and p != RAY_AMM_V4 for p in order):
        return out
    seen, stack = {}, []  # stack: (program, its running number)
    for line in meta.get("logMessages") or []:
        if line.startswith("Log truncated"):
            return None
        m = re.match(r"Program (\w+) invoke \[(\d+)\]", line)
        if m:
            n = seen[m.group(1)] = seen.get(m.group(1), -1) + 1
            stack = stack[:int(m.group(2)) - 1] + [(m.group(1), n)]
            continue
        m = re.match(r"Program log: Instruction: (\w+)", line)
        if m and stack:
            prog, n = stack[-1]
            if prog in POOL_SPACE and prog != RAY_AMM_V4 and LP_IX.search(m.group(1)) and "swap" not in m.group(1).lower():
                if n >= len(order.get(prog, [])):
                    return None
                out.append((m.group(1), order[prog][n].get("accounts") or []))
        elif re.match(r"Program \w+ (success|failed)", line) and stack:
            stack.pop()
    return out


def removes_and_adds(tx):
    """(a liquidity removal ran, a deposit ran) in this transaction, from its instruction names."""
    names = [n for n, _ in lp_instructions(tx) or []]
    return (any(re.search(r"remove|decrease|withdraw", n, re.I) for n in names),
            any(re.search(r"add|increase|deposit", n, re.I) for n in names))


def closed_pnl(flows, base, quote, pb_now, pq_now, series_b, series_q):
    """PnL of a pool the wallet has left: withdrawn - deposited, and the result against having kept the tokens."""
    r = position_pnl(flows, base, quote, None, pb_now, pq_now, series_b, series_q)
    r.pop("note", None)
    flows = sorted(flows, key=lambda x: x[0])
    first = sum(flows[0][1].get(m, 0.0) * (p or 0) for m, p in ((base, pb_now), (quote, pq_now))) if flows else 0
    if first >= 0:  # the oldest flow we see is a withdrawal: the deposit is older than the transactions read
        return {**r, "note": "opened before the transactions read: no PnL"}
    dep = wd = 0.0
    for ts, f in flows:
        usd = 0.0
        for mint, series, now in ((base, series_b, pb_now), (quote, series_q, pq_now)):
            px = price_at(series, ts, now) if f.get(mint) else 0.0
            if px is None:
                return {**r, "note": "no CoinGecko price for the day of a deposit or withdrawal: no USD PnL"}
            usd += f.get(mint, 0.0) * px
        dep, wd = (dep - usd, wd) if usd < 0 else (dep, wd + usd)
    if dep <= 0 or wd > 1.5 * dep:
        return {**r, "note": "the deposits read do not explain the withdrawals: no PnL"}
    r.update(deposited_usd=round(dep, 2), withdrawn_usd=round(wd, 2), pnl_usd=round(wd - dep, 2),
             pnl_pct=round((wd - dep) / dep * 100, 2), closed=max(t for t, _ in flows))
    if pb_now is not None and pq_now is not None:
        r["vs_hold_usd"] = round(-(r["net_in"]["base"] * pb_now + r["net_in"]["quote"] * pq_now), 2)
    return r


def wallet_closed(address, cg=None, rpc=None):
    """Pools this wallet provided liquidity to in its last HISTORY_TXS transactions and has since left."""
    cg, rpc = cg or live_client(), rpc or live_rpc()
    t0 = time.time()
    open_pools = {m["pool"] for m in lookup_wallet(address, cg, rpc, analyse=False)["positions"]}
    listed = _raw(rpc.url, "getSignaturesForAddress", [address, {"limit": HISTORY_TXS}])
    if listed is None:
        raise RuntimeError("the wallet's signatures could not be read")
    sigs = [s for s in listed if s.get("err") is None]

    def get_tx(s):
        if time.time() - t0 > BUDGET_S:
            return None
        return _raw(rpc.url, "getTransaction", [s["signature"], {"encoding": "jsonParsed",
                                                                  "maxSupportedTransactionVersion": 0}])
    with ThreadPoolExecutor(THREADS) as ex:
        txs = list(ex.map(get_tx, sigs))
        lp, unread, unassigned = [], sum(1 for tx in txs if not tx), 0
        for tx in txs:
            ixs = lp_instructions(tx) if tx else []
            if ixs is None:
                unread += 1
            elif ixs:
                lp.append((tx, ixs))
        cand = list(dict.fromkeys(a for _, ixs in lp for _, accs in ixs for a in accs))
        chunks = [cand[i:i + 100] for i in range(0, len(cand), 100)]
        space = {}
        for chunk, res in zip(chunks, ex.map(lambda c: _raw(rpc.url, "getMultipleAccounts", [
                c, {"encoding": "base64", "dataSlice": {"offset": 0, "length": 0}}]), chunks)):
            unread += not res
            for k, v in zip(chunk, res["value"] if res else []):
                if v and v["owner"] in POOL_SPACE and POOL_SPACE[v["owner"]][0] <= v.get("space", 0) <= POOL_SPACE[v["owner"]][1]:
                    space[k] = v["owner"]
        by_pool, tainted = {}, set()  # tainted: a flow of this pool is known to be missing
        for tx, ixs in lp:
            pools = {a for _, accs in ixs for a in accs if a in space}
            if len(pools) == 1:
                if not pools <= open_pools:
                    by_pool.setdefault(pools.pop(), []).append(tx)
            elif pools or any(re.search(r"liquidity|^deposit|^withdraw", name, re.I) for name, _ in ixs):
                tainted |= pools
                unassigned += 1  # two pools in one transaction, or a pool account that could not be recognised
        recent = sorted(by_pool, key=lambda p: -max(t.get("blockTime") or 0 for t in by_pool[p]))
        over = len(recent[MAX_CLOSED:])
        recent = recent[:MAX_CLOSED]
        info = cg_pools(cg, recent)
        over += sum(1 for p in recent if p not in info)
        recent = [p for p in recent if p in info]
        pj = [(p, t) for p in recent for t in ("base", "quote")]
        series = dict(zip(pj, ex.map(lambda j: daily_prices(cg, *j), pj)))
    rpc.calls += 1 + len(sigs) + len(chunks)
    out = []
    for pool in recent:
        p = info[pool]
        flows = []
        for tx in by_pool[pool]:
            f = tx_flow(tx, address, [p["base"], p["quote"]])
            if f and any(abs(v) > 0 for v in f.values()):
                flows.append((tx.get("blockTime") or 0, f))
            if f and not any(v > 0 for v in f.values()) and removes_and_adds(tx) == (True, False):
                unassigned += 1  # the removed tokens were swapped to a third one
                tainted.add(pool)
        if not flows:
            continue
        if series[(pool, "base")] is None or series[(pool, "quote")] is None:
            unread += 1
            out.append({"pool": pool, "name": p["name"], "dex": p["dex"], "opened": min(t for t, _ in flows),
                        "note": "prices could not be read right now: try again"})
            continue
        out.append({"pool": pool, "name": p["name"], "dex": p["dex"],
                    **closed_pnl(flows, p["base"], p["quote"], p.get("base_price_usd"), p.get("quote_price_usd"),
                                 series[(pool, "base")], series[(pool, "quote")])})
    for r in out:
        if (unread or r["pool"] in tainted) and "pnl_usd" in r:  # the missing transaction may be this pool's
            for k in ("deposited_usd", "withdrawn_usd", "pnl_usd", "pnl_pct", "vs_hold_usd"):
                r.pop(k, None)
            r["note"] = "a transaction could not be read or booked to one pool: no PnL"
    done = [r for r in out if "pnl_usd" in r]
    no_pnl = len(out) - len(done)
    tot = {"positions": len(out), "with_pnl": len(done),
           "deposited_usd": round(sum(r["deposited_usd"] for r in done), 2),
           "withdrawn_usd": round(sum(r["withdrawn_usd"] for r in done), 2),
           "pnl_usd": round(sum(r["pnl_usd"] for r in done), 2),
           "vs_hold_usd": round(sum(r.get("vs_hold_usd") or 0 for r in done), 2)}
    tot["pnl_pct"] = round(tot["pnl_usd"] / tot["deposited_usd"] * 100, 2) if tot["deposited_usd"] else None
    missing = [text for n, text in (
        (unread, f"{unread} reads failed"), (unassigned, f"{unassigned} transactions could not be booked to one pool"),
        (over, f"{over} more pools are not shown"), (no_pnl, f"{no_pnl} pools have no PnL"),
        (len(listed) >= HISTORY_TXS, f"deposits older than the last {HISTORY_TXS} transactions are not seen")) if n]
    if missing:  # a sum with a hole in it is not a result
        for k in ("deposited_usd", "withdrawn_usd", "pnl_usd", "pnl_pct", "vs_hold_usd"):
            tot[k] = None
    read = sum(1 for t in txs if t)
    return {"type": "wallet_closed", "address": address, "positions": out, "total": tot,
            "transactions_read": read, "oldest": min((t.get("blockTime") or 0 for t in txs if t), default=None),
            "complete": not missing, "missing": missing, "partial": unread > 0,
            "method": "liquidity instructions (not swaps) in the wallet's latest transactions, grouped by pool; "
                      "USD at CoinGecko daily closes; pools the wallet still has a position in are left out",
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "provenance": "live",
            "seconds": round(time.time() - t0, 1), "coingecko_calls": cg.calls, "rpc_calls": rpc.calls}


if __name__ == "__main__":
    print(json.dumps((wallet_closed if "--closed" in sys.argv else wallet_pnl)(sys.argv[1]), indent=1))
