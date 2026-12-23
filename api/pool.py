"""Vercel Python function: GET /api/pool?address=<pool>&usd=1000&range=10 -> 30-day history + range simulation (JSON).

Needs the project environment variables COINGECKO_API_KEY and HELIUS_RPC_URL (a Helius mainnet URL; getProgramAccounts
and DAS are used). Read-only. Request rules, error texts and the 5-minute CDN cache: netyield/web.py.
"""
import os, sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from netyield.sim import pool_extras  # noqa: E402
from netyield.web import make_handler  # noqa: E402


class handler(make_handler("pool", lambda p: pool_extras(p["address"], p["usd"], p["range"]))):  # Vercel looks for a class named handler in this file
    pass
