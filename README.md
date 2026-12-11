<p><img src="tools/assets/logo-banner.png" alt="NetYield" width="420"></p>

# NetYield

**See what you really earn as a Solana LP: swap-fee APY minus impermanent loss, with risk flags, for every pool.**

**Live app: https://netyield-psi.vercel.app** · Data by [CoinGecko API](https://www.coingecko.com/en/api) · Read-only, no wallet, no signing.

Built for the CoinGecko × Superteam "Long Tail" hackathon (Trading track). The repo was created on 5 Dec 2026; everything here was built inside the 1–15 Dec window.

## Why "net" matters: one real example

From the 8 Dec 2026 scan (`site/scan.json`, generated 2026-12-08 20:59 UTC), pool **SOL / USDT 0.01%** on Raydium CLMM
([`3nMFwZXw…MqEgF`](https://netyield-psi.vercel.app/#p=3nMFwZXwY1s1M5s8vYAHqd4wGs4iSxXE4LRoUMMYqEgF)), TVL $501k, risk LOW:

| | value |
|---|---|
| Fee APY (7-day fees, annualised) | **16.58%** |
| SOL vs USDT over the 7 days | −17.2% |
| Impermanent loss over the 7 days | −0.44% |
| **Net result for an LP vs simply holding, same 7 days** | **−0.13%** |

A dashboard that shows only fee APR says "16.6%". An LP who sat in that pool for that week ended up slightly **behind** just holding the two tokens. NetYield shows both numbers side by side for every pool, and the example card at the top of the page opens this pool.

## What it does

- **Net APY table** for ~3,100 Solana pools (TVL ≥ $10k, 24h volume ≥ $1k): fee APY (24h and 7d), IL over 7 days, net APY, net over the window vs holding, "$1,000 in this pool → $/day".
- **DEX buttons**: All, Pump.fun (PumpSwap), Meteora (DLMM, DAMM v2), Orca, Raydium (CLMM, CPMM, AMM v4); the KPIs follow the button.
- **New pools tab**: pools younger than a week get net since launch and net per day instead of a misleading annualised figure.
- **Risk flags** (LOW / MED / HIGH, with the reasons): live mint or freeze authority, honeypot flag, top-10 holder concentration, developer holding, low GT score, thin pool, pool age. "Hide high risk" is on by default.
- **Same pair, every DEX**: a tab that lists every pair traded on 2+ pools (e.g. SOL/USDC trades on 20+ pools across Meteora, Orca, Raydium and PumpSwap) with the best place to LP it, net of IL, and the gap to the worst. The pool detail shows the same comparison.
- **Last 30 days chart** (live): fees earned, impermanent loss and net vs holding for a full-range LP who joined 30 days ago, from CoinGecko daily OHLCV.
- **Range simulator** (live, Orca and Raydium CLMM): pick an amount and a range (±1% to ±50%); NetYield replays the last 7 days hour by hour and shows time in range, fees, IL and net vs holding, next to a full-range position.
- **Fresh data**: a GitHub Actions workflow rescans every 6 hours and the site redeploys on its own.
- **Fee tier read from the chain**, not guessed (CoinGecko's `pool_fee_percentage` is null for most Solana pools).
- **Top LP wallets**: the 1,387 biggest liquidity providers across the 300 largest non-high-risk pools, with their positions, share of pool and in/out of range.
- **Pool detail → "Who provides the liquidity"**: the top positions in a pool and what share each holds.
- **Live lookup**: paste **any** pool or wallet address and press Enter. A Vercel function reads the chain and CoinGecko live (pool ~1–2 s, a large wallet ~5 s).

## Screenshots

| | |
|---|---|
| ![Net APY table with the SOL/USDT example card](docs/screenshots/1-net-apy-table.png) | ![Pool detail for SOL/USDT](docs/screenshots/2-pool-detail-sol-usdt.png) |
| Net APY table, DEX buttons and the SOL/USDT example | Pool detail: fee tier from chain, fee APY vs IL, who provides the liquidity |
| ![Top LP wallets](docs/screenshots/3-top-lp-wallets.png) | ![Live wallet lookup](docs/screenshots/4-live-wallet-lookup.png) |
| Top LP wallets | Live lookup of a wallet: every LP position found onchain, with range and pool risk |
| ![Same pair on every DEX](docs/screenshots/6-same-pair-every-dex.png) | ![30-day chart and range simulator](docs/screenshots/5-30-days-and-range-simulator.png) |
| Same pair, every DEX: best place to LP each pair, net of IL | Live 30-day chart and the ±5% range simulator on Orca SOL/USDC |

## Try it in 60 seconds (judges)

1. Open https://netyield-psi.vercel.app.
2. Click the **SOL / USDT** example card at the top: fee APY 16.6% vs net −0.13% for the week.
3. Click a DEX button (e.g. **Meteora**) and sort by **Net APY**; untick **Hide high risk** to see what gets filtered and why.
4. Scroll the pool detail: the **Same pair on other DEXes** table, the **30-day chart**, and the **Range simulator** (set ±5% and press Simulate).
5. Open the **Same pair, every DEX** tab, then the **Top LP wallets** tab and click a wallet to see its positions.
6. Paste any Solana pool or wallet address into the search box and press **Enter** (or **Look up live**). Try pool `3nMFwZXwY1s1M5s8vYAHqd4wGs4iSxXE4LRoUMMYqEgF` or wallet `45ADcnEoJHRWQxHJ7gWr4xqDtAemvrM6DszrsLkZaPa9`.

## How CoinGecko API is used

All market data comes from the CoinGecko onchain (GeckoTerminal) Pro API, `x-cg-pro-api-key` header (`netyield/cg.py`):

| Endpoint | Used for |
|---|---|
| `/pools/megafilter` (`networks=solana`, per-DEX `dexes=`) | The pool universe: every Solana pool above the TVL and volume floors, per DEX |
| `/networks/solana/pools/multi/{addresses}` | Live lookup: up to 30 pools per call (the pools a wallet is in) |
| `/networks/solana/pools/{pool}/ohlcv/day` and `/hour` | Price ratio over 7 days → impermanent loss and net APY; hourly bars for pools younger than a day |
| `/networks/solana/pools/{pool}/ohlcv/day?limit=31` | 30-day chart: daily fees and running IL / net (live, `/api/pool`) |
| `/networks/solana/pools/{pool}/ohlcv/hour?limit=169` | Range simulator: hourly price and volume of the last 7 days (live, `/api/pool`) |
| `/networks/solana/pools/{pool}/info` | Token risk: mint/freeze authority, honeypot, holder distribution, developer holding, GT score |
| `/networks/solana/pools/{pool}/liquidity_events` | Add/remove history in the wallet view (CoinGecko covers PumpSwap and Meteora DAMM v2) |

A full scan makes about 10k CoinGecko calls (6 threads) and takes ~18 minutes. Every page showing this data carries "Data by CoinGecko".

## How Solana is used

Everything onchain is **read-only** RPC (`getMultipleAccounts`, `getProgramAccounts`, Helius DAS `getAssetBatch`); the code contains no signing.

- **Fee tier and LP share decoded from pool accounts**: Orca Whirlpool `fee_rate`/`protocol_fee_rate`; Meteora DLMM base + variable fee and `protocol_share`; Raydium CLMM/CPMM `AmmConfig`; Raydium AMM v4 fixed 0.25% (0.22% to LPs); PumpSwap global `FeeConfig` tiers; Meteora DAMM v2 fee scheduler.
- **LP positions**: Orca, Raydium CLMM and DAMM v2 position accounts (liquidity, ticks) valued from the pool's sqrt price; position owner = holder of the position NFT, found through the PDA `["position", nft_mint]` and Helius DAS.
- **Meteora DLMM**: `PositionV2` shares per bin, valued exactly from the `BinArray` accounts (PDA `["bin_array", pair, index]`), including the extension bins of wide positions.
- **Range simulator**: the pool's active liquidity and sqrt price (Orca Whirlpool, Raydium CLMM) and its two vault balances, so a simulated position's share of each hour's fees is its liquidity ÷ (pool liquidity + its own).
- **LP-token pools** (PumpSwap, Raydium AMM v4, CPMM): holders of the LP mint × pool reserves.

## Run it yourself

Python 3.11+, standard library only (pytest for tests).

```bash
cp .env.example .env        # fill in your own keys, then:
set -a; . ./.env; set +a

python -m netyield.scan --out data/scan.json      # pools, onchain fees, IL, net APY, risk (~18 min)
python -m netyield.lps data/scan.json --out data/lps.json   # top LP wallets (~4 min, needs a Helius RPC)
python tools/build_site.py                        # page + data into site/
python -m http.server -d site 8000                # open http://localhost:8000
python -m pytest -q                               # 17 tests
python tools/validate.py data/scan.json > VALIDATION.md
```

Live lookup locally: `python -c "from netyield.lookup import lookup; import json; print(json.dumps(lookup('3nMFwZXwY1s1M5s8vYAHqd4wGs4iSxXE4LRoUMMYqEgF'), indent=1)[:2000])"`.

**Deploy (Vercel)**: import the repo, no build command, output directory `site`; `api/lookup.py` becomes the `/api/lookup` function. Set `COINGECKO_API_KEY` and `HELIUS_RPC_URL` in the project's environment variables. `api/pool.py` serves `/api/pool` (30-day history + range simulation).

**Auto rescan**: `.github/workflows/rescan.yml` runs every 6 hours (and on demand). Add the repository secrets `COINGECKO_API_KEY` and, for LP wallets, `HELIUS_RPC_URL`; it commits fresh `site/scan.json` / `site/lps.json`, and Vercel redeploys.

## Validation

`VALIDATION.md` checks the scan against each venue's own API (65 non-high-risk Raydium and Orca pools, 8 Dec):

- Fee tier read from the chain = venue fee rate in **65 of 65** pools.
- TVL median gap 0.2% (Raydium) / 0.4% (Orca).
- Fee APY on the same basis (gross fee, venue volume): median gap 0.2% / 0.4%. The shown figure is lower on purpose: it uses CoinGecko volume and only the LP share of the fee.
- LP positions: CLMM positions sum to the pool's reserves; DLMM positions sum to 95–97% of reserves (the rest is limit orders).

## Limits (honest list)

- Net APY uses the **last 7 days**; it is a measurement of the past week, not a forecast.
- Concentrated-liquidity pools: IL uses the full-range formula `2√r/(1+r) − 1`; a narrow in-range position has more IL (and more fees) than shown.
- Meteora DLMM fees use the base fee as a floor when the variable fee is not active at scan time.
- The table is a snapshot from the last scan (time shown on the page); live lookup is real time.
- Range simulator: the pool's active liquidity is today's value, held constant over the 7 days; only Orca and Raydium CLMM pools for now (Meteora DLMM bins next).
- 30-day chart: daily fee APY uses today's TVL (CoinGecko OHLCV has no TVL history).
- Liquidity add/remove history only for PumpSwap and Meteora DAMM v2 (CoinGecko coverage).

## Layout

`netyield/cg.py` CoinGecko client · `fees.py` onchain fee decoders · `history.py`, `apy.py` IL and net APY · `risk.py` risk flags · `scan.py` the scan · `lps.py` LP positions and wallets · `lookup.py` live lookup · `sim.py` 30-day history and range simulator · `api/lookup.py` Vercel function · `tools/page.html` the page · `tests/`.
