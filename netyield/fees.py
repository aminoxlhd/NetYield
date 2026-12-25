"""Read each pool's swap fee from its account on Solana mainnet.

CoinGecko's pool_fee_percentage is often null for Solana pools, so the fee
tier is decoded from the pool (or its config) account. Every decoder returns
the fee as a fraction (0.0025 == 0.25%) or None when unknown.
Layouts verified against the programs' published IDLs and spot-checked
against Raydium/Meteora/Orca APIs (see README "Validation").
"""
import base64, json, os, struct, time, urllib.error, urllib.request

ORCA = "whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc"
RAY_CLMM = "CAMMCzo5YL8w4VFF8KVHrK22GGUsp5VTaW7grrKgrWqK"
RAY_AMM_V4 = "675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8"
RAY_CPMM = "CPMMoo8L3F4NbTegBCKVNunggL7H1ZpdTHKxQB5qKP1C"
DLMM = "LBUZKhRxPF3XUpBCjp4YzTKgLccjZhTSDM9YuVaPwxo"
PUMPSWAP = "pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA"
DAMM_V2 = "cpamdpZCGKUy5JxQXB4dcpGPiikHawvSWAd6mEn1sGG"
# Pump fee program config for PumpSwap: PDA(["fee_config", PUMPSWAP], pfeeUxB6jkeY1Hxd7CsFCAjcbHA9rWtchMGdZ6VojVZ)
PUMP_FEE_CONFIG = "5PHirr8joyTMp9JMm6nW7hNDVyEYdkzDqazxPD7RaTjx"
DEFAULT_PUBKEY = bytes(32)

ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def b58encode(b: bytes) -> str:
    n = int.from_bytes(b, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = ALPHABET[r] + out
    pad = len(b) - len(b.lstrip(b"\0"))
    return "1" * pad + out


class Rpc:
    def __init__(self, url=None):
        # Helius first when set (bare key or full URL), then SOLANA_RPC_URL; empty values fall through.
        h = os.environ.get("HELIUS_RPC_URL", "").strip()
        if h and not h.startswith("http"):
            h = "https://mainnet.helius-rpc.com/?api-key=" + h
        self.url = url or h or os.environ.get("SOLANA_RPC_URL", "").strip() or "https://api.mainnet-beta.solana.com"

    def accounts(self, keys):
        out = {}
        for i in range(0, len(keys), 100):
            chunk = keys[i:i + 100]
            body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "getMultipleAccounts",
                               "params": [chunk, {"encoding": "base64"}]}).encode()
            req = urllib.request.Request(self.url, body, {"Content-Type": "application/json"})
            for n in range(6):  # a busy RPC answers 429 for a few seconds: wait 0.5 to 8 s, then give up
                try:
                    with urllib.request.urlopen(req, timeout=30) as r:
                        vals = json.load(r)["result"]["value"]
                    break
                except urllib.error.HTTPError as e:
                    if n == 5 or (e.code != 429 and e.code < 500):
                        raise
                    time.sleep(0.5 * 2 ** n)
            for k, v in zip(chunk, vals):
                if v:
                    out[k] = (v["owner"], base64.b64decode(v["data"][0]))
        return out


def orca_fee(data: bytes):
    # Whirlpool: disc 8, config 32, bump 1, tick_spacing u16, fee_tier_seed 2, fee_rate u16 (/1e6)
    return struct.unpack_from("<H", data, 45)[0] / 1e6


def dlmm_base_fee(data: bytes):
    # LbPair: disc 8, StaticParameters{base_factor u16 @8 ... base_fee_power_factor u8 @34}, bin_step u16 @80
    base_factor = struct.unpack_from("<H", data, 8)[0]
    power = data[34]
    bin_step = struct.unpack_from("<H", data, 80)[0]
    return base_factor * bin_step * 10 * (10 ** power) / 1e9


def dlmm_dynamic_fee(data: bytes):
    """Base fee + current variable (volatility) fee, capped at 10%.

    variable = variable_fee_control * (volatility_accumulator * bin_step)^2, rounded up
    to 1e-9 fee units (Meteora lb_clmm get_variable_fee). volatility_accumulator is a
    snapshot that decays between swaps, so this is the fee right now, not a 24h average.
    """
    vfc = struct.unpack_from("<I", data, 16)[0]
    va = struct.unpack_from("<I", data, 40)[0]
    bin_step = struct.unpack_from("<H", data, 80)[0]
    base = dlmm_base_fee(data)
    var = 0.0
    if vfc:
        var = ((vfc * (va * bin_step) ** 2 + 99_999_999_999) // 100_000_000_000) / 1e9
    return min(base + var, 0.10), base, var


def clmm_config_key(data: bytes):
    # PoolState: disc 8, bump 1, amm_config Pubkey @9
    return b58encode(data[9:41])


def clmm_config_fee(data: bytes):
    # AmmConfig: disc 8, bump 1, index u16, owner 32, protocol_fee_rate u32, trade_fee_rate u32 @47 (/1e6)
    return struct.unpack_from("<I", data, 47)[0] / 1e6


def cpmm_config_key(data: bytes):
    # PoolState: disc 8, amm_config Pubkey @8
    return b58encode(data[8:40])


def cpmm_config_fee(data: bytes):
    # AmmConfig: disc 8, bump 1, disable_create 1, index u16, trade_fee_rate u64 @12 (/1e6)
    return struct.unpack_from("<Q", data, 12)[0] / 1e6


def orca_lp_share(data: bytes):
    # protocol_fee_rate u16 @47, basis points of the fee (/1e4)
    return 1 - struct.unpack_from("<H", data, 47)[0] / 1e4


def dlmm_lp_share(data: bytes):
    # StaticParameters.protocol_share u16 @32, basis points (/1e4)
    return 1 - struct.unpack_from("<H", data, 32)[0] / 1e4


def clmm_lp_share(cfg: bytes):
    # protocol_fee_rate u32 @43, trade_fee_rate u32 @47, tick_spacing u16 @51, fund_fee_rate u32 @53
    return 1 - (struct.unpack_from("<I", cfg, 43)[0] + struct.unpack_from("<I", cfg, 53)[0]) / 1e6


def cpmm_lp_share(cfg: bytes):
    # protocol_fee_rate u64 @20, fund_fee_rate u64 @28, both /1e6 of the trade fee
    return 1 - (struct.unpack_from("<Q", cfg, 20)[0] + struct.unpack_from("<Q", cfg, 28)[0]) / 1e6


def pump_fee_config(data: bytes):
    """FeeConfig: disc 8, bump 1, admin 32, flat Fees{lp,protocol,creator u64 bps} @41,
    Vec<FeeTier{market_cap_lamports_threshold u128, Fees}> @65. Returns (flat, tiers asc)."""
    flat = struct.unpack_from("<3Q", data, 41)
    n = struct.unpack_from("<I", data, 65)[0]
    tiers, o = [], 69
    for _ in range(n):
        th = int.from_bytes(data[o:o + 16], "little")
        tiers.append((th, struct.unpack_from("<3Q", data, o + 16)))
        o += 40
    return flat, sorted(tiers)


def pump_fees_for(cfg, canonical, mcap_lamports=None):
    """(lp, protocol, creator) bps. Canonical pump.fun pools use the market-cap tiers;
    other PumpSwap pools pay the flat fees. Unknown market cap -> tier above the first
    threshold (graduated coins start above it)."""
    flat, tiers = cfg
    if not canonical or not tiers:
        return flat
    if mcap_lamports is None:
        return tiers[1][1] if len(tiers) > 1 else tiers[0][1]
    fees = tiers[0][1]
    for th, f in tiers:
        if mcap_lamports >= th:
            fees = f
    return fees


def pumpswap_is_canonical(data: bytes):
    # Pool: disc 8, bump 1, index u16, creator, base_mint, quote_mint, lp_mint, base_ta, quote_ta (32 each),
    # lp_supply u64, coin_creator Pubkey @211 (non-default for pools migrated from pump.fun)
    return len(data) >= 243 and data[211:243] != DEFAULT_PUBKEY


def damm_v2_fee(data: bytes):
    """Pool.pool_fees.base_fee: cliff_fee_numerator u64 @8 (/1e9), base_fee_mode u8 @16,
    first_factor u16 @22 (number of periods), third_factor u64 @32 (reduction factor).
    Modes 0 and 3 are linear schedules (by time / by market cap): floor = cliff - reduction * periods.
    Modes 1 and 4 are exponential: floor = cliff * (1 - reduction/1e4) ^ periods.
    Mode 2 is the rate limiter, whose base fee is the cliff. With a schedule the floor (end of
    schedule) is returned, which is what an LP gets once the launch window has passed.
    The dynamic (volatility) part is ignored, so like DLMM this is a floor."""
    cliff, mode = struct.unpack_from("<QB", data, 8)
    nper = struct.unpack_from("<H", data, 22)[0]
    red = struct.unpack_from("<Q", data, 32)[0]
    fee = cliff
    if nper and red:
        if mode in (0, 3):
            fee = cliff - red * nper
        elif mode in (1, 4) and red <= 10_000:
            fee = cliff * (1 - red / 1e4) ** nper
    return min(max(fee, 0), cliff) / 1e9


def damm_v2_lp_share(data: bytes):
    # protocol_fee_percent u8 @48 (percent of the trading fee; referral is paid out of it)
    return 1 - data[48] / 100


def pool_fees(addresses, rpc=None, mcap_lamports=None):
    """Return {pool: (swap_fee, lp_share, method)}; LP earns swap_fee * lp_share."""
    rpc = rpc or Rpc()
    accts = rpc.accounts(list(addresses))
    fees, need_cfg, pump = {}, {}, []
    dyn = {}
    for addr, (owner, data) in accts.items():
        try:
            if owner == ORCA:
                fees[addr] = (orca_fee(data), orca_lp_share(data), "onchain:orca")
            elif owner == DLMM:
                # The variable part is a snapshot of current volatility and swings from swap to swap,
                # so the APY uses the base fee (a floor); the fee right now is kept for display.
                total, base, var = dlmm_dynamic_fee(data)
                fees[addr] = (base, dlmm_lp_share(data), "onchain:dlmm.base_fee (floor)")
                dyn[addr] = total
            elif owner == RAY_AMM_V4:
                fees[addr] = (0.0025, 0.88, "fixed:raydium_amm_v4 (0.22% to LPs)")
            elif owner == DAMM_V2:
                fees[addr] = (damm_v2_fee(data), damm_v2_lp_share(data), "onchain:damm_v2.base_fee (floor)")
            elif owner == PUMPSWAP:
                pump.append((addr, pumpswap_is_canonical(data)))
            elif owner == RAY_CLMM:
                need_cfg[addr] = (clmm_config_key(data), clmm_config_fee, clmm_lp_share, "onchain:raydium_clmm.amm_config")
            elif owner == RAY_CPMM:
                need_cfg[addr] = (cpmm_config_key(data), cpmm_config_fee, cpmm_lp_share, "onchain:raydium_cpmm.amm_config")
        except (struct.error, IndexError):
            continue
    if pump:
        cfg_acct = rpc.accounts([PUMP_FEE_CONFIG]).get(PUMP_FEE_CONFIG)
        if cfg_acct:
            cfg = pump_fee_config(cfg_acct[1])
            for addr, canonical in pump:
                lp, prot, cr = pump_fees_for(cfg, canonical, (mcap_lamports or {}).get(addr))
                total = (lp + prot + cr) / 1e4
                if total > 0:
                    fees[addr] = (total, lp / 1e4 / total, "onchain:pumpswap.fee_config" + (".tier" if canonical else ".flat"))
    if need_cfg:
        cfgs = rpc.accounts(sorted({v[0] for v in need_cfg.values()}))
        for addr, (cfg, fee_fn, share_fn, method) in need_cfg.items():
            if cfg in cfgs:
                try:
                    data = cfgs[cfg][1]
                    fees[addr] = (fee_fn(data), share_fn(data), method)
                except struct.error:
                    pass
    pool_fees.dlmm_fee_now = dyn
    return fees
