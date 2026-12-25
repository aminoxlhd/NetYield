"""Live lookup of any Solana address: a pool (any DEX CoinGecko tracks) or a wallet.

Pool  -> fee read onchain, 24h and 7-day fee APY, IL, net APY (or net since launch for young pools),
         risk flags, the wallets that provide its liquidity, and the latest adds / removes.
Wallet -> every LP position it holds on Orca, Raydium CLMM, Meteora DLMM and DAMM v2 (position accounts and
         position NFTs) and its LP tokens of PumpSwap, Raydium AMM v4 and CPMM, each with its share of the
         pool, value (share x CoinGecko TVL), range, the pool's net APY, and its recent adds / removes.
Read-only. Used by the Vercel function api/lookup.py and by `python -m netyield.lookup <address>`.
"""
import hashlib, json, struct, sys, time
from concurrent.futures import ThreadPoolExecutor

from .cg import live_client, NotFound
from .depth import full_range_factors
from .fees import ORCA, RAY_CLMM, RAY_AMM_V4, RAY_CPMM, DLMM, PUMPSWAP, DAMM_V2, b58encode, pool_fees
from .lps import live_rpc, raydium_lp_supply, positions, clmm_value, u128, SYSTEM, dlmm_parse, dlmm_values
from .scan import pool_row, apply_fee, add_history, add_risk
from .unclaimed import clmm_unclaimed, dlmm_unclaimed, array_start, tick_array_seed, ORCA_TICKS, RAY_TICKS

NOT_TRACKED = "CoinGecko does not track this pool"
NOT_LISTED = "this pool is not in the current list (the most traded pools with 7 days of history that are not high risk)"
MAX_ANALYSED = 12  # pools of one wallet that get fee, history and risk (4 CoinGecko calls each)
DEX_PROGRAMS = {ORCA, RAY_CLMM, RAY_AMM_V4, RAY_CPMM, DLMM, PUMPSWAP, DAMM_V2}
TOKEN = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022 = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
RAY_AMM_V4_AUTH = "5Q544fKrFoe6tsEbD7S8EmxGTJYAKtTVhAW5Q5pge4j1"
RAY_CPMM_AUTH = "GpMZbSM2GgvTKHJirzeGfMFoaZ8UR2X7F4v8vHTvxFbL"
ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
DLMM_POSITION_V2 = b58encode(hashlib.sha256(b"account:PositionV2").digest()[:8])

# --- program derived addresses (pure Python: sha256 + ed25519 on-curve test) ---
_P = 2 ** 255 - 19
_D = -121665 * pow(121666, _P - 2, _P) % _P


def b58decode(s):
    n = 0
    for c in s:
        n = n * 58 + ALPHABET.index(c)
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    return b"\0" * (len(s) - len(s.lstrip("1"))) + raw


def on_curve(b):
    y = int.from_bytes(b, "little") & ((1 << 255) - 1)
    if y >= _P:
        return False
    u, v = (y * y - 1) % _P, (_D * y * y + 1) % _P
    x2 = u * pow(v, _P - 2, _P) % _P
    if x2 == 0:
        return not (b[31] >> 7)
    return pow(x2, (_P - 1) // 2, _P) == 1


def find_pda(seeds, program):
    prog = b58decode(program)
    for bump in range(255, -1, -1):
        h = hashlib.sha256(b"".join(seeds) + bytes([bump]) + prog + b"ProgramDerivedAddress").digest()
        if not on_curve(h):
            return b58encode(h)
    raise ValueError("no PDA")


def position_pda(program, nft_mint):
    return find_pda([b"position", b58decode(nft_mint)], program)


# --- shared helpers ---
def cg_pools(cg, addresses):
    """CoinGecko pool rows for up to 30 addresses per call -> {address: pool dict}."""
    if hasattr(cg, "rows"):  # the stored small scan
        return {a: dict(cg.rows[a]) for a in addresses if a in cg.rows}
    out = {}
    addresses = list(dict.fromkeys(addresses))
    for i in range(0, len(addresses), 30):
        chunk = addresses[i:i + 30]
        try:
            rows = cg.get("/networks/solana/pools/multi/" + ",".join(chunk), include="dex").get("data") or []
        except NotFound:  # the only answer that means "not tracked"; a refused key or an outage must not look like it
            continue
        for r in rows:
            p = pool_row(r)
            out[p["address"]] = p
    return out


def events_for(cg, pool):
    try:
        rows = cg.get(f"/networks/solana/pools/{pool}/liquidity_events").get("data") or []
    except Exception:
        return None  # CoinGecko has liquidity events for PumpSwap and Meteora DAMM v2 pools only
    return [{"t": a.get("block_timestamp"), "kind": a.get("kind"), "wallet": a.get("tx_from_address"),
             "usd": round(float(a.get("volume_in_usd") or 0), 2), "tx": a.get("tx_hash")}
            for a in (r["attributes"] for r in rows)]


def analyse_pools(cg, rpc, pools):
    """Fee, history and risk for pool dicts (in place)."""
    if hasattr(cg, "rows"):  # the stored scan has them already
        return
    mcap = {p["address"]: int(p["fdv_usd"] * p["base_price_native"] / p["base_price_usd"] * 1e9)
            for p in pools if p.get("fdv_usd") and p.get("base_price_native") and p.get("base_price_usd")}
    fees = pool_fees([p["address"] for p in pools], rpc=rpc, mcap_lamports=mcap)
    for p in pools:
        apply_fee(p, fees)
    factors = full_range_factors([p["address"] for p in pools], rpc)
    for p in pools:
        p["full_range_fee_factor"] = factors.get(p["address"])

    def one(p):
        if p["swap_fee"] is not None:
            add_history(cg, p)
        add_risk(cg, p)
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(one, pools))


# --- pool lookup ---
def lookup_pool(address, cg, rpc, account=None):
    pools = cg_pools(cg, [address])
    if address not in pools:
        return {"type": "pool", "address": address, "error": NOT_LISTED if hasattr(cg, "rows") else NOT_TRACKED}
    p = pools[address]
    analyse_pools(cg, rpc, [p])
    owner, data = account or rpc.accounts([address])[address]
    lps, n_pos, burned = [], None, None
    try:
        pos = positions(rpc, address, owner, data)
        supply = next((v for k, kind, v, _ in pos if kind == "supply"), None)
        burned_v = next((v for k, kind, v, _ in pos if kind == "burned"), 0.0)
        pos = [x for x in pos if x[1] not in ("supply", "burned")]
        total = supply or sum(v for _, _, v, _ in pos)
        n_pos = len(pos)
        burned = round(burned_v / total, 6) if burned_v and total else None
        agg = {}
        for key, kind, v, inr in pos:
            e = agg.setdefault(key, [0.0, False, 0, kind])
            e[0] += v
            e[1] = e[1] or inr
            e[2] += 1
        top = sorted(agg.items(), key=lambda kv: -kv[1][0])[:15]
        owners = rpc.nft_owners([k for k, e in top if e[3] == "nft"])
        merged = {}
        for key, (v, inr, n, kind) in top:
            w = owners.get(key) if kind == "nft" else key
            if not w or not total:
                continue
            m = merged.setdefault(w, {"wallet": w, "share": 0.0, "usd": 0.0, "in_range": False, "positions": 0})
            m["share"] += v / total
            m["usd"] += v / total * (p["tvl_usd"] or 0)
            m["in_range"] = m["in_range"] or inr
            m["positions"] += n
        lps = sorted(merged.values(), key=lambda m: -m["share"])
        for m in lps:
            m["share"], m["usd"] = round(m["share"], 6), round(m["usd"], 2)
    except Exception:
        lps = [{"error": "LP wallets could not be read"}]
    return {"type": "pool", "address": address, "pool": p, "lps": lps, "positions": n_pos, "burned_share": burned,
            "events": events_for(cg, address)}


# --- wallet lookup ---
def token_accounts(rpc, wallet):
    out = []
    for prog in (TOKEN, TOKEN_2022):
        res = rpc.call("getTokenAccountsByOwner", [wallet, {"programId": prog}, {"encoding": "jsonParsed"}])["value"]
        for a in res:
            info = a["account"]["data"]["parsed"]["info"]
            amt = info["tokenAmount"]
            if int(amt["amount"]) > 0:
                out.append({"mint": info["mint"], "amount": int(amt["amount"]), "decimals": amt["decimals"],
                            "pubkey": a["pubkey"]})
    return out


def lookup_wallet(address, cg, rpc, analyse=True):
    t0 = time.time()
    acct_of = {}  # pool -> the position accounts / LP token accounts behind it (their history gives the PnL)
    held = token_accounts(rpc, address)
    # 1) position NFTs: Orca, Raydium CLMM, DAMM v2 positions live at PDA("position", nft_mint)
    nfts = [t["mint"] for t in held if t["amount"] == 1 and t["decimals"] == 0]
    cand = {}
    for m in nfts:
        for prog in (ORCA, RAY_CLMM, DAMM_V2):
            cand[position_pda(prog, m)] = (prog, m)
    accs = rpc.accounts(list(cand)) if cand else {}
    nft_pos = []
    for pda, (prog, m) in cand.items():
        if pda in accs and accs[pda][0] == prog:
            d = accs[pda][1]
            acct_of.setdefault(b58encode(d[41:73] if prog == RAY_CLMM else d[8:40]), []).append(pda)
            if prog == ORCA:
                nft_pos.append((b58encode(d[8:40]), prog, u128(d, 72), *struct.unpack_from("<ii", d, 88), d))
            elif prog == RAY_CLMM:
                nft_pos.append((b58encode(d[41:73]), prog, u128(d, 81), *struct.unpack_from("<ii", d, 73), d))
            else:
                nft_pos.append((b58encode(d[8:40]), prog, u128(d, 152) + u128(d, 168) + u128(d, 184), None, None, d))
    # 2) DLMM positions are owned by the wallet directly
    dlmm = rpc.gpa(DLMM, 40, address, {"offset": 8, "length": 400_000},
                   [{"memcmp": {"offset": 0, "bytes": DLMM_POSITION_V2}}])
    dlmm_pos = [(b58encode(d[0:32]), pk, *dlmm_parse(d, base=8)[1:]) for pk, d in dlmm if len(d) >= 7920 - 8]
    dlmm_raw = dict(dlmm)
    for pool, pk, *_ in dlmm_pos:
        acct_of.setdefault(pool, []).append(pk)
    # 3) LP tokens: the LP mint's authority tells the DEX
    fung = [t for t in held if not (t["amount"] == 1 and t["decimals"] == 0)]
    mints = rpc.accounts([t["mint"] for t in fung]) if fung else {}
    lp_tok = []
    pump_auth = {}
    for t in fung:
        if t["mint"] not in mints:
            continue
        md = mints[t["mint"]][1]
        if struct.unpack_from("<I", md, 0)[0] != 1:
            continue
        auth = b58encode(md[4:36])
        if auth == RAY_AMM_V4_AUTH:
            lp_tok.append((t, RAY_AMM_V4, 464, None))
        elif auth == RAY_CPMM_AUTH:
            lp_tok.append((t, RAY_CPMM, 136, None))
        else:
            pump_auth[auth] = t
    if pump_auth:  # a PumpSwap LP mint's authority is the pool itself
        a2 = rpc.accounts(list(pump_auth))
        for auth, t in pump_auth.items():
            if auth in a2 and a2[auth][0] == PUMPSWAP and b58encode(a2[auth][1][107:139]) == t["mint"]:
                lp_tok.append((t, PUMPSWAP, auth, struct.unpack_from("<Q", a2[auth][1], 203)[0]))
    lp_pools = {}
    for t, prog, where, supply in lp_tok:
        if prog == PUMPSWAP:
            lp_pools[where] = (t, supply)
        else:
            for pk, _ in rpc.gpa(prog, where, t["mint"], {"offset": 0, "length": 0}):
                lp_pools[pk] = (t, supply)
    # pool data for valuation
    pool_addrs = sorted({x[0] for x in nft_pos} | {x[0] for x in dlmm_pos} | set(lp_pools))
    paccs = rpc.accounts(pool_addrs) if pool_addrs else {}
    rows = []
    # tick arrays of the range boundaries, for the fees not collected yet (one batched read)
    tick_pda = {}
    for pool, prog, liq, tl, tu, _ in nft_pos:
        if liq and pool in paccs and prog in (ORCA, RAY_CLMM):
            spacing = struct.unpack_from("<H", paccs[pool][1], 41 if prog == ORCA else 235)[0]
            for tk in (tl, tu):
                start = array_start(tk, spacing, ORCA_TICKS if prog == ORCA else RAY_TICKS) if spacing else 0
                tick_pda[(pool, tk)] = find_pda([b"tick_array", b58decode(pool), tick_array_seed(prog, start)], prog)
    try:
        tick_accs = rpc.accounts(list(set(tick_pda.values()))) if tick_pda else {}
    except Exception:
        tick_accs = {}
    vault_keys = {}
    for pool, prog, *_ in nft_pos:
        if pool in paccs and prog in (ORCA, RAY_CLMM):
            pd = paccs[pool][1]
            vault_keys[pool] = tuple(b58encode(x) for x in ((pd[133:165], pd[213:245]) if prog == ORCA
                                                            else (pd[137:169], pd[169:201])))
    bals = rpc.accounts(list({k for pair in vault_keys.values() for k in pair})) if vault_keys else {}
    damm_total = {}  # pool liquidity of a DAMM v2 pool, read once per pool
    for pool, prog, liq, tl, tu, pos_d in nft_pos:
        if not liq or pool not in paccs:
            continue
        pd = paccs[pool][1]
        if prog == DAMM_V2:
            if pool not in damm_total:
                damm_total[pool] = sum(u128(d, 112) + u128(d, 128) + u128(d, 144) for _, d in
                                       rpc.gpa(DAMM_V2, 8, pool, {"offset": 40, "length": 160}))
            total = damm_total[pool]
            rows.append({"pool": pool, "share": liq / total if total else None, "in_range": True})
            continue
        s = u128(pd, 65 if prog == ORCA else 253) / 2 ** 64
        v, inr = clmm_value(liq, tl, tu, s)
        try:
            ra, rb = (struct.unpack_from("<Q", bals[k][1], 64)[0] for k in vault_keys[pool])
            total = ra * s * s + rb
        except KeyError:
            total = 0
        fee = None
        try:
            fee = clmm_unclaimed(prog, pd, pos_d, tick_accs.get(tick_pda.get((pool, tl))),
                                 tick_accs.get(tick_pda.get((pool, tu))))
        except (struct.error, IndexError):
            pass
        rows.append({"pool": pool, "share": v / total if total else None, "in_range": inr,
                     "fee_share": (fee[0] * s * s + fee[1]) / total if fee and total else None})
    # DLMM: exact position value from the bins, pool value from its reserves (LbPair reserve_x @152, reserve_y @184),
    # both at the active bin price
    dpools = [p for p in {x[0] for x in dlmm_pos} if p in paccs]
    vaults = {p: (b58encode(paccs[p][1][152:184]), b58encode(paccs[p][1][184:216])) for p in dpools}
    vb = rpc.accounts([v for pair in vaults.values() for v in pair]) if vaults else {}
    for pool in dpools:
        d = paccs[pool][1]
        mine_list = [(pk, lower, shares) for p, pk, lower, shares in dlmm_pos if p == pool]
        bins = {}
        mine = sum(dlmm_values(rpc, pool, d, mine_list, bins).values())
        price = (1 + struct.unpack_from("<H", d, 80)[0] / 1e4) ** struct.unpack_from("<i", d, 76)[0]
        active = struct.unpack_from("<i", d, 76)[0]
        inr = any(lower <= active <= lower + max((i for i, sh in enumerate(shares) if sh), default=0)
                  for _, lower, shares in mine_list)
        try:
            ax, ay = (struct.unpack_from("<Q", vb[v][1], 64)[0] for v in vaults[pool])
            total = ax * price + ay
        except KeyError:
            total = 0
        fee = 0.0

        def bin_of(b):
            arr = bins.get(b // 70)
            o = 56 + 144 * (b - (b // 70) * 70)
            return arr[o:o + 144] if arr and len(arr) >= o + 144 else None
        for pk, lower, shares in mine_list:
            try:
                f = dlmm_unclaimed(dlmm_raw[pk], lower, shares, bin_of)
            except (struct.error, IndexError, KeyError):
                f = None
            if f is None:
                fee = None
                break
            fee += f[0] * price + f[1]
        if mine:
            rows.append({"pool": pool, "share": min(mine / total, 1.0) if total else None, "in_range": inr,
                         "fee_share": fee / total if fee is not None and total else None})
    for pool, (t, supply) in lp_pools.items():
        if supply is None and pool in paccs:  # Raydium: the pool's own count, which includes burned LP
            supply = raydium_lp_supply(paccs[pool][0], paccs[pool][1])
        acct_of.setdefault(pool, []).append(t["pubkey"])
        # LP-token pools add the fees to the pool itself: nothing is left to collect
        rows.append({"pool": pool, "share": t["amount"] / supply if supply else None, "in_range": True,
                     "fee_share": 0.0, "lp_mint": t["mint"]})
    # merge by pool, add CoinGecko pool data, analysis and value
    merged = {}
    for r in rows:
        m = merged.setdefault(r["pool"], {"pool": r["pool"], "share": 0.0, "in_range": False, "positions": 0})
        m["share"] += r["share"] or 0
        m["unread"] = m.get("unread", False) or r["share"] is None
        if r.get("fee_share") is not None:
            m["fee_share"] = m.get("fee_share", 0.0) + r["fee_share"]
        elif "fee_share" in r:
            m["fee_unread"] = True
        if r.get("lp_mint"):
            m["lp_mint"] = r["lp_mint"]
        m["in_range"] = m["in_range"] or bool(r["in_range"])
        m["positions"] += 1
    t_chain = time.time() - t0
    cgp = cg_pools(cg, list(merged))
    if analyse and time.time() - t0 < 30:  # stay inside the 60 s function limit: APY/risk only when there is time
        largest = sorted(cgp.values(), key=lambda p: -merged[p["address"]]["share"] * (p["tvl_usd"] or 0))[:MAX_ANALYSED]
        analyse_pools(cg, rpc, largest)
    else:
        largest = []
    out, events = [], []
    for pool, m in merged.items():
        p = cgp.get(pool)
        unreadable = m.pop("unread")  # an unreadable share or TVL is unknown, not worth $0
        m["usd"] = round(m["share"] * p["tvl_usd"], 2) if p and p["tvl_usd"] and not unreadable else None
        m["share"] = round(m["share"], 6)
        # fees earned and not collected yet; None when any of the pool's positions could not be read
        fs, unread = m.pop("fee_share", None), m.pop("fee_unread", False)
        m["fees_usd"] = round(fs * (p["tvl_usd"] or 0), 2) if p and fs is not None and not unread and 0 <= fs < 1 \
            else None
        m["pool_info"] = p
        m["accounts"] = acct_of.get(pool, [])
        out.append(m)
    ev_pools = [p for p in largest if p["dex"] in ("pumpswap", "meteora-damm-v2")]
    with ThreadPoolExecutor(4) as ex:
        for p, ev in zip(ev_pools, ex.map(lambda p: events_for(cg, p["address"]) or [], ev_pools)):
            events += [{"pool": p["address"], "name": p["name"], **e} for e in ev if e["wallet"] == address]
    out.sort(key=lambda m: -(m["usd"] or 0))
    events.sort(key=lambda e: e["t"] or "", reverse=True)
    return {"type": "wallet", "address": address, "positions": out, "events": events,
            "usd": round(sum(m["usd"] or 0 for m in out), 2), "token_accounts": len(held), "analysed_pools": len(largest),
            "seconds_onchain": round(t_chain, 1)}


def lookup(address, cg=None, rpc=None):
    cg, rpc = cg or live_client(), rpc or live_rpc()
    t = time.time()
    try:
        b = b58decode(address)
        if len(b) != 32:
            raise ValueError
    except (ValueError, IndexError):
        return {"error": "not a Solana address"}
    acc = rpc.accounts([address]).get(address)
    if acc and acc[0] in DEX_PROGRAMS:
        res = lookup_pool(address, cg, rpc, acc)
    elif acc is None or acc[0] == SYSTEM:
        res = lookup_wallet(address, cg, rpc)
    elif acc[0] in (TOKEN, TOKEN_2022):
        res = {"type": "token", "address": address,
               "note": "This is a token mint. Search it in the table to see its pools."}
    else:  # e.g. a pump.fun bonding curve or another DEX: CoinGecko data only, no LP wallets
        res = lookup_pool(address, cg, rpc, acc)
        if res.get("error"):
            res = {"type": "other", "address": address, "owner_program": acc[0],
                   "note": "Not a wallet, and not a pool CoinGecko tracks (a program account)."}
    seen = [res.get("pool") or {}]
    if res["type"] == "wallet":
        seen = [m["pool_info"] or {} for m in res["positions"]]
    if any(p.get("history_error") or p.get("risk_unread") for p in seen) or any("error" in x for x in res.get("lps") or []):
        res["partial"] = True
    res.update(generated_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), provenance="delayed" if hasattr(cg, "rows") else "live",
               prices_at=getattr(cg, "generated_at", None),
               seconds=round(time.time() - t, 1), coingecko_calls=cg.calls, rpc_calls=rpc.calls)
    return res


if __name__ == "__main__":
    print(json.dumps(lookup(sys.argv[1]), indent=1))
