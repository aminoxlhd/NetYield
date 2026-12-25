"""Who provides the liquidity: top LP wallets per pool, read from Solana mainnet.

For each pool we list every LP position (or the biggest LP-token holders), value
each one in the pool's own units, and turn that into a share of the pool and a
USD estimate (share x pool TVL from CoinGecko). Read-only: RPC reads only.

How each DEX is read (layouts from the programs' published source):
- Orca Whirlpool  Position: whirlpool @8, position_mint @40, liquidity u128 @72, tick_lower i32 @88, tick_upper i32 @92.
  Pool: sqrt_price u128 @65.
- Raydium CLMM    PersonalPositionState: nft_mint @9, pool_id @41, tick_lower i32 @73, tick_upper i32 @77, liquidity u128 @81.
  PoolState (packed): sqrt_price_x64 u128 @253.
- Meteora DLMM    PositionV2: lb_pair @8, owner @40, liquidity_shares [u128; 70] @72, lower_bin_id i32 @7912. Each
  bin's tokens are split by share / bin liquidity_supply from the pool's BinArray accounts, valued at the active price.
- Meteora DAMM v2 Position: pool @8, nft_mint @40, unlocked/vested/permanent-locked liquidity u128 @152/@168/@184.
  Every position spans the pool's full price range, so value is proportional to liquidity.
- PumpSwap, Raydium AMM v4 and CPMM: LP token. Holders from getTokenLargestAccounts (top 20); the pool's LP supply is
  the pool's own count (PumpSwap lp_supply u64 @203; Raydium: raydium_lp_supply), which includes burned LP.
NFT positions (Orca, Raydium CLMM, DAMM v2) belong to whoever holds the position NFT; owners come from the
DAS getAssetBatch method (Helius).
"""
import base64, hashlib, json, os, struct, time, urllib.request
from collections import defaultdict

from .fees import ORCA, RAY_CLMM, RAY_AMM_V4, RAY_CPMM, DLMM, PUMPSWAP, DAMM_V2, b58encode

Q64 = 2 ** 64


def rpc_url():
    for k in ("HELIUS_RPC_URL", "RPC_HELIUS_2"):
        v = os.environ.get(k, "").strip()
        if v:
            return v if v.startswith("http") else "https://mainnet.helius-rpc.com/?api-key=" + v
    return os.environ.get("SOLANA_RPC_URL", "").strip() or "https://api.mainnet-beta.solana.com"


class Rpc:
    def __init__(self, url=None, min_interval=0.1, attempts=5, pause=3):
        self.attempts, self.pause = attempts, pause  # a web request cannot wait as long as a scan
        self.url = url or rpc_url()
        self.min_interval, self._last, self.calls = min_interval, 0.0, 0

    def call(self, method, params):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
        for attempt in range(self.attempts):
            wait = self.min_interval - (time.time() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.time()
            self.calls += 1
            try:
                req = urllib.request.Request(self.url, body, {"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=90) as r:
                    j = json.load(r)
            except urllib.error.HTTPError as e:
                if e.code == 429 or e.code >= 500:
                    time.sleep(self.pause * (attempt + 1))
                    continue
                raise
            if "error" in j:
                raise RuntimeError(f"{method}: {j['error']}")
            return j["result"]
        raise RuntimeError(f"{method}: failed after retries")

    def gpa(self, program, offset, pool, data_slice, extra=()):
        filters = [{"memcmp": {"offset": offset, "bytes": pool}}, *extra]
        cfg = {"encoding": "base64", "dataSlice": data_slice, "filters": filters}
        try:
            res = self.call("getProgramAccounts", [program, cfg])
        except RuntimeError as e:
            if "V2" not in str(e) and "overloaded" not in str(e):
                raise
            # Helius asks for the paginated method on big programs
            res, key = [], None
            while True:
                page = self.call("getProgramAccountsV2", [program, {**cfg, "limit": 1000,
                                                                   **({"paginationKey": key} if key else {})}])
                res += page.get("accounts") or []
                key = page.get("paginationKey")
                if not key:
                    break
        return [(a["pubkey"], base64.b64decode(a["account"]["data"][0])) for a in res]

    def accounts(self, keys):
        out = {}
        for i in range(0, len(keys), 100):
            chunk = keys[i:i + 100]
            for k, v in zip(chunk, self.call("getMultipleAccounts", [chunk, {"encoding": "base64"}])["value"]):
                if v:
                    out[k] = (v["owner"], base64.b64decode(v["data"][0]))
        return out

    def nft_owners(self, mints):
        out = {}
        for i in range(0, len(mints), 1000):
            for a in self.call("getAssetBatch", {"ids": mints[i:i + 1000]}) or []:
                if a and a.get("ownership") and a["ownership"].get("owner"):
                    out[a["id"]] = a["ownership"]["owner"]
        # DAS has no owner for some older position NFTs: find the token account holding the 1 NFT
        holder = {}
        for m in (m for m in mints if m not in out):
            try:
                accs = [a for a in self.call("getTokenLargestAccounts", [m])["value"] if a["amount"] == "1"]
            except RuntimeError:
                continue
            if accs:
                holder[accs[0]["address"]] = m
        for k, (_, d) in self.accounts(list(holder)).items():
            out[holder[k]] = b58encode(d[32:64])
        return out


def live_rpc():
    """Client for one web request: short waits, so the visitor gets an answer inside the 60 s limit."""
    return Rpc(min_interval=0.02, attempts=3, pause=1)


def u128(b, o):
    lo, hi = struct.unpack_from("<QQ", b, o)
    return lo + (hi << 64)


def clmm_value(liq, tl, tu, sqrt_p):
    """Position value in token1 raw units for a concentrated-liquidity range (price = sqrt_p^2, token1 per token0)."""
    if not (-443636 <= tl < tu <= 443636):  # not a position account (some other account matched the filter)
        return 0.0, False
    sa, sb = 1.0001 ** (tl / 2), 1.0001 ** (tu / 2)
    if sqrt_p <= sa:
        x, y = liq * (1 / sa - 1 / sb), 0.0
    elif sqrt_p >= sb:
        x, y = 0.0, liq * (sb - sa)
    else:
        x, y = liq * (1 / sqrt_p - 1 / sb), liq * (sqrt_p - sa)
    return x * sqrt_p * sqrt_p + y, sa <= sqrt_p < sb


# owner to the end of the account: wide positions keep the bins past the first 70 in an extension after byte 8120,
# 112 bytes per bin (liquidity_share u128, then reward and fee info)
DLMM_POS_SLICE = {"offset": 40, "length": 400_000}


def dlmm_parse(d, base=40):
    """PositionV2 bytes starting at account offset `base` -> (owner, lower_bin_id, liquidity_shares[])."""
    o = lambda x: x - base  # noqa: E731
    shares = [u128(d, o(72) + 16 * i) for i in range(70)]
    lower, upper = struct.unpack_from("<ii", d, o(7912))
    for j in range(max(upper - lower + 1 - 70, 0)):
        if o(8120) + 112 * j + 16 > len(d):
            break
        shares.append(u128(d, o(8120) + 112 * j))
    return b58encode(d[o(40):o(72)]), lower, shares


def dlmm_values(rpc, pool, pool_data, plist, arrays_out=None):
    """Exact value of DLMM positions at today's price, in raw quote units.

    plist: [(key, lower_bin_id, shares[70])]. Each bin's tokens are split by share / bin liquidity_supply
    (BinArray PDA ["bin_array", pair, index i64]; Bin = 144 bytes from offset 56: amount_x u64, amount_y u64,
    price u128, liquidity_supply u128 ...). Value = x * price(active bin) + y.
    """
    from .lookup import find_pda  # local import: lookup imports this module
    price = (1 + struct.unpack_from("<H", pool_data, 80)[0] / 1e4) ** struct.unpack_from("<i", pool_data, 76)[0]
    need = set()
    for _, lower, shares in plist:
        for i, sh in enumerate(shares):
            if sh:
                need.add((lower + i) // 70)
    pda = {idx: find_pda([b"bin_array", b58decode32(pool), struct.pack("<q", idx)], DLMM) for idx in need}
    arrays = rpc.accounts(list(pda.values())) if pda else {}
    if arrays_out is not None:  # bin array index -> account data, for callers that also need the bins' fee growth
        arrays_out.update({idx: arrays[k][1] for idx, k in pda.items() if k in arrays})
    out = {}
    for key, lower, shares in plist:
        v = 0.0
        for i, sh in enumerate(shares):
            if not sh:
                continue
            b = lower + i
            arr = arrays.get(pda[b // 70])
            if not arr:
                continue
            o = 56 + 144 * (b - (b // 70) * 70)
            ax, ay = struct.unpack_from("<QQ", arr[1], o)
            supply = u128(arr[1], o + 32)
            if supply:
                v += (ax * price + ay) * sh / supply
        out[key] = out.get(key, 0.0) + v
    return out


def b58decode32(s):
    from .lookup import b58decode
    return b58decode(s)


def raydium_lp_supply(prog, pool_data):
    """LP tokens as the pool counts them, burned ones included: AMM v4 lp_amount u64 @720, CPMM lp_supply u64 @333.
    The mint's supply is smaller where LP was burned (POPCAT / SOL: 0.8% of the pool's count, read 2026-12-23)."""
    return struct.unpack_from("<Q", pool_data, 720 if prog == RAY_AMM_V4 else 333)[0]


def positions(rpc, pool, prog, pool_data):
    """List of (holder_key, kind, value, in_range) where holder_key is a wallet or an NFT mint to resolve."""
    out = []
    if prog == ORCA:
        s = u128(pool_data, 65) / Q64
        for _, d in rpc.gpa(ORCA, 8, pool, {"offset": 40, "length": 56}):
            liq = u128(d, 32)
            if liq:
                tl, tu = struct.unpack_from("<ii", d, 48)
                v, inr = clmm_value(liq, tl, tu, s)
                out.append((b58encode(d[0:32]), "nft", v, inr))
    elif prog == RAY_CLMM:
        s = u128(pool_data, 253) / Q64
        for _, d in rpc.gpa(RAY_CLMM, 41, pool, {"offset": 9, "length": 88}):
            liq = u128(d, 72)
            if liq:
                tl, tu = struct.unpack_from("<ii", d, 64)
                v, inr = clmm_value(liq, tl, tu, s)
                out.append((b58encode(d[0:32]), "nft", v, inr))
    elif prog == DLMM:
        # PositionV2 accounts only (other DLMM accounts also carry the pair at offset 8); bins past the first 70
        # of an extended position are not counted
        disc = b58encode(hashlib.sha256(b"account:PositionV2").digest()[:8])
        plist = [(pk, *dlmm_parse(d)) for pk, d in rpc.gpa(DLMM, 8, pool, DLMM_POS_SLICE,
                                                         [{"memcmp": {"offset": 0, "bytes": disc}}])
                 if len(d) >= 7920 - 40]
        vals = dlmm_values(rpc, pool, pool_data, [(pk, lower, shares) for pk, owner, lower, shares in plist])
        active = struct.unpack_from("<i", pool_data, 76)[0]
        for pk, owner, lower, shares in plist:
            hi = lower + max((i for i, sh in enumerate(shares) if sh), default=0)
            if vals.get(pk):
                out.append((owner, "wallet", vals[pk], lower <= active <= hi))
    elif prog == DAMM_V2:
        for _, d in rpc.gpa(DAMM_V2, 8, pool, {"offset": 40, "length": 160}):
            v = u128(d, 112) + u128(d, 128) + u128(d, 144)
            if v:
                out.append((b58encode(d[0:32]), "nft", float(v), True))
    elif prog in (PUMPSWAP, RAY_AMM_V4, RAY_CPMM):
        if prog == PUMPSWAP:
            lp_mint, supply = b58encode(pool_data[107:139]), struct.unpack_from("<Q", pool_data, 203)[0]
        else:
            lp_mint = b58encode(pool_data[464:496] if prog == RAY_AMM_V4 else pool_data[136:168])
            supply = raydium_lp_supply(prog, pool_data)
        largest = rpc.call("getTokenLargestAccounts", [lp_mint])["value"]
        accs = rpc.accounts([a["address"] for a in largest])
        for a in largest:
            amt = int(a["amount"])
            if amt and a["address"] in accs:
                out.append((b58encode(accs[a["address"]][1][32:64]), "wallet", float(amt), True))
        out.append(("__supply__", "supply", float(supply), True))
        # LP burned at launch or migration is locked forever: the pool still counts it, the mint does not
        minted = int(rpc.call("getTokenSupply", [lp_mint])["value"]["amount"])
        out.append(("__burned__", "burned", float(max(supply - minted, 0)), True))
    return out


def top_lps(pools, rpc=None, top_n=10, log=print):
    """pools: scan rows (address, dex, tvl_usd, name). Returns {pool: {"lps": [...], "positions": n}}."""
    rpc = rpc or Rpc()
    accs = rpc.accounts([p["address"] for p in pools])
    result, nft_needed = {}, set()
    for i, p in enumerate(pools):
        a = p["address"]
        if a not in accs:
            continue
        try:
            pos = positions(rpc, a, accs[a][0], accs[a][1])
        except Exception as e:  # one pool must not stop the run
            log(f"  {p['name']} {p['dex']}: {str(e)[:100]}")
            continue
        supply = next((v for k, kind, v, _ in pos if kind == "supply"), None)
        burned = next((v for k, kind, v, _ in pos if kind == "burned"), 0.0)
        pos = [x for x in pos if x[1] not in ("supply", "burned")]
        total = supply or sum(v for _, _, v, _ in pos)
        if not total:
            continue
        by = defaultdict(lambda: [0.0, False, 0, None])  # value, any in range, positions, kind
        for key, kind, v, inr in pos:
            e = by[key]
            e[0] += v
            e[1] = e[1] or inr
            e[2] += 1
            e[3] = kind
        ranked = sorted(by.items(), key=lambda kv: -kv[1][0])[:top_n]
        lps = []
        for key, (v, inr, n, kind) in ranked:
            share = v / total
            lps.append({"key": key, "kind": kind, "share": round(share, 6), "usd": round(share * (p["tvl_usd"] or 0), 2),
                        "in_range": inr, "positions": n})
            if kind == "nft":
                nft_needed.add(key)
        result[a] = {"positions": len(pos), "lps": lps, "basis": "lp_supply" if supply else "all_positions"}
        if burned:
            result[a]["burned_share"] = round(burned / total, 6)
        if (i + 1) % 25 == 0:
            log(f"  {i + 1}/{len(pools)} pools, {rpc.calls} rpc calls")
    owners = rpc.nft_owners(sorted(nft_needed)) if nft_needed else {}
    for r in result.values():
        merged = {}
        for lp in r["lps"]:
            wallet = owners.get(lp["key"]) if lp["kind"] == "nft" else lp["key"]
            if not wallet:
                continue
            m = merged.setdefault(wallet, {"wallet": wallet, "share": 0, "usd": 0, "in_range": False, "positions": 0})
            m["share"] = round(m["share"] + lp["share"], 6)
            m["usd"] = round(m["usd"] + lp["usd"], 2)
            m["in_range"] = m["in_range"] or lp["in_range"]
            m["positions"] += lp["positions"]
        r["lps"] = sorted(merged.values(), key=lambda m: -m["share"])
    return result


def wallets(lp_map, pools_by_addr):
    """Turn per-pool LPs into per-wallet portfolios over the scanned pools."""
    w = defaultdict(lambda: {"usd": 0.0, "pools": []})
    for pool, r in lp_map.items():
        p = pools_by_addr[pool]
        for lp in r["lps"]:
            e = w[lp["wallet"]]
            e["usd"] += lp["usd"]
            e["pools"].append({"pool": pool, "name": p["name"], "dex": p["dex"], "share": lp["share"], "usd": lp["usd"],
                               "in_range": lp["in_range"]})
    for e in w.values():
        e["usd"] = round(e["usd"], 2)
        e["pools"].sort(key=lambda x: -x["usd"])
    return dict(sorted(w.items(), key=lambda kv: -kv[1]["usd"]))


SYSTEM = "11111111111111111111111111111111"


def wallet_kinds(rpc, addrs):
    """'wallet' for a normal account (System-owned or empty), else 'program' (a vault, locker or other PDA)."""
    accs = rpc.accounts(addrs)
    return {a: ("wallet" if a not in accs or accs[a][0] == SYSTEM else "program") for a in addrs}


def liquidity_events(cg, pools):
    """Latest add/remove events from CoinGecko (onchain liquidity_events: PumpSwap and Meteora DAMM v2 pools)."""
    out = {}
    for p in pools:
        if p["dex"] not in ("pumpswap", "meteora-damm-v2"):
            continue
        try:
            rows = cg.get(f"/networks/solana/pools/{p['address']}/liquidity_events").get("data") or []
        except Exception:
            continue
        ev = []
        for r in rows:
            a = r["attributes"]
            ev.append({"t": a.get("block_timestamp"), "kind": a.get("kind"), "wallet": a.get("tx_from_address"),
                       "usd": round(float(a.get("volume_in_usd") or 0), 2), "tx": a.get("tx_hash")})
        out[p["address"]] = ev
    return out


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("scan", nargs="?", default="data/scan.json")
    ap.add_argument("--out", default="data/lps.json")
    ap.add_argument("--top", type=int, default=300, help="pools by TVL, high-risk pools skipped")
    args = ap.parse_args()
    scan = json.load(open(args.scan))
    pools = [p for p in scan["pools"] if p.get("risk") in ("LOW", "MED") and p.get("swap_fee") is not None
             and p["dex"] in ("orca", "raydium-clmm", "meteora", "meteora-damm-v2", "pumpswap", "raydium", "raydium-cp")]
    pools = sorted(pools, key=lambda p: -(p["tvl_usd"] or 0))[:args.top]
    rpc = Rpc()
    t = time.time()
    lp_map = top_lps(pools, rpc)
    by = {p["address"]: p for p in pools}
    from .cg import CoinGecko
    events = {} if scan.get("mode") == "small" else liquidity_events(CoinGecko(), pools)  # not on the Demo plan
    w = wallets(lp_map, by)
    for pool, ev in events.items():
        for e in ev:
            if e["wallet"] in w:
                w[e["wallet"]].setdefault("activity", []).append({"pool": pool, "name": by[pool]["name"], **e})
    kinds = wallet_kinds(rpc, list(w))
    for a, e in w.items():
        e["kind"] = kinds.get(a, "wallet")
        if "activity" in e:
            e["activity"].sort(key=lambda x: x["t"] or "", reverse=True)
    out = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "provenance": "live",
           "source": "Solana mainnet accounts (positions, LP token holders, position NFT owners); USD = share x CoinGecko TVL"
                     + ("; add/remove events = CoinGecko liquidity_events" if events else ""),
           "scan_generated_at": scan["generated_at"], "pools": lp_map, "events": events, "wallets": w}
    json.dump(out, open(args.out, "w"), separators=(",", ":"))
    print(f"{len(lp_map)} pools, {len(out['wallets'])} wallets, {rpc.calls} rpc calls, {time.time() - t:.0f}s -> {args.out}")


if __name__ == "__main__":
    main()
