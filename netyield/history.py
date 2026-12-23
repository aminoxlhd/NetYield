"""7-day history from CoinGecko pool OHLCV: average daily volume and the pair's own price move (base priced in the
quote token), for IL. Both come from the same candles over the same stretch of time.

The window runs from the open of the day `days` days ago (UTC) to now, so it is 7 to 8 days long and its real length is
returned. CoinGecko leaves out candles without trades: inside the window such a day counts as zero volume.
Candles, newest first: [timestamp, open, high, low, close, volume].
"""
import datetime as dt, time

from .apy import full_range_il

STEP = {"day": 86400, "hour": 3600}


def _candles(cg, address, currency, count, timeframe="day"):
    d = cg.get(f"/networks/solana/pools/{address}/ohlcv/{timeframe}", aggregate=1, limit=count, currency=currency)
    return ((d.get("data") or {}).get("attributes") or {}).get("ohlcv_list") or []


def unix(iso):
    return dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() if iso else None


def _window(cg, address, timeframe, count, created, now):
    """Volume, price ratio, IL and real length over the last `count` candles' time, the running one included."""
    now, step = now or time.time(), STEP[timeframe]
    start = now // step * step - (count - 1) * step
    usd = [c for c in _candles(cg, address, "usd", count, timeframe) if c and int(c[0]) >= start]
    tok = [c for c in _candles(cg, address, "token", count, timeframe) if c and int(c[0]) >= start]
    out = {"vol_avg_usd": None, "price_ratio": None, "il_fraction": None, "days_used": 0}
    if not tok:
        return out, 0
    first = int(tok[-1][0])
    if created and first <= created < first + step:  # the pool was born inside its first candle
        first = created
    span = (now - first) / 86400
    last_close, first_open = float(tok[0][4]), float(tok[-1][1])
    if span <= 0 or last_close <= 0 or first_open <= 0:
        return out, len(tok)
    if any(c[5] is not None for c in usd):
        out["vol_avg_usd"] = sum(float(c[5] or 0) for c in usd) / span
        out["days_used"] = span
    out["price_ratio"] = last_close / first_open
    out["il_fraction"] = full_range_il(out["price_ratio"])
    out["il_span_days"] = span
    return out, len(tok)


def pool_history(cg, address, days=7, created=None, now=None):
    """dict with vol_avg_usd (per day), price_ratio, il_fraction, days_used, il_span_days. created: unix time or None."""
    out, n = _window(cg, address, "day", days + 1, created, now)
    if n < 2:  # one daily candle: hourly ones say more
        return {"vol_avg_usd": None, "price_ratio": None, "il_fraction": None, "days_used": 0}
    return out


def young_pool_history(cg, address, hours=24, created=None, now=None):
    """For pools with less than two daily candles: the same from hourly candles, volume scaled to a day."""
    return _window(cg, address, "hour", hours + 1, created, now)[0]
