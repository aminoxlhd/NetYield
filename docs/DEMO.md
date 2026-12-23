# NetYield demo video script (≤ 3 min)

Written for the page of 15 December 2026. Since then the "Net APY" column is called "Fees − IL, vs holding" and a "Deposit, 7 days" column was added; the video still shows the old names.

Record https://netyield-psi.vercel.app in a 1440×900 browser window. Voice lines are in quotes; if you prefer no voice, put the same lines as captions. Total: about 2 min 50 s.

**0:00–0:25 The problem, one real pool** — main page, point at the card at the top.
"Every LP dashboard shows fee APR. This SOL/USDT pool on Raydium showed 16.6% fee APY in the week to 8 December. But SOL fell 17% that week. After impermanent loss, an LP ended 0.13% behind someone who simply held the two tokens. NetYield compares every pool with simply holding: fees minus impermanent loss."

**0:25–0:55 The whole market** — click Meteora, then Orca, then Pump.fun. Sort by Net APY. Untick "Hide high risk", point at a HIGH badge.
"It scans about three thousand Solana pools on PumpSwap, Meteora, Orca and Raydium, every six hours. Volume, TVL and price history come from the CoinGecko API. The fee tier is read from each pool's own account on Solana, because CoinGecko doesn't have it for most Solana pools. Risk flags hide tokens with a live mint authority or concentrated holders."

**0:55–1:35 One pool, everything** — open https://netyield-psi.vercel.app/pool/Czfq3xZZDmsdGdUyrNLtRhGc47cXcZtLG4crryfu44zE and scroll slowly.
"Every pool has its own page. SOL/USDC on Orca: net APY, the fee from the chain, and the same pair on every other DEX, so you can compare their last 7 days. This chart is the last 30 days: fees in green, impermanent loss in red, net in purple."
Set the range to ±5% and press Simulate.
"And the range simulator replays the last 7 days hour by hour with the pool's real liquidity: time in range, fees, impermanent loss and net against holding, next to a full-range position." (Read the two net numbers on screen out loud; they change every day.)

**1:35–2:15 Who the LPs are** — scroll to "Who provides the liquidity", click the first wallet; the wallet page opens.
"NetYield also reads every LP position on chain: Orca and Raydium positions, Meteora bins, LP tokens. Click a wallet and you get its page: LP value, how many positions are in range, and its net APY weighted by value."
Then open https://netyield-psi.vercel.app/wallet/45ADcnEoJHRWQxHJ7gWr4xqDtAemvrM6DszrsLkZaPa9.
"This one holds over two million dollars across about twenty pools. Any wallet or pool address works, read live."

**2:15–2:40 Honest numbers** — open https://netyield-psi.vercel.app/pool/AaCGocTxrRjqqRPsncCAYBGZJPS2faqsJzdpDizFufss, then show VALIDATION.md on GitHub.
"When a pool has days without trades, NetYield does not invent a 7-day APY. It says the data is insufficient. And the fee read from the chain matches the venue in 89 of 89 pools we checked."

**2:40–2:55 Close** — back to the main page, then the GitHub README.
"NetYield. Read-only, open source, data by CoinGecko, built on Solana. Know your net before you LP."

## Recording tips
- Use Loom, OBS or QuickTime (File → New Screen Recording). 1080p is enough.
- Open the four links in tabs before you start, so nothing loads on camera.
- Wait until the 30-day chart and the simulator have loaded (about 3 seconds) before scrolling to them.
- Upload to YouTube (unlisted is fine) or Loom and paste the link in the Superteam form.
