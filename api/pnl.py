"""Vercel Python function: GET /api/pnl?address=<wallet>[&closed=1] -> PnL of its LP positions from its own transactions (JSON).

Needs the project environment variables COINGECKO_API_KEY and HELIUS_RPC_URL (a Helius mainnet URL; getProgramAccounts
and DAS are used). Read-only. Request rules, error texts and the 5-minute CDN cache: netyield/web.py.
"""
import os, sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from netyield.pnl import wallet_pnl, wallet_closed  # noqa: E402
from netyield.web import make_handler  # noqa: E402


class handler(make_handler("pnl", lambda p: (wallet_closed if p.get("closed") else wallet_pnl)(p["address"]))):  # Vercel looks for a class named handler in this file
    pass
