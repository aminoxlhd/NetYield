"""Risk flags for the token an LP would be exposed to, from CoinGecko pool info.

Each pool gets a level (LOW / MED / HIGH) and the reasons behind it, so the page can show
why. Thresholds are simple and written here on purpose: anyone can read and argue with them.
"""
import datetime as dt

QUOTES = {"So11111111111111111111111111111111111111112", "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
          "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"}  # SOL, USDC, USDT
PUMP_RATIO = 100  # a price up this much inside the 7-day window makes the pool HIGH


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def assess(info_rows, tvl_usd, pool_created_at, now=None, price_ratio=None):
    """Missing data is never "safe": it is a reason of its own, and no data at all is UNKNOWN.

    info_rows: data[] of /networks/solana/pools/{pool}/info. price_ratio: last price / first price
    of the 7-day window (or since launch). Returns (level, reasons, token)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    tokens = [r["attributes"] for r in info_rows if r.get("type") == "token"]
    risky = [t for t in tokens if t.get("address") not in QUOTES]
    hi, med = [], []
    if not tokens:
        return "UNKNOWN", ["no token data"], {}
    for t in risky:
        sym = t.get("symbol") or "?"
        if t.get("mint_authority") == "yes":
            hi.append(f"{sym}: mint authority live")
        if t.get("freeze_authority") == "yes":
            hi.append(f"{sym}: freeze authority live")
        if any(t.get(k) not in ("yes", "no") for k in ("mint_authority", "freeze_authority")):
            med.append(f"{sym}: mint or freeze authority not known")
        if t.get("is_honeypot") == "yes":
            hi.append(f"{sym}: flagged honeypot")
        # Top 10 includes pool vaults and exchanges, so the bar is high; big, listed tokens are skipped.
        top10 = _f(((t.get("holders") or {}).get("distribution_percentage") or {}).get("top_10"))
        count = (t.get("holders") or {}).get("count")
        holders = count or 0
        if count is None:
            med.append(f"{sym}: number of holders not known")
        elif count < 100:
            hi.append(f"{sym}: only {count} holders")
        established = t.get("coingecko_coin_id") and holders > 50_000
        if top10 is not None and not established:
            if top10 > 80:
                hi.append(f"{sym}: top 10 holders {top10:.0f}%")
            elif top10 > 50:
                med.append(f"{sym}: top 10 holders {top10:.0f}%")
        dev = _f(t.get("developer_holding_percentage"))
        if dev is not None and dev > 10:
            med.append(f"{sym}: developer holds {dev:.0f}%")
        score = _f(t.get("gt_score"))
        if score is not None and score < 50:
            med.append(f"{sym}: GT score {score:.0f}")
    if tvl_usd is not None and tvl_usd < 50_000:
        med.append(f"thin pool: TVL ${tvl_usd:,.0f}")
    if price_ratio is not None and price_ratio >= PUMP_RATIO:
        hi.append(f"price up {price_ratio:,.0f}x within 7 days")
    if pool_created_at:
        age_d = (now - dt.datetime.fromisoformat(pool_created_at.replace("Z", "+00:00"))).total_seconds() / 86400
        if age_d < 1:
            hi.append(f"pool is {age_d * 24:.0f} hours old")
        elif age_d < 7:
            med.append(f"pool is {age_d:.1f} days old")
    level = "HIGH" if hi else "MED" if med else "LOW"
    main = risky[0] if risky else {}
    return level, hi + med, {"symbol": main.get("symbol"), "address": main.get("address"),
                             "top10_pct": _f(((main.get("holders") or {}).get("distribution_percentage") or {}).get("top_10")),
                             "holders": (main.get("holders") or {}).get("count"),
                             "mint_authority": main.get("mint_authority"), "freeze_authority": main.get("freeze_authority"),
                             "gt_score": _f(main.get("gt_score"))}
