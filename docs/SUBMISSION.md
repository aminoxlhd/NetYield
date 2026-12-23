# Superteam submission: text ready to paste

This is the text as submitted on 15 Dec 2026. Corrections since then: "really earn" and "net APY" mean the result compared with holding, not a profit; scans run every 7 to 17 hours in practice, not every 6; pools without trades at the start of the 7 days have no 7-day figure (more than the 2% stated below until 23 Dec 2026). Current description: README.md.

Listing: "Long Tail: Trading & Financial Markets with Coingecko Data". Deadline 15 Dec 2026, 23:59 UTC.
The form has 7 fields. Fields 1, 3, 4, 5 and 7 are ready below. Fields 2 and 6 need you.

## Main link (live app)
https://netyield-psi.vercel.app

## 1. Public GitHub repository
https://github.com/aminoxlhd/NetYield

## 2. Demo video, up to 3 minutes
https://youtu.be/v3dKml7MWj4

## 3. Project name and one-line pitch
NetYield: see what you really earn as a Solana LP. Fee APY minus impermanent loss, with risk flags, for about 3,000 pools on PumpSwap, Meteora, Orca and Raydium, plus a page for every pool and every LP wallet.

## 4. What role does Coingecko API play in your project?
CoinGecko's onchain API is the market-data backbone. Without it there is no product.

- Pool universe: /onchain/pools/megafilter per DEX gives every Solana pool above our TVL and volume floors (about 3,000 pools, rescanned every 6 hours, around 10,000 calls per scan).
- Net yield: pool OHLCV (daily) gives the 7-day volume for fee APY and the pair's own price move for impermanent loss. Net APY = fee APY minus IL over the same 7 days. Pools whose candles do not cover exactly 7 days are flagged "Insufficient 7-day data" instead of shown with a wrong number.
- Live 30-day chart and range simulator: daily OHLCV (31 candles) and hourly OHLCV (169 candles) are fetched live per pool. The simulator replays the last 7 days hour by hour for a concentrated position.
- Risk flags: /pools/{pool}/info gives mint and freeze authority, honeypot flag, holder concentration, developer holding and GT score.
- Live lookup: /pools/multi prices every pool a wallet is in. liquidity_events gives add and remove history for PumpSwap and Meteora DAMM v2 pools.
- Wallet PnL: /pools/{pool}/ohlcv/day (token=base and token=quote) gives the USD price of each token on the day of every deposit and withdrawal, so each open position gets a real PnL and a result against simply holding. The same prices value the positions a wallet has already closed, and rank the largest LP wallets by real PnL.

Every page that shows this data carries "Data by CoinGecko".

## 5. How does your project use Solana?
NetYield reads Solana mainnet directly, read-only (no wallet, no signing).

- Fee tiers from the chain: CoinGecko's pool fee is empty for most Solana pools, so we decode each pool's own account: Orca Whirlpool fee and protocol fee, Meteora DLMM base and variable fee, Meteora DAMM v2 fee scheduler, Raydium CLMM and CPMM AmmConfig, Raydium AMM v4, and the PumpSwap fee config. We keep only the share that reaches LPs. Checked against Raydium's and Orca's own APIs: 89 of 89 pools match.
- LP positions: we read every position account of a pool (Orca, Raydium CLMM, Meteora DAMM v2 position NFTs; Meteora DLMM bins from BinArray accounts; LP-token holders for PumpSwap and Raydium AMM v4 / CPMM), value each one at the current price, and find its owner. That gives "who provides the liquidity" for each pool and a page for every wallet with all its positions, in range or out.
- Range simulator: the pool's active liquidity and price are read from the pool account, so a simulated position's share of fees is real, not assumed.
- Wallet PnL: each position's own transactions give every deposit, withdrawal and fee claim; fees earned and not collected yet are computed from chain state (fee growth inside the range from Orca and Raydium tick arrays, per-bin fee growth on Meteora DLMM), with no transaction simulated.

## 6. Team members' X handles
@Amine68078515

## 7. Any feedback on building with Coingecko API? (optional)
- megafilter with the dexes filter made a whole-market scan possible in one pass. Very useful.
- pool_fee_percentage is empty for most Solana pools, so we had to read fees from the chain. Filling it would help every yield tool.
- Daily OHLCV skips days without trades. That is reasonable, but a flag or zero-volume candles would prevent mixed-window mistakes (we hit one and now check the window).
- liquidity_events only covers PumpSwap and Meteora DAMM v2 on Solana. Orca, Raydium CLMM and Meteora DLMM coverage would be great.
- OHLCV has no TVL history, so historical fee APY has to use today's TVL.

## Screenshots (the listing asks for 2 to 4; they are also in the README)
1. docs/screenshots/1-net-apy-table.png
2. docs/screenshots/2-pool-page.png
3. docs/screenshots/3-wallet-page.png
4. docs/screenshots/5-30-days-and-range-simulator.png

## Checklist against the listing
- Live app link: yes.
- Public repo: yes.
- README with setup steps and .env.example (no keys): yes. Repo history checked for leaked keys: none.
- "How CoinGecko API is used" and "How Solana is used" sections: yes.
- 2 to 4 screenshots: yes (6 in the README).
- New project, built from 5 Dec 2026 (inside the 1 to 15 Dec window): stated in the README.
- CoinGecko attribution wherever data is shown: header and footer of every page.
- Demo video up to 3 minutes: https://youtu.be/v3dKml7MWj4
