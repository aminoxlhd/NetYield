# NetYield

**See what you really earn as a Solana LP.**

**Live: https://netyield-psi.vercel.app** (static page, data from the latest scan in `site/scan.json`)

NetYield scans Solana's DEX pools and shows, for each one, the APY a liquidity provider would earn from swap fees, and the net APY after estimated impermanent loss, with risk flags.

Status: work in progress for the CoinGecko × Superteam "Long Tail" hackathon (build window 1–15 Dec 2026). Read-only: no wallet, no signing.

## What works today (v0.1, 5 Dec)
- Pulls Solana pools sorted by 24h volume from the CoinGecko onchain API (`/networks/solana/pools`).
- Reads each pool's real fee tier and LP fee share **from its account on Solana mainnet**, because CoinGecko's `pool_fee_percentage` is null for most Solana pools:
  - Orca Whirlpools: `fee_rate`, `protocol_fee_rate`
  - Meteora DLMM: base fee from `base_factor × bin_step × 10 × 10^power`, `protocol_share`
  - Raydium CLMM / CPMM: the pool's `AmmConfig` (`trade_fee_rate`, protocol and fund fee rates)
  - Raydium AMM v4: fixed 0.25%, 0.22% to LPs
- Fee APY for LPs = 24h volume × fee × LP share ÷ TVL × 365.

```bash
python -m netyield.scan --pages 10 --out data/scan.json
python -m pytest -q
```

## How CoinGecko API is used
Pool list, TVL (`reserve_in_usd`), 24h volume, price change and pool age come from the CoinGecko onchain API. Coming next: pool OHLCV (impermanent-loss estimate and 30-day APY history), liquidity add/remove events, top holders. Data by CoinGecko API.

## How Solana is used
Pool and config accounts are read directly from Solana mainnet (`getMultipleAccounts`) and decoded to get each pool's fee tier and the share that goes to LPs.

## Early validation (5 Dec, 24h window)
- Orca: our gross fee APY matches Orca's own `yieldOverTvl` within ~1% on 13 pools (we additionally subtract the protocol fee).
- Meteora DLMM: we use the **base fee only**, so we under-state pools where the dynamic fee is active (e.g. cbBTC/SOL: ours 511% vs Meteora 24h fees ≈ 757%). Fix planned: add the variable fee.
- Raydium AMM v4 SOL/USDC: ours 121% vs Raydium API 60%; the 24h volume figures differ between sources. Under investigation.

## Roadmap
1. Net APY after impermanent loss (OHLCV), risk flags (mint/freeze authority, holder concentration, liquidity removals).
2. Web page: sortable table, filters, pool detail, "if you add $1,000".
3. Validation write-up, screenshots, demo video.
