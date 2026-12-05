"""Fee APY maths. All APYs are simple annualised rates (APR-style), in percent."""


def fee_apy(volume_24h_usd, fee_fraction, tvl_usd):
    """Fee APY % = daily volume x fee / TVL x 365. None if inputs are missing."""
    if not volume_24h_usd or fee_fraction is None or not tvl_usd or tvl_usd <= 0:
        return None
    return volume_24h_usd * fee_fraction / tvl_usd * 365 * 100


def full_range_il(price_ratio):
    """Impermanent loss of a full-range constant-product position (fraction, <= 0)."""
    if price_ratio <= 0:
        return -1.0
    return 2 * price_ratio ** 0.5 / (1 + price_ratio) - 1
