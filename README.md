<p><img src="tools/assets/logo-banner.png" alt="NetYield" width="420"></p>

# NetYield

**See what a Solana LP gained or lost compared with just holding: swap fees minus impermanent loss, and what the deposit became, with risk flags.**

**Live app: https://netyield-psi.vercel.app** · **[Demo video (2:49)](https://youtu.be/v3dKml7MWj4)** · Data by [CoinGecko API](https://www.coingecko.com/en/api) · Read-only, no wallet, no signing.

Built for the CoinGecko × Superteam "Long Tail" hackathon (Trading track). The repo was created on 5 Dec 2026; everything here was built inside the 1–15 Dec window.

## Why fee APY is not enough

A fee APY says nothing about the two things that decide an LP's week: the price move of the token and the impermanent loss. NetYield shows three numbers side by side for every pool with 7 days of history:

- **Fee APY**: what the pool's fees paid per year, at the pace of the last 7 days.
- **Fees − IL, vs holding**: how much better or worse a full-range LP did than keeping the two tokens. Not a profit: when the token falls, holding loses too.
- **Deposit, 7 days**: what the deposit itself became, fees included, priced in the quote token.

## What it does

- **Pool table** for about 2,600 to 3,200 Solana pools (it changes with each scan) (TVL ≥ $10k, 24h volume ≥ $1k): fee APY (24h and 7d), IL over 7 days, fees minus IL compared with holding, and what a deposit became over the last 7 days.
- **DEX buttons**: All, Pump.fun (PumpSwap), Meteora (DLMM, DAMM v2), Orca, Raydium (CLMM, CPMM, AMM v4); the KPIs follow the button.
- **New pools tab**: pools younger than a week show the comparison with holding since launch and per day, with no annualised and no deposit figure.
- **Risk flags** (LOW / MED / HIGH, with the reasons): live mint or freeze authority, honeypot flag, top-10 holder concentration, developer holding, fewer than 100 holders, unknown authorities or holder count, low GT score, thin pool, pool age, price up 100x or more within 7 days. A pool without token data is UNKNOWN. "Hide high and unknown risk" is on by default.
- **Same pair, every DEX**: a tab that lists every pair traded on 2+ pools (e.g. SOL/USDC trades on 20+ pools across Meteora, Orca, Raydium and PumpSwap) ranked by fees minus IL of a full-range deposit over the last 7 days, and the gap between first and last. The pool detail shows the same comparison.
- **Last 30 days chart** (live): fees earned, impermanent loss and net vs holding for a full-range LP who joined 30 days ago, from CoinGecko daily OHLCV (not for Meteora DLMM).
- **Range simulator** (live, Orca and Raydium CLMM): pick an amount and a range (±1% to ±50%); NetYield replays the last 7 days hour by hour and shows time in range, fees, IL and net vs holding, next to a full-range position.
- **A page for every pool** (`/pool/<address>`): headline numbers, fee tier and its source, risk reasons, the same pair on other DEXes, the 30-day chart, the range simulator and who provides the liquidity. Works for any pool, also ones outside the scan (read live).
- **A page for every wallet** (`/wallet/<address>`): LP value, number of pools, how many positions are in range, value-weighted result of its pools vs holding, split by DEX, and every position read live. Pool and wallet pages link to each other.
- **Real PnL of any wallet** (on the wallet page, `/api/pnl`): every add, remove and fee claim is read from the position's own Solana transactions and valued at the CoinGecko daily price of that day. For each open position: deposited, taken out, fees earned and not collected yet, value now, PnL in USD, and the result against simply holding the same tokens (fees earned minus impermanent loss). When the deposits do not explain a position, or are older than the price history, the page says so instead of guessing.
- **Uncollected fees, computed from chain state** (`netyield/unclaimed.py`): for Orca Whirlpools (fixed and dynamic tick arrays) and Raydium CLMM, fee growth inside the range from the pool and the two boundary ticks; for Meteora DLMM, per-bin fee growth against the position's checkpoints. No transaction is simulated, and a read that fails a check adds nothing.
- **Closed positions**: pools a wallet has already left, found from the liquidity instructions (swaps ignored) in its latest 200 transactions, with realised PnL and the result against holding.
- **Best LPs by real PnL** tab: the largest LP wallets ranked by the PnL of their open positions, PnL % or result against holding; wallets with unread positions come last (`site/pnl.json`, refreshed by the `wallet-pnl` workflow).
- **No misleading 7-day numbers**: CoinGecko skips daily candles on days without trades. A pool whose candles do not reach back to the first of the last 7 days is taken out of the ranking and shows "Insufficient 7-day data" instead of a number.
- **Fresh data**: a GitHub Actions workflow is scheduled every 6 hours (GitHub often starts it late: 7 to 17 hours between scans were seen) and the site redeploys on its own. A scan older than 24 hours is marked OLD DATA.
- **Fee tier read from the chain**, not guessed (CoinGecko's `pool_fee_percentage` is null for most Solana pools).
- **Top LP wallets**: the ~1,400 biggest liquidity providers across the 300 largest non-high-risk pools, with their positions, share of pool and in/out of range.
- **Pool detail → "Who provides the liquidity"**: the top positions in a pool and what share each holds.
- **Live lookup**: paste **any** pool or wallet address and press Enter. A Vercel function reads the chain and CoinGecko live (pool ~1–2 s, a large wallet ~5 s).

## Screenshots

| | |
|---|---|
| ![Pool table with the example card](docs/screenshots/1-net-apy-table.png) | ![Pool page](docs/screenshots/2-pool-page.png) |
| Pool table and DEX buttons (all screenshots: 23 Dec 2026) | Pool page: fee tier from chain, same pair on other DEXes |
| ![Wallet page](docs/screenshots/3-wallet-page.png) | ![Same pair on every DEX](docs/screenshots/4-same-pair-every-dex.png) |
| Wallet page: PnL of the open positions and every LP position, read live | Same pair, every DEX: each pair ranked by the last 7 days compared with holding |
| ![30-day chart and range simulator](docs/screenshots/5-30-days-and-range-simulator.png) | ![Top LP wallets](docs/screenshots/6-top-lp-wallets.png) |
| Live 30-day chart and the ±5% range simulator on Orca SOL/USDC | Top LP wallets |

## Try it in 60 seconds (judges)

1. Open https://netyield-psi.vercel.app. The card at the top shows a pool of the current scan with a high fee APY whose deposit still lost value.
2. Click a DEX button (e.g. **Meteora**) and sort by **Fees − IL, vs holding**; untick **Hide high and unknown risk** to see what gets filtered and why.
3. Open a pool page: https://netyield-psi.vercel.app/pool/Czfq3xZZDmsdGdUyrNLtRhGc47cXcZtLG4crryfu44zE (SOL/USDC on Orca). Scroll to **Same pair on other DEXes**, the **30-day chart** and the **Range simulator** (set ±5% and press Simulate).
4. In **Who provides the liquidity**, click a wallet: you land on its wallet page, e.g. https://netyield-psi.vercel.app/wallet/45ADcnEoJHRWQxHJ7gWr4xqDtAemvrM6DszrsLkZaPa9.
5. Back on the main page, open the **Same pair, every DEX** tab and the **Top LP wallets** tab.
6. Paste any Solana pool or wallet address into the search box and press **Enter** (or **Look up live**).
7. A pool with missing days: https://netyield-psi.vercel.app/pool/AaCGocTxrRjqqRPsncCAYBGZJPS2faqsJzdpDizFufss shows "Insufficient 7-day data" instead of a wrong APY.

## How CoinGecko API is used

All market data comes from the CoinGecko onchain (GeckoTerminal) Pro API, `x-cg-pro-api-key` header (`netyield/cg.py`):

| Endpoint | Used for |
|---|---|
| `/pools/megafilter` (`networks=solana`, per-DEX `dexes=`) | The pool universe: every Solana pool above the TVL and volume floors, per DEX |
| `/networks/solana/pools/multi/{addresses}` | Live lookup: up to 30 pools per call (the pools a wallet is in) |
| `/networks/solana/pools/{pool}/ohlcv/day` and `/hour` | Price ratio over 7 days → impermanent loss and net APY; hourly bars for pools younger than a day |
| `/networks/solana/pools/{pool}/ohlcv/day?limit=31` | 30-day chart: daily fees and running IL / net (live, `/api/pool`) |
| `/networks/solana/pools/{pool}/ohlcv/day?token=base` and `token=quote` | USD price of each token on the day of every deposit and withdrawal → wallet PnL (live, `/api/pnl`) |
| `/networks/solana/pools/{pool}/ohlcv/hour?limit=169` | Range simulator: hourly price and volume of the last 7 days (live, `/api/pool`) |
| `/networks/solana/pools/{pool}/info` | Token risk: mint/freeze authority, honeypot, holder distribution, developer holding, GT score |
| `/networks/solana/pools/{pool}/liquidity_events` | Add/remove history in the wallet view (CoinGecko covers PumpSwap and Meteora DAMM v2) |

A full scan makes about 10k CoinGecko calls (6 threads) and takes 20 to 30 minutes. Every page showing this data carries "Data by CoinGecko".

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

python -m netyield.scan --out data/scan.json      # pools, onchain fees, IL, net APY, risk (20-30 min)
python -m netyield.lps data/scan.json --out data/lps.json   # top LP wallets (4-30 min by RPC plan, needs a Helius RPC)
python tools/build_site.py                        # page + data into site/
python -m http.server -d site 8000                # open http://localhost:8000
python -m pytest -q                               # tests
python tools/validate.py data/scan.json > VALIDATION.md
```

Live lookup locally: `python -c "from netyield.lookup import lookup; import json; print(json.dumps(lookup('3nMFwZXwY1s1M5s8vYAHqd4wGs4iSxXE4LRoUMMYqEgF'), indent=1)[:2000])"`.

**Deploy (Vercel)**: import the repo, no build command, output directory `site`; `api/lookup.py` becomes the `/api/lookup` function. Set `COINGECKO_API_KEY` and `HELIUS_RPC_URL` in the project's environment variables. `api/pool.py` serves `/api/pool` (30-day history + range simulation). `vercel.json` rewrites `/pool/<address>` and `/wallet/<address>` to the page.

**Auto rescan**: `.github/workflows/rescan.yml` runs every 6 hours (and on demand). Add the repository secrets `COINGECKO_API_KEY` and, for LP wallets, `HELIUS_RPC_URL`; it commits fresh `site/scan.json` / `site/lps.json`, and Vercel redeploys.

**Small scan (free CoinGecko plan)**: with the repository secret `COINGECKO_DEMO_KEY`, the same workflow runs `python -m netyield.small` once a day instead. It keeps the 150 most traded pools with at least $50k TVL and 7 days of history that are not high risk, within the 10,000 calls a month of the Demo plan. The API functions then answer from `netyield/small.json` and make no CoinGecko call, so the key is not needed on Vercel. In this mode there are no new-pool list, no lookup of pools outside the list, no wallet PnL and no add/remove history, and wallet positions get a dollar value only in listed pools. Dollar volumes are converted from the quote token at its average price of each day. To go back to the full scan, delete the secret, `netyield/small.json` and `state/small.json`.

## Validation

`VALIDATION.md` checks the scan against each venue's own API. Latest run: scan of 13 Dec 22:08 UTC, 89 non-high-risk Raydium and Orca pools.

- Fee tier read from the chain = the venue's trade fee rate in **89 of 89** pools (60 Raydium, 29 Orca).
- 5 of the Raydium pools also charge a creator fee (0.05% to 1.00%) that goes to the pool creator, not to LPs. Raydium's headline fee rate includes it; NetYield's LP fee leaves it out on purpose.
- TVL median gap 0.6% (Raydium) / 0.4% (Orca); 24h volume CoinGecko ÷ venue median 1.00.
- Fee APY on the same basis (gross fee, venue volume): within 20% in 89 of 89, median gap 1.1% / 0.4%. The shown figure uses only the LP share of the fee and CoinGecko's volume, so it differs more: within 20% in 63 of 89.
- **Not validated against another source**: IL, the comparison with holding, wallet PnL, and the fees of PumpSwap and Meteora.
- LP positions: CLMM positions sum to the pool's reserves; DLMM positions sum to 95–97% of reserves (the rest is limit orders).
- 7-day window: every ranked pool's window runs from the open of the day 7 days ago to now, 7 to 8 days, for price and volume alike (tested); pools with gaps are flagged, not ranked.

## Limits (honest list)

- The comparison with holding is **not a profit**: when the token falls, holding loses too. It uses the **last 7 days**; it is a measurement of the past week, not a forecast.
- Concentrated-liquidity pools: the fee APY shown is the pool average, which narrow positions earn. For the comparison with holding, Orca and Raydium CLMM fees are scaled to what a full-range deposit gets (its liquidity ÷ the pool's active liquidity today, `netyield/depth.py`), to match the full-range IL formula `2√r/(1+r) − 1`. Meteora DLMM, and DAMM v2 pools with their own price limits, get no such figure. A narrow in-range position has more IL and more fees: use the range simulator.
- Meteora DLMM fees use the base fee as a floor when the variable fee is not active at scan time.
- The table is a snapshot from the last scan (time shown on the page); pool pages, wallet pages and live lookup read the chain in real time.
- Wallet PnL reads up to 12 open positions per wallet (100 transactions each) and the wallet's latest 200 transactions for closed ones; a busy wallet gets a partial answer that says which positions were not read, and a wallet with 200 or more transactions gets no total for closed positions; uncollected fees are not read for Meteora DAMM v2; value now is the share of the pool × CoinGecko TVL plus uncollected fees; USD PnL needs the deposit to be inside CoinGecko's daily history (about 6 months), older positions show the comparison with holding only; SOL rent of position accounts counts as a small deposit.
- Pools without trades at the start of the 7 days get no 7-day figures at all (21 of 2,631 pools in the scan of 23 Dec 2026).
- Range simulator: the pool's active liquidity is today's value, held constant over the 7 days; only Orca and Raydium CLMM pools for now (Meteora DLMM bins next).
- 30-day chart: daily fee APY uses today's TVL (CoinGecko OHLCV has no TVL history).
- Liquidity add/remove history only for PumpSwap and Meteora DAMM v2 (CoinGecko coverage).

## Layout

`netyield/cg.py` CoinGecko client · `fees.py` onchain fee decoders · `history.py`, `apy.py` IL and net APY · `risk.py` risk flags · `scan.py` the scan · `lps.py` LP positions and wallets · `pnl.py` wallet PnL from its transactions · `unclaimed.py` uncollected fees from chain state · `leaderboard.py` PnL of the largest wallets · `depth.py` full-range share of the fees · `lookup.py` live lookup · `web.py` request rules of the API functions · `sim.py` 30-day history and range simulator · `small.py` the small daily scan for the free plan · `api/lookup.py` Vercel function · `tools/page.html` the page · `tests/`.

## Licence

The code is under the [MIT licence](LICENSE). The licence does not cover the NetYield name and logo, or the prices, volumes and TVL in the data files, which come from CoinGecko and stay under its terms.
