# NetYield demo video script (≤ 3 min)

Record the live site https://netyield-psi.vercel.app at 1440×900. Voice lines in quotes.

**0:00–0:25 The problem, with one real pool**
Show the SOL / USDT example card at the top, then click it.
"Most LP dashboards show fee APR. This SOL/USDT pool on Raydium paid 16.6% fee APY over the week of 1–8 December. But SOL fell 17% against USDT that week. After impermanent loss, an LP finished 0.13% behind someone who just held the two tokens. NetYield shows the number LPs actually get: net of IL."

**0:25–0:55 The pool detail**
Scroll the detail: fee tier 0.010%, LPs keep 84%, fee APY 24h / 7d, IL, "$1,000 → $/day", risk LOW, who provides the liquidity.
"The fee tier is read straight from the pool account on Solana, because CoinGecko doesn't have it for most Solana pools. Volume, TVL and price history come from the CoinGecko API. We validated the onchain fee tier against Raydium and Orca: 65 of 65 pools match."

**0:55–1:35 The whole market**
Back to the table. Click Meteora, then Orca, then Pump.fun. Sort by Net APY. Untick "Hide high risk" and point at a HIGH flag and its reasons.
"About 3,100 Solana pools across PumpSwap, Meteora, Orca and Raydium, ranked by net APY. Risk flags come from CoinGecko pool info: live mint or freeze authority, holder concentration, pool age. High risk is hidden by default."
Click "New pools": "Pools younger than a week get net since launch per day, not a fake annualised number."

**1:35–2:10 Who the LPs are**
Open Top LP wallets, click one wallet.
"We also read every LP position onchain: Orca and Raydium CLMM positions, Meteora DLMM bins, LP tokens. These are the biggest liquidity providers on Solana, what pools they're in, and whether they're in range."

**2:10–2:45 Live lookup**
Paste wallet 45ADcnEoJHRWQxHJ7gWr4xqDtAemvrM6DszrsLkZaPa9 in the search box, press Enter, wait for the panel.
"Paste any pool or wallet and NetYield reads the chain and CoinGecko live: 22 positions, $2.3M, each with its pool's net APY and risk."

**2:45–3:00 Close**
Show the README on GitHub.
"NetYield: read-only, open source, data by CoinGecko, built on Solana. Know your net before you LP."
