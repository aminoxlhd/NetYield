"""Read each pool's swap fee from its account on Solana mainnet.

CoinGecko's pool_fee_percentage is often null for Solana pools, so the fee
tier is decoded from the pool (or its config) account. Every decoder returns
the fee as a fraction (0.0025 == 0.25%) or None when unknown.
Layouts verified against the programs' published IDLs and spot-checked
against Raydium/Meteora/Orca APIs (see README "Validation").
"""
import base64, json, os, struct, urllib.request

ORCA = "whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc"
RAY_CLMM = "CAMMCzo5YL8w4VFF8KVHrK22GGUsp5VTaW7grrKgrWqK"
RAY_AMM_V4 = "675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8"
RAY_CPMM = "CPMMoo8L3F4NbTegBCKVNunggL7H1ZpdTHKxQB5qKP1C"
DLMM = "LBUZKhRxPF3XUpBCjp4YzTKgLccjZhTSDM9YuVaPwxo"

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
        self.url = url or os.environ.get("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")

    def accounts(self, keys):
        out = {}
        for i in range(0, len(keys), 100):
            chunk = keys[i:i + 100]
            body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "getMultipleAccounts",
                               "params": [chunk, {"encoding": "base64"}]}).encode()
            req = urllib.request.Request(self.url, body, {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                vals = json.load(r)["result"]["value"]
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


def pool_fees(addresses, rpc=None):
    """Return {pool: (swap_fee, lp_share, method)}; LP earns swap_fee * lp_share."""
    rpc = rpc or Rpc()
    accts = rpc.accounts(list(addresses))
    fees, need_cfg = {}, {}
    for addr, (owner, data) in accts.items():
        try:
            if owner == ORCA:
                fees[addr] = (orca_fee(data), orca_lp_share(data), "onchain:orca")
            elif owner == DLMM:
                total, base, var = dlmm_dynamic_fee(data)
                fees[addr] = (total, dlmm_lp_share(data), "onchain:dlmm.base+variable_fee" if var else "onchain:dlmm.base_fee")
            elif owner == RAY_AMM_V4:
                fees[addr] = (0.0025, 0.88, "fixed:raydium_amm_v4 (0.22% to LPs)")
            elif owner == RAY_CLMM:
                need_cfg[addr] = (clmm_config_key(data), clmm_config_fee, clmm_lp_share, "onchain:raydium_clmm.amm_config")
            elif owner == RAY_CPMM:
                need_cfg[addr] = (cpmm_config_key(data), cpmm_config_fee, cpmm_lp_share, "onchain:raydium_cpmm.amm_config")
        except (struct.error, IndexError):
            continue
    if need_cfg:
        cfgs = rpc.accounts(sorted({v[0] for v in need_cfg.values()}))
        for addr, (cfg, fee_fn, share_fn, method) in need_cfg.items():
            if cfg in cfgs:
                try:
                    data = cfgs[cfg][1]
                    fees[addr] = (fee_fn(data), share_fn(data), method)
                except struct.error:
                    pass
    return fees
