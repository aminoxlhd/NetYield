"""7-day history from CoinGecko pool OHLCV: average daily volume and the
pair's own price move (base priced in the quote token), for IL.

Daily candles, newest first: [timestamp, open, high, low, close, volume].
"""
from .apy import full_range_il


def _candles(cg, address, currency, days):
    d = cg.get(f"/networks/solana/pools/{address}/ohlcv/day", aggregate=1, limit=days + 1, currency=currency)
    return ((d.get("data") or {}).get("attributes") or {}).get("ohlcv_list") or []


def pool_history(cg, address, days=7):
    """Return dict with vol_avg_usd, price_ratio (pair price now / `days` ago), il_fraction, days_used.

    The latest candle is today's partial day, so volume averages the `days` full days before it.
    Price ratio uses today's close vs the close `days` days earlier.
    """
    usd = _candles(cg, address, "usd", days)
    tok = _candles(cg, address, "token", days)
    out = {"vol_avg_usd": None, "price_ratio": None, "il_fraction": None, "days_used": 0}
    full = [c for c in usd[1:days + 1] if c and c[5] is not None]
    if full:
        out["vol_avg_usd"] = sum(float(c[5]) for c in full) / len(full)
        out["days_used"] = len(full)
    if len(tok) >= 2:
        now, then = float(tok[0][4]), float(tok[min(days, len(tok) - 1)][4])
        span = (int(tok[0][0]) - int(tok[min(days, len(tok) - 1)][0])) / 86400
        if now > 0 and then > 0 and span > 0:
            out["price_ratio"] = now / then
            out["il_fraction"] = full_range_il(now / then)
            out["il_span_days"] = span
    return out
